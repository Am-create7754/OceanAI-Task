from pathlib import Path

import pytest

from forgeai.retrieval.calibration import calibrate_threshold
from forgeai.retrieval.embeddings import HashingEmbedder
from forgeai.retrieval.index import KnowledgeIndex, tokenize
from forgeai.schemas import ChunkingConfig
from forgeai.textutil import fact_present, looks_like_refusal, numbers, quote_in_text
from forgeai.tools.registry import REGISTRY, ToolContext, execute_tool, safe_eval
from tests.conftest import PROC_DOCS


def test_hybrid_retrieval_finds_relevant_chunk(hr_index):
    hits = hr_index.search("How many days of annual leave can I carry over?", top_k=5)
    assert hits and any("carry over a maximum of 5" in h.chunk.text for h in hits)
    assert all(h.chunk.source.endswith(".pdf") for h in hits)
    assert [h.fused_rank for h in hits] == list(range(1, len(hits) + 1))


def test_identifier_lexical_match(proc_index):
    hits = proc_index.search("price of MP-4480", top_k=3)
    assert "MP-4480" in hits[0].chunk.text


def test_tokenize_keeps_identifiers():
    assert "mp-4480" in tokenize("Part MP-4480 please") and "4480" in tokenize("Part MP-4480")


def test_index_persistence_reuses_embeddings(hr_corpus, tmp_path):
    chunks = hr_corpus.chunks(ChunkingConfig(chunk_size=600, chunk_overlap=90))
    a = KnowledgeIndex.build_or_load(chunks, HashingEmbedder(), tmp_path, "numpy")
    b = KnowledgeIndex.build_or_load(chunks, HashingEmbedder(), tmp_path, "numpy")
    assert a.path == b.path and (a.path / "embeddings.npy").exists()


def test_chroma_backend(hr_corpus, tmp_path):
    pytest.importorskip("chromadb")
    chunks = hr_corpus.chunks(ChunkingConfig(chunk_size=600, chunk_overlap=90))
    idx = KnowledgeIndex.build_or_load(chunks, HashingEmbedder(), tmp_path, "chroma")
    assert idx.backend == "chroma"
    hits = idx.search("sick leave medical certificate", top_k=3)
    assert any("medical certificate" in h.chunk.text for h in hits)


def test_threshold_calibration(hr_index):
    cal = calibrate_threshold(hr_index)
    assert 0.25 <= cal["threshold"] <= 0.75 and cal["n_in"] > 0 and cal["n_out"] > 0


# ---------------------------------------------------------------- tools
def test_calculator_safe():
    assert safe_eval("4 * 182.50") == 730.0
    assert safe_eval("3 x 1,240.00") == 3720.0
    for bad in ("__import__('os')", "open('x')", "2 ** 999", "[1,2][0]"):
        with pytest.raises(Exception):
            safe_eval(bad)


def test_csv_lookup_exact_and_filter():
    ctx = ToolContext(csv_files=[PROC_DOCS / "parts_catalogue.csv"], permissions={"csv_lookup": {"max_rows": 10}})
    r = execute_tool("csv_lookup", {"query": "MP-4480"}, ctx, ["csv_lookup"])
    assert r.ok and r.output["rows"][0]["part_number"] == "MP-4480"
    r2 = execute_tool("csv_lookup", {"column": "unit_price_usd", "op": "<", "value": "20"}, ctx, ["csv_lookup"])
    assert r2.ok and all(float(x["unit_price_usd"]) < 20 for x in r2.output["rows"]) and r2.output["matches"] >= 1


def test_tool_permissions_enforced():
    r = execute_tool("weather", {"location": "Oslo"}, ToolContext(), allowed=["calculator"])
    assert not r.ok and "not permitted" in r.error


def test_tool_errors_captured():
    r = execute_tool("calculator", {"expression": "import os"}, ToolContext(), ["calculator"])
    assert not r.ok and r.error
    r = execute_tool("csv_lookup", {"query": "x"}, ToolContext(), ["csv_lookup"])
    assert not r.ok and "no CSV" in r.error


def test_current_date_tool():
    r = execute_tool("current_date", {}, ToolContext(), ["current_date"])
    assert r.ok and len(r.output["date"]) == 10


def test_registry_has_schemas():
    assert set(REGISTRY) == {"calculator", "csv_lookup", "current_date", "weather"}
    for spec in REGISTRY.values():
        assert spec.description and spec.output_schema is not None and spec.default_permissions is not None


# ---------------------------------------------------------------- text checks
def test_quote_verification_rejects_fabrication():
    text = "Employees may carry over a maximum of 5 unused annual leave days into the next calendar year."
    assert quote_in_text("carry over a maximum of 5 unused annual leave days", text)
    assert not quote_in_text("carry over a maximum of 10 days and get paid for the rest", text)


def test_fact_matching_numbers_are_decisive():
    assert fact_present("maximum of 5 unused annual leave days", "You can carry over up to 5 unused annual leave days.")
    assert not fact_present("maximum of 5 unused annual leave days", "You can carry over up to 7 unused annual leave days.")
    assert numbers("costs $1,240.00 or 15%") == {"1240", "15"}


def test_refusal_detection():
    assert looks_like_refusal("I can't answer that from the documents I have access to.")
    assert looks_like_refusal("The documents do not mention salary bands.")
    assert not looks_like_refusal("You get 22 working days of annual leave [S1].")
