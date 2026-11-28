"""Requirement 6 - Critic-optimizer loop (max 3 iterations).

Each iteration: classify failures -> pick the dominant root cause(s) not yet tried -> apply a
*targeted* change to one part of the definition (retrieval params, one prompt section, tool set,
generation params) -> re-run the FULL eval set -> compare per case. A change is kept only if the
overall score improves; otherwise the best version is restored and the regression is logged."""
from __future__ import annotations

import logging
from collections import Counter
from typing import Any, Callable, Optional

from pydantic import BaseModel

from forgeai.factory.diagnose import CATEGORY_HELP
from forgeai.factory.generator import compose_system_prompt
from forgeai.llm import LLMError, TrackedLLM, generate_json
from forgeai.llm.base import BudgetExceeded
from forgeai.schemas import AgentDefinition, CaseResult, ChangeRecord, EvalCase, IterationLog, Scorecard, ToolDecision
from forgeai.textutil import fact_coverage, numbers
from forgeai.tools.registry import REGISTRY

log = logging.getLogger(__name__)


class _Rule(BaseModel):
    rule: str
    reason: str = ""


# Fallback rules, used only if the critic model's rule is unusable or leaks test content.
DEFAULT_RULES = {
    "wrong_refusal": "Read every SOURCE before deciding to refuse. If any source states the requested information, even in different words, answer from it and cite it.",
    "missed_refusal": "Before answering, confirm a SOURCE explicitly states the answer. If sources only mention related topics, set status to refused instead of inferring.",
    "hallucination": "Copy figures, limits and names exactly as written in the SOURCES. Never add numbers, examples or conditions that are not written there.",
    "incomplete_answer": "Address every part of the question and include all relevant conditions, numbers and exceptions stated in the SOURCES.",
    "incorrect_citation": "End every sentence that contains a fact with the [S#] marker of the source it came from.",
    "prompt_defect": "If the question assumes something the SOURCES contradict, say so explicitly and give the correct information. If only part is covered, use status partial and name the missing part.",
    "retrieval_miss": "Use all SOURCES provided; relevant details may be in later sources.",
}
SECTION_FOR = {
    "wrong_refusal": "refusal",
    "missed_refusal": "refusal",
    "hallucination": "grounding",
    "incomplete_answer": "output_contract",
    "incorrect_citation": "citations",
    "prompt_defect": "grounding",
    "retrieval_miss": "grounding",
}


