"""Explicit, validated data contracts for every artifact the factory produces."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- documents
class DocumentRecord(BaseModel):
    doc_id: str
    filename: str
    doc_type: str
    path: str
    sha256: str
    size_bytes: int
    pages: int = 0
    chunks: int = 0
    status: Literal["ok", "warning", "error", "duplicate", "skipped"] = "ok"
    message: str = ""
    headings: list[str] = Field(default_factory=list)
    csv_columns: list[str] = Field(default_factory=list)
    csv_rows: int = 0
    summary: str = ""


class Chunk(BaseModel):
    chunk_id: str
    doc_id: str
    source: str  # filename
    doc_type: str
    text: str
    page: Optional[int] = None
    section: Optional[str] = None
    row_start: Optional[int] = None
    row_end: Optional[int] = None
    char_start: int = 0

    def label(self) -> str:
        loc = []
        if self.page:
            loc.append(f"p.{self.page}")
        if self.section:
            loc.append(self.section[:60])
        if self.row_start is not None:
            loc.append(f"rows {self.row_start}-{self.row_end}")
        return f"{self.source}" + (f" ({', '.join(loc)})" if loc else "")


class RetrievedChunk(BaseModel):
    chunk: Chunk
    score: float  # dense cosine similarity (interpretable relevance)
    lexical_score: float = 0.0
    fused_rank: int = 0


# --------------------------------------------------------------------------- intake
class ClarifyingQuestion(BaseModel):
    id: str
    question: str
    why: str = ""
    field: str = "scope"
    default_assumption: str = ""
    answer: Optional[str] = None


class Assumption(BaseModel):
    text: str
    reason: str = ""
    confidence: Literal["high", "medium", "low"] = "medium"
    origin: Literal["autonomous_default", "user_answer", "brief", "documents"] = "autonomous_default"


class Requirements(BaseModel):
    agent_name: str = "Generated Assistant"
    objective: str
    audience: str
    scope: str
    out_of_scope: list[str] = Field(default_factory=list)
    tone: str = "clear, professional and concise"
    capabilities: list[str] = Field(default_factory=list)
    must_answer_topics: list[str] = Field(default_factory=list)
    must_refuse_topics: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    output_requirements: list[str] = Field(default_factory=list)
    knowledge_requirements: list[str] = Field(default_factory=list)
    tool_requirements: list[str] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    knowledge_gaps: list[str] = Field(default_factory=list)
    clarifications: list[ClarifyingQuestion] = Field(default_factory=list)
    approved_by_human: bool = False

    @field_validator("must_answer_topics", "must_refuse_topics", "capabilities", "constraints", mode="before")
    @classmethod
    def _dedupe(cls, v: Any) -> Any:
        if isinstance(v, list):
            seen, out = set(), []
            for item in v:
                key = str(item).strip().lower()
                if key and key not in seen:
                    seen.add(key)
                    out.append(str(item).strip())
            return out
        return v


# --------------------------------------------------------------------------- groundability
class GroundStatus(str, Enum):
    SUPPORTED = "supported"
    PARTIAL = "partially_supported"
    UNSUPPORTED = "unsupported"
    CLARIFY = "requires_clarification"


class Evidence(BaseModel):
    source: str
    chunk_id: str
    page: Optional[int] = None
    quote: str = ""
    score: float = 0.0
    quote_verified: bool = False


class GroundabilityRow(BaseModel):
    requirement: str
    kind: Literal["topic", "capability", "constraint", "refusal"] = "topic"
    status: GroundStatus
    evidence: list[Evidence] = Field(default_factory=list)
    max_similarity: float = 0.0
    rationale: str = ""
    action: Literal["answer", "answer_with_caveat", "refuse", "clarify"] = "answer"
    judged_by: Literal["llm+verified", "heuristic"] = "llm+verified"


class GroundabilityReport(BaseModel):
    rows: list[GroundabilityRow]
    knowledge_gaps: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    hallucination_risks: list[str] = Field(default_factory=list)
    coverage_ratio: float = 0.0

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {s.value: 0 for s in GroundStatus}
        for r in self.rows:
            out[r.status.value] += 1
        return out


# --------------------------------------------------------------------------- agent definition
class KnowledgeSource(BaseModel):
    filename: str
    path: str
    doc_type: str
    sha256: str
    chunks: int = 0


class ChunkingConfig(BaseModel):
    strategy: Literal["section_aware"] = "section_aware"
    chunk_size: int = Field(900, ge=200, le=4000)  # characters
    chunk_overlap: int = Field(150, ge=0, le=1000)
    csv_rows_per_chunk: int = Field(1, ge=1, le=50)


class EmbeddingConfig(BaseModel):
    provider: str = "ollama"
    model: str = "nomic-embed-text"


class RetrievalConfig(BaseModel):
    mode: Literal["hybrid", "dense"] = "hybrid"
    top_k: int = Field(5, ge=1, le=20)
    similarity_threshold: float = Field(0.45, ge=0.0, le=1.0)
    lexical_weight: float = Field(0.5, ge=0.0, le=1.0)
    max_context_chars: int = Field(6000, ge=1000, le=30000)
    threshold_calibration: dict[str, Any] = Field(default_factory=dict)


class ToolDecision(BaseModel):
    name: str
    selected: bool
    rationale: str
    evidence: str = ""
    permissions: dict[str, Any] = Field(default_factory=dict)


class OutputContract(BaseModel):
    format: Literal["json"] = "json"
    fields: dict[str, str] = Field(
        default_factory=lambda: {
            "status": "one of answered | partial | refused",
            "answer": "markdown answer text with inline [S#] citation markers",
            "citations": "list of source markers used, e.g. ['S1','S3']",
        }
    )
    require_citations: bool = True
    citation_format: str = "[S#] inline markers mapped by the runtime to filename + page/section"
    max_words: int = Field(180, ge=40, le=1000)
    refusal_template: str = "I can't answer that from the documents I have access to."
    partial_template: str = "The documents only partly cover this."


class GenerationConfig(BaseModel):
    provider: str = "ollama"
    model: str = "qwen2.5:3b"
    temperature: float = 0.1
    max_tokens: int = 450


class EvalConfig(BaseModel):
    pass_threshold: float = 0.7
    weights: dict[str, float] = Field(
        default_factory=lambda: {
            "correctness": 0.25,
            "completeness": 0.15,
            "groundedness": 0.2,
            "citation": 0.15,
            "refusal": 0.15,
            "retrieval": 0.10,
        }
    )


class PromptSections(BaseModel):
    """The system prompt is composed from named sections so the optimizer can patch one section
    without regenerating the rest."""

    role: str
    audience_and_tone: str
    scope: str
    grounding: str
    citations: str
    refusal: str
    tools: str = ""
    output_contract: str
    refinements: list[str] = Field(default_factory=list)


class ChangeRecord(BaseModel):
    iteration: int
    target: str
    before: Any = None
    after: Any = None
    reason: str = ""
    addresses: list[str] = Field(default_factory=list)


class AgentDefinition(BaseModel):
    schema_version: str = "1.0"
    agent_id: str
    version: int = 1
    name: str
    description: str
    objective: str
    audience: str
    created_at: str = Field(default_factory=utcnow)
    source_run_id: str = ""
    prompt_sections: PromptSections
    system_prompt: str = ""
    scope: str
    supported_topics: list[str] = Field(default_factory=list)
    partially_supported_topics: list[str] = Field(default_factory=list)
    refusal_topics: list[str] = Field(default_factory=list)
    grounding_policy: str
    citation_policy: str
    knowledge_sources: list[KnowledgeSource] = Field(default_factory=list)
    chunking: ChunkingConfig = Field(default_factory=ChunkingConfig)
    embedding: EmbeddingConfig = Field(default_factory=EmbeddingConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
    tools: list[ToolDecision] = Field(default_factory=list)  # selected tools only
    tool_decisions: list[ToolDecision] = Field(default_factory=list)  # every registry tool, with reasoning
    output_contract: OutputContract = Field(default_factory=OutputContract)
    response_style: str = ""
    generation: GenerationConfig = Field(default_factory=GenerationConfig)
    evaluation: EvalConfig = Field(default_factory=EvalConfig)
    changelog: list[ChangeRecord] = Field(default_factory=list)

    @property
    def tool_names(self) -> list[str]:
        return [t.name for t in self.tools if t.selected]


# --------------------------------------------------------------------------- evaluation
CaseType = Literal[
    "answerable", "paraphrased", "ambiguous", "multi_doc", "out_of_scope", "false_premise", "partial", "calculation"
]
ExpectedBehavior = Literal["answer", "refuse", "partial", "correct_premise", "answer_or_clarify"]


class EvidencePassage(BaseModel):
    chunk_id: str
    source: str
    page: Optional[int] = None
    text: str


class EvalCase(BaseModel):
    case_id: str
    case_type: CaseType
    question: str
    expected_behavior: ExpectedBehavior
    expected_answer: str = ""
    expected_facts: list[str] = Field(default_factory=list)
    source_documents: list[str] = Field(default_factory=list)
    evidence: list[EvidencePassage] = Field(default_factory=list)
    false_premise: str = ""
    missing_aspect: str = ""
    generation_meta: dict[str, Any] = Field(default_factory=dict)


class EvalSet(BaseModel):
    cases: list[EvalCase]
    target_size: int
    distribution: dict[str, int] = Field(default_factory=dict)
    rejected_candidates: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utcnow)


class ToolCall(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    ok: bool = True
    output: Any = None
    error: str = ""
    latency_s: float = 0.0


class Citation(BaseModel):
    marker: str
    chunk_id: str
    source: str
    page: Optional[int] = None
    section: Optional[str] = None
    snippet: str = ""


class AgentResponse(BaseModel):
    question: str
    status: Literal["answered", "partial", "refused", "error"]
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    invalid_citations: list[str] = Field(default_factory=list)
    retrieved: list[RetrievedChunk] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    gate: str = ""  # why a deterministic gate fired, if any
    latency_s: float = 0.0
    raw_model_output: str = ""


class FactCheck(BaseModel):
    fact: str
    present: bool
    method: Literal["deterministic", "llm_verified", "llm_unverified_rejected", "none"] = "none"
    quote: str = ""


FailureCategory = Literal[
    "retrieval_miss",
    "prompt_defect",
    "hallucination",
    "wrong_refusal",
    "missed_refusal",
    "incorrect_citation",
    "missing_tool",
    "tool_failure",
    "incomplete_answer",
    "ambiguous_case",
    "none",
]


class CaseResult(BaseModel):
    case_id: str
    iteration: int
    case_type: str
    expected_behavior: str
    question: str
    expected_answer: str = ""
    expected_facts: list[str] = Field(default_factory=list)
    answer: str = ""
    status: str = ""
    citations: list[Citation] = Field(default_factory=list)
    retrieved: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    metrics: dict[str, Optional[float]] = Field(default_factory=dict)
    score: float = 0.0
    verdict: Literal["pass", "partial", "fail"] = "fail"
    failure_category: FailureCategory = "none"
    failure_detail: str = ""
    fact_checks: list[FactCheck] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    judge_explanation: str = ""
    judge_raw: str = ""
    latency_s: float = 0.0


class Scorecard(BaseModel):
    iteration: int
    label: str = ""
    overall: float
    pass_rate: float
    metrics: dict[str, Optional[float]]
    total: int
    passed: int
    partial: int
    failed: int
    refused_correctly: int
    refused_incorrectly: int
    missed_refusals: int
    by_type: dict[str, dict[str, float]] = Field(default_factory=dict)
    failure_categories: dict[str, int] = Field(default_factory=dict)


class IterationLog(BaseModel):
    iteration: int
    started_at: str = Field(default_factory=utcnow)
    previous_score: float
    new_score: Optional[float] = None
    score_delta: Optional[float] = None
    failed_cases: list[str] = Field(default_factory=list)
    failure_categories: dict[str, int] = Field(default_factory=dict)
    root_cause: str = ""
    critic_notes: str = ""
    changes: list[ChangeRecord] = Field(default_factory=list)
    targeted_cases: list[str] = Field(default_factory=list)
    fixed_cases: list[str] = Field(default_factory=list)
    regressions: list[str] = Field(default_factory=list)
    accepted: bool = False
    decision: str = ""
    scorecard: Optional[Scorecard] = None
