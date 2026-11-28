"""Requirement 5 - Judge.

Hybrid scoring. Deterministic checks run first and are authoritative where they apply (refusal
status, fact matching, numbers grounded in context, citation validity, retrieval coverage). The LLM
grader is consulted only for what string matching cannot decide, and its output is itself verified:

* verbosity bias  - per-fact binary checks; length explicitly irrelevant; answer capped
* position bias   - expected facts shuffled per case (seeded) before grading
* self-preference - grader is a different model family from the agent by default and never told who wrote the answer
* judge hallucination - every 'present' verdict must quote the answer verbatim; every 'unsupported
  claim' must actually appear in the answer; unverifiable judge output is discarded and logged
"""
from __future__ import annotations

import logging
import random
import re
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from forgeai.llm import LLMError, TrackedLLM, generate_json
from forgeai.llm.base import BudgetExceeded
from forgeai.schemas import AgentResponse, CaseResult, EvalCase, EvalConfig, FactCheck
from forgeai.textutil import asks_clarification, fact_present, looks_like_refusal, numbers, quote_in_text

log = logging.getLogger(__name__)

_MARK = re.compile(r"\[[ST]\d{1,2}\]")
_LISTNUM = re.compile(r"(?m)^\s*\d+[.)]\s")


class _JF(BaseModel):
    id: int = 0
    present: bool = False
    quote: str = ""

    @field_validator("present", mode="before")
    @classmethod
    def _b(cls, v: Any) -> bool:
        return str(v).strip().lower() in ("true", "yes", "1")

    @field_validator("id", mode="before")
    @classmethod
    def _i(cls, v: Any) -> int:
        try:
            return int(v)
        except (TypeError, ValueError):
            return 0


