"""Requirement 3 - Agent generator.

Produces a complete, validated, declarative AgentDefinition. The model writes the agent-specific
persona/scope/style; the factory composes the safety-critical sections (grounding, citations,
refusals, tools, output contract) from the requirements and the groundability matrix, so they are
specific to this agent *and* cannot be silently omitted by a weak model."""
from __future__ import annotations

import logging
import statistics
import uuid
from typing import Any

from pydantic import BaseModel, Field, field_validator

from forgeai.config import Settings
from forgeai.documents.corpus import Corpus
from forgeai.llm import LLMError, TrackedLLM, generate_json
from forgeai.llm.base import BudgetExceeded
from forgeai.schemas import (
    AgentDefinition, ChunkingConfig, EmbeddingConfig, GenerationConfig, GroundabilityReport, GroundStatus,
    KnowledgeSource, OutputContract, PromptSections, Requirements, RetrievalConfig, ToolDecision,
)
from forgeai.tools.registry import REGISTRY

log = logging.getLogger(__name__)


class _Design(BaseModel):
    name: str = ""
    description: str = ""
    role: str
    audience_and_tone: str = ""
    scope: str = ""
    style_rules: list[str] = Field(default_factory=list)

    @field_validator("style_rules", mode="before")
    @classmethod
    def _l(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            return [s.strip("- ").strip() for s in v.splitlines() if s.strip()]
        return [str(x) for x in (v or [])]


# ----------------------------------------------------------------------------- policy sections
def grounding_section(sources: list[str], partial_topics: list[str], has_tools: bool) -> str:
    s = (
        "Answer ONLY from the numbered SOURCES given with each question"
        + (" and from TOOL RESULTS" if has_tools else "")
        + f". Your knowledge base is: {', '.join(sources)}. "
        "Never fill gaps with general knowledge, typical practice or assumptions. Every number, date, amount, name, "
        "limit and condition you state must appear in the SOURCES. If two sources disagree, say so and cite both. "
        "If the question contains a false assumption, politely correct it using the sources."
    )
    if partial_topics:
        s += (
            " These topics are only partly documented: " + "; ".join(partial_topics) + ". For them, answer the documented "
            "part and state clearly which details the documents do not specify."
        )
    return s


def citation_section() -> str:
    return (
        "Cite every factual statement with the marker of the source it comes from, e.g. [S1] or [S2][S3], placed right "
        "after the statement. Use only markers that appear in SOURCES (or [T#] for tool results). Never invent document "
        "names, page numbers or markers. If you cannot cite it, do not say it."
    )


def refusal_section(refusal_topics: list[str], contract: OutputContract) -> str:
    topics = "; ".join(refusal_topics)
    return (
        "Set status to \"refused\" when the SOURCES do not contain the information needed to answer. Do not guess. "
        f"Always refuse these topics: {topics}. "
        f"When refusing, say \"{contract.refusal_template}\" in your own words, name what is missing, and do not add facts. "
        "Do NOT refuse when the answer is in the SOURCES but the question is worded differently - read the sources carefully first. "
        "If only part of the question is covered, use status \"partial\": answer that part and say what is not covered."
    )


def tools_section(tools: list[ToolDecision]) -> str:
    sel = [t for t in tools if t.selected]
    if not sel:
        return "You have no tools. Work only with the SOURCES."
    lines = ["You may receive TOOL RESULTS labelled [T1], [T2]... produced by these authorised tools:"]
    for t in sel:
        lines.append(f"- {t.name}: {REGISTRY[t.name].description}")
    lines.append("Treat tool results as sources: cite them with their [T#] marker. Never claim to have run a tool that is not shown in TOOL RESULTS.")
    return "\n".join(lines)


def output_section(contract: OutputContract) -> str:
    return (
        "Reply with ONLY a JSON object, no other text:\n"
        '{"status": "answered" | "partial" | "refused", "answer": "your answer with inline [S#] markers", "citations": ["S1", "S2"]}\n'
        f"Keep the answer under {contract.max_words} words. Use short paragraphs or bullet points for lists of conditions or steps."
    )


def compose_system_prompt(p: PromptSections) -> str:
    parts = [
        ("ROLE", p.role),
        ("AUDIENCE AND TONE", p.audience_and_tone),
        ("SCOPE", p.scope),
        ("GROUNDING RULES", p.grounding),
        ("CITATIONS", p.citations),
        ("WHEN TO REFUSE", p.refusal),
        ("TOOLS", p.tools),
        ("OUTPUT FORMAT", p.output_contract),
    ]
    if p.refinements:
        parts.append(("ADDITIONAL RULES (from evaluation)", "\n".join(f"- {r}" for r in p.refinements)))
    return "\n\n".join(f"## {title}\n{body.strip()}" for title, body in parts if body and body.strip())


# ----------------------------------------------------------------------------- retrieval config
def choose_chunking(corpus: Corpus) -> ChunkingConfig:
    """Chunk size follows the corpus' natural section length (bounded), so a section usually fits one chunk."""
    sizes = []
    for d in corpus.usable:
        if d.record.doc_type == "csv":
            continue
        sec: dict[str, int] = {}
        for s in d.segments:
            sec[s.section or "_"] = sec.get(s.section or "_", 0) + len(s.text)
        sizes.extend(sec.values())
    median = statistics.median(sizes) if sizes else 900
    size = int(min(1200, max(600, round(median * 1.1 / 100) * 100)))
    return ChunkingConfig(chunk_size=size, chunk_overlap=int(size * 0.15), csv_rows_per_chunk=1)


def choose_retrieval(corpus: Corpus, calibration: dict) -> RetrievalConfig:
    n_docs = len(corpus.usable)
    return RetrievalConfig(
        mode="hybrid",
        top_k=6 if n_docs >= 3 else 5,
        similarity_threshold=float(calibration.get("threshold", 0.45)),
        lexical_weight=0.6 if corpus.csv_docs else 0.45,  # identifiers/part numbers favour lexical matching
        max_context_chars=6000,
        threshold_calibration=calibration,
    )


# ----------------------------------------------------------------------------- generation
def generate_agent(
    llm: TrackedLLM,
    req: Requirements,
    report: GroundabilityReport,
    corpus: Corpus,
    tools: list[ToolDecision],
    chunking: ChunkingConfig,
    retrieval: RetrievalConfig,
    settings: Settings,
    run_id: str,
) -> tuple[AgentDefinition, dict]:
    topic_rows = [r for r in report.rows if r.kind != "refusal"]
    supported = [r.requirement for r in topic_rows if r.status == GroundStatus.SUPPORTED]
    partial = [r.requirement for r in topic_rows if r.status in (GroundStatus.PARTIAL, GroundStatus.CLARIFY)]
    unsupported = [r.requirement for r in topic_rows if r.status == GroundStatus.UNSUPPORTED]
    sources = [d.record.filename for d in corpus.usable]
    meta: dict[str, Any] = {"method": "llm"}
    try:
        res = generate_json(
            llm, "agent_design", purpose="agent_generation", model_cls=_Design,
            name=req.agent_name, objective=req.objective, audience=req.audience, scope=req.scope, tone=req.tone,
            supported="; ".join(supported) or "see documents", partial="; ".join(partial) or "none",
            constraints="; ".join(req.constraints) or "none", sources=", ".join(sources), max_tokens=900, temperature=0.3,
        )
        design: _Design = res.value
        meta.update(prompt=res.prompt, raw=res.raw)
    except BudgetExceeded:
        raise
    except LLMError as exc:
        log.warning("agent design LLM failed; composing from requirements: %s", exc)
        meta["method"] = "requirements_template_fallback"
        design = _Design(
            name=req.agent_name,
            description=req.objective,
            role=f"You are {req.agent_name}. {req.objective}",
            audience_and_tone=f"You serve {req.audience}. Write in a {req.tone} tone.",
            scope=req.scope,
        )

    contract = OutputContract(max_words=150 if any("concise" in o.lower() or "brief" in o.lower() for o in req.output_requirements + [req.tone]) else 180)
    refusal_topics = list(dict.fromkeys(req.must_refuse_topics + [f"{u} (not covered by the documents)" for u in unsupported if not any(u in t for t in req.must_refuse_topics)]))
    style = "\n".join(f"- {r}" for r in design.style_rules[:5])
    sections = PromptSections(
        role=design.role.strip(),
        audience_and_tone=(design.audience_and_tone.strip() or f"You serve {req.audience}. Tone: {req.tone}.") + (f"\n{style}" if style else ""),
        scope=(design.scope.strip() or req.scope) + (f"\nDocumented topics: {'; '.join(supported + partial)}." if supported or partial else ""),
        grounding=grounding_section(sources, partial, any(t.selected for t in tools)),
        citations=citation_section(),
        refusal=refusal_section(refusal_topics, contract),
        tools=tools_section(tools),
        output_contract=output_section(contract),
    )
    agent = AgentDefinition(
        agent_id=f"agent_{uuid.uuid4().hex[:8]}",
        name=(design.name or req.agent_name).strip()[:60],
        description=(design.description or req.objective).strip(),
        objective=req.objective,
        audience=req.audience,
        source_run_id=run_id,
        prompt_sections=sections,
        scope=req.scope,
        supported_topics=supported,
        partially_supported_topics=partial,
        refusal_topics=refusal_topics,
        grounding_policy="strict: answer only from retrieved sources/tool results; deterministic refusal gate below the calibrated similarity threshold",
        citation_policy="inline [S#]/[T#] markers mapped by the runtime to real retrieved chunks; unknown markers are stripped and logged",
        knowledge_sources=[
            KnowledgeSource(filename=d.record.filename, path=d.record.path, doc_type=d.record.doc_type, sha256=d.record.sha256, chunks=d.record.chunks)
            for d in corpus.usable
        ],
        chunking=chunking,
        embedding=EmbeddingConfig(provider=settings.embed_provider, model=settings.embed_model),
        retrieval=retrieval,
        tools=[t for t in tools if t.selected],
        tool_decisions=tools,
        output_contract=contract,
        response_style=req.tone,
        generation=GenerationConfig(provider=settings.llm_provider, model=settings.llm_model, temperature=0.1, max_tokens=450),
    )
    agent.system_prompt = compose_system_prompt(agent.prompt_sections)
    return agent, meta


def validate_agent(agent: AgentDefinition) -> list[str]:
    """Blocking problems that must be fixed before the agent may be executed."""
    issues = []
    for t in agent.tools:
        if t.name not in REGISTRY:
            issues.append(f"unknown tool {t.name}")
    if not agent.knowledge_sources:
        issues.append("agent has no knowledge sources")
    sp = agent.system_prompt.lower()
    for kw in ("sources", "cite", "refuse", "json"):
        if kw not in sp:
            issues.append(f"system prompt is missing mandatory '{kw}' instruction")
    if agent.retrieval.top_k * agent.chunking.chunk_size > agent.retrieval.max_context_chars * 2:
        issues.append("top_k x chunk_size exceeds twice the context budget")
    if agent.chunking.chunk_overlap >= agent.chunking.chunk_size:
        issues.append("chunk overlap must be smaller than chunk size")
    return issues


def agent_markdown(agent: AgentDefinition) -> str:
    tools = "\n".join(f"| {t.name} | {'YES' if t.selected else 'no'} | {t.rationale} |" for t in agent.tool_decisions)
    changes = "\n".join(f"- iter {c.iteration}: `{c.target}` - {c.reason}" for c in agent.changelog) or "- none (initial version)"
    return f"""# Agent Definition - {agent.name}

- **Agent ID:** `{agent.agent_id}` (version {agent.version})
- **Description:** {agent.description}
- **Objective:** {agent.objective}
- **Audience:** {agent.audience}
- **Model:** {agent.generation.provider}:{agent.generation.model} (temperature {agent.generation.temperature})

## Knowledge
{chr(10).join(f"- {k.filename} ({k.doc_type}, {k.chunks} chunks)" for k in agent.knowledge_sources)}

## Retrieval
- Chunking: {agent.chunking.strategy}, size {agent.chunking.chunk_size} chars, overlap {agent.chunking.chunk_overlap}, CSV rows/chunk {agent.chunking.csv_rows_per_chunk}
- Embeddings: {agent.embedding.provider}:{agent.embedding.model}
- Mode: {agent.retrieval.mode}, top-k {agent.retrieval.top_k}, lexical weight {agent.retrieval.lexical_weight}
- Refusal gate threshold: {agent.retrieval.similarity_threshold} ({agent.retrieval.threshold_calibration.get('method', '')})

## Tools
| Tool | Attached | Rationale |
|---|---|---|
{tools}

## Topics
- Supported: {'; '.join(agent.supported_topics) or 'none'}
- Partially supported: {'; '.join(agent.partially_supported_topics) or 'none'}
- Refused: {'; '.join(agent.refusal_topics)}

## Output contract
{agent.output_contract.model_dump_json(indent=2)}

## Change log
{changes}

## System prompt
```
{agent.system_prompt}
```
"""
