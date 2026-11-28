"""Embedding providers: Ollama (default), OpenAI-compatible, and a deterministic hashing embedder
used for offline unit tests (never silently substituted in a real run)."""
from __future__ import annotations

import hashlib
import logging
import math
import re
from typing import Protocol

import numpy as np
import requests

from forgeai.config import Settings

log = logging.getLogger(__name__)


class EmbeddingError(RuntimeError):
    pass


class Embedder(Protocol):
    name: str
    model: str

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


def _normalize(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


class OllamaEmbedder:
    name = "ollama"

    def __init__(self, model: str, host: str, batch: int = 32, timeout: int = 120):
        self.model = model
        self.host = host.rstrip("/")
        self.batch = batch
        self.timeout = timeout
        # nomic-style models are trained with task prefixes; using them measurably improves retrieval
        self._prefix = "nomic" in model.lower()

    def _embed(self, texts: list[str]) -> np.ndarray:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch):
            part = texts[i : i + self.batch]
            try:
                r = requests.post(f"{self.host}/api/embed", json={"model": self.model, "input": part}, timeout=self.timeout)
            except requests.RequestException as exc:
                raise EmbeddingError(f"Ollama embeddings unreachable: {exc}") from exc
            if r.status_code == 404:
                raise EmbeddingError(f"Embedding model '{self.model}' missing. Run: ollama pull {self.model}")
            if r.status_code >= 400:
                raise EmbeddingError(f"Ollama embed error {r.status_code}: {r.text[:200]}")
            out.extend(r.json()["embeddings"])
        return _normalize(np.asarray(out, dtype=np.float32))

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return self._embed([("search_document: " + t) if self._prefix else t for t in texts])

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed([("search_query: " + text) if self._prefix else text])[0]


class OpenAIEmbedder:
    name = "openai"

    def __init__(self, model: str, base_url: str, api_key: str):
        if not api_key:
            raise EmbeddingError("OPENAI_API_KEY not set")
        self.model, self.base_url, self.api_key = model, base_url.rstrip("/"), api_key

    def _embed(self, texts: list[str]) -> np.ndarray:
        r = requests.post(
            f"{self.base_url}/embeddings",
            json={"model": self.model, "input": texts},
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=120,
        )
        if r.status_code >= 400:
            raise EmbeddingError(f"embedding API error {r.status_code}: {r.text[:200]}")
        return _normalize(np.asarray([d["embedding"] for d in r.json()["data"]], dtype=np.float32))

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return self._embed(texts)

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed([text])[0]


_TOKEN = re.compile(r"[a-z0-9]+")


class HashingEmbedder:
    """Deterministic bag-of-words + char-trigram hashing embedder. Test/offline use only."""

    name = "hashing"

    def __init__(self, model: str = "hashing-512", dim: int = 512):
        self.model = model
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        toks = _TOKEN.findall(text.lower())
        feats = toks + [t[i : i + 3] for t in toks for i in range(max(1, len(t) - 2))]
        for f in feats:
            h = int(hashlib.md5(f.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0 if (h >> 20) & 1 else -1.0
        n = math.sqrt(float((v * v).sum())) or 1.0
        return v / n

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._vec(t) for t in texts]) if texts else np.zeros((0, self.dim), dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text)


_FASTEMBED_MODELS: dict[str, object] = {}


class FastEmbedder:
    """In-process ONNX embeddings (fastembed). No server, no GPU - used for cloud hosting where Ollama is absent."""

    name = "fastembed"

    def __init__(self, model: str = "BAAI/bge-small-en-v1.5"):
        self.model = model if "/" in model else "BAAI/bge-small-en-v1.5"

    def _m(self):
        if self.model not in _FASTEMBED_MODELS:
            from fastembed import TextEmbedding

            _FASTEMBED_MODELS[self.model] = TextEmbedding(self.model)
        return _FASTEMBED_MODELS[self.model]

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        return _normalize(np.asarray(list(self._m().passage_embed(texts)), dtype=np.float32))

    def embed_query(self, text: str) -> np.ndarray:
        return _normalize(np.asarray(list(self._m().query_embed([text])), dtype=np.float32))[0]


def ollama_available(settings: Settings) -> bool:
    try:
        return requests.get(f"{settings.ollama_host.rstrip('/')}/api/tags", timeout=2).ok
    except requests.RequestException:
        return False


def make_embedder(provider: str, model: str, settings: Settings) -> Embedder:
    provider = (provider or "ollama").lower()
    if provider == "fastembed":
        return FastEmbedder(model)
    if provider == "ollama":
        return OllamaEmbedder(model, settings.ollama_host)
    if provider in {"openai", "openai_compat", "api"}:
        return OpenAIEmbedder(model, settings.openai_base_url, settings.openai_api_key)
    if provider == "hashing":
        return HashingEmbedder(model)
    raise EmbeddingError(f"unknown embedding provider {provider}")
