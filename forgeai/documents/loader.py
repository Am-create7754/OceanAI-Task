"""File validation and text extraction for PDF, TXT, Markdown, CSV and DOCX.

Every file yields either an ExtractedDocument or a DocumentRecord with status error/duplicate,
so one bad file never aborts a run.
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from forgeai.schemas import DocumentRecord

log = logging.getLogger(__name__)

SUPPORTED = {".pdf": "pdf", ".txt": "txt", ".md": "markdown", ".markdown": "markdown", ".csv": "csv", ".docx": "docx"}


@dataclass
class Segment:
    """A contiguous piece of text with location metadata (one page, one section, or a CSV row)."""

    text: str
    page: Optional[int] = None
    section: Optional[str] = None
    row: Optional[int] = None


@dataclass
class ExtractedDocument:
    record: DocumentRecord
    segments: list[Segment] = field(default_factory=list)
    csv_header: list[str] = field(default_factory=list)
    csv_rows: list[dict[str, str]] = field(default_factory=list)

    @property
    def full_text(self) -> str:
        return "\n\n".join(s.text for s in self.segments)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def clean_text(text: str) -> str:
    text = text.replace("\x00", " ").replace(" ", " ")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # de-hyphenate line-broken words
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


_HEADING = re.compile(r"^(#{1,6}\s+.+|(?:\d+(?:\.\d+)*\.?|[A-Z]\.)\s+[A-Z][^\n]{2,80}|[A-Z][A-Z0-9 &/,()\-]{3,70})$")


def detect_heading(line: str) -> Optional[str]:
    s = line.strip()
    if not s or len(s) > 90 or s.endswith((".", ",", ";", ":")) and not s.startswith("#"):
        return None
    if _HEADING.match(s):
        return s.lstrip("#").strip()
    words = s.split()
    # short Title Case line without sentence punctuation, e.g. "S-101 Kestrel Marine Engine Parts"
    if 2 <= len(words) <= 9 and len(s) <= 70 and not s.endswith((".", ",", ";", ":", ")")):
        caps = sum(1 for w in words if w[:1].isupper() or w[:1].isdigit())
        if caps / len(words) >= 0.75 and words[0][:1].isupper():
            return s
    return None


def _read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _sectionize(text: str, page: Optional[int] = None, start_section: Optional[str] = None) -> list[Segment]:
    """Split text into segments at detected headings, remembering the active heading."""
    segs: list[Segment] = []
    current = start_section
    buf: list[str] = []
    for line in text.splitlines():
        h = detect_heading(line)
        if h:
            if "".join(buf).strip():
                segs.append(Segment("\n".join(buf).strip(), page=page, section=current))
            buf = [line.strip()]
            current = h
        else:
            buf.append(line)
    if "".join(buf).strip():
        segs.append(Segment("\n".join(buf).strip(), page=page, section=current))
    return segs


def _extract_pdf(path: Path) -> list[Segment]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:
            raise ValueError("PDF is encrypted") from exc
    segs: list[Segment] = []
    section: Optional[str] = None
    for i, page in enumerate(reader.pages, start=1):
        try:
            txt = clean_text(page.extract_text() or "")
        except Exception as exc:  # a single broken page must not lose the document
            log.warning("page %d of %s failed to extract: %s", i, path.name, exc)
            continue
        if not txt:
            continue
        page_segs = _sectionize(txt, page=i, start_section=section)
        if page_segs:
            section = page_segs[-1].section
        segs.extend(page_segs)
    return segs


def _extract_docx(path: Path) -> list[Segment]:
    import docx  # python-docx

    d = docx.Document(str(path))
    segs: list[Segment] = []
    section: Optional[str] = None
    buf: list[str] = []
    for p in d.paragraphs:
        style = (p.style.name or "").lower() if p.style is not None else ""
        text = p.text.strip()
        if not text:
            continue
        if style.startswith("heading") or style == "title":
            if buf:
                segs.append(Segment(clean_text("\n".join(buf)), section=section))
            section, buf = text, [text]
        else:
            buf.append(text)
    if buf:
        segs.append(Segment(clean_text("\n".join(buf)), section=section))
    for t_i, table in enumerate(d.tables, start=1):
        rows = [" | ".join(c.text.strip() for c in r.cells) for r in table.rows]
        if rows:
            segs.append(Segment("\n".join(rows), section=f"Table {t_i}"))
    return segs


def _extract_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    text = _read_text_file(path)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    header = [h.strip() for h in (reader.fieldnames or []) if h is not None]
    if not header:
        raise ValueError("CSV has no header row")
    rows = []
    for row in reader:
        clean = {str(k).strip(): (str(v).strip() if v is not None else "") for k, v in row.items() if k is not None}
        if any(clean.values()):
            rows.append(clean)
    if not rows:
        raise ValueError("CSV has a header but no data rows")
    return header, rows


def csv_row_to_text(header: list[str], row: dict[str, str]) -> str:
    return "; ".join(f"{h}: {row.get(h, '')}" for h in header if row.get(h, "") != "")


def load_document(path: Path, doc_id: str, seen_hashes: Optional[dict[str, str]] = None, max_mb: int = 25) -> ExtractedDocument:
    """Validate and extract one file. Never raises for content problems; status carries the outcome."""
    path = Path(path)
    ext = path.suffix.lower()
    doc_type = SUPPORTED.get(ext, ext.lstrip(".") or "unknown")
    size = path.stat().st_size if path.exists() else 0
    rec = DocumentRecord(doc_id=doc_id, filename=path.name, doc_type=doc_type, path=str(path), sha256="", size_bytes=size)

    def fail(status: str, msg: str) -> ExtractedDocument:
        rec.status = status  # type: ignore[assignment]
        rec.message = msg
        log.warning("document %s: %s", path.name, msg)
        return ExtractedDocument(rec)

    if not path.exists():
        return fail("error", "file not found")
    if ext not in SUPPORTED:
        return fail("skipped", f"unsupported file type '{ext}' (supported: {', '.join(sorted(set(SUPPORTED)))})")
    if size == 0:
        return fail("error", "file is empty")
    if size > max_mb * 1024 * 1024:
        return fail("error", f"file larger than {max_mb} MB")
    rec.sha256 = sha256_file(path)
    if seen_hashes is not None:
        if rec.sha256 in seen_hashes:
            return fail("duplicate", f"identical content to {seen_hashes[rec.sha256]}; ignored")
        seen_hashes[rec.sha256] = path.name

    out = ExtractedDocument(rec)
    try:
        if doc_type == "pdf":
            out.segments = _extract_pdf(path)
            rec.pages = max((s.page or 0) for s in out.segments) if out.segments else 0
        elif doc_type in ("txt", "markdown"):
            out.segments = _sectionize(clean_text(_read_text_file(path)))
        elif doc_type == "docx":
            out.segments = _extract_docx(path)
        elif doc_type == "csv":
            header, rows = _extract_csv(path)
            out.csv_header, out.csv_rows = header, rows
            rec.csv_columns, rec.csv_rows = header, len(rows)
            out.segments = [Segment(csv_row_to_text(header, r), row=i + 1, section=path.stem) for i, r in enumerate(rows)]
    except Exception as exc:
        return fail("error", f"extraction failed: {type(exc).__name__}: {exc}")

    if not out.segments or not out.full_text.strip():
        hint = " (scanned/image-only PDF? OCR is not supported)" if doc_type == "pdf" else ""
        rec.status = "error"
        rec.message = "no extractable text" + hint
        return out
    rec.headings = list(dict.fromkeys(s.section for s in out.segments if s.section and doc_type != "csv"))[:40]
    if len(out.full_text) < 200 and doc_type != "csv":
        rec.status = "warning"
        rec.message = "very little text extracted; document may be mostly images"
    return out
