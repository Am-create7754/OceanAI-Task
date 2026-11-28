"""Requirement 2 - Groundability guard.

Every must-answer topic and capability is checked against the knowledge base: retrieve evidence,
let the model classify coverage, then *verify* the model's evidence quotes deterministically. A
'supported' verdict without a verifiable quote is downgraded. Unsupported requirements are never
dropped: they become knowledge gaps and explicit refusal rules for the generated agent."""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from forgeai.documents.corpus import Corpus
from forgeai.llm import LLMError, TrackedLLM, generate_json
from forgeai.llm.base import BudgetExceeded
from forgeai.retrieval.index import KnowledgeIndex
from forgeai.schemas import Evidence, GroundabilityReport, GroundabilityRow, GroundStatus, Requirements
from forgeai.textutil import quote_in_text

log = logging.getLogger(__name__)

_STATUS_MAP = {
    "supported": GroundStatus.SUPPORTED,
    "partially_supported": GroundStatus.PARTIAL,
    "partial": GroundStatus.PARTIAL,
    "unsupported": GroundStatus.UNSUPPORTED,
    "requires_clarification": GroundStatus.CLARIFY,
}
_ACTION = {
    GroundStatus.SUPPORTED: "answer",
    GroundStatus.PARTIAL: "answer_with_caveat",
    GroundStatus.UNSUPPORTED: "refuse",
    GroundStatus.CLARIFY: "clarify",
}


class _Ev(BaseModel):
    passage: int = 1
    quote: str = ""

    @field_validator("passage", mode="before")
    @classmethod
    def _p(cls, v: Any) -> int:
        try:
            return int(str(v).strip("[]S# "))
        except ValueError:
            return 1


