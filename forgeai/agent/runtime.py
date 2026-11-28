"""Requirement 8 - Generic agent runtime.

Loads ANY AgentDefinition produced by the factory and runs it: knowledge base -> hybrid retrieval ->
authorised tools -> deterministic relevance gate -> grounded generation under the output contract
-> citation mapping to real retrieved evidence. Nothing here knows about any specific demo."""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Optional

from forgeai.config import Settings, get_settings
from forgeai.documents.chunker import chunk_document
from forgeai.documents.loader import load_document
from forgeai.llm import LLMError, TrackedLLM, extract_json, generate_json
from forgeai.llm.base import BudgetExceeded
from forgeai.llm.providers import make_provider
from forgeai.retrieval.embeddings import Embedder, make_embedder, ollama_available
from forgeai.retrieval.index import KnowledgeIndex
from forgeai.schemas import AgentDefinition, AgentResponse, Chunk, Citation, RetrievedChunk, ToolCall
from forgeai.textutil import looks_like_refusal
from forgeai.tools.registry import REGISTRY, ToolContext, execute_tool

log = logging.getLogger(__name__)

_MARKER = re.compile(r"\[([ST]\d{1,2})\]")
_QTY = re.compile(r"\b(\d{1,5})\s*(?:units?|pcs|pieces|sets?|kits?|x)\b", re.I)
_ARITH = re.compile(r"\b(?:total|sum|how much (?:would|will|does)|cost of|multiply|calculate|times)\b", re.I)
_DATEQ = re.compile(r"\b(?:today|current date|days (?:until|left|from now)|this (?:week|month|year))\b", re.I)
_WEATHERQ = re.compile(r"\b(?:weather|forecast|wind|temperature|rain)\b", re.I)
_TABLEQ = re.compile(r"\b(?:list|which parts|all parts|cheapest|most expensive|under|below|above|more than|less than)\b", re.I)
_IDENT = re.compile(r"\b(?=[A-Za-z0-9\-/]*\d)(?=[A-Za-z0-9\-/]*[A-Za-z])[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)+\b|\b[A-Z]{2,}\d{2,}\b")


def resolve_source_path(path: str, definition_path: Optional[Path]) -> Path:
    """Knowledge paths are stored relative to the repo when possible so committed runs stay portable."""
    p = Path(path)
    if p.exists():
        return p
    from forgeai.config import ROOT_DIR

    for base in [ROOT_DIR] + ([definition_path.parent.parent] if definition_path else []):
        cand = base / path
        if cand.exists():
            return cand
    return p


