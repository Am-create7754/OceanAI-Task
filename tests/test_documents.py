from pathlib import Path

from forgeai.documents.chunker import chunk_document
from forgeai.documents.corpus import ingest_folder
from forgeai.documents.loader import detect_heading, load_document
from forgeai.schemas import ChunkingConfig
from tests.conftest import HR_DOCS, PROC_DOCS


def test_pdf_extraction_pages_and_headings():
    doc = load_document(HR_DOCS / "Leave_Policy.pdf", "d01")
    assert doc.record.status == "ok"
    assert doc.record.pages >= 1
    assert "3. Carry-Over of Unused Leave" in doc.record.headings
    assert "22 working days" in doc.full_text


def test_csv_processing_rows_become_records():
    doc = load_document(PROC_DOCS / "parts_catalogue.csv", "d01")
    assert doc.record.status == "ok"
    assert "unit_price_usd" in doc.record.csv_columns
    assert doc.record.csv_rows == 35
    chunks = chunk_document(doc, ChunkingConfig(csv_rows_per_chunk=1))
    assert len(chunks) == 35
    assert chunks[0].row_start == 1 and "part_number: MP-4471" in chunks[0].text


def test_txt_and_markdown(tmp_path: Path):
    (tmp_path / "a.txt").write_text("FIRST SECTION\nSome policy text that is long enough to be a chunk of text.\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("# Title\n## Rules\nRule one applies to everyone in the office at all times.\n", encoding="utf-8")
    c = ingest_folder(tmp_path)
    assert {d.record.filename for d in c.usable} == {"a.txt", "b.md"}
    md = next(d for d in c.usable if d.record.filename == "b.md")
    assert "Rules" in md.record.headings


def test_docx_extraction(tmp_path: Path):
    import docx

    d = docx.Document()
    d.add_heading("Expenses", level=1)
    d.add_paragraph("Claims must be submitted within 30 days with receipts attached.")
    d.save(tmp_path / "x.docx")
    doc = load_document(tmp_path / "x.docx", "d01")
    assert doc.record.status in ("ok", "warning")  # very short docs are flagged, not rejected
    assert "30 days" in doc.full_text and doc.segments[0].section == "Expenses"


def test_bad_files_do_not_crash(tmp_path: Path):
    (tmp_path / "empty.txt").write_text("", encoding="utf-8")
    (tmp_path / "image.png").write_bytes(b"\x89PNG....")
    (tmp_path / "broken.pdf").write_bytes(b"%PDF-1.4 this is not really a pdf")
    (tmp_path / "header_only.csv").write_text("a,b,c\n", encoding="utf-8")
    (tmp_path / "good.txt").write_text("A valid document with enough text to be useful for retrieval tests.", encoding="utf-8")
    (tmp_path / "dup.txt").write_text("A valid document with enough text to be useful for retrieval tests.", encoding="utf-8")
    c = ingest_folder(tmp_path)
    status = {r.filename: r.status for r in c.records}
    assert status["empty.txt"] == "error"
    assert status["image.png"] == "skipped"
    assert status["broken.pdf"] == "error"
    assert status["header_only.csv"] == "error"
    assert sorted([status["good.txt"], status["dup.txt"]]) == ["duplicate", "warning"]
    assert len(c.usable) == 1


def test_chunk_overlap_and_size():
    doc = load_document(HR_DOCS / "Employee_Benefits.pdf", "d01")
    chunks = chunk_document(doc, ChunkingConfig(chunk_size=300, chunk_overlap=100))
    assert all(len(c.text) <= 300 + 80 for c in chunks)  # + section prefix
    assert all(c.source == "Employee_Benefits.pdf" and c.page for c in chunks)
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_heading_detection():
    assert detect_heading("3. Carry-Over of Unused Leave") == "3. Carry-Over of Unused Leave"
    assert detect_heading("S-101 Kestrel Marine Engine Parts") is not None
    assert detect_heading("Employees must notify their manager before 10:00.") is None