class _Verdict(BaseModel):
    status: str
    evidence: list[_Ev] = Field(default_factory=list)
    missing: str = ""
    conflict: str = ""
    rationale: str = ""

    @field_validator("status", mode="before")
    @classmethod
    def _s(cls, v: Any) -> str:
        return str(v).strip().lower().replace(" ", "_").replace("-", "_")

    @field_validator("evidence", mode="before")
    @classmethod
    def _e(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [x if isinstance(x, dict) else {"quote": str(x)} for x in v]
        return []


def _tables(corpus: Corpus) -> str:
    if not corpus.csv_docs:
        return "(none)"
    return "\n".join(f"- {d.record.filename}: columns = {', '.join(d.record.csv_columns)}" for d in corpus.csv_docs)


_GENERIC = set(
    "answer answers question questions information info details detail policy policies rule rules procedure procedures "
    "document documents citation citations cite source sources employee employees staff company general about related "
    "with from their what when where which handle handling provide explain support".split()
)


_ABBREV = {"qty": "quantity", "qtys": "quantities", "no": "number", "num": "number", "nbr": "number", "desc": "description",
           "amt": "amount", "pct": "percent", "usd": "price", "id": "identifier", "min": "minimum", "max": "maximum",
           "dept": "department", "mfr": "manufacturer", "addr": "address", "uom": "unit", "eta": "arrival"}


def expand_abbreviations(text: str) -> str:
    """'min_order_qty' -> 'min order qty minimum quantity' so schema words match natural-language topics."""
    toks = re.split(r"[_\W]+", text.lower())
    return " ".join(toks + [_ABBREV[t] for t in toks if t in _ABBREV])


def term_coverage(requirement: str, text: str) -> tuple[Optional[float], list[str]]:
    """Share of the requirement's distinctive terms (>=4 letters, non-generic) present in `text`.
    Prefix matching (5 chars) tolerates inflection: 'requesting' ~ 'requested'. None if no such terms."""
    terms = [t for t in re.findall(r"[a-z]{4,}", requirement.lower()) if t not in _GENERIC]
    if not terms:
        return None, []
    words = set(re.findall(r"[a-z]{3,}", expand_abbreviations(text)))
    prefixes = {w[:5] for w in words}
    missing = [t for t in terms if t not in words and t[:5] not in prefixes]
    return 1 - len(missing) / len(terms), missing


def check_requirement(
    llm: TrackedLLM, index: KnowledgeIndex, corpus: Corpus, requirement: str, kind: str, objective: str, threshold: float
) -> tuple[Optional[GroundabilityRow], str]:
    hits = index.search(requirement, top_k=3)
    max_sim = max((h.score for h in hits), default=0.0)
    passages = "\n\n".join(f"[{i}] ({h.chunk.label()})\n{h.chunk.text[:700]}" for i, h in enumerate(hits, start=1))
    try:
        res = generate_json(
            llm, "groundability_judge", purpose="groundability", model_cls=_Verdict,
            requirement=requirement, objective=objective, tables=_tables(corpus), passages=passages or "(no passages retrieved)",
            max_tokens=500,
        )
        v: _Verdict = res.value
        judged_by = "llm+verified"
    except BudgetExceeded:
        raise
    except LLMError as exc:
        # No model judgement: never auto-refuse on similarity alone - flag for clarification (answered with caveats).
        log.warning("groundability LLM failed for %r: %s - using similarity heuristic", requirement, exc)
        status = "partially_supported" if max_sim >= threshold else "requires_clarification"
        v = _Verdict(status=status, rationale=f"heuristic (model output unusable): top similarity {max_sim:.2f} vs threshold {threshold:.2f}; needs human review")
        judged_by = "heuristic"

    if v.status == "not_a_knowledge_need":
        return None, ""
    status = _STATUS_MAP.get(v.status, GroundStatus.CLARIFY)

    evidence: list[Evidence] = []
    for e in v.evidence[:3]:
        if not e.quote.strip() or not hits:
            continue
        # verify against every retrieved passage; small models often cite the wrong passage number
        found = next((h for h in hits if quote_in_text(e.quote, h.chunk.text)), None)
        h = found or (hits[e.passage - 1] if 1 <= e.passage <= len(hits) else hits[0])
        evidence.append(Evidence(source=h.chunk.source, chunk_id=h.chunk.chunk_id, page=h.chunk.page, quote=e.quote[:300], score=h.score, quote_verified=found is not None))
    rationale = v.rationale
    if v.missing:
        rationale += f" Missing: {v.missing}"
    # Table-schema evidence: if the requirement names a field that a CSV table actually has
    # (e.g. "min order quantities" ~ column min_order_qty), the data exists - deterministic positive signal.
    schema_hit = ""
    if kind == "topic":
        for d in corpus.csv_docs:
            cov, _ = term_coverage(requirement, " ".join(d.record.csv_columns))
            if cov == 1.0:
                schema_hit = f"{d.record.filename} columns {', '.join(d.record.csv_columns)}"
                break

    # ---- deterministic guards against an over-optimistic model -------------------------
    verified_any = any(e.quote_verified for e in evidence)
    if judged_by == "llm+verified" and status == GroundStatus.SUPPORTED and not verified_any:
        status = GroundStatus.PARTIAL
        rationale += " [guard: downgraded from 'supported' - no evidence quote could be verified in the passages]"
    if status in (GroundStatus.SUPPORTED, GroundStatus.PARTIAL) and max_sim < threshold - 0.08 and not verified_any:
        status = GroundStatus.UNSUPPORTED
        rationale += f" [guard: top retrieval similarity {max_sim:.2f} is far below the relevance threshold]"
    if status == GroundStatus.UNSUPPORTED and verified_any and max_sim >= threshold + 0.1:
        status = GroundStatus.PARTIAL
        rationale += " [guard: verified evidence exists; upgraded to partial for human review]"
    # Relevance guard: a verified quote proves the words exist, not that they are ABOUT the requirement
    # (e.g. "salary bands" "supported" by a pension sentence containing "salary"). The requirement's
    # distinctive terms must actually occur in the retrieved passages.
    if schema_hit:
        if status in (GroundStatus.UNSUPPORTED, GroundStatus.CLARIFY) or (status == GroundStatus.PARTIAL and not verified_any):
            status = GroundStatus.SUPPORTED if status == GroundStatus.PARTIAL else GroundStatus.PARTIAL
            rationale += f" [guard: the table schema has this field ({schema_hit}) - record-level data exists]"
        if not any(ev.quote_verified for ev in evidence):
            csv_hit = next((h for h in hits if h.chunk.doc_type == "csv"), None)
            if csv_hit:
                evidence.insert(0, Evidence(source=csv_hit.chunk.source, chunk_id=csv_hit.chunk.chunk_id, quote=csv_hit.chunk.text[:200],
                                            score=csv_hit.score, quote_verified=True))
    elif kind != "capability" and status in (GroundStatus.SUPPORTED, GroundStatus.PARTIAL):
        cov, missing = term_coverage(requirement, " ".join(h.chunk.text for h in hits))
        if cov is not None and cov <= 0.5:
            status = GroundStatus.UNSUPPORTED
            rationale += f" [guard: key term(s) {missing} do not occur in any retrieved passage - evidence is not about this requirement]"
        elif cov is not None and cov < 1.0 and status == GroundStatus.SUPPORTED:
            status = GroundStatus.PARTIAL
            rationale += f" [guard: key term(s) {missing} not found in the passages - downgraded to partial]"
    if not evidence and hits and status != GroundStatus.UNSUPPORTED:
        h = hits[0]
        evidence.append(Evidence(source=h.chunk.source, chunk_id=h.chunk.chunk_id, page=h.chunk.page, quote=h.chunk.text[:160], score=h.score, quote_verified=False))

    row = GroundabilityRow(
        requirement=requirement, kind=kind, status=status, evidence=evidence, max_similarity=round(max_sim, 3),
        rationale=rationale.strip(), action=_ACTION[status], judged_by=judged_by,
    )
    return row, v.conflict


def analyze_groundability(
    llm: TrackedLLM, index: KnowledgeIndex, corpus: Corpus, req: Requirements, threshold: float, workers: int = 1
) -> GroundabilityReport:
    items: list[tuple[str, str]] = [(t, "topic") for t in req.must_answer_topics]
    items += [(c, "capability") for c in req.capabilities if c.lower() not in {t.lower() for t in req.must_answer_topics}]
    # Refusal topics the requester raised are checked too: an unsupported one confirms the refusal, a
    # supported one is a conflict between the brief and the documents that a human should see.
    from forgeai.factory.intake import BASELINE_REFUSALS

    items += [(t, "refusal") for t in req.must_refuse_topics if t not in BASELINE_REFUSALS][:3]
    rows: list[GroundabilityRow] = []
    conflicts: list[str] = []
    from forgeai.parallel import pmap

    checked = pmap(lambda it: check_requirement(llm, index, corpus, it[0], it[1], req.objective, threshold), items[:16], workers)
    for (text, kind), (row, c) in zip(items[:16], checked):
        if row is None:
            continue
        if c and len(c) > 10 and row.status != GroundStatus.UNSUPPORTED:
            conflicts.append(f"{text}: {c}")
        if kind == "refusal":
            if row.status in (GroundStatus.SUPPORTED, GroundStatus.PARTIAL):
                conflicts.append(f"'{text}' is marked must-refuse, but the documents appear to cover it ({row.status.value}); kept as a refusal - review.")
            row.action = "refuse"
        rows.append(row)

    gaps = [f"{r.requirement} - {r.rationale}" for r in rows if r.status in (GroundStatus.UNSUPPORTED, GroundStatus.PARTIAL)]
    risks = []
    for r in rows:
        if r.status == GroundStatus.UNSUPPORTED:
            risks.append(f"Users may ask about '{r.requirement}'; the documents cannot answer, so the agent must refuse rather than guess.")
        elif r.status == GroundStatus.PARTIAL:
            risks.append(f"'{r.requirement}' is only partly documented; answers must state what is missing.")
    if any(not d.record.csv_columns for d in corpus.csv_docs):
        risks.append("A CSV file has no recognisable columns.")
    answer_rows = [r for r in rows if r.kind != "refusal"]
    supported = sum(1 for r in answer_rows if r.status == GroundStatus.SUPPORTED) + 0.5 * sum(1 for r in answer_rows if r.status == GroundStatus.PARTIAL)
    return GroundabilityReport(
        rows=rows, knowledge_gaps=gaps, conflicts=conflicts, hallucination_risks=risks,
        coverage_ratio=round(supported / len(answer_rows), 3) if answer_rows else 0.0,
    )


def apply_to_requirements(req: Requirements, report: GroundabilityReport) -> Requirements:
    """Flag gaps at the requirements stage: unsupported topics move to the refusal list (never silently dropped)."""
    req = req.model_copy(deep=True)
    req.knowledge_gaps = report.knowledge_gaps
    for r in report.rows:
        if r.status == GroundStatus.UNSUPPORTED and r.kind != "refusal":
            tag = f"{r.requirement} (requested in brief but not covered by the documents)"
            if tag not in req.must_refuse_topics:
                req.must_refuse_topics.append(tag)
    return req


def groundability_markdown(report: GroundabilityReport) -> str:
    icon = {"supported": "SUPPORTED", "partially_supported": "PARTIAL", "unsupported": "UNSUPPORTED", "requires_clarification": "CLARIFY"}
    lines = [
        "# Groundability Report",
        "",
        f"Coverage ratio: **{report.coverage_ratio:.0%}** (supported = 1, partial = 0.5)",
        f"Status counts: {report.counts()}",
        "",
        "| Requirement | Kind | Status | Top sim. | Evidence (verified?) | Action | Rationale |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in report.rows:
        ev = "<br>".join(f"{e.source}{' p.' + str(e.page) if e.page else ''}: \"{e.quote[:90]}\" {'(verified)' if e.quote_verified else '(unverified)'}" for e in r.evidence[:2]) or "none"
        lines.append(f"| {r.requirement} | {r.kind} | {icon[r.status.value]} | {r.max_similarity:.2f} | {ev} | {r.action} | {r.rationale.replace('|', '/')} |")
    lines += ["", "## Knowledge gaps"] + [f"- {g}" for g in report.knowledge_gaps or ["none"]]
    lines += ["", "## Conflicting evidence"] + [f"- {c}" for c in report.conflicts or ["none detected"]]
    lines += ["", "## Hallucination risks"] + [f"- {r}" for r in report.hallucination_risks or ["none identified"]]
    return "\n".join(lines) + "\n"
