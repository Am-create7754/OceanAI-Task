"""The factory pipeline: orchestrates every stage, persists state to SQLite and artifacts to
runs/<run_id>/, and supports autonomous runs, CLI dialogue and a UI pause/resume for interactive
clarification (human checkpoint)."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from forgeai.agent.runtime import AgentRuntime
from forgeai.config import ROOT_DIR, Settings, get_settings
from forgeai.documents.corpus import Corpus, ingest_folder
from forgeai.factory import evalgen as evalgen_mod
from forgeai.factory.evalgen import EvalGenerator
from forgeai.factory.generator import agent_markdown, choose_chunking, choose_retrieval, generate_agent, validate_agent
from forgeai.factory.groundability import analyze_groundability, apply_to_requirements, groundability_markdown
from forgeai.factory.intake import analyze_brief, apply_answers, apply_autonomous, cli_ask, requirements_markdown
from forgeai.factory.judge import Judge, judge_self_test
from forgeai.factory.optimizer import Optimizer
from forgeai.factory.report import final_report, scorecard_markdown, verdict_for
from forgeai.factory.scoring import run_eval, scorecard
from forgeai.llm import BudgetExceeded, UsageTracker, build_llms
from forgeai.prompts import load as load_prompt
from forgeai.retrieval.calibration import calibrate_threshold
from forgeai.retrieval.embeddings import make_embedder
from forgeai.retrieval.index import KnowledgeIndex
from forgeai.schemas import (
    AgentDefinition, CaseResult, ClarifyingQuestion, EvalSet, GroundabilityReport, IterationLog, Requirements, Scorecard,
)
from forgeai.storage.artifacts import ArtifactStore
from forgeai.storage.db import Database

log = logging.getLogger("forgeai.pipeline")

STAGES = [
    "document_analysis", "intake", "groundability", "requirements", "agent_generation", "eval_generation",
    "initial_evaluation", "failure_diagnosis", "optimization", "final_evaluation", "report",
]
STAGE_LABELS = {
    "document_analysis": "Document analysis", "intake": "Intake interview", "groundability": "Groundability guard",
    "requirements": "Requirements", "agent_generation": "Agent generation", "eval_generation": "Evaluation generation",
    "initial_evaluation": "Initial testing", "failure_diagnosis": "Failure diagnosis", "optimization": "Optimization",
    "final_evaluation": "Final testing", "report": "Report generation",
}


def new_run_id(brief: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", brief.lower())[:28].strip("-") or "agent"
    return f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{slug}"


def portable(path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(ROOT_DIR)).replace("\\", "/")
    except ValueError:
        return str(path)


class _DBLogHandler(logging.Handler):
    def __init__(self, db: Database, run_id: str, stage_ref: dict):
        super().__init__(level=logging.INFO)
        self.db, self.run_id, self.stage_ref = db, run_id, stage_ref

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.name.startswith(("forgeai", "__main__")):
                self.db.log(self.run_id, record.levelname, self.stage_ref.get("stage", ""), self.format(record)[:1000])
        except Exception:
            pass


class FactoryRun:
    def __init__(self, run_id: str, settings: Optional[Settings] = None, db: Optional[Database] = None):
        self.settings = settings or get_settings()
        self.run_id = run_id
        self.db = db or Database(self.settings.db_path)
        self.dir = self.settings.runs_dir / run_id
        self.store = ArtifactStore(self.dir, run_id, self.db)
        self.tracker = UsageTracker(max_calls=self.settings.max_llm_calls, max_seconds=self.settings.max_run_minutes * 60)
        self._last_usage_write = 0.0

        def _persist_usage(t: UsageTracker) -> None:
            if time.time() - self._last_usage_write > 5:
                self._last_usage_write = time.time()
                self.db.update_run(self.run_id, usage_json=t.snapshot())

        self.tracker.on_record = _persist_usage
        self.worker, self.judge_llm = build_llms(self.settings, self.tracker)
        self.embedder = make_embedder(self.settings.embed_provider, self.settings.embed_model, self.settings)
        self._stage = {"stage": ""}
        self._handler: Optional[logging.Handler] = None

    # ------------------------------------------------------------------ setup
    @classmethod
    def create(cls, brief: str, docs_dir: Path, mode: str = "autonomous", settings: Optional[Settings] = None,
               run_id: Optional[str] = None) -> "FactoryRun":
        settings = settings or get_settings()
        run_id = run_id or new_run_id(brief)
        run = cls(run_id, settings)
        inp = run.dir / "input" / "documents"
        inp.mkdir(parents=True, exist_ok=True)
        for p in sorted(Path(docs_dir).rglob("*")):
            if p.is_file():
                shutil.copy2(p, inp / p.name)
        run.store.write_text("input/brief.md", brief.strip() + "\n", "input")
        cfg = {"mode": mode, "llm": f"{settings.llm_provider}:{settings.llm_model}", "judge": f"{settings.judge_provider}:{settings.judge_model}",
               "embed": f"{settings.embed_provider}:{settings.embed_model}", "eval_cases": settings.eval_target_cases,
               "max_iterations": settings.max_iterations, "max_llm_calls": settings.max_llm_calls, "max_run_minutes": settings.max_run_minutes}
        run.store.write_json("input/run_config.json", cfg, "input")
        run.db.create_run(run_id, brief, mode, cfg, portable(run.dir))
        run.db.init_stages(run_id, STAGES)
        return run

    def _attach_logging(self) -> None:
        if self._handler:
            return
        (self.dir / "logs").mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(self.dir / "logs" / "pipeline.log", encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
        dbh = _DBLogHandler(self.db, self.run_id, self._stage)
        dbh.setFormatter(logging.Formatter("%(message)s"))
        root = logging.getLogger("forgeai")
        root.setLevel(logging.INFO)
        root.addHandler(fh)
        root.addHandler(dbh)
        self._handler = dbh
        self._fh = fh

    def _detach_logging(self) -> None:
        root = logging.getLogger("forgeai")
        for h in (self._handler, getattr(self, "_fh", None)):
            if h:
                root.removeHandler(h)
                h.close()
        self._handler = None

    def stage(self, name: str):
        run = self

        class _Ctx:
            def __enter__(self_inner):
                run._stage["stage"] = name
                run.db.set_stage(run.run_id, name, "running")
                run.db.update_run(run.run_id, status=f"running:{name}", usage_json=run.tracker.snapshot())
                log.info("=== stage %s started", name)
                self_inner.t0 = time.time()
                self_inner.summary = ""
                self_inner.details: Any = None
                return self_inner

            def __exit__(self_inner, exc_type, exc, tb):
                dt = time.time() - self_inner.t0
                if exc is None:
                    run.db.set_stage(run.run_id, name, "completed", self_inner.summary or f"done in {dt:.0f}s", self_inner.details)
                    log.info("=== stage %s completed in %.0fs: %s", name, dt, self_inner.summary)
                else:
                    run.db.set_stage(run.run_id, name, "failed", f"{type(exc).__name__}: {exc}"[:500])
                    log.error("stage %s failed: %s\n%s", name, exc, "".join(traceback.format_exception(exc_type, exc, tb))[-2000:])
                run.db.update_run(run.run_id, usage_json=run.tracker.snapshot())
                return False

        return _Ctx()

    # ------------------------------------------------------------------ shared state helpers
    def _corpus(self) -> Corpus:
        return ingest_folder(self.dir / "input" / "documents", self.settings.max_upload_mb)

    def _index(self, corpus: Corpus, chunking) -> KnowledgeIndex:
        chunks = corpus.chunks(chunking)
        return KnowledgeIndex.build_or_load(chunks, self.embedder, self.settings.index_dir, self.settings.vector_backend)

    # ------------------------------------------------------------------ phase A
    def run_intake(self, mode: str, ask: Optional[Callable[[list[ClarifyingQuestion]], list[ClarifyingQuestion]]] = None) -> str:
        """Document analysis + intake. Returns 'continue' or 'awaiting_input' (UI interactive mode)."""
        self._attach_logging()
        brief = (self.dir / "input" / "brief.md").read_text(encoding="utf-8")
        with self.stage("document_analysis") as st:
            corpus = self._corpus()
            if not corpus.usable:
                raise RuntimeError("no usable documents: " + "; ".join(f"{r.filename}: {r.message}" for r in corpus.rejected))
            chunking = choose_chunking(corpus)
            idx = self._index(corpus, chunking)
            self.db.save_documents(self.run_id, corpus.records)
            self.store.write_json("intake/documents.json", corpus.records, "documents")
            self.store.write_text("intake/knowledge_profile.md", corpus.profile(), "documents")
            self.store.write_json("retrieval/chunks_metadata.json", [c.model_dump(exclude={"text"}) | {"preview": c.text[:160]} for c in idx.chunks], "retrieval")
            calib = calibrate_threshold(idx, self.settings.seed)
            self.store.write_json("retrieval/index_metadata.json", {
                "backend": idx.backend, "embedder": f"{self.embedder.name}:{self.embedder.model}", "chunks": len(idx.chunks),
                "chunking": chunking.model_dump(), "index_path": portable(idx.path), "threshold_calibration": calib}, "retrieval")
            bad = [f"{r.filename} ({r.status}: {r.message})" for r in corpus.records if r.status not in ("ok",)]
            st.summary = f"{len(corpus.usable)} usable documents, {len(idx.chunks)} chunks" + (f"; issues: {'; '.join(bad)}" if bad else "")
            st.details = {"documents": [r.model_dump() for r in corpus.records], "calibration": calib}
        with self.stage("intake") as st:
            res = analyze_brief(self.worker, brief, corpus, self.settings.max_questions)
            self.store.write_json("intake/clarifying_questions.json", res.questions, "intake")
            self.store.write_json("requirements/requirements_draft.json", res.requirements, "requirements")
            self.store.write_text("intake/intake_prompt.txt", res.prompt or "(heuristic fallback - no prompt)", "prompt")
            st.summary = f"{len(res.questions)} clarifying questions; {len(res.requirements.must_answer_topics)} topics; method={res.method}"
            st.details = {"questions": [q.model_dump() for q in res.questions]}
        req = res.requirements
        if mode == "interactive" and res.questions:
            if ask is not None:  # CLI dialogue
                answered = ask(res.questions)
                req, notes = apply_answers(self.worker, req, answered)
                self.store.write_json("intake/answers.json", [q.model_dump() for q in answered], "intake")
            else:  # UI: pause until answers are submitted
                self.db.update_run(self.run_id, status="awaiting_input")
                self.db.set_stage(self.run_id, "requirements", "pending", "waiting for the requester's answers / approval")
                self._detach_logging()
                return "awaiting_input"
        else:
            req = apply_autonomous(req, res.questions)
            self.store.write_json("intake/answers.json", {"mode": "autonomous", "answers": []}, "intake")
        self.store.write_json("intake/assumptions.json", req.assumptions, "intake")
        self.store.write_json("requirements/requirements_stage1.json", req, "requirements")
        return "continue"

    def submit_answers(self, answers: dict[str, str], edited_requirements: Optional[dict] = None) -> None:
        """UI human checkpoint: merge answers and (optionally) a human-edited requirements document."""
        qs = [ClarifyingQuestion.model_validate(q) for q in (self.store.read_json("intake/clarifying_questions.json") or [])]
        for q in qs:
            q.answer = answers.get(q.id) or None
        req = Requirements.model_validate(self.store.read_json("requirements/requirements_draft.json"))
        req, _ = apply_answers(self.worker, req, qs)
        if edited_requirements:
            merged = req.model_dump() | {k: v for k, v in edited_requirements.items() if k in Requirements.model_fields}
            req = Requirements.model_validate(merged)
            req.approved_by_human = True
        self.store.write_json("intake/answers.json", [q.model_dump() for q in qs], "intake")
        self.store.write_json("intake/assumptions.json", req.assumptions, "intake")
        self.store.write_json("requirements/requirements_stage1.json", req, "requirements")
        self.db.update_run(self.run_id, status="queued")

    # ------------------------------------------------------------------ phase B
    def run_build(self) -> dict:
        self._attach_logging()
        try:
            return self._run_build()
        except BudgetExceeded as exc:
            log.error("budget exceeded: %s", exc)
            self.db.update_run(self.run_id, status="failed", error=f"budget exceeded: {exc}")
            raise
        except Exception as exc:
            self.db.update_run(self.run_id, status="failed", error=f"{type(exc).__name__}: {exc}"[:1000])
            for s in self.db.stages(self.run_id):
                if s["status"] == "pending":
                    self.db.set_stage(self.run_id, s["stage"], "skipped", "not reached because an earlier stage failed")
            raise
        finally:
            self.store.write_json("reports/usage.json", self.tracker.snapshot(), "report")
            self._detach_logging()

    def _run_build(self) -> dict:
        s = self.settings
        brief = (self.dir / "input" / "brief.md").read_text(encoding="utf-8")
        req = Requirements.model_validate(self.store.read_json("requirements/requirements_stage1.json"))
        corpus = self._corpus()
        chunking = choose_chunking(corpus)
        index = self._index(corpus, chunking)
        calib = (self.store.read_json("retrieval/index_metadata.json") or {}).get("threshold_calibration") or calibrate_threshold(index, s.seed)

        checkpoint = all(self.store.exists(p) for p in (
            "groundability/matrix.json", "requirements/requirements.json", "agent/agent_definition.json",
            "evaluations/generated_test_set.json", "evaluations/eval_set_meta.json"))
        if getattr(self, "resume", False) and checkpoint:
            # Checkpoint resume: reuse the saved, already-validated outputs of the generation stages and
            # continue with evaluation. Stage records say so explicitly.
            ground = GroundabilityReport.model_validate(self.store.read_json("groundability/matrix.json"))
            req = Requirements.model_validate(self.store.read_json("requirements/requirements.json"))
            agent = AgentDefinition.model_validate(self.store.read_json("agent/agent_definition.json"))
            from forgeai.schemas import EvalCase

            meta = self.store.read_json("evaluations/eval_set_meta.json")
            evalset = EvalSet(cases=[EvalCase.model_validate(c) for c in self.store.read_json("evaluations/generated_test_set.json")], **meta)
            for stg in ("groundability", "requirements", "agent_generation", "eval_generation"):
                self.db.set_stage(self.run_id, stg, "completed", "resumed from checkpoint (saved artifacts reused, not recomputed)")
            log.info("resumed run %s from checkpoint: %d eval cases, agent %s", self.run_id, len(evalset.cases), agent.agent_id)
            return self._evaluate_and_report(brief, req, ground, corpus, agent, evalset)
        return self._generate_then_evaluate(brief, req, corpus, chunking, index, calib)

    def _generate_then_evaluate(self, brief, req, corpus, chunking, index, calib) -> dict:
        s = self.settings
        with self.stage("groundability") as st:
            ground = analyze_groundability(self.worker, index, corpus, req, calib.get("threshold", 0.45), s.parallel)
            self.store.write_json("groundability/matrix.json", ground, "groundability")
            self.store.write_text("groundability/report.md", groundability_markdown(ground), "groundability")
            self.db.save_groundability(self.run_id, ground.rows)
            st.summary = f"{ground.counts()} coverage={ground.coverage_ratio:.0%}"
        with self.stage("requirements") as st:
            req = apply_to_requirements(req, ground)
            self.store.write_json("requirements/requirements.json", req, "requirements")
            self.store.write_text("requirements/requirements.md", requirements_markdown(req), "requirements")
            self.db.save_requirements(self.run_id, req.model_dump_json())
            self.db.update_run(self.run_id, agent_name=req.agent_name)
            st.summary = f"{len(req.must_answer_topics)} must-answer, {len(req.must_refuse_topics)} must-refuse, {len(req.knowledge_gaps)} gaps flagged"
        with self.stage("agent_generation") as st:
            from forgeai.tools.selection import select_tools

            tools, tool_method = select_tools(self.worker, brief, req, corpus)
            agent, meta = generate_agent(self.worker, req, ground, corpus, tools, chunking, choose_retrieval(corpus, calib), s, self.run_id)
            for k in agent.knowledge_sources:
                k.path = portable(Path(k.path))
            issues = validate_agent(agent)
            if issues:
                raise ValueError("generated agent failed validation: " + "; ".join(issues))
            self._save_agent(agent, "agent", None, 0)
            self.store.write_json("agent/tool_selection.json", {"method": tool_method, "decisions": [t.model_dump() for t in tools]}, "agent")
            self.store.write_text("agent/generation_prompt.txt", meta.get("prompt", "(fallback - no prompt)"), "prompt")
            self.db.save_tool_decisions(self.run_id, tools)
            self.db.update_run(self.run_id, agent_id=agent.agent_id, agent_name=agent.name)
            st.summary = f"{agent.name}; tools: {', '.join(agent.tool_names) or 'none'}; top_k={agent.retrieval.top_k}, threshold={agent.retrieval.similarity_threshold}"
        with self.stage("eval_generation") as st:
            gen = EvalGenerator(self.worker, self.judge_llm, index, corpus, req, ground, seed=s.seed, workers=s.parallel)
            evalset = gen.generate(s.eval_target_cases)
            self.store.write_json("evaluations/generated_test_set.json", evalset.cases, "evaluation")
            self.store.write_json("evaluations/eval_set_meta.json", {k: v for k, v in evalset.model_dump().items() if k != "cases"}, "evaluation")
            self.store.write_json("evaluations/rejected_candidates.json", evalset.rejected_candidates, "evaluation")
            self.store.write_text("evaluations/generation_prompt.txt", gen.prompts_used(), "prompt")
            self.db.save_cases(self.run_id, evalset.cases)
            st.summary = f"{len(evalset.cases)} verified cases {evalset.distribution}; {len(evalset.rejected_candidates)} candidates rejected"
            if len(evalset.cases) < 5:
                raise RuntimeError("too few verifiable evaluation cases to evaluate the agent: " + "; ".join(evalset.limitations))
        return self._evaluate_and_report(brief, req, ground, corpus, agent, evalset)

    def _evaluate_and_report(self, brief, req, ground, corpus, agent, evalset) -> dict:
        s = self.settings

        judge = Judge(self.judge_llm, agent.evaluation, seed=s.seed)
        selftest = judge_self_test(judge, evalset.cases)
        self.store.write_json("evaluations/judge_self_test.json", selftest, "evaluation")

        def evaluate(a: AgentDefinition, iteration: int, label: str = "") -> tuple[list[CaseResult], Scorecard]:
            rt = AgentRuntime(a, llm=self.worker, settings=s, embedder=self.embedder)
            stage = self._stage["stage"]

            def prog(msg: str) -> None:
                self.db.set_stage(self.run_id, stage, "running", f"{label or 'iter ' + str(iteration)}: {msg}")
            results = run_eval(rt, judge, evalset.cases, iteration, prog, workers=s.parallel)
            card = scorecard(results, iteration, label or f"iter {iteration}")
            return results, card

        with self.stage("initial_evaluation") as st:
            results0, card0 = evaluate(agent, 0, "initial")
            self.store.write_json("evaluations/initial_results.json", results0, "evaluation")
            self.db.save_results(self.run_id, 0, results0)
            self.db.update_run(self.run_id, initial_score=card0.overall)
            st.summary = f"overall {card0.overall:.1%}, pass {card0.passed}/{card0.total}"
            st.details = card0.model_dump()
        with self.stage("failure_diagnosis") as st:
            diag = {
                "failure_categories": card0.failure_categories,
                "failures": [{"case_id": r.case_id, "type": r.case_type, "verdict": r.verdict, "category": r.failure_category, "detail": r.failure_detail}
                             for r in results0 if r.verdict != "pass"],
            }
            self.store.write_json("optimization/initial_diagnosis.json", diag, "optimization")
            st.summary = f"{len(diag['failures'])} non-passing cases: {card0.failure_categories}"
        with self.stage("optimization") as st:
            opt = Optimizer(self.worker, s.max_iterations, s.min_iteration_gain)

            def on_iter(it: IterationLog, cand: AgentDefinition, res: list[CaseResult]) -> None:
                self.store.write_json(f"optimization/iteration_{it.iteration}.json", it, "optimization")
                self.store.write_json(f"optimization/iteration_{it.iteration}_results.json", res, "optimization")
                self.store.write_json(f"optimization/iteration_{it.iteration}_agent.json", cand, "optimization")
                self.db.save_iteration(self.run_id, it)
                self.db.save_results(self.run_id, it.iteration, res)
                self.db.save_agent(cand, portable(self.dir / f"optimization/iteration_{it.iteration}_agent.json"), it.new_score, it.iteration)

            best, best_results, best_card, iters = opt.run(agent, evalset.cases, results0, card0, evaluate, on_iter)
            for it in iters:  # also persist iterations that stopped before re-evaluation
                if not self.store.exists(f"optimization/iteration_{it.iteration}.json"):
                    self.store.write_json(f"optimization/iteration_{it.iteration}.json", it, "optimization")
                    self.db.save_iteration(self.run_id, it)
            self.store.write_json("optimization/summary.json", {"iterations": [i.model_dump() for i in iters], "best_version": best.version,
                                                                 "best_score": best_card.overall, "initial_score": card0.overall}, "optimization")
            st.summary = f"{len(iters)} iteration(s); best v{best.version} {card0.overall:.1%} -> {best_card.overall:.1%}"
        confirm_card: Optional[Scorecard] = None
        if s.confirm_final:
            with self.stage("final_evaluation") as st:
                # independent confirmation run of the selected version - exposes run-to-run noise instead of reporting a lucky draw
                final_results, confirm_card = evaluate(best, 99, "final (confirmation)")
                self.db.save_results(self.run_id, 99, final_results)
                st.summary = f"confirmation run {confirm_card.overall:.1%} (optimizer estimate {best_card.overall:.1%})"
        else:
            final_results = best_results
            self.db.set_stage(self.run_id, "final_evaluation", "skipped",
                              "confirmation re-run disabled (FORGE_CONFIRM_RUN=0); final = best version's measured results")
        self.store.write_json("evaluations/final_results.json", final_results, "evaluation")
        final_card = confirm_card or best_card
        with self.stage("report") as st:
            best.version = max(best.version, 1)
            self._save_agent(best, "agent", final_card.overall, 99)
            cards = [card0] + [i.scorecard for i in iters if i.scorecard] + ([confirm_card] if confirm_card else [])
            self.store.write_json("reports/scorecard.json", {"initial": card0, "iterations": [i.scorecard for i in iters if i.scorecard],
                                                             "best_during_optimization": best_card, "final": final_card,
                                                             "confirmation_run": confirm_card is not None}, "report")
            self.store.write_text("reports/scorecard.md", scorecard_markdown(cards), "report")
            usage = self.tracker.snapshot()
            # report the providers that actually ran, not the configured names
            models = {"worker": self.worker.name, "judge": self.judge_llm.name, "embed": f"{self.embedder.name}:{self.embedder.model}"}
            md = final_report(run_id=self.run_id, brief=brief, req=req, ground=ground, agent=best, evalset=evalset, initial=card0,
                              final=best_card, final_results=final_results, iterations=iters, confirm=confirm_card,
                              judge_stats=judge.stats, judge_selftest=selftest, usage=usage, models=models,
                              rejected_docs=[f"{r.filename}: {r.message}" for r in corpus.rejected])
            self.store.write_text("reports/final_report.md", md, "report")
            verdict, _ = verdict_for(final_card)
            self.db.update_run(self.run_id, status="completed", overall_score=final_card.overall, pass_rate=final_card.pass_rate,
                               verdict=verdict, usage_json=usage)
            st.summary = f"{verdict}: {final_card.overall:.1%} overall, {final_card.passed}/{final_card.total} passed"
        return {"run_id": self.run_id, "agent_id": best.agent_id, "score": final_card.overall, "verdict": verdict,
                "definition": portable(self.dir / "agent" / "agent_definition.json")}

    def _save_agent(self, agent: AgentDefinition, folder: str, score: Optional[float], iteration: int) -> None:
        self.store.write_json(f"{folder}/agent_definition.json", agent, "agent")
        self.store.write_text(f"{folder}/system_prompt.txt", agent.system_prompt, "agent")
        self.store.write_text(f"{folder}/agent_definition.md", agent_markdown(agent), "agent")
        self.db.save_agent(agent, portable(self.dir / folder / "agent_definition.json"), score, iteration)


def run_factory(brief: str, docs_dir: Path, mode: str = "autonomous", settings: Optional[Settings] = None,
                ask: Optional[Callable] = None, run_id: Optional[str] = None) -> dict:
    run = FactoryRun.create(brief, docs_dir, mode, settings, run_id)
    state = run.run_intake(mode, ask=ask)
    if state == "awaiting_input":
        return {"run_id": run.run_id, "status": "awaiting_input"}
    return run.run_build()
