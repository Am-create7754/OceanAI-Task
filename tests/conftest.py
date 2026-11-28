from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from forgeai.config import Settings  # noqa: E402
from forgeai.documents.corpus import ingest_folder  # noqa: E402
from forgeai.llm.base import TrackedLLM, UsageTracker  # noqa: E402
from forgeai.retrieval.embeddings import HashingEmbedder  # noqa: E402
from forgeai.retrieval.index import KnowledgeIndex  # noqa: E402
from forgeai.schemas import ChunkingConfig  # noqa: E402
from tests.fakes import FakeProvider  # noqa: E402

HR_DOCS = ROOT / "demos" / "hr_policy" / "documents"
PROC_DOCS = ROOT / "demos" / "procurement" / "documents"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        llm_provider="fake", judge_provider="fake", embed_provider="hashing", embed_model="hashing-512",
        runs_dir=tmp_path / "runs", data_dir=tmp_path / "data", vector_backend="numpy", eval_target_cases=20,
    )


@pytest.fixture
def fake_llm() -> TrackedLLM:
    return TrackedLLM(FakeProvider(), UsageTracker())


@pytest.fixture
def hr_corpus():
    return ingest_folder(HR_DOCS)


@pytest.fixture
def proc_corpus():
    return ingest_folder(PROC_DOCS)


@pytest.fixture
def hr_index(hr_corpus, tmp_path):
    return KnowledgeIndex.build_or_load(hr_corpus.chunks(ChunkingConfig(chunk_size=600, chunk_overlap=90)), HashingEmbedder(), tmp_path / "idx", "numpy")


@pytest.fixture
def proc_index(proc_corpus, tmp_path):
    return KnowledgeIndex.build_or_load(proc_corpus.chunks(ChunkingConfig(chunk_size=600, chunk_overlap=90)), HashingEmbedder(), tmp_path / "idx", "numpy")
