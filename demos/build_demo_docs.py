"""Render the synthetic demo source documents (Markdown) into the PDF knowledge bases the factory ingests.

The Markdown sources were LLM-synthesised (see demos/SYNTHESIS.md for the prompts). Rendering to PDF
exercises the real PDF extraction path (pages, headings) instead of feeding the factory clean text.

    python demos/build_demo_docs.py
"""
from __future__ import annotations

import shutil
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

HERE = Path(__file__).resolve().parent


def md_to_pdf(src: Path, dst: Path) -> None:
    styles = getSampleStyleSheet()
    story = []
    for line in src.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        text = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if line.startswith("# "):
            story += [Paragraph(text[2:], styles["Title"]), Spacer(1, 0.3 * cm)]
        elif line.startswith("## "):
            story += [Spacer(1, 0.2 * cm), Paragraph(text[3:], styles["Heading2"])]
        else:
            story += [Paragraph(text, styles["BodyText"]), Spacer(1, 0.15 * cm)]
    dst.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(str(dst), pagesize=A4, leftMargin=2.2 * cm, rightMargin=2.2 * cm, title=src.stem).build(story)


def build(demo: str) -> None:
    src_dir, out_dir = HERE / demo / "source", HERE / demo / "documents"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    for f in sorted(src_dir.iterdir()):
        if f.suffix == ".md":
            md_to_pdf(f, out_dir / f"{f.stem}.pdf")
        else:
            shutil.copy2(f, out_dir / f.name)
    print(demo, "->", sorted(p.name for p in out_dir.iterdir()))


if __name__ == "__main__":
    for d in ("hr_policy", "procurement"):
        build(d)
