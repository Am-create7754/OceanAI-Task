"""A Corpus = the set of successfully ingested documents for one run, plus a compact profile that
lets small models 'see' the whole knowledge base without reading all of it."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from forgeai.documents.chunker import chunk_document
from forgeai.documents.loader import SUPPORTED, ExtractedDocument, load_document
from forgeai.schemas import Chunk, ChunkingConfig, DocumentRecord

log = logging.getLogger(__name__)


@dataclass
class Corpus:
    documents: list[ExtractedDocument] = field(default_factory=list)
    rejected: list[DocumentRecord] = field(default_factory=list)

    @property
    def usable(self) -> list[ExtractedDocument]:
        return [d for d in self.documents if d.record.status in ("ok", "warning")]

    @property
    def records(self) -> list[DocumentRecord]:
        return [d.record for d in self.documents] + self.rejected

    @property
    def csv_docs(self) -> list[ExtractedDocument]:
        return [d for d in self.usable if d.record.doc_type == "csv"]

    def chunks(self, cfg: ChunkingConfig) -> list[Chunk]:
        out: list[Chunk] = []
        for d in self.usable:
            cs = chunk_document(d, cfg)
            d.record.chunks = len(cs)
            out.extend(cs)
        return out

    def total_chars(self) -> int:
        return sum(len(d.full_text) for d in self.usable)

    def profile(self, max_chars_per_doc: int = 450) -> str:
        """Human/LLM-readable digest of the knowledge base: names, structure, opening text, CSV schema."""
        parts = []
        for d in self.usable:
            r = d.record
            if r.doc_type == "csv":
                sample = "\n".join("  - " + "; ".join(f"{k}={v}" for k, v in row.items()) for row in d.csv_rows[:3])
                parts.append(
                    f"### {r.filename} (CSV table, {r.csv_rows} rows)\nColumns: {', '.join(r.csv_columns)}\nSample rows:\n{sample}"
                )
            else:
                heads = "; ".join(r.headings[:18])
                opening = d.full_text[:max_chars_per_doc].replace("\n", " ")
                parts.append(
                    f"### {r.filename} ({r.doc_type}, {r.pages or 'n/a'} pages, {len(d.full_text)} chars)\n"
                    f"Section headings: {heads or 'none detected'}\nOpening text: {opening}"
                )
        return "\n\n".join(parts) if parts else "(no usable documents)"


def ingest_folder(folder: Path, max_mb: int = 25) -> Corpus:
    folder = Path(folder)
    corpus = Corpus()
    seen: dict[str, str] = {}
    files = sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.startswith((".", "~$")))
    for i, path in enumerate(files, start=1):
        doc = load_document(path, doc_id=f"d{i:02d}", seen_hashes=seen, max_mb=max_mb)
        if doc.record.status in ("ok", "warning"):
            corpus.documents.append(doc)
        else:
            corpus.rejected.append(doc.record)
    log.info("ingested %d usable documents, %d rejected", len(corpus.usable), len(corpus.rejected))
    return corpus


__all__ = ["Corpus", "ingest_folder", "SUPPORTED"]
