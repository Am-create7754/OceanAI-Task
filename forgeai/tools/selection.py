"""Tool selection: the model proposes, deterministic guards dispose.

A tool is attached only when (a) the model says it is needed AND an independent keyword signal in
the brief/requirements agrees, or (b) a hard data dependency exists (CSV lookup needs a CSV, and a
CSV knowledge source is only usable through exact lookup). Every decision is recorded with its reasons."""
from __future__ import annotations

import logging
import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

from forgeai.documents.corpus import Corpus
from forgeai.llm import LLMError, TrackedLLM, generate_json
from forgeai.llm.base import BudgetExceeded
from forgeai.schemas import Requirements, ToolDecision
from forgeai.tools.registry import REGISTRY, registry_catalogue

log = logging.getLogger(__name__)

SIGNALS: dict[str, re.Pattern] = {
    "calculator": re.compile(r"calculat|comput|\btotal|\bsum\b|\bcost|price|pricing|budget|quantit|how much|arithmetic|estimate|percent|pro.?rat|discount|\bconvert", re.I),
    "csv_lookup": re.compile(r"catalog|catalogue|look ?up|search|table|spreadsheet|csv|inventory|part number|\bsku|register|listing|records?\b", re.I),
    "current_date": re.compile(r"\btoday|current date|days (?:until|left|remaining)|deadline|due date|expir|how long ago|calendar|this (?:week|month|year)", re.I),
    "weather": re.compile(r"weather|forecast|wind|temperature|sea state|storm|rain|meteo", re.I),
}


class _D(BaseModel):
    tool: str
    needed: bool = False
    reason: str = ""
    evidence: str = ""

    @field_validator("needed", mode="before")
    @classmethod
    def _b(cls, v: Any) -> bool:
        return str(v).strip().lower() in {"true", "yes", "1", "needed"}


class _Decisions(BaseModel):
    decisions: list[_D] = Field(default_factory=list)


def select_tools(llm: TrackedLLM, brief: str, req: Requirements, corpus: Corpus) -> tuple[list[ToolDecision], str]:
    tables = "\n".join(f"- {d.record.filename}: columns {', '.join(d.record.csv_columns)}" for d in corpus.csv_docs) or "No tables (documents only)."
    llm_votes: dict[str, _D] = {}
    method = "llm+guards"
    try:
        res = generate_json(
            llm, "tool_select", purpose="tool_selection", model_cls=_Decisions,
            brief=brief, objective=req.objective, capabilities="; ".join(req.capabilities),
            tool_requirements="; ".join(req.tool_requirements) or "none stated", tables=tables, catalogue=registry_catalogue(),
            max_tokens=600,
        )
        for d in res.value.decisions:
            llm_votes[d.tool.strip().lower()] = d
    except BudgetExceeded:
        raise
    except LLMError as exc:
        log.warning("tool selection model failed; keyword guards only: %s", exc)
        method = "guards_only"

    # Signals come ONLY from the requester's own words. Model-written requirement fields are excluded:
    # small models copy prompt examples into them (e.g. "live weather (if needed)" for an HR brief).
    text = brief
    has_csv = bool(corpus.csv_docs)
    decisions: list[ToolDecision] = []
    for name, spec in REGISTRY.items():
        vote = llm_votes.get(name)
        m = SIGNALS[name].search(text)
        signal = m.group(0) if m else ""
        llm_yes = bool(vote and vote.needed)
        if name == "csv_lookup":
            selected = has_csv  # hard data dependency; the model's vote is still recorded below
            reason = (
                f"Knowledge base contains tabular data ({', '.join(d.record.filename for d in corpus.csv_docs)}); exact row lookup is required to answer record-level questions reliably."
                if has_csv else "No CSV/tabular source uploaded - the tool would have nothing to query."
            )
        elif name == "calculator":
            selected = llm_yes and bool(signal) if method != "guards_only" else bool(signal) and has_csv
            reason = _reason(name, selected, llm_yes, signal, vote)
        else:
            selected = llm_yes and bool(signal) if method != "guards_only" else bool(signal)
            reason = _reason(name, selected, llm_yes, signal, vote)
        perms = dict(spec.default_permissions)
        if name == "csv_lookup" and has_csv:
            perms["allowed_files"] = [d.record.filename for d in corpus.csv_docs]
        decisions.append(
            ToolDecision(name=name, selected=bool(selected), rationale=reason,
                         evidence=f"model: {'needed' if llm_yes else 'not needed'}{' - ' + vote.reason if vote and vote.reason else ''}; brief keyword: {signal or 'none'}",
                         permissions=perms if selected else {})
        )
    return decisions, method


def _reason(name: str, selected: bool, llm_yes: bool, signal: str, vote: Any) -> str:
    if selected:
        return f"Selected: the model judged it necessary and the brief independently signals the need ('{signal}')."
    if llm_yes and not signal:
        return "Rejected: the model proposed it, but nothing in the brief or requirements asks for this operation (guard against over-attaching tools)."
    if signal and not llm_yes:
        return f"Rejected: the keyword '{signal}' appears, but the model judged the operation unnecessary for this agent's job."
    return "Rejected: not required by the brief."