class AgentRuntime:
    def __init__(
        self,
        agent: AgentDefinition,
        llm: Optional[TrackedLLM] = None,
        settings: Optional[Settings] = None,
        embedder: Optional[Embedder] = None,
        index: Optional[KnowledgeIndex] = None,
        definition_path: Optional[Path] = None,
    ):
        self.agent = agent
        self.settings = settings or get_settings()
        # Portability: an agent built with local Ollama models can still run where Ollama is absent (e.g. the
        # hosted demo). Each substitution is recorded and shown to the user - never silent.
        self.substitutions: list[str] = []
        gen_provider, gen_model = agent.generation.provider, agent.generation.model
        emb_provider, emb_model = agent.embedding.provider, agent.embedding.model
        if (gen_provider == "ollama" or emb_provider == "ollama") and llm is None and not ollama_available(self.settings):
            if gen_provider == "ollama" and self.settings.llm_provider != "ollama":
                self.substitutions.append(f"model {gen_model} (Ollama, unavailable here) -> {self.settings.llm_model}")
                gen_provider, gen_model = self.settings.llm_provider, self.settings.llm_model
            if emb_provider == "ollama" and embedder is None and self.settings.embed_provider != "ollama":
                self.substitutions.append(f"embeddings {emb_model} -> {self.settings.embed_model} (index rebuilt)")
                emb_provider, emb_model = self.settings.embed_provider, self.settings.embed_model
        self.llm = llm or TrackedLLM(make_provider(gen_provider, gen_model, self.settings))
        self.embedder = embedder or make_embedder(emb_provider, emb_model, self.settings)
        self.definition_path = definition_path
        self.csv_files: list[Path] = []
        self.load_warnings: list[str] = []
        self.index = index or self._build_index()
        if emb_provider != agent.embedding.provider:
            # similarity scales differ between embedding models: recalibrate the refusal gate on the new index
            from forgeai.retrieval.calibration import calibrate_threshold

            self.agent = agent.model_copy(deep=True)
            cal = calibrate_threshold(self.index)
            old = agent.retrieval.similarity_threshold
            self.agent.retrieval.similarity_threshold = cal["threshold"]
            self.substitutions.append(f"refusal gate recalibrated for the new embeddings: {old:.3f} -> {cal['threshold']:.3f}")
        allowed = set()
        for t in agent.tools:
            allowed.update(t.permissions.get("allowed_files", []))
        self.tool_ctx = ToolContext(
            csv_files=[p for p in self.csv_files if not allowed or p.name in allowed],
            permissions={t.name: t.permissions for t in agent.tools},
        )

    # ------------------------------------------------------------------ loading
    @classmethod
    def from_file(cls, path: Path, **kw: Any) -> "AgentRuntime":
        path = Path(path)
        agent = AgentDefinition.model_validate_json(path.read_text(encoding="utf-8"))
        return cls(agent, definition_path=path, **kw)

    def _build_index(self) -> KnowledgeIndex:
        chunks: list[Chunk] = []
        seen: dict[str, str] = {}
        for i, src in enumerate(self.agent.knowledge_sources, start=1):
            p = resolve_source_path(src.path, self.definition_path)
            doc = load_document(p, doc_id=f"d{i:02d}", seen_hashes=seen)
            if doc.record.status not in ("ok", "warning"):
                self.load_warnings.append(f"{src.filename}: {doc.record.message}")
                continue
            if src.sha256 and doc.record.sha256 != src.sha256:
                self.load_warnings.append(f"{src.filename}: content changed since the agent was generated")
            if doc.record.doc_type == "csv":
                self.csv_files.append(p)
            chunks.extend(chunk_document(doc, self.agent.chunking))
        return KnowledgeIndex.build_or_load(chunks, self.embedder, self.settings.index_dir, self.settings.vector_backend)

    @property
    def allowed_tools(self) -> list[str]:
        return [t.name for t in self.agent.tools if t.selected]

    # ------------------------------------------------------------------ pipeline steps
    def retrieve(self, query: str) -> list[RetrievedChunk]:
        r = self.agent.retrieval
        return self.index.search(query, top_k=r.top_k, mode=r.mode, lexical_weight=r.lexical_weight)

    def plan_tools(self, question: str, retrieved: list[RetrievedChunk]) -> list[ToolCall]:
        """Deterministic routing first; the LLM planner only when a needed tool cannot be routed by rule.

        Skipping the planner call matters on CPU: its different prompt prefix evicts the cached system
        prompt, so every answer would re-process ~2k tokens (measured ~3 min/answer on the demo laptop)."""
        allowed = self.allowed_tools
        if not allowed:
            return []
        results: list[ToolCall] = []
        ids = _IDENT.findall(question)
        lookup: Optional[ToolCall] = None
        if "csv_lookup" in allowed and ids:
            lookup = execute_tool("csv_lookup", {"query": " ".join(ids)}, self.tool_ctx, allowed)
            results.append(lookup)
        qty = _QTY.search(question)
        if "calculator" in allowed and qty and lookup and lookup.ok and lookup.output.get("rows"):
            row = lookup.output["rows"][0]
            price_col = next((k for k in row if re.search(r"price|cost|rate|amount", k, re.I)), None)
            price = re.sub(r"[^\d.]", "", str(row.get(price_col, ""))) if price_col else ""
            if price:
                results.append(execute_tool("calculator", {"expression": f"{qty.group(1)} * {price}"}, self.tool_ctx, allowed))
        needs_more = ("calculator" in allowed and _ARITH.search(question) and not any(r.tool == "calculator" for r in results)) or (
            "current_date" in allowed and _DATEQ.search(question)) or ("weather" in allowed and _WEATHERQ.search(question)) or (
            "csv_lookup" in allowed and not ids and _TABLEQ.search(question))
        if not needs_more:
            return results
        return results + self._llm_plan(question, retrieved, allowed, skip={r.tool for r in results})

    def _llm_plan(self, question: str, retrieved: list[RetrievedChunk], allowed: list[str], skip: set[str]) -> list[ToolCall]:
        calls: list[dict[str, Any]] = []
        tools_desc = "\n".join(f"- {n}: {REGISTRY[n].description} Input: {json.dumps(REGISTRY[n].input_schema)}" for n in allowed)
        tables = "\n".join(f"- {p.name}" for p in self.tool_ctx.csv_files) or "none"
        try:
            res = generate_json(
                self.llm, "tool_plan", purpose="agent_tool_plan", tools=tools_desc, tables=tables,
                sources="\n".join(f"- {h.chunk.text[:300]}" for h in retrieved[:3]) or "none", question=question,
                max_tokens=250, retries=1,
            )
            raw_calls = res.value.get("calls", []) if isinstance(res.value, dict) else []
            calls = [c for c in raw_calls if isinstance(c, dict) and c.get("tool") in allowed][:2]
        except BudgetExceeded:
            raise
        except LLMError as exc:
            log.info("tool planner produced no valid plan: %s", exc)
        results = []
        for c in [c for c in calls if c["tool"] not in skip][:2]:
            args = c.get("args") if isinstance(c.get("args"), dict) else {}
            results.append(execute_tool(c["tool"], args, self.tool_ctx, allowed))
        return results

    def _context(self, retrieved: list[RetrievedChunk], tool_calls: list[ToolCall]) -> tuple[str, dict[str, Any]]:
        budget = self.agent.retrieval.max_context_chars
        lines, mapping, used = [], {}, 0
        for i, h in enumerate(retrieved, start=1):
            text = h.chunk.text
            if used + len(text) > budget and lines:
                break
            mapping[f"S{i}"] = h
            lines.append(f"[S{i}] {h.chunk.label()}\n{text}")
            used += len(text)
        ok_tools = [t for t in tool_calls if t.ok]
        for j, t in enumerate(ok_tools, start=1):
            mapping[f"T{j}"] = t
            out = {k: v for k, v in t.output.items() if k != "columns"} if isinstance(t.output, dict) else t.output
            lines.append(f"[T{j}] TOOL RESULT from {t.tool}({json.dumps(t.args)}):\n{json.dumps(out, default=str)[:900]}")
        for t in tool_calls:
            if not t.ok:
                lines.append(f"(tool {t.tool} failed: {t.error})")
        return "\n\n".join(lines), mapping

    def _map_citations(self, answer: str, listed: list[str], mapping: dict[str, Any]) -> tuple[str, list[Citation], list[str]]:
        markers = list(dict.fromkeys(_MARKER.findall(answer) + [str(m).strip("[] ") for m in listed if m]))
        cits, invalid = [], []
        for m in markers:
            obj = mapping.get(m)
            if obj is None:
                invalid.append(m)
                continue
            if isinstance(obj, RetrievedChunk):
                c = obj.chunk
                cits.append(Citation(marker=m, chunk_id=c.chunk_id, source=c.source, page=c.page, section=c.section, snippet=c.text[:240]))
            else:
                cits.append(Citation(marker=m, chunk_id=f"tool:{obj.tool}", source=f"tool:{obj.tool}", snippet=json.dumps(obj.output, default=str)[:240]))
        for m in invalid:  # never show the user a citation that does not map to real evidence
            answer = answer.replace(f"[{m}]", "")
        return answer.strip(), cits, invalid

    # ------------------------------------------------------------------ main entry
    def answer(self, question: str, history: Optional[list[dict[str, str]]] = None) -> AgentResponse:
        t0 = time.time()
        q = question.strip()
        retrieval_query = q
        if history and len(q.split()) < 7:  # short follow-ups inherit the previous user turn for retrieval
            prev = next((h["content"] for h in reversed(history) if h.get("role") == "user"), "")
            retrieval_query = f"{prev} {q}".strip()
        retrieved = self.retrieve(retrieval_query)
        tool_calls = self.plan_tools(q, retrieved)

        top = max((h.score for h in retrieved), default=0.0)
        thr = self.agent.retrieval.similarity_threshold
        ident_hit = any(i.lower() in h.chunk.text.lower() for i in _IDENT.findall(q) for h in retrieved)
        tool_ok = any(t.ok and t.output and (t.tool != "csv_lookup" or t.output.get("returned", 0) > 0) for t in tool_calls)
        if top < thr and not ident_hit and not tool_ok:
            return AgentResponse(
                question=q, status="refused",
                answer=f"{self.agent.output_contract.refusal_template} The knowledge base has no passage relevant enough to this question, so I won't guess.",
                retrieved=retrieved, tool_calls=tool_calls,
                gate=f"relevance gate: top similarity {top:.3f} < threshold {thr:.3f}", latency_s=round(time.time() - t0, 2),
            )

        context, mapping = self._context(retrieved, tool_calls)
        convo = ""
        if history:
            convo = "PREVIOUS CONVERSATION (for reference only, not a source):\n" + "\n".join(
                f"{h['role']}: {h['content'][:300]}" for h in history[-4:]
            ) + "\n\n"
        user = f"{convo}SOURCES:\n{context}\n\nQUESTION: {q}\n\nAnswer using only the SOURCES, following the output format."
        messages = [{"role": "system", "content": self.agent.system_prompt}, {"role": "user", "content": user}]
        gen = self.agent.generation
        try:
            resp = self.llm.complete(messages, purpose="agent_answer", json_mode=True, temperature=gen.temperature, max_tokens=gen.max_tokens, seed=self.settings.seed)
            raw = resp.text
        except BudgetExceeded:
            raise
        except LLMError as exc:
            return AgentResponse(question=q, status="error", answer=f"Model error: {exc}", retrieved=retrieved, tool_calls=tool_calls, latency_s=round(time.time() - t0, 2))

        status, answer, listed = "answered", raw, []
        try:
            data = extract_json(raw)
            if isinstance(data, dict):
                answer = str(data.get("answer") or "").strip() or raw
                status = str(data.get("status") or "answered").strip().lower()
                listed = data.get("citations") or []
                if isinstance(listed, str):
                    listed = re.findall(r"[ST]\d+", listed)
        except ValueError:
            log.info("agent output was not JSON; using raw text (output-contract violation recorded)")
            status = "answered"
        if status not in ("answered", "partial", "refused"):
            status = "answered"
        answer, cits, invalid = self._map_citations(answer, listed if isinstance(listed, list) else [], mapping)
        gate = ""
        if status == "answered" and not cits and looks_like_refusal(answer):
            status = "refused"
        elif status == "refused" and cits and not looks_like_refusal(answer):
            # Seen in demos: small models answer correctly (e.g. correcting a false premise) with citations but
            # label the reply "refused". The status must describe the content, so reconcile and record it.
            status = "answered"
            gate = "status reconciled: model labelled a cited, substantive answer as 'refused'"
        return AgentResponse(
            question=q, status=status, answer=answer, citations=cits, invalid_citations=invalid, retrieved=retrieved,
            tool_calls=tool_calls, gate=gate, latency_s=round(time.time() - t0, 2), raw_model_output=raw,
        )
