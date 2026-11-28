"""Section-aware chunking with overlap. CSV rows become self-describing record chunks."""
from __future__ import annotations

import hashlib
import re

from forgeai.documents.loader import ExtractedDocument, Segment, csv_row_to_text
from forgeai.schemas import Chunk, ChunkingConfig

_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|\n{2,}|\n(?=[-*•]\s|\d+[.)]\s)")


def _split_units(text: str) -> list[str]:
    """Split into sentence/bullet units so chunks never cut through the middle of a sentence."""
    return [re.sub(r"\s*\n\s*", " ", u).strip() for u in _SENT.split(text) if u and u.strip()]


def _windows(units: list[str], size: int, overlap: int) -> list[str]:
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for u in units:
        if len(u) > size:  # pathological long unit: hard wrap
            for i in range(0, len(u), max(1, size - overlap)):
                piece = u[i : i + size]
                if cur:
                    chunks.append(" ".join(cur))
                    cur, cur_len = [], 0
                chunks.append(piece)
            continue
        if cur_len + len(u) + 1 > size and cur:
            chunks.append(" ".join(cur))
            # carry trailing units as overlap
            carry: list[str] = []
            carry_len = 0
            for prev in reversed(cur):
                if carry_len + len(prev) > overlap:
                    break
                carry.insert(0, prev)
                carry_len += len(prev) + 1
            cur, cur_len = carry, carry_len
        cur.append(u)
        cur_len += len(u) + 1
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def _cid(doc_id: str, idx: int, text: str) -> str:
    return f"{doc_id}-c{idx:03d}-{hashlib.sha1(text.encode()).hexdigest()[:6]}"


def chunk_document(doc: ExtractedDocument, cfg: ChunkingConfig) -> list[Chunk]:
    rec = doc.record
    chunks: list[Chunk] = []
    if rec.doc_type == "csv":
        rows = doc.csv_rows
        n = cfg.csv_rows_per_chunk
        for start in range(0, len(rows), n):
            group = rows[start : start + n]
            text = f"[{rec.filename}] " + "\n".join(csv_row_to_text(doc.csv_header, r) for r in group)
            chunks.append(
                Chunk(
                    chunk_id=_cid(rec.doc_id, len(chunks), text),
                    doc_id=rec.doc_id,
                    source=rec.filename,
                    doc_type="csv",
                    text=text,
                    section=rec.filename,
                    row_start=start + 1,
                    row_end=start + len(group),
                )
            )
        return chunks

    # merge consecutive small segments of the same section/page before windowing
    merged: list[Segment] = []
    for seg in doc.segments:
        if merged and merged[-1].section == seg.section and merged[-1].page == seg.page and len(merged[-1].text) + len(seg.text) < cfg.chunk_size:
            merged[-1] = Segment(merged[-1].text + "\n" + seg.text, page=seg.page, section=seg.section)
        else:
            merged.append(Segment(seg.text, page=seg.page, section=seg.section))

    offset = 0
    for seg in merged:
        text = seg.text
        if seg.section and text.startswith(seg.section):  # heading is re-attached on its own line below
            text = text[len(seg.section):].strip()
        for piece in _windows(_split_units(text), cfg.chunk_size, cfg.chunk_overlap):
            if len(piece.strip()) < 25:
                continue
            # prefix the section title so retrieval and the model both see the context
            body = f"{seg.section}\n{piece}" if seg.section else piece
            chunks.append(
                Chunk(
                    chunk_id=_cid(rec.doc_id, len(chunks), body),
                    doc_id=rec.doc_id,
                    source=rec.filename,
                    doc_type=rec.doc_type,
                    text=body,
                    page=seg.page,
                    section=seg.section,
                    char_start=offset,
                )
            )
            offset += len(piece)
    return chunks