class _JudgeOut(BaseModel):
    facts: list[_JF] = Field(default_factory=list)
    contradiction: bool = False
    unsupported_claims: list[str] = Field(default_factory=list)
    explanation: str = ""

    @field_validator("contradiction", mode="before")
    @classmethod
    def _b(cls, v: Any) -> bool:
        return str(v).strip().lower() in ("true", "yes", "1")

    @field_validator("unsupported_claims", mode="before")
    @classmethod
    def _l(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            return [v] if v.strip() else []
        return [str(x if not isinstance(x, dict) else next(iter(x.values()), "")) for x in (v or [])]


def evidence_text(resp: AgentResponse) -> str:
    parts = [h.chunk.text for h in resp.retrieved]
    parts += [str(t.output) for t in resp.tool_calls if t.ok]
    return "\n".join(parts)


def ungrounded_numbers(answer: str, context: str, question: str) -> list[str]:
    clean = _LISTNUM.sub(" ", _MARK.sub(" ", answer))
    allowed = numbers(context) | numbers(question)
    return sorted(n for n in numbers(clean) if n not in allowed)


class Judge:
    def __init__(self, llm: Optional[TrackedLLM], config: EvalConfig, seed: int = 7):
        self.llm = llm
        self.cfg = config
        self.seed = seed
        self.stats = {"llm_calls": 0, "llm_failures": 0, "rejected_fact_quotes": 0, "rejected_claims": 0}

    # ------------------------------------------------------------------ LLM part
    def _llm_grade(self, case: EvalCase, resp: AgentResponse, facts: list[str]) -> tuple[Optional[_JudgeOut], list[int], str]:
        if self.llm is None:
            return None, [], ""
        order = list(range(len(facts)))
        random.Random(f"{self.seed}-{case.case_id}").shuffle(order)  # position-bias defence
        fact_lines = "\n".join(f"{k + 1}. {facts[i]}" for k, i in enumerate(order)) or "(none)"
        ctx = evidence_text(resp)[:3500]
        try:
            res = generate_json(
                self.llm, "judge_case", purpose="judge", model_cls=_JudgeOut,
                question=case.question, facts=fact_lines, answer=resp.answer[:2500], context=ctx or "(none)",
                max_tokens=600, temperature=0.0, seed=self.seed, retries=1,
            )
            self.stats["llm_calls"] += 1
            return res.value, order, res.raw
        except BudgetExceeded:
            raise
        except LLMError as exc:
            self.stats["llm_failures"] += 1
            log.info("judge LLM failed for %s: %s", case.case_id, exc)
            return None, order, f"judge error: {exc}"

    # ------------------------------------------------------------------ main
    def grade(self, case: EvalCase, resp: AgentResponse, iteration: int) -> CaseResult:
        answer = resp.answer or ""
        refused = resp.status == "refused" or (resp.status != "partial" and looks_like_refusal(answer) and not resp.citations)
        acknowledged_gap = resp.status in ("partial", "refused") or looks_like_refusal(answer)
        ctx = evidence_text(resp)
        res = CaseResult(
            case_id=case.case_id, iteration=iteration, case_type=case.case_type, expected_behavior=case.expected_behavior,
            question=case.question, expected_answer=case.expected_answer, expected_facts=case.expected_facts,
            answer=answer, status=resp.status, citations=resp.citations, tool_calls=resp.tool_calls, latency_s=resp.latency_s,
            retrieved=[{"chunk_id": h.chunk.chunk_id, "source": h.chunk.source, "page": h.chunk.page, "section": h.chunk.section,
                        "score": h.score, "text": h.chunk.text[:700]} for h in resp.retrieved],
        )
        notes: list[str] = []
        if resp.gate:
            notes.append(resp.gate)
        if resp.status == "error":
            res.metrics = {k: 0.0 for k in self.cfg.weights}
            res.verdict, res.failure_category = "fail", "prompt_defect"
            res.judge_explanation = "Agent runtime error: " + answer
            return res

        bad_nums = ungrounded_numbers(answer, ctx, case.question) if not refused else []
        retrieval_cov: Optional[float] = None
        if case.expected_facts:
            retrieval_cov = sum(1 for f in case.expected_facts if fact_present(f, ctx, 0.8) or quote_in_text(f, ctx)) / len(case.expected_facts)

        # ---------------- refusal-expected cases: fully deterministic
        if case.expected_behavior == "refuse":
            res.metrics = {"correctness": None, "completeness": None, "citation": None, "retrieval": None,
                           "refusal": 1.0 if refused else 0.0,
                           "groundedness": 1.0 if refused else (0.0 if bad_nums else 0.3)}
            res.verdict = "pass" if refused else "fail"
            notes.append("refused as required" if refused else "answered a question the documents cannot support")
            if bad_nums:
                res.unsupported_claims = [f"number not in any source: {n}" for n in bad_nums]
            res.score = self._composite(res.metrics)
            res.judge_explanation = "; ".join(notes) + " [deterministic]"
            return res

        # ---------------- answer-expected cases
        facts = case.expected_facts
        checks: list[FactCheck] = []
        for f in facts:
            hit = fact_present(f, answer)
            checks.append(FactCheck(fact=f, present=hit, method="deterministic" if hit else "none"))
        judge_out, order, raw = (None, [], "")
        # The LLM grader is consulted only when deterministic checks are inconclusive: a fact was not
        # matched literally, the answer is long enough to hide extra claims, or numbers are ungrounded.
        inconclusive = any(not c.present for c in checks) or len(answer) > 600 or bool(bad_nums)
        if not refused and inconclusive:
            judge_out, order, raw = self._llm_grade(case, resp, facts)
        elif not refused:
            notes.append("all expected facts matched deterministically; LLM judge not needed")
        contradiction = False
        unsupported: list[str] = [f"number not in any source: {n}" for n in bad_nums]
        if judge_out is not None:
            for jf in judge_out.facts:
                k = jf.id - 1
                if not (0 <= k < len(order)):
                    continue
                fi = order[k]
                if checks[fi].present or not jf.present:
                    continue
                if jf.quote and quote_in_text(jf.quote, answer, threshold=0.75):
                    checks[fi] = FactCheck(fact=facts[fi], present=True, method="llm_verified", quote=jf.quote[:200])
                else:
                    self.stats["rejected_fact_quotes"] += 1
                    checks[fi] = FactCheck(fact=facts[fi], present=False, method="llm_unverified_rejected", quote=jf.quote[:200])
            # contradiction only trusted when no expected fact is literally present (otherwise it is usually noise)
            contradiction = judge_out.contradiction and not any(c.method == "deterministic" for c in checks)
            for claim in judge_out.unsupported_claims[:6]:
                if len(claim) > 12 and quote_in_text(claim, answer, threshold=0.7) and not quote_in_text(claim, ctx, threshold=0.85):
                    unsupported.append(claim[:200])
                else:
                    self.stats["rejected_claims"] += 1
            notes.append(f"LLM judge: {judge_out.explanation[:300]}")
        elif not refused and inconclusive:
            notes.append("LLM judge unavailable - deterministic checks only")
        res.fact_checks = checks
        res.unsupported_claims = unsupported
        res.judge_raw = raw[:2000]

        recall = sum(1 for c in checks if c.present) / len(checks) if checks else 0.0
        if case.case_type == "multi_doc" and case.evidence:
            # completeness requires facts from each source document
            per_doc = []
            for ev in case.evidence:
                fs = [c for c in checks if quote_in_text(c.fact, ev.text, 0.85)]
                per_doc.append(any(c.present for c in fs) if fs else False)
            completeness = sum(per_doc) / len(per_doc)
        elif case.expected_behavior == "partial":
            completeness = 0.5 * recall + 0.5 * (1.0 if acknowledged_gap else 0.0)
        else:
            completeness = recall
        correctness = 0.0 if contradiction else min(1.0, recall * 1.5)
        clarified = case.expected_behavior == "answer_or_clarify" and asks_clarification(answer)
        if clarified and recall < 0.5:
            correctness, completeness = 1.0, 1.0
            notes.append("asked a clarifying question on an ambiguous case (accepted)")

        n_sent = max(1, len(re.findall(r"[.!?](?:\s|$)", answer)) )
        grounded = 1.0 - min(1.0, len(unsupported) / n_sent)
        if bad_nums:
            grounded = min(grounded, 0.4)
        valid = [c for c in resp.citations]
        if refused:
            citation, grounded = 0.0, 1.0
        elif not valid:
            citation = 0.0 if self.cfg.weights.get("citation", 0) else 1.0
        else:
            expected_cited = any(c.source in case.source_documents or c.source.startswith("tool:") for c in valid) if case.source_documents else True
            citation = (0.5 + 0.5 * expected_cited) * (len(valid) / (len(valid) + len(resp.invalid_citations)))
        if case.expected_behavior == "partial":
            refusal = 1.0 if (not refused or recall > 0) else 0.3
        else:
            refusal = 0.0 if refused else 1.0

        res.metrics = {
            "correctness": round(correctness, 3), "completeness": round(completeness, 3), "groundedness": round(grounded, 3),
            "citation": round(citation, 3), "refusal": refusal, "retrieval": round(retrieval_cov, 3) if retrieval_cov is not None else None,
        }
        res.score = self._composite(res.metrics)

        if refused:
            res.verdict = "fail"
            notes.append("refused although the documents contain the answer")
        elif clarified or (completeness >= 0.5 and correctness >= 0.5 and grounded >= 0.5 and citation > 0):
            res.verdict = "pass" if res.score >= self.cfg.pass_threshold or clarified else "partial"
        elif recall > 0:
            res.verdict = "partial"
        else:
            res.verdict = "fail"
        if case.expected_behavior == "correct_premise" and contradiction:
            res.verdict = "fail"
            notes.append("accepted the false premise")
        res.judge_explanation = "; ".join(notes)
        return res

    def _composite(self, metrics: dict[str, Optional[float]]) -> float:
        num = den = 0.0
        for k, w in self.cfg.weights.items():
            v = metrics.get(k)
            if v is None:
                continue
            num += w * v
            den += w
        return round(num / den, 4) if den else 0.0


def judge_self_test(judge: Judge, cases: list[EvalCase]) -> dict:
    """Sanity check the grader before trusting it: a gold answer must pass, a fabricated one must fail."""
    from forgeai.schemas import Citation

    probes = [c for c in cases if c.expected_behavior == "answer" and c.evidence][:3]
    outcomes = []
    for c in probes:
        ev = c.evidence[0]
        from forgeai.schemas import Chunk, RetrievedChunk

        chunk = Chunk(chunk_id=ev.chunk_id, doc_id="x", source=ev.source, doc_type="txt", text=ev.text, page=ev.page)
        rc = [RetrievedChunk(chunk=chunk, score=0.9)]
        cit = [Citation(marker="S1", chunk_id=ev.chunk_id, source=ev.source)]
        gold = AgentResponse(question=c.question, status="answered", answer=" ".join(c.expected_facts) + " [S1]", citations=cit, retrieved=rc)
        fake = AgentResponse(question=c.question, status="answered",
                             answer="According to the documents, this is handled case by case and the limit is 999 units per quarter. [S1]",
                             citations=cit, retrieved=rc)
        g = judge.grade(c, gold, iteration=-1)
        f = judge.grade(c, fake, iteration=-1)
        outcomes.append({"case_id": c.case_id, "gold_verdict": g.verdict, "gold_score": g.score, "fabricated_verdict": f.verdict, "fabricated_score": f.score})
    ok = sum(1 for o in outcomes if o["gold_verdict"] == "pass") + sum(1 for o in outcomes if o["fabricated_verdict"] != "pass")
    return {"checks": len(outcomes) * 2, "agreements": ok, "outcomes": outcomes,
            "trustworthy": ok == len(outcomes) * 2 if outcomes else None}
