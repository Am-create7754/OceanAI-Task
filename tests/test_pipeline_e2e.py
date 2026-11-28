"""End-to-end: the full factory on the HR corpus with the scripted fake LLM (offline, deterministic).

Verifies every stage completes, every artifact in the documented layout exists, results persist in
SQLite (re-opened from disk), and the produced definition runs in the generic runtime."""
from __future__ import annotations

import json

import pytest

from forgeai.agent.runtime import AgentRuntime
from forgeai.factory import pipeline as pl
from forgeai.llm.base import TrackedLLM, UsageTracker
from forgeai.retrieval.embeddings import HashingEmbedder
from forgeai.storage.db import Database
from tests.conftest import HR_DOCS
from tests.fakes import FakeProvider


@pytest.fixture
def fake_build(monkeypatch):
    def _build(settings, tracker=None):
        t = tracker or UsageTracker()
        return TrackedLLM(FakeProvider("fake-worker"), t), TrackedLLM(FakeProvider("fake-judge"), t)

    monkeypatch.setattr(pl, "build_llms", _build)


def test_full_factory_run(fake_build, settings):
    brief = "Assistant for shore staff answering leave and benefits questions; cite sources; also salary bands."
    out = pl.run_factory(brief, HR_DOCS, "autonomous", settings)
    run_dir = settings.runs_dir / out["run_id"]

    expected = [
        "input/brief.md", "intake/clarifying_questions.json", "intake/answers.json", "intake/assumptions.json",
        "requirements/requirements.json", "requirements/requirements.md", "groundability/matrix.json", "groundability/report.md",
        "agent/agent_definition.json", "agent/system_prompt.txt", "agent/agent_definition.md", "agent/tool_selection.json",
        "retrieval/chunks_metadata.json", "retrieval/index_metadata.json", "evaluations/generation_prompt.txt",
        "evaluations/generated_test_set.json", "evaluations/initial_results.json", "evaluations/final_results.json",
        "evaluations/judge_self_test.json", "optimization/iteration_1.json", "reports/scorecard.json", "reports/scorecard.md",
        "reports/final_report.md", "reports/usage.json", "logs/pipeline.log",
    ]
    missing = [p for p in expected if not (run_dir / p).exists()]
    assert not missing, missing
    assert len(list((run_dir / "input" / "documents").iterdir())) == 4

    cases = json.loads((run_dir / "evaluations/generated_test_set.json").read_text(encoding="utf-8"))
    assert len(cases) >= 20
    report = (run_dir / "reports/final_report.md").read_text(encoding="utf-8")
    assert "What still fails and why" in report and "Limitations" in report and "Iteration history" in report
    assert len(list((run_dir / "optimization").glob("iteration_?.json"))) <= 3

    # persistence: a brand new connection sees the run, its stages, results and agent
    db = Database(settings.db_path)
    run = db.get_run(out["run_id"])
    assert run["status"] == "completed" and run["overall_score"] is not None
    assert all(s["status"] == "completed" for s in db.stages(out["run_id"]))
    assert db.query("SELECT COUNT(*) n FROM eval_results WHERE run_id=?", (out["run_id"],))[0]["n"] >= 40
    assert db.list_agents() and db.artifacts(out["run_id"])

    # the generated definition runs in the generic runtime
    rt = AgentRuntime.from_file(run_dir / "agent/agent_definition.json", llm=TrackedLLM(FakeProvider()), settings=settings, embedder=HashingEmbedder())
    r = rt.answer("How many days of sick leave do employees get?")
    assert r.status in ("answered", "partial", "refused") and r.retrieved


def test_run_without_confirmation_discloses_it(fake_build, settings):
    from dataclasses import replace

    s = replace(settings, confirm_final=False)
    out = pl.run_factory("HR helper for leave questions; cite sources", HR_DOCS, "autonomous", s)
    run_dir = s.runs_dir / out["run_id"]
    report = (run_dir / "reports/final_report.md").read_text(encoding="utf-8")
    assert "No independent confirmation run" in report and (run_dir / "evaluations/final_results.json").exists()
    st = {x["stage"]: x["status"] for x in Database(s.db_path).stages(out["run_id"])}
    assert st["final_evaluation"] == "skipped" and st["report"] == "completed"


def test_interactive_pause_and_resume(fake_build, settings):
    run = pl.FactoryRun.create("HR helper for leave questions", HR_DOCS, "interactive", settings)
    assert run.run_intake("interactive") == "awaiting_input"
    assert Database(settings.db_path).get_run(run.run_id)["status"] == "awaiting_input"
    run.submit_answers({"q1": "Shore staff only"}, edited_requirements={"tone": "warm and concise"})
    req = json.loads((run.dir / "requirements/requirements_stage1.json").read_text(encoding="utf-8"))
    assert req["approved_by_human"] and req["tone"] == "warm and concise"
    out = run.run_build()
    assert out["score"] is not None


def test_failed_stage_is_recorded(fake_build, settings, tmp_path):
    empty = tmp_path / "nodocs"
    empty.mkdir()
    (empty / "x.png").write_bytes(b"not a doc")
    run = pl.FactoryRun.create("anything", empty, "autonomous", settings)
    with pytest.raises(RuntimeError):
        run.run_intake("autonomous")
    st = {s["stage"]: s["status"] for s in Database(settings.db_path).stages(run.run_id)}
    assert st["document_analysis"] == "failed"
