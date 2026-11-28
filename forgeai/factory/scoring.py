"""Running the eval set against an agent and aggregating honest scorecards."""
from __future__ import annotations

import logging
from statistics import mean
from typing import Callable, Optional

from forgeai.agent.runtime import AgentRuntime
from forgeai.factory.diagnose import classify_all
from forgeai.factory.judge import Judge
from forgeai.schemas import AgentResponse, CaseResult, EvalCase, Scorecard

log = logging.getLogger(__name__)
METRICS = ["correctness", "completeness", "groundedness", "citation", "refusal", "retrieval"]


def run_eval(
    runtime: AgentRuntime, judge: Judge, cases: list[EvalCase], iteration: int,
    progress: Optional[Callable[[str], None]] = None, workers: int = 1,
) -> list[CaseResult]:
    # Two phases, batched by model: all agent answers first, then all judging. On memory-constrained
    # machines this avoids swapping the agent and judge models in and out on every case, and keeps
    # each model's prompt-prefix cache (system prompt / judge instructions) warm. With an API provider,
    # each phase runs `workers` requests concurrently.
    from forgeai.parallel import pmap

    done = {"a": 0, "j": 0}

    def answer(case: EvalCase) -> AgentResponse:
        try:
            resp = runtime.answer(case.question)
        except Exception as exc:  # a crash on one case is recorded, not hidden, and does not stop the run
            if exc.__class__.__name__ == "BudgetExceeded":
                raise
            log.exception("runtime crashed on %s", case.case_id)
            resp = AgentResponse(question=case.question, status="error", answer=f"{type(exc).__name__}: {exc}")
        done["a"] += 1
        if progress:
            progress(f"answering {done['a']}/{len(cases)}: {case.case_id} -> {resp.status}")
        return resp

    responses = pmap(answer, cases, workers)

    def grade(pair: tuple[EvalCase, AgentResponse]) -> CaseResult:
        r = judge.grade(pair[0], pair[1], iteration)
        done["j"] += 1
        if progress:
            progress(f"judging {done['j']}/{len(cases)}: {pair[0].case_id} -> {r.verdict}")
        return r

    results = pmap(grade, list(zip(cases, responses)), workers)
    classify_all(results, runtime.agent)
    return results


def scorecard(results: list[CaseResult], iteration: int, label: str = "") -> Scorecard:
    def avg(k: str) -> Optional[float]:
        vals = [r.metrics.get(k) for r in results if r.metrics.get(k) is not None]
        return round(mean(vals), 4) if vals else None

    by_type: dict[str, dict[str, float]] = {}
    for r in results:
        t = by_type.setdefault(r.case_type, {"n": 0, "passed": 0, "score_sum": 0.0})
        t["n"] += 1
        t["passed"] += r.verdict == "pass"
        t["score_sum"] += r.score
    for t in by_type.values():
        t["pass_rate"] = round(t["passed"] / t["n"], 3)
        t["avg_score"] = round(t.pop("score_sum") / t["n"], 3)
    cats: dict[str, int] = {}
    for r in results:
        if r.failure_category != "none":
            cats[r.failure_category] = cats.get(r.failure_category, 0) + 1
    refuse = [r for r in results if r.expected_behavior == "refuse"]
    answer = [r for r in results if r.expected_behavior != "refuse"]
    n = len(results) or 1
    return Scorecard(
        iteration=iteration, label=label,
        overall=round(mean(r.score for r in results), 4) if results else 0.0,
        pass_rate=round(sum(r.verdict == "pass" for r in results) / n, 4),
        metrics={k: avg(k) for k in METRICS},
        total=len(results),
        passed=sum(r.verdict == "pass" for r in results),
        partial=sum(r.verdict == "partial" for r in results),
        failed=sum(r.verdict == "fail" for r in results),
        refused_correctly=sum(r.metrics.get("refusal") == 1.0 for r in refuse),
        refused_incorrectly=sum(r.failure_category == "wrong_refusal" or (r.metrics.get("refusal") == 0.0) for r in answer),
        missed_refusals=sum(r.metrics.get("refusal") == 0.0 for r in refuse),
        by_type=by_type,
        failure_categories=cats,
    )
