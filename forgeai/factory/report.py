"""Requirement 7 - Honest reporting: scorecards and a final report that states what still fails and why."""
from __future__ import annotations

from collections import Counter
from typing import Any, Optional

from forgeai.factory.diagnose import CATEGORY_HELP
from forgeai.schemas import AgentDefinition, CaseResult, EvalSet, GroundabilityReport, IterationLog, Requirements, Scorecard

METRIC_LABELS = {
    "correctness": "Correctness", "completeness": "Completeness", "groundedness": "Groundedness",
    "citation": "Citation quality", "refusal": "Refusal correctness", "retrieval": "Retrieval quality",
}


def pct(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v * 100:.1f}%"


def verdict_for(card: Scorecard) -> tuple[str, str]:
    """Quality status from measured performance. Thresholds are fixed and published, never tuned per run."""
    o, refusal = card.overall, card.metrics.get("refusal") or 0
    if card.total < 20:
        return "INCONCLUSIVE", "Fewer than 20 verified test cases - the score is not statistically meaningful."
    if o >= 0.85 and refusal >= 0.9 and (card.metrics.get("groundedness") or 0) >= 0.85:
        return "READY FOR PILOT", "Strong measured quality; still review the remaining failures before production use."
    if o >= 0.7:
        return "USABLE WITH SUPERVISION", "Most behaviour is correct, but known failure modes remain (see below)."
    if o >= 0.5:
        return "NEEDS IMPROVEMENT", "The agent is unreliable on a significant share of cases."
    return "NOT READY", "The agent fails most evaluation cases."


def scorecard_markdown(cards: list[Scorecard]) -> str:
    head = "| Metric | " + " | ".join(c.label or f"iter {c.iteration}" for c in cards) + " |"
    sep = "|---|" + "---|" * len(cards)
    rows = [head, sep, "| **Overall (weighted)** | " + " | ".join(f"**{pct(c.overall)}**" for c in cards) + " |",
            "| Pass rate | " + " | ".join(f"{pct(c.pass_rate)} ({c.passed}/{c.total})" for c in cards) + " |"]
    for k, label in METRIC_LABELS.items():
        rows.append(f"| {label} | " + " | ".join(pct(c.metrics.get(k)) for c in cards) + " |")
    rows.append("| Partial / failed | " + " | ".join(f"{c.partial} / {c.failed}" for c in cards) + " |")
    rows.append("| Refused correctly / incorrectly / missed | " + " | ".join(f"{c.refused_correctly} / {c.refused_incorrectly} / {c.missed_refusals}" for c in cards) + " |")
    return "# Scorecard\n\n" + "\n".join(rows) + "\n"


