"""Failure classification: every non-passing case gets exactly one root-cause category, decided by
deterministic evidence (retrieval coverage, gate decisions, tool errors, judge findings)."""
from __future__ import annotations

from collections import Counter

from forgeai.schemas import AgentDefinition, CaseResult

CATEGORY_HELP = {
    "retrieval_miss": "The evidence needed was not in the retrieved context.",
    "wrong_refusal": "The agent refused although the retrieved context contained the answer.",
    "missed_refusal": "The agent answered a question the documents cannot support.",
    "hallucination": "The answer contains claims or numbers not supported by the context.",
    "incomplete_answer": "Evidence was retrieved but the answer omitted required facts.",
    "incorrect_citation": "Missing, invalid or irrelevant citations.",
    "prompt_defect": "Instruction-following failure (output contract, premise correction, format).",
    "missing_tool": "The question needed a tool the agent does not have.",
    "tool_failure": "A tool call failed or returned nothing useful.",
    "ambiguous_case": "The test case itself is questionable (judge disagreement / unverifiable expectation).",
}


def classify(r: CaseResult, agent: AgentDefinition) -> tuple[str, str]:
    m = r.metrics
    if r.verdict == "pass":
        return "none", ""
    failed_tools = [t for t in r.tool_calls if not t.ok]
    if failed_tools:
        return "tool_failure", f"{failed_tools[0].tool}: {failed_tools[0].error[:150]}"
    if r.expected_behavior == "refuse":
        if r.unsupported_claims:
            return "hallucination", "answered an unanswerable question with unsupported content: " + "; ".join(r.unsupported_claims[:2])
        return "missed_refusal", "answered a question that the knowledge base was verified not to cover"
    if r.case_type == "calculation" and "calculator" not in agent.tool_names:
        return "missing_tool", "arithmetic question but no calculator attached"
    retrieval = m.get("retrieval")
    refused = r.status == "refused" or (m.get("refusal") == 0.0)
    if refused:
        if retrieval is not None and retrieval < 0.5:
            return "retrieval_miss", f"refused; only {retrieval:.0%} of expected facts were in the retrieved context"
        gate = "relevance gate fired" if "gate" in r.judge_explanation else "model chose to refuse"
        return "wrong_refusal", f"refused although {retrieval:.0%} of expected facts were retrieved ({gate})" if retrieval is not None else "refused an answerable question"
    if r.unsupported_claims and (m.get("groundedness") or 0) < 0.5:
        return "hallucination", "; ".join(r.unsupported_claims[:2])
    if r.expected_behavior == "correct_premise" and "false premise" in r.judge_explanation:
        return "prompt_defect", "went along with the user's false assumption"
    if (m.get("completeness") or 0) < 0.5 or (m.get("correctness") or 0) < 0.5:
        if retrieval is not None and retrieval < 0.5:
            return "retrieval_miss", f"only {retrieval:.0%} of expected facts were in the retrieved context"
        if r.expected_behavior == "partial":
            return "prompt_defect", "did not separate the documented part from the missing part"
        return "incomplete_answer", f"evidence retrieved ({retrieval:.0%}) but answer covered {m.get('completeness', 0):.0%} of expected facts"
    if (m.get("citation") or 0) < 0.5:
        return "incorrect_citation", "no valid citation of the expected source"
    if r.unsupported_claims:
        return "hallucination", "; ".join(r.unsupported_claims[:2])
    if any(fc.method == "llm_unverified_rejected" for fc in r.fact_checks):
        return "ambiguous_case", "judge claimed facts it could not quote; verdict uncertain"
    return "incomplete_answer", "below pass threshold on the composite score"


def classify_all(results: list[CaseResult], agent: AgentDefinition) -> Counter:
    c: Counter = Counter()
    for r in results:
        cat, detail = classify(r, agent)
        r.failure_category = cat  # type: ignore[assignment]
        r.failure_detail = detail
        if cat != "none":
            c[cat] += 1
    return c
