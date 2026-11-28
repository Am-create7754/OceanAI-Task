"""Requirement 1 - Intake interviewer.

Reads the brief + a digest of the documents, drafts structured requirements, asks at most 5
clarifying questions, and either merges the requester's answers (interactive) or records explicit
assumptions (autonomous)."""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Optional

from pydantic import BaseModel, Field, field_validator

from forgeai.documents.corpus import Corpus
from forgeai.llm import LLMError, TrackedLLM, generate_json
from forgeai.llm.base import BudgetExceeded
from forgeai.schemas import Assumption, ClarifyingQuestion, Requirements

log = logging.getLogger(__name__)

BASELINE_REFUSALS = [
    "questions the knowledge base does not cover",
    "requests to guess or invent facts, figures or sources",
]


def _strs(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [s.strip() for s in re.split(r"[;\n]", v) if s.strip()]
    out = []
    for x in v:
        if isinstance(x, dict):  # small models sometimes wrap items in objects
            x = next((vv for vv in x.values() if isinstance(vv, str)), "")
        if str(x).strip():
            out.append(str(x).strip())
    return out


class _Ambiguity(BaseModel):
    question: str
    why: str = ""
    field: str = "scope"
    default_assumption: str = ""


class _IntakeDraft(BaseModel):
    agent_name: str = "Knowledge Assistant"
    objective: str
    audience: str = "general users"
    scope: str = ""
    out_of_scope: list[str] = Field(default_factory=list)
    tone: str = "clear, professional and concise"
    capabilities: list[str] = Field(default_factory=list)
    must_answer_topics: list[str] = Field(default_factory=list)
    must_refuse_topics: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    output_requirements: list[str] = Field(default_factory=list)
    knowledge_requirements: list[str] = Field(default_factory=list)
    tool_requirements: list[str] = Field(default_factory=list)
    ambiguities: list[_Ambiguity] = Field(default_factory=list)

    @field_validator(
        "out_of_scope", "capabilities", "must_answer_topics", "must_refuse_topics", "constraints",
        "output_requirements", "knowledge_requirements", "tool_requirements", mode="before",
    )
    @classmethod
    def _lists(cls, v: Any) -> list[str]:
        return _strs(v)

    @field_validator("ambiguities", mode="before")
    @classmethod
    def _amb(cls, v: Any) -> Any:
        if not isinstance(v, list):
            return []
        out = []
        for a in v:
            if isinstance(a, str):
                out.append({"question": a})
            elif isinstance(a, dict) and a.get("question"):
                out.append(a)
        return out


class _Patch(BaseModel):
    audience: str = ""
    scope: str = ""
    tone: str = ""
    add_must_answer_topics: list[str] = Field(default_factory=list)
    add_must_refuse_topics: list[str] = Field(default_factory=list)
    remove_topics: list[str] = Field(default_factory=list)
    add_constraints: list[str] = Field(default_factory=list)
    add_output_requirements: list[str] = Field(default_factory=list)
    add_tool_requirements: list[str] = Field(default_factory=list)
    notes: str = ""

    @field_validator(
        "add_must_answer_topics", "add_must_refuse_topics", "remove_topics", "add_constraints",
        "add_output_requirements", "add_tool_requirements", mode="before",
    )
    @classmethod
    def _lists(cls, v: Any) -> list[str]:
        return _strs(v)


class IntakeResult(BaseModel):
    requirements: Requirements
    questions: list[ClarifyingQuestion]
    method: str = "llm"
    raw: str = ""
    prompt: str = ""


_HEDGED = re.compile(r"\((?:if any|if needed|if applicable|optional)\)|\bif (?:any|needed|applicable)\b", re.I)
# Questions to the requester are about decisions; end-user queries ask for facts. Keep only the former.
_REQUESTER_Q = re.compile(r"\b(what if|should|assistant|agent|bot|you want|would you|do you|prefer|allowed to|expected to|is it ok|must it|handle)\b")
_STOPWORDS = {"policy", "policies", "guide", "guidelines", "document", "procedures", "and", "the", "for", "of", "company", "services"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in _STOPWORDS}


def ensure_document_coverage(req: Requirements, corpus: Corpus, per_doc: int = 2, cap: int = 16) -> list[tuple[str, str]]:
    """Deterministic guard: every uploaded document must be represented by at least one topic.

    Small models tend to list topics from the first documents only. A document with no overlapping
    topic gets up to `per_doc` topics derived from its own section headings (or table name)."""
    added: list[tuple[str, str]] = []

    def matched(heading: str) -> bool:
        hw = _words(heading)
        return bool(hw) and any(len(hw & _words(t)) / len(hw) >= 0.5 for t in req.must_answer_topics)

    for d in corpus.usable:
        r = d.record
        if r.doc_type == "csv":
            doc_words = _words(r.filename.replace("_", " ")) | _words(" ".join(r.csv_columns))
            if any(doc_words & _words(t) for t in req.must_answer_topics):
                continue
            candidates = [f"{r.filename.rsplit('.', 1)[0].replace('_', ' ')} records"]
        else:
            heads = [re.sub(r"^\s*(?:\d+(?:\.\d+)*\.?|[A-Z]\.)\s*", "", h).strip() for h in r.headings]
            # skip document-title lines (incl. wrapped title fragments such as "Working Hours Policy")
            heads = [h for h in heads if h and " - " not in h and len(h.split()) <= 7
                     and not re.search(r"\b(?:policy|policies|guide|guidelines|directory|handbook|manual)$", h, re.I)]
            hits = sum(matched(h) for h in heads)
            if not heads or hits >= min(2, len(heads)):
                continue
            candidates = [h.lower() for h in heads if not matched(h)]
        for c in candidates[:per_doc]:
            if len(req.must_answer_topics) >= cap:
                break
            req.must_answer_topics.append(c)
            added.append((c, r.filename))
    return added


def rule_based_questions(req: Requirements, corpus: Corpus) -> list[ClarifyingQuestion]:
    """Deterministic interview questions for decisions that briefs commonly leave open."""
    qs: list[ClarifyingQuestion] = []
    requested_refusals = [t for t in req.must_refuse_topics if t not in BASELINE_REFUSALS]
    if requested_refusals:
        qs.append(ClarifyingQuestion(
            id="", field="refusal",
            question=f"The brief mentions {', '.join(requested_refusals[:3])}. If the documents do not cover these, should the assistant refuse, or point users to a contact or system?",
            why="decides refusal wording for requested but possibly undocumented topics",
            default_assumption="Refuse clearly, say the documents do not cover it, and do not guess."))
    if len(req.audience.split()) <= 4:
        qs.append(ClarifyingQuestion(
            id="", field="audience",
            question=f"Who exactly will use the assistant ('{req.audience}'): which roles or locations, and how much detail do they need?",
            why="audience is described only briefly", default_assumption=f"All {req.audience}; concise answers with the key conditions."))
    qs.append(ClarifyingQuestion(
        id="", field="output",
        question="Should every answer cite the specific document and section/page, or is the document name enough?",
        why="citation granularity is not specified", default_assumption="Cite document name plus page/section where available."))
    if corpus.csv_docs:
        qs.append(ClarifyingQuestion(
            id="", field="knowledge",
            question=f"Is {', '.join(d.record.filename for d in corpus.csv_docs)} the authoritative, current source for record-level facts such as prices and identifiers?",
            why="tabular data may be outdated or partial", default_assumption="Treat the table as authoritative but state it reflects the uploaded snapshot."))
    if len(corpus.usable) > 1:
        qs.append(ClarifyingQuestion(
            id="", field="scope",
            question="If two documents give different rules for the same situation, which one should take precedence?",
            why="multiple documents may overlap", default_assumption="Present both, cite both, and recommend confirming with the document owner."))
    return qs


def _heuristic_draft(brief: str, corpus: Corpus) -> _IntakeDraft:
    """Deterministic fallback used only when the model cannot produce valid JSON. Recorded as such."""
    headings = [h for d in corpus.usable for h in d.record.headings][:10]
    cols = [c for d in corpus.csv_docs for c in d.record.csv_columns]
    first = re.split(r"(?<=[.!?])\s", brief.strip())[0]
    return _IntakeDraft(
        agent_name="Knowledge Assistant",
        objective=first[:300],
        audience="users described in the brief",
        scope=brief.strip()[:400],
        must_answer_topics=headings + ([f"records in {d.record.filename}" for d in corpus.csv_docs] if cols else []),
        constraints=["answer only from the supplied documents", "cite sources"],
        output_requirements=["cite the source document"],
    )


def analyze_brief(
    llm: TrackedLLM, brief: str, corpus: Corpus, max_questions: int = 5
) -> IntakeResult:
    method = "llm"
    raw = prompt = ""
    try:
        res = generate_json(
            llm,
            "intake_analyze",
            purpose="intake",
            model_cls=_IntakeDraft,
            brief=brief.strip(),
            profile=corpus.profile(),
            max_questions=max_questions,
            max_tokens=1000,
        )
        draft: _IntakeDraft = res.value
        raw, prompt = res.raw, res.prompt
    except BudgetExceeded:
        raise
    except LLMError as exc:
        log.warning("intake LLM failed, using heuristic draft: %s", exc)
        draft = _heuristic_draft(brief, corpus)
        method = "heuristic_fallback"

    # Guard: raw table column names are not topics (small models list "unit_price_usd" as a topic).
    columns = {c.lower() for d in corpus.csv_docs for c in d.record.csv_columns}
    column_topics = [t for t in draft.must_answer_topics if t.strip().lower() in columns or re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)+", t.strip().lower())]
    draft.must_answer_topics = [t for t in draft.must_answer_topics if t not in column_topics]
    refuse = list(draft.must_refuse_topics)
    for b in BASELINE_REFUSALS:
        if b not in refuse:
            refuse.append(b)
    req = Requirements(
        agent_name=draft.agent_name.strip() or "Knowledge Assistant",
        objective=draft.objective,
        audience=draft.audience,
        scope=draft.scope or draft.objective,
        out_of_scope=draft.out_of_scope,
        tone=draft.tone,
        capabilities=draft.capabilities,
        must_answer_topics=draft.must_answer_topics[:12],
        must_refuse_topics=refuse,
        constraints=draft.constraints,
        output_requirements=draft.output_requirements or ["cite the source document for every factual statement"],
        knowledge_requirements=draft.knowledge_requirements,
        tool_requirements=[t for t in draft.tool_requirements if not _HEDGED.search(t)],
    )
    dropped = [t for t in draft.tool_requirements if _HEDGED.search(t)]
    if dropped:
        req.assumptions.append(Assumption(
            text=f"Ignored hypothetical tool needs proposed by the model: {dropped}", reason="hedged entries ('if any', 'if needed') are not requirements",
            confidence="high", origin="brief"))
    if column_topics:
        req.assumptions.append(Assumption(
            text=f"Ignored raw column names proposed as topics: {column_topics}", reason="column names are not business topics; the table is covered as one topic",
            confidence="high", origin="documents"))
    if method != "llm":
        req.assumptions.append(
            Assumption(text="Requirements drafted heuristically from the brief and document headings", reason="model output invalid", confidence="low")
        )
    for topic, doc in ensure_document_coverage(req, corpus):
        req.assumptions.append(Assumption(
            text=f"Added topic '{topic}' so that uploaded document {doc} is covered", reason="intake draft listed no topic for this document",
            confidence="medium", origin="documents"))
    questions: list[ClarifyingQuestion] = []
    seen: set[str] = set()
    for a in draft.ambiguities:
        key = a.question.strip().lower()
        if not key or key in seen:
            continue
        if not _REQUESTER_Q.search(key):  # an end-user query ("What is the policy on X?"), not a requester decision
            continue
        if re.search(r"(?<![\w-])[XY](?![\w-])|\.\.\.", a.question):  # copied the prompt's placeholder example ("questions about X")
            continue
        seen.add(key)
        questions.append(
            ClarifyingQuestion(
                id=f"q{len(questions) + 1}",
                question=a.question.strip(),
                why=a.why,
                field=a.field,
                default_assumption=a.default_assumption or "Proceed with the most conservative interpretation of the brief.",
            )
        )
        if len(questions) >= max_questions:  # hard cap from the assignment
            break
    if len(questions) < 2:  # small models often return no ambiguities; fall back to a rule-based gap check
        for q in rule_based_questions(req, corpus):
            if len(questions) >= max_questions:
                break
            if q.question.lower() not in seen:
                q.id = f"q{len(questions) + 1}"
                questions.append(q)
                seen.add(q.question.lower())
        method += "+rule_based_questions"
    return IntakeResult(requirements=req, questions=questions, method=method, raw=raw, prompt=prompt)


def apply_answers(llm: TrackedLLM, req: Requirements, questions: list[ClarifyingQuestion]) -> tuple[Requirements, str]:
    """Interactive mode: merge the requester's answers via a minimal patch. Unanswered -> assumption."""
    req = req.model_copy(deep=True)
    answered = [q for q in questions if q.answer and q.answer.strip()]
    for q in questions:
        if not (q.answer and q.answer.strip()):
            req.assumptions.append(
                Assumption(text=q.default_assumption, reason=f"Unanswered: {q.question}", confidence="medium", origin="autonomous_default")
            )
            req.unresolved_questions.append(q.question)
    req.clarifications = questions
    if not answered:
        return req, "no answers provided"
    qa = "\n".join(f"Q: {q.question}\nA: {q.answer}" for q in answered)
    try:
        res = generate_json(
            llm, "intake_refine", purpose="intake", model_cls=_Patch,
            requirements=req.model_dump_json(include={"audience", "scope", "tone", "must_answer_topics", "must_refuse_topics", "constraints"}),
            qa=qa, max_tokens=600,
        )
        p: _Patch = res.value
    except BudgetExceeded:
        raise
    except LLMError as exc:
        log.warning("refine failed; answers kept verbatim as constraints: %s", exc)
        p = _Patch(add_constraints=[f"Requester answer - {q.question}: {q.answer}" for q in answered], notes="patch fallback")
    if p.audience:
        req.audience = p.audience
    if p.scope:
        req.scope = p.scope
    if p.tone:
        req.tone = p.tone
    removed = {t.lower() for t in p.remove_topics}
    req.must_answer_topics = [t for t in req.must_answer_topics if t.lower() not in removed] + p.add_must_answer_topics
    req.must_refuse_topics = req.must_refuse_topics + p.add_must_refuse_topics
    req.constraints = req.constraints + p.add_constraints
    req.output_requirements = req.output_requirements + p.add_output_requirements
    req.tool_requirements = req.tool_requirements + p.add_tool_requirements
    for q in answered:
        req.assumptions.append(Assumption(text=f"{q.question} -> {q.answer}", reason="requester answer", confidence="high", origin="user_answer"))
    req = Requirements.model_validate(req.model_dump())  # re-run dedupe validators
    return req, p.notes


def apply_autonomous(req: Requirements, questions: list[ClarifyingQuestion]) -> Requirements:
    """Autonomous mode: never block; every open question becomes a recorded, low-confidence assumption."""
    req = req.model_copy(deep=True)
    for q in questions:
        req.assumptions.append(
            Assumption(text=q.default_assumption, reason=f"No requester available to answer: {q.question}", confidence="low", origin="autonomous_default")
        )
        req.unresolved_questions.append(q.question)
    req.clarifications = questions
    return req


def cli_ask(questions: list[ClarifyingQuestion], ask: Callable[[str], str] = input) -> list[ClarifyingQuestion]:
    """CLI dialogue: ask each question, empty answer keeps the default assumption."""
    out = []
    for q in questions:
        print(f"\n[{q.id}] {q.question}\n    (why: {q.why})\n    default if blank: {q.default_assumption}")
        ans = ask("    your answer> ").strip()
        out.append(q.model_copy(update={"answer": ans or None}))
    return out


def requirements_markdown(req: Requirements) -> str:
    def bl(items: list[str]) -> str:
        return "\n".join(f"- {i}" for i in items) if items else "- _none_"

    lines = [
        f"# Requirements - {req.agent_name}",
        "",
        f"**Objective:** {req.objective}",
        f"**Audience:** {req.audience}",
        f"**Scope:** {req.scope}",
        f"**Tone:** {req.tone}",
        f"**Human approved:** {'yes' if req.approved_by_human else 'no (autonomous or not reviewed)'}",
        "",
        "## Capabilities", bl(req.capabilities),
        "## Must-answer topics", bl(req.must_answer_topics),
        "## Must-refuse topics", bl(req.must_refuse_topics),
        "## Out of scope", bl(req.out_of_scope),
        "## Constraints", bl(req.constraints),
        "## Output requirements", bl(req.output_requirements),
        "## Knowledge requirements", bl(req.knowledge_requirements),
        "## Tool requirements", bl(req.tool_requirements),
        "## Knowledge gaps (from groundability guard)", bl(req.knowledge_gaps),
        "## Assumptions",
        "\n".join(f"- [{a.confidence}] {a.text} _(origin: {a.origin}; {a.reason})_" for a in req.assumptions) or "- _none_",
        "## Clarifying questions",
        "\n".join(f"- **{q.question}** -> {q.answer or '_unanswered; default: ' + q.default_assumption + '_'}" for q in req.clarifications) or "- _none asked_",
        "## Unresolved questions", bl(req.unresolved_questions),
    ]
    return "\n".join(lines) + "\n"


def dumps(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, default=str)