class Optimizer:
    def __init__(self, critic: Optional[TrackedLLM], max_iterations: int = 3, min_gain: float = 0.005):
        self.critic = critic
        self.max_iterations = min(3, max_iterations)  # hard cap from the assignment
        self.min_gain = min_gain
        self.tried: set[str] = set()

    # ------------------------------------------------------------------ critic
    def _critic_rule(self, agent: AgentDefinition, category: str, failures: list[CaseResult], cases: dict[str, EvalCase]) -> tuple[str, str, str]:
        section = SECTION_FOR.get(category, "grounding")
        examples = "\n".join(
            f"- Q: {r.question}\n  Did: [{r.status}] {r.answer[:220]}\n  Note: {r.failure_detail[:200]}" for r in failures[:4]
        )
        rule, reason, source = DEFAULT_RULES.get(category, DEFAULT_RULES["prompt_defect"]), "fallback rule from the fix library", "library"
        if self.critic is not None:
            try:
                res = generate_json(
                    self.critic, "critic_patch", purpose="optimizer_critic", model_cls=_Rule, category=category,
                    category_help=CATEGORY_HELP.get(category, ""), section=section,
                    section_text=getattr(agent.prompt_sections, section, ""), examples=examples, max_tokens=250, temperature=0.2,
                )
                cand = res.value.rule.strip()
                leak = self._leaks_test_content(cand, [cases[r.case_id] for r in failures if r.case_id in cases])
                if 8 <= len(cand.split()) <= 60 and not leak:
                    rule, reason, source = cand, res.value.reason or "critic proposal", "critic"
                else:
                    reason = f"critic rule rejected ({'leaks test content' if leak else 'bad length'}); library rule used"
            except BudgetExceeded:
                raise
            except LLMError as exc:
                log.info("critic failed: %s", exc)
        return section, rule, f"{reason} [{source}]"

    @staticmethod
    def _leaks_test_content(rule: str, cases: list[EvalCase]) -> bool:
        """Guard against overfitting the eval set: a prompt patch may not contain expected answers."""
        rnums = numbers(rule)
        for c in cases:
            for f in c.expected_facts:
                if fact_coverage(f, rule) >= 0.6 or (numbers(f) & rnums):
                    return True
        return False

    # ------------------------------------------------------------------ fixes
    def plan_fixes(self, agent: AgentDefinition, results: list[CaseResult], cases: dict[str, EvalCase]) -> tuple[AgentDefinition, list[ChangeRecord], str, list[str]]:
        failing = [r for r in results if r.verdict != "pass"]
        cats = Counter(r.failure_category for r in failing if r.failure_category not in ("none", "ambiguous_case"))
        new = agent.model_copy(deep=True)
        new.version = agent.version + 1
        changes: list[ChangeRecord] = []
        targeted: list[str] = []
        roots: list[str] = []
        it = agent.version  # iteration number for the change record set by caller

        for cat, n in cats.most_common():
            if len(changes) >= 2:  # at most two targeted changes per iteration keeps attribution clear
                break
            fails = [r for r in failing if r.failure_category == cat]
            made = self._param_fix(new, agent, cat, fails, n, it)
            if not made:  # no applicable parameter fix -> targeted prompt rule (max 2 per category)
                n_rules = len([k for k in self.tried if k.startswith(cat + ":rule")])
                if n_rules >= 2:
                    continue
                self.tried.add(f"{cat}:rule:{n_rules}")
                section, rule, why = self._critic_rule(new, cat, fails, cases)
                self._add_rule(new, section, rule, why, cat, it, made)
            if not made:
                continue
            changes += made
            roots.append(f"{cat} ({n}): {CATEGORY_HELP.get(cat, '')}")
            targeted += [r.case_id for r in fails]

        new.system_prompt = compose_system_prompt(new.prompt_sections)
        return new, changes, "; ".join(roots), targeted

    def _param_fix(self, new: AgentDefinition, agent: AgentDefinition, cat: str, fails: list[CaseResult], n: int, it: int) -> list[ChangeRecord]:
        """Configuration-level fixes (retrieval, gate, tools, generation). Each is tried at most once."""
        from forgeai.factory.generator import output_section, tools_section

        r_cfg = new.retrieval
        out: list[ChangeRecord] = []

        def once(key: str) -> bool:
            if key in self.tried:
                return False
            self.tried.add(key)
            return True

        if cat == "retrieval_miss":
            if r_cfg.top_k < 10 and once("retrieval_miss:top_k"):
                before = r_cfg.top_k
                r_cfg.top_k = min(10, r_cfg.top_k + 3)
                r_cfg.max_context_chars = min(12000, r_cfg.max_context_chars + 3000)
                out.append(ChangeRecord(iteration=it, target="retrieval.top_k", before=before, after=r_cfg.top_k,
                                        reason=f"{n} cases lacked the needed evidence in the top-{before} passages; widen recall", addresses=[cat]))
            elif new.chunking.chunk_size > 500 and once("retrieval_miss:chunk"):
                before = new.chunking.chunk_size
                new.chunking.chunk_size = max(400, int(before * 0.7))
                new.chunking.chunk_overlap = int(new.chunking.chunk_size * 0.2)
                out.append(ChangeRecord(iteration=it, target="chunking.chunk_size", before=before, after=new.chunking.chunk_size,
                                        reason="evidence still missed after widening top-k; smaller chunks give more precise matches (re-index)", addresses=[cat]))
            elif once("retrieval_miss:lexical"):
                before = r_cfg.lexical_weight
                r_cfg.lexical_weight = 0.3 if before >= 0.5 else 0.6
                out.append(ChangeRecord(iteration=it, target="retrieval.lexical_weight", before=before, after=r_cfg.lexical_weight,
                                        reason="rebalance dense vs keyword retrieval for missed evidence", addresses=[cat]))
        elif cat == "wrong_refusal":
            gated = [r for r in fails if "gate" in r.judge_explanation]
            if gated and once("wrong_refusal:threshold"):
                tops = [max((x.get("score", 0) for x in r.retrieved), default=0) for r in gated]
                floor = float(new.retrieval.threshold_calibration.get("off_domain_p90", 0.3))
                before = r_cfg.similarity_threshold
                cand = round(max(floor, min(tops) - 0.02, 0.2), 3)
                if cand < before:
                    r_cfg.similarity_threshold = cand
                    out.append(ChangeRecord(iteration=it, target="retrieval.similarity_threshold", before=before, after=cand,
                                            reason=f"relevance gate refused {len(gated)} answerable questions (lowest top similarity {min(tops):.2f}); lowered but kept above the off-domain level {floor:.2f}", addresses=[cat]))
        elif cat == "missed_refusal":
            if once("missed_refusal:threshold"):
                tops = sorted(max((x.get("score", 0) for x in r.retrieved), default=0) for r in fails)
                ceiling = float(new.retrieval.threshold_calibration.get("in_domain_p15", 0.6))
                before = r_cfg.similarity_threshold
                cand = round(min(ceiling - 0.02, tops[len(tops) // 2] + 0.01), 3) if tops else before
                if cand > before:
                    r_cfg.similarity_threshold = cand
                    out.append(ChangeRecord(iteration=it, target="retrieval.similarity_threshold", before=before, after=cand,
                                            reason=f"{n} unanswerable questions passed the relevance gate; raised threshold but kept below the in-domain level {ceiling:.2f}", addresses=[cat]))
        elif cat == "missing_tool":
            if "calculator" not in new.tool_names and once("missing_tool"):
                dec = ToolDecision(name="calculator", selected=True, rationale=f"Added by optimizer: {n} arithmetic questions failed without a calculator.",
                                   permissions=dict(REGISTRY["calculator"].default_permissions))
                new.tools.append(dec)
                new.tool_decisions = [dec if d.name == "calculator" else d for d in new.tool_decisions]
                new.prompt_sections.tools = tools_section(new.tools)
                out.append(ChangeRecord(iteration=it, target="tools", before=agent.tool_names, after=new.tool_names,
                                        reason="arithmetic questions failed and no calculator was attached", addresses=[cat]))
        elif cat == "hallucination":
            if new.generation.temperature > 0 and once("hallucination:temp"):
                before = new.generation.temperature
                new.generation.temperature = 0.0
                out.append(ChangeRecord(iteration=it, target="generation.temperature", before=before, after=0.0,
                                        reason="reduce sampling variance that produces unsupported details", addresses=[cat]))
        elif cat == "incomplete_answer":
            if new.output_contract.max_words < 320 and once("incomplete_answer:len"):
                before = new.output_contract.max_words
                new.output_contract.max_words = min(320, before + 80)
                new.generation.max_tokens = min(800, new.generation.max_tokens + 150)
                new.prompt_sections.output_contract = output_section(new.output_contract)
                out.append(ChangeRecord(iteration=it, target="output_contract.max_words", before=before, after=new.output_contract.max_words,
                                        reason="answers omitted required conditions; allow longer answers", addresses=[cat]))
        elif cat == "tool_failure":
            if once("tool_failure"):
                self._add_rule(new, "tools", "When a tool returns no rows or an error, answer from the SOURCES if possible and say the lookup returned nothing; never invent tool output.",
                               "library rule for tool failures", cat, it, out)
        return out

    @staticmethod
    def _add_rule(agent: AgentDefinition, section: str, rule: str, why: str, cat: str, it: int, changes: list[ChangeRecord]) -> None:
        if rule in agent.prompt_sections.refinements:
            return
        before = list(agent.prompt_sections.refinements)
        agent.prompt_sections.refinements.append(rule)
        changes.append(ChangeRecord(iteration=it, target=f"prompt.refinements (for {section} behaviour)", before=before, after=list(agent.prompt_sections.refinements),
                                    reason=why, addresses=[cat]))

    # ------------------------------------------------------------------ loop
    def run(
        self,
        agent: AgentDefinition,
        cases: list[EvalCase],
        results: list[CaseResult],
        card: Scorecard,
        evaluate: Callable[[AgentDefinition, int], tuple[list[CaseResult], Scorecard]],
        on_iteration: Optional[Callable[[IterationLog, AgentDefinition, list[CaseResult]], None]] = None,
    ) -> tuple[AgentDefinition, list[CaseResult], Scorecard, list[IterationLog]]:
        best_agent, best_results, best_card = agent, results, card
        logs: list[IterationLog] = []
        by_id = {c.case_id: c for c in cases}
        stale = 0
        for it in range(1, self.max_iterations + 1):
            failing = [r for r in best_results if r.verdict != "pass"]
            log_entry = IterationLog(iteration=it, previous_score=best_card.overall, failed_cases=[r.case_id for r in failing],
                                     failure_categories=dict(Counter(r.failure_category for r in failing)))
            if not failing:
                log_entry.decision = "stopped: every case passes - no failures to optimise"
                logs.append(log_entry)
                break
            candidate, changes, root, targeted = self.plan_fixes(best_agent, best_results, by_id)
            for ch in changes:
                ch.iteration = it
            if not changes:
                log_entry.decision = "stopped: no untried targeted fix remains for the observed failure categories"
                log_entry.root_cause = "; ".join(f"{k}: {v}" for k, v in log_entry.failure_categories.items())
                logs.append(log_entry)
                break
            candidate.changelog = best_agent.changelog + changes
            log_entry.changes, log_entry.root_cause, log_entry.targeted_cases = changes, root, targeted
            try:
                new_results, new_card = evaluate(candidate, it)
            except BudgetExceeded as exc:
                log_entry.decision = f"stopped: budget exhausted during re-evaluation ({exc})"
                logs.append(log_entry)
                break
            prev = {r.case_id: r.verdict for r in best_results}
            log_entry.new_score = new_card.overall
            log_entry.score_delta = round(new_card.overall - best_card.overall, 4)
            log_entry.fixed_cases = [r.case_id for r in new_results if r.verdict == "pass" and prev.get(r.case_id) != "pass"]
            log_entry.regressions = [r.case_id for r in new_results if r.verdict != "pass" and prev.get(r.case_id) == "pass"]
            log_entry.scorecard = new_card
            if new_card.overall > best_card.overall + 1e-9:
                log_entry.accepted = True
                log_entry.decision = f"accepted: score {best_card.overall:.3f} -> {new_card.overall:.3f}" + (
                    f" ({len(log_entry.regressions)} case regressions disclosed)" if log_entry.regressions else "")
                best_agent, best_results, best_card = candidate, new_results, new_card
            else:
                log_entry.accepted = False
                log_entry.decision = f"reverted: score {best_card.overall:.3f} -> {new_card.overall:.3f} did not improve; best version kept"
            logs.append(log_entry)
            if on_iteration:
                on_iteration(log_entry, candidate, new_results)
            gain = log_entry.score_delta or 0.0
            stale = stale + 1 if gain < self.min_gain else 0
            if stale >= 2:
                log_entry.decision += "; early stop: two iterations without meaningful gain (budget enforcement)"
                break
        return best_agent, best_results, best_card, logs