def final_report(
    *,
    run_id: str,
    brief: str,
    req: Requirements,
    ground: GroundabilityReport,
    agent: AgentDefinition,
    evalset: EvalSet,
    initial: Scorecard,
    final: Scorecard,
    final_results: list[CaseResult],
    iterations: list[IterationLog],
    confirm: Optional[Scorecard],
    judge_stats: dict[str, Any],
    judge_selftest: dict[str, Any],
    usage: dict[str, Any],
    models: dict[str, str],
    rejected_docs: list[str],
) -> str:
    status, status_note = verdict_for(confirm or final)
    reported = confirm or final
    fails = [r for r in final_results if r.verdict != "pass"]
    cat_counts = Counter(r.failure_category for r in fails)
    L: list[str] = []
    L += [f"# ForgeAI Final Report - {agent.name}", "",
          f"- Run: `{run_id}`  |  Agent: `{agent.agent_id}` v{agent.version}",
          f"- Models: agent/generator `{models.get('worker')}`, judge `{models.get('judge')}`, embeddings `{models.get('embed')}`",
          f"- LLM usage: {usage.get('calls')} calls, {usage.get('tokens_in')} prompt + {usage.get('tokens_out')} completion tokens, {usage.get('wall_seconds', 0) / 60:.1f} min wall time", "",
          "## Verdict", "", f"**{status}** - measured overall score **{pct(reported.overall)}**, pass rate **{pct(reported.pass_rate)}** ({reported.passed}/{reported.total} cases).", "",
          status_note, ""]
    if confirm is not None:
        drift = confirm.overall - final.overall
        L += [f"The final score comes from an independent confirmation run of the selected version. During optimisation the same version scored "
              f"{pct(final.overall)}; the confirmation run scored {pct(confirm.overall)} (difference {drift * 100:+.1f} pts), "
              "which indicates the run-to-run noise of a small local model.", ""]
    else:
        L += ["No independent confirmation run was performed (disabled to fit the compute budget). The final score is the best "
              "version's score from the optimisation loop; because it was *selected* as the maximum over iterations, it is "
              "optimistically biased by run-to-run noise.", ""]
    L += ["## Brief", "", f"> {brief.strip()}", "",
          "## Scorecard", "", scorecard_markdown([initial] + [it.scorecard for it in iterations if it.scorecard] + ([confirm] if confirm else [])).replace("# Scorecard\n\n", ""), "",
          "## Iteration history", ""]
    if not iterations:
        L.append("No optimisation iterations ran.")
    for it in iterations:
        L += [f"### Iteration {it.iteration} - {'ACCEPTED' if it.accepted else 'NOT ACCEPTED'}",
              f"- Score before: {pct(it.previous_score)} -> after: {pct(it.new_score)} (delta {((it.score_delta or 0) * 100):+.1f} pts)",
              f"- Failure categories before: {it.failure_categories}",
              f"- Root cause targeted: {it.root_cause or 'n/a'}"]
        for ch in it.changes:
            L.append(f"- Change `{ch.target}`: {_short(ch.before)} -> {_short(ch.after)} - {ch.reason}")
        L += [f"- Fixed cases: {', '.join(it.fixed_cases) or 'none'}",
              f"- Regressions (passed before, not after): {', '.join(it.regressions) or 'none'}",
              f"- Decision: {it.decision}", ""]
    L += ["## Results by case type", "", "| Type | Cases | Pass rate | Avg score |", "|---|---|---|---|"]
    for t, v in sorted(reported.by_type.items()):
        L.append(f"| {t} | {int(v['n'])} | {pct(v['pass_rate'])} | {pct(v['avg_score'])} |")
    L += ["", "## What still fails and why", ""]
    if not fails:
        L.append("All cases passed in the final evaluation. Treat this with suspicion: the eval set is model-generated and may be too easy (see limitations).")
    for cat, n in cat_counts.most_common():
        L.append(f"### {cat} - {n} case(s)")
        L.append(f"_{CATEGORY_HELP.get(cat, '')}_")
        for r in [x for x in fails if x.failure_category == cat][:6]:
            L.append(f"- `{r.case_id}` ({r.case_type}, {r.verdict}): \"{r.question[:140]}\" -> {r.failure_detail[:220]}")
        L.append("")
    L += ["## Groundability summary", "", f"Coverage ratio {pct(ground.coverage_ratio)}; counts {ground.counts()}."]
    for r in ground.rows:
        if r.status.value != "supported":
            L.append(f"- **{r.requirement}** -> {r.status.value}: {r.rationale[:200]}")
    L += ["", "## Evaluation set", "", f"{len(evalset.cases)} verified cases (target {evalset.target_size}); distribution {evalset.distribution}. "
          f"{len(evalset.rejected_candidates)} generated candidates were rejected by verification (see `evaluations/rejected_candidates.json`).", ""]
    L += ["## Judge reliability", "",
          f"- Self-test (gold answer must pass, fabricated answer must fail): {judge_selftest.get('agreements')}/{judge_selftest.get('checks')} agreements.",
          f"- LLM judge calls: {judge_stats.get('llm_calls')}, failures (fell back to deterministic checks): {judge_stats.get('llm_failures')}.",
          f"- Judge claims rejected because the quoted evidence was not in the answer: {judge_stats.get('rejected_fact_quotes')} fact verdicts, {judge_stats.get('rejected_claims')} unsupported-claim flags.", ""]
    L += ["## Limitations", ""]
    lim = []
    if rejected_docs:
        lim.append("Documents: some files could not be used - " + "; ".join(rejected_docs))
    if ground.knowledge_gaps:
        lim.append(f"Documents: {len(ground.knowledge_gaps)} requested topics are unsupported or only partly supported by the documents (see groundability report); the agent is instructed to refuse/caveat them.")
    lim += [f"Evaluation: {x}" for x in evalset.limitations]
    lim += [
        "Evaluation: the test set is generated by a small model from the same documents the agent uses; it measures faithfulness to the documents, not real-user satisfaction, and may under-represent hard multi-hop questions.",
        "Evaluation: deterministic fact matching can miss correct paraphrases with different wording; the LLM judge recovers some of these only when it can quote the answer.",
        f"Retrieval: hybrid dense+BM25 over {sum(k.chunks for k in agent.knowledge_sources)} chunks; no reranker, no OCR for scanned PDFs, tables inside PDFs are flattened to text.",
        f"Model: {models.get('worker')} is a small local model; it occasionally ignores format or citation instructions and results vary between runs.",
        "Tools: tool calls are planned by the same small model; the calculator and CSV lookup are deterministic, but choosing to call them is not.",
        f"Optimisation: at most 3 iterations; each change is kept only if the overall score improves on this eval set, which risks mild overfitting to it.",
    ]
    L += [f"- {x}" for x in lim]
    L += ["", "## Final agent definition", "", "See `agent/agent_definition.json` (machine-readable) and `agent/agent_definition.md`.",
          f"Tools attached: {', '.join(agent.tool_names) or 'none'}. Rejected tools: " + "; ".join(f"{d.name} ({d.rationale[:90]})" for d in agent.tool_decisions if not d.selected), ""]
    return "\n".join(L) + "\n"


def _short(v: Any) -> str:
    s = str(v)
    return s if len(s) < 90 else s[:87] + "..."
