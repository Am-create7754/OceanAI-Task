"""Persistent hybrid retrieval: dense vectors (ChromaDB, or a NumPy fallback) fused with BM25.

Dense cosine similarity is kept on every result because it is the interpretable relevance signal
used by the runtime's refusal gate and by the retrieval inspector.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
from collections import Counter
from pathlib import Path
from typing import Optional

import numpy as np

from forgeai.retrieval.embeddings import Embedder
from forgeai.schemas import Chunk, RetrievedChunk

log = logging.getLogger(__name__)

_WORD = re.compile(r"[a-z0-9]+(?:[-_/.][a-z0-9]+)*")
_STOP = set(
    "a an the of to in on for and or is are was were be been by with as at from that this these those it its "
    "what which who whom how when where why do does did can could should would will shall may might i we you "
    "our your their my me us them he she they there here not no any all about into than then so if".split()
)


def tokenize(text: str) -> list[str]:
    toks = []
    for t in _WORD.findall(text.lower()):
        if t in _STOP:
            continue
        toks.append(t)
        if any(c in t for c in "-_/."):  # keep compound identifiers AND their parts
            toks.extend(p for p in re.split(r"[-_/.]", t) if p and p not in _STOP)
    return toks


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.4, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = docs
        self.N = len(docs)
        self.avgdl = (sum(len(d) for d in docs) / self.N) if self.N else 0.0
        self.tf = [Counter(d) for d in docs]
        df: Counter = Counter()
        for d in docs:
            df.update(set(d))
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()}

    def scores(self, query: list[str]) -> np.ndarray:
        out = np.zeros(self.N, dtype=np.float32)
        for i, tf in enumerate(self.tf):
            dl = len(self.docs[i]) or 1
            s = 0.0
            for t in query:
                f = tf.get(t)
                if not f:
                    continue
                s += self.idf.get(t, 0.0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1)))
            out[i] = s
        return out


_CHROMA_CLIENTS: dict[str, object] = {}
_CHROMA_LOCK = threading.Lock()


def _chroma_client(path: Path):
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    key = str(path.resolve())
    with _CHROMA_LOCK:
        if key not in _CHROMA_CLIENTS:
            _CHROMA_CLIENTS[key] = chromadb.PersistentClient(path=key, settings=ChromaSettings(anonymized_telemetry=False))
        return _CHROMA_CLIENTS[key]


def index_key(chunks: list[Chunk], embedder_name: str) -> str:
    h = hashlib.sha1(embedder_name.encode())
    for c in chunks:
        h.update(c.chunk_id.encode())
    return h.hexdigest()[:16]


class KnowledgeIndex:
    """Build once, persist, reload. Search returns RetrievedChunk with dense + lexical scores."""

    def __init__(self, chunks: list[Chunk], embeddings: np.ndarray, embedder: Embedder, path: Path, backend: str):
        self.chunks = chunks
        self.by_id = {c.chunk_id: c for c in chunks}
        self.embedder = embedder
        self.path = path
        self.backend = backend
        self._emb = embeddings  # always kept in memory (small corpora) for exact cosine scores
        self._bm25 = BM25([tokenize(c.text) for c in chunks])
        self._collection = None
        if backend == "chroma":
            try:
                client = _chroma_client(path / "chroma")
                self._collection = client.get_or_create_collection("chunks", metadata={"hnsw:space": "cosine"})
            except Exception as exc:  # explicit, logged degradation
                log.warning("ChromaDB unavailable (%s); using exact NumPy search", exc)
                self.backend = "numpy"

    # ------------------------------------------------------------------ build / load
    @classmethod
    def build_or_load(cls, chunks: list[Chunk], embedder: Embedder, root: Path, backend: str = "chroma") -> "KnowledgeIndex":
        key = index_key(chunks, f"{embedder.name}:{embedder.model}")
        path = Path(root) / key
        emb_file = path / "embeddings.npy"
        meta_file = path / "chunks.json"
        if emb_file.exists() and meta_file.exists():
            stored = [Chunk.model_validate(c) for c in json.loads(meta_file.read_text(encoding="utf-8"))]
            if [c.chunk_id for c in stored] == [c.chunk_id for c in chunks]:
                emb = np.load(emb_file)
                idx = cls(stored, emb, embedder, path, backend)
                idx._ensure_chroma()
                return idx
        path.mkdir(parents=True, exist_ok=True)
        log.info("embedding %d chunks with %s:%s", len(chunks), embedder.name, embedder.model)
        emb = embedder.embed_documents([c.text for c in chunks]) if chunks else np.zeros((0, 8), dtype=np.float32)
        np.save(emb_file, emb)
        meta_file.write_text(json.dumps([c.model_dump() for c in chunks], ensure_ascii=False), encoding="utf-8")
        idx = cls(chunks, emb, embedder, path, backend)
        idx._ensure_chroma()
        return idx

    def _ensure_chroma(self) -> None:
        if self._collection is None or not self.chunks:
            return
        try:
            if self._collection.count() == len(self.chunks):
                return
            ids = [c.chunk_id for c in self.chunks]
            metas = [
                {"source": c.source, "page": c.page or 0, "section": (c.section or "")[:200], "doc_type": c.doc_type}
                for c in self.chunks
            ]
            for i in range(0, len(ids), 256):
                self._collection.upsert(
                    ids=ids[i : i + 256],
                    embeddings=self._emb[i : i + 256].tolist(),
                    documents=[c.text for c in self.chunks[i : i + 256]],
                    metadatas=metas[i : i + 256],
                )
        except Exception as exc:
            log.warning("ChromaDB upsert failed (%s); falling back to NumPy search", exc)
            self._collection = None
            self.backend = "numpy"

    # ------------------------------------------------------------------ search
    def _dense(self, qv: np.ndarray, n: int) -> list[tuple[int, float]]:
        if self._collection is not None:
            try:
                res = self._collection.query(query_embeddings=[qv.tolist()], n_results=min(n, len(self.chunks)))
                pos = {c.chunk_id: i for i, c in enumerate(self.chunks)}
                return [(pos[cid], 1.0 - float(d)) for cid, d in zip(res["ids"][0], res["distances"][0]) if cid in pos]
            except Exception as exc:
                log.warning("Chroma query failed (%s); exact search used", exc)
        sims = self._emb @ qv
        order = np.argsort(-sims)[:n]
        return [(int(i), float(sims[i])) for i in order]

    def search(
        self, query: str, top_k: int = 5, mode: str = "hybrid", lexical_weight: float = 0.5, sources: Optional[set[str]] = None
    ) -> list[RetrievedChunk]:
        if not self.chunks or not query.strip():
            return []
        qv = self.embedder.embed_query(query)
        pool = max(top_k * 4, 20)
        dense = self._dense(qv, pool)
        exact = self._emb @ qv  # exact cosine for every chunk (cheap at this scale)
        lex = self._bm25.scores(tokenize(query))
        rrf: dict[int, float] = {}
        for rank, (i, _) in enumerate(dense):
            rrf[i] = rrf.get(i, 0.0) + (1 - lexical_weight if mode == "hybrid" else 1.0) / (60 + rank)
        if mode == "hybrid" and lexical_weight > 0:
            for rank, i in enumerate(np.argsort(-lex)[:pool]):
                if lex[i] <= 0:
                    break
                rrf[int(i)] = rrf.get(int(i), 0.0) + lexical_weight / (60 + rank)
        ordered = sorted(rrf.items(), key=lambda kv: -kv[1])
        out: list[RetrievedChunk] = []
        lmax = float(lex.max()) if len(lex) and lex.max() > 0 else 1.0
        for i, _ in ordered:
            c = self.chunks[i]
            if sources and c.source not in sources:
                continue
            out.append(
                RetrievedChunk(chunk=c, score=round(float(exact[i]), 4), lexical_score=round(float(lex[i]) / lmax, 4), fused_rank=len(out) + 1)
            )
            if len(out) >= top_k:
                break
        return out

    def top_similarity(self, query: str) -> float:
        if not self.chunks:
            return 0.0
        return float((self._emb @ self.embedder.embed_query(query)).max())
