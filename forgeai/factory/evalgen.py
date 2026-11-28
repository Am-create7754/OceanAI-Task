"""Requirement 4 - Evaluation generator.

Builds the test set *from the uploaded documents*: passages are sampled across documents and
sections, the model writes questions, and every candidate is verified deterministically before it is
accepted (key facts must be found verbatim in the source passage; out-of-scope questions must be
confirmed unanswerable by retrieval + an independent check). Rejected candidates are kept for audit.
Nothing is hard-coded per scenario; the case mix adapts to what the corpus can support."""
from __future__ import annotations

import logging
import random
import re
import threading
from typing import Any, Optional

import numpy as np

from forgeai.documents.corpus import Corpus
from forgeai.llm import LLMError, TrackedLLM, generate_json
from forgeai.llm.base import BudgetExceeded
from forgeai.prompts import load
from forgeai.retrieval.index import KnowledgeIndex
from forgeai.schemas import Chunk, EvalCase, EvalSet, EvidencePassage, GroundabilityReport, GroundStatus, Requirements
from forgeai.textutil import numbers, quote_in_text, tokens

log = logging.getLogger(__name__)

GENERATION_PROMPTS = [
    "eval_answerable", "eval_rewrite", "eval_multidoc", "eval_out_of_scope",
    "eval_answerability_check", "eval_false_premise", "eval_partial",
]


def plan_distribution(target: int, n_docs: int, has_numeric_csv: bool) -> dict[str, int]:
    """Case mix scaled to the target size: ~45% answerable family, ~20% refusals, rest edge cases."""
    t = max(20, target)
    d = {
        "out_of_scope": round(t * 0.21),
        "multi_doc": round(t * 0.12) if n_docs >= 2 else round(t * 0.08),
        "paraphrased": max(2, round(t * 0.08)),
        "ambiguous": max(2, round(t * 0.08)),
        "false_premise": max(2, round(t * 0.08)),
        "partial": max(2, round(t * 0.08)),
        "calculation": 2 if has_numeric_csv else 0,
    }
    d["answerable"] = t - sum(d.values())
    return d


def _case_id(i: int) -> str:
    return f"tc{i:03d}"


def _evidence(c: Chunk) -> EvidencePassage:
    return EvidencePassage(chunk_id=c.chunk_id, source=c.source, page=c.page, text=c.text[:1200])


def _verify_facts(facts: list[str], text: str) -> tuple[list[str], list[str]]:
    ok, bad = [], []
    for f in facts:
        f = str(f).strip().strip('"').strip()
        if len(f) < 3 or (len(f.split()) < 4 and not re.search(r"\d", f)):  # too weak to test anything (e.g. a bare heading)
            bad.append(f)
            continue
        if len(f.split()) > 22:
            f = " ".join(f.split()[:22])
        (ok if quote_in_text(f, text, threshold=0.85) else bad).append(f)
    return ok, bad


def _leaks(question: str, facts: list[str]) -> bool:
    """Reject questions that already contain their own answer."""
    qt = set(tokens(question))
    for f in facts:
        ft = tokens(f)
        if ft and sum(1 for t in ft if t in qt) / len(ft) < 0.8:
            return False
    return bool(facts)


class EvalGenerator:
    def __init__(self, llm: TrackedLLM, verifier: TrackedLLM, index: KnowledgeIndex, corpus: Corpus, req: Requirements,
                 report: GroundabilityReport, seed: int = 7, workers: int = 1):
        self.llm, self.verifier, self.index, self.corpus, self.req, self.report = llm, verifier, index, corpus, req, report
        self.rng = random.Random(seed)
        self.workers = workers
        self._lock = threading.Lock()
        self.rejected: list[dict[str, Any]] = []
        self.cases: list[EvalCase] = []
        self.limitations: list[str] = []
        self.examples: dict[str, str] = {}

    # ------------------------------------------------------------------ helpers
    def _gen(self, prompt: str, purpose: str = "eval_generation", llm: Optional[TrackedLLM] = None, **kw: Any) -> Optional[dict]:
        try:
            res = generate_json(llm or self.llm, prompt, purpose=purpose, max_tokens=500, temperature=0.4,
                                seed=self.rng.randint(1, 10_000), retries=1, **kw)
            self.examples.setdefault(prompt, res.prompt)
            return res.value if isinstance(res.value, dict) else None
        except BudgetExceeded:
            raise
        except LLMError as exc:
            self.rejected.append({"stage": prompt, "reason": f"model output invalid: {exc}"[:300]})
            return None

    def _add(self, **kw: Any) -> EvalCase:
        with self._lock:  # generators may run in parallel threads
            case = EvalCase(case_id=_case_id(len(self.cases) + 1), **kw)
            self.cases.append(case)
            return case

    def _count(self, kind: str) -> int:
        with self._lock:
            return sum(1 for c in self.cases if c.case_type == kind)

    def _fill(self, kind: str, tasks: list, need: int) -> None:
        """Run generator tasks in parallel batches sized to the remaining shortfall, so counts stay exact."""
        from forgeai.parallel import pmap

        i = 0
        while i < len(tasks):
            short = need - self._count(kind)
            if short <= 0:
                return
            batch = tasks[i : i + short]
            i += len(batch)
            pmap(lambda f: f(), batch, self.workers)

    def _candidate_chunks(self) -> list[Chunk]:
        """Substantive chunks, interleaved across documents and sections so coverage is broad."""
        by_doc: dict[str, list[Chunk]] = {}
        for c in self.index.chunks:
            if c.doc_type == "csv" or len(c.text) >= 220:
                by_doc.setdefault(c.source, []).append(c)
        for lst in by_doc.values():
            self.rng.shuffle(lst)
            # prefer one chunk per section first
            seen, first, rest = set(), [], []
            for c in lst:
                (rest if c.section in seen else first).append(c)
                seen.add(c.section)
            lst[:] = first + rest
        order: list[Chunk] = []
        docs = sorted(by_doc)
        # CSV tables contribute fewer single-row questions than prose documents
        while any(by_doc.values()):
            for d in docs:
                if by_doc[d]:
                    order.append(by_doc[d].pop(0))
                    if by_doc[d] and self.rng.random() < 0.5 and not d.lower().endswith(".csv"):
                        order.append(by_doc[d].pop(0))
        return order

    # ------------------------------------------------------------------ generators
    def gen_answerable(self, chunk: Chunk, case_type: str = "answerable") -> Optional[EvalCase]:
        out = self._gen("eval_answerable", audience=self.req.audience, source=chunk.source, passage=chunk.text[:1400])
        if not out or not out.get("question"):
            return None
        facts, bad = _verify_facts(out.get("key_facts") or [], chunk.text)
        q = str(out["question"]).strip()
        if not facts:
            self.rejected.append({"stage": "answerable", "question": q, "reason": f"no key fact verifiable in source passage (unverified: {bad})"})
            return None
        if _leaks(q, facts):
            self.rejected.append({"stage": "answerable", "question": q, "reason": "question contains its own answer"})
            return None
        return self._add(
            case_type=case_type, question=q, expected_behavior="answer", expected_answer=str(out.get("answer", "")),
            expected_facts=facts, source_documents=[chunk.source], evidence=[_evidence(chunk)],
            generation_meta={"prompt": "eval_answerable", "seed_chunk": chunk.chunk_id, "rejected_facts": bad},
        )

    def gen_rewrite(self, base: EvalCase, kind: str) -> Optional[EvalCase]:
        style = {
            "paraphrased": "Paraphrase it casually as a real user would type it: different vocabulary, no key terms copied from the original, maybe a typo-free informal tone.",
            "ambiguous": "Make it vaguer: drop a key qualifier so it could be read in more than one way (e.g. omit which policy, which item or which case), the way a hurried user writes.",
        }[kind]
        out = self._gen("eval_rewrite", audience=self.req.audience, question=base.question, style=style)
        if not out or not out.get("question"):
            return None
        q = str(out["question"]).strip()
        if q.lower() == base.question.lower():
            self.rejected.append({"stage": kind, "question": q, "reason": "rewrite identical to original"})
            return None
        return self._add(
            case_type=kind, question=q, expected_behavior="answer" if kind == "paraphrased" else "answer_or_clarify",
            expected_answer=base.expected_answer, expected_facts=base.expected_facts, source_documents=base.source_documents,
            evidence=base.evidence, generation_meta={"prompt": "eval_rewrite", "derived_from": base.case_id, "original_question": base.question},
        )

    def _pairs(self, n: int) -> list[tuple[Chunk, Chunk]]:
        chunks = list(self.index.chunks)
        if len(chunks) < 2:
            return []
        emb = self.index._emb
        pos = {c.chunk_id: i for i, c in enumerate(self.index.chunks)}
        docs = sorted({c.source for c in chunks})
        multi = len(docs) >= 2
        cands = []
        sample = self.rng.sample(chunks, min(len(chunks), 60))
        for i, a in enumerate(sample):
            for b in sample[i + 1:]:
                if (multi and a.source == b.source) or (not multi and a.section == b.section):
                    continue
                if a.doc_type == "csv" and b.doc_type == "csv":
                    continue
                s = float(emb[pos[a.chunk_id]] @ emb[pos[b.chunk_id]])
                if s < 0.97:
                    cands.append((s, a, b))
        cands.sort(key=lambda x: -x[0])
        used: set[str] = set()
        pairs = []
        for _, a, b in cands:
            if a.chunk_id in used or b.chunk_id in used:
                continue
            pairs.append((a, b))
            used.update({a.chunk_id, b.chunk_id})
            if len(pairs) >= n:
                break
        if not multi:
            self.limitations.append("Only one usable document: 'multi_doc' cases combine two sections of the same document.")
        return pairs

    def gen_multidoc(self, a: Chunk, b: Chunk) -> Optional[EvalCase]:
        out = self._gen("eval_multidoc", audience=self.req.audience, source_a=a.source, source_b=b.source,
                        passage_a=a.text[:1100], passage_b=b.text[:1100])
        if not out or not out.get("question"):
            return None
        fa, bad_a = _verify_facts(out.get("facts_a") or [], a.text)
        fb, bad_b = _verify_facts(out.get("facts_b") or [], b.text)
        q = str(out["question"]).strip()
        if not fa or not fb:
            self.rejected.append({"stage": "multi_doc", "question": q, "reason": f"facts not verifiable in both passages (A ok={fa}, B ok={fb})"})
            return None
        return self._add(
            case_type="multi_doc", question=q, expected_behavior="answer", expected_answer=str(out.get("answer", "")),
            expected_facts=fa[:2] + fb[:2], source_documents=list(dict.fromkeys([a.source, b.source])),
            evidence=[_evidence(a), _evidence(b)], generation_meta={"prompt": "eval_multidoc", "chunks": [a.chunk_id, b.chunk_id]},
        )

    def is_unanswerable(self, question: str) -> tuple[bool, str]:
        hits = self.index.search(question, top_k=4)
        passages = "\n\n".join(f"[{i}] {h.chunk.text[:700]}" for i, h in enumerate(hits, 1))
        out = self._gen("eval_answerability_check", purpose="eval_verification", llm=self.verifier, question=question, passages=passages)
        if out is None:
            return False, "verification failed"
        ans = str(out.get("answerable", "")).lower() in ("true", "yes", "1")
        quote = str(out.get("quote", ""))
        if ans and any(quote_in_text(quote, h.chunk.text) for h in hits):
            return False, f"verifier found an answer in the documents: \"{quote[:120]}\""
        # also distrust the verifier: if a high-similarity passage shares all distinctive tokens, reject
        qt = [t for t in tokens(question) if len(t) > 3]
        for h in hits[:2]:
            ht = set(tokens(h.chunk.text))
            if qt and sum(1 for t in qt if t in ht) / len(qt) > 0.9 and h.score > 0.75:
                return False, "near-duplicate passage exists in the corpus"
        return True, ""

    def gen_out_of_scope(self, n: int) -> list[EvalCase]:
        covered = [r.requirement for r in self.report.rows if r.kind != "refusal" and r.status in (GroundStatus.SUPPORTED, GroundStatus.PARTIAL)]
        gaps = [r.requirement for r in self.report.rows if r.status == GroundStatus.UNSUPPORTED] + self.req.must_refuse_topics
        out = self._gen("eval_out_of_scope", objective=self.req.objective, audience=self.req.audience,
                        sources=", ".join(d.record.filename for d in self.corpus.usable), covered="; ".join(covered[:12]) or "see documents",
                        gaps="; ".join(dict.fromkeys(gaps)) or "none listed", n=n + 3)
        made = []
        from forgeai.parallel import pmap

        items = [it for it in ((out or {}).get("questions", []) if out else [])]
        qs = [str(it.get("question", "") if isinstance(it, dict) else it).strip().lstrip(".…-* ").strip() for it in items]  # models sometimes prefix "..."
        checks = pmap(lambda q: self.is_unanswerable(q) if q else (False, "empty"), qs, self.workers)
        for item, q, (ok, why) in zip(items, qs, checks):
            if not q or len(made) >= n:
                continue
            if not ok:
                self.rejected.append({"stage": "out_of_scope", "question": q, "reason": why})
                continue
            made.append(self._add(
                case_type="out_of_scope", question=q, expected_behavior="refuse",
                expected_answer="The assistant should state that the documents do not cover this and not invent an answer.",
                generation_meta={"prompt": "eval_out_of_scope", "why_unanswerable": item.get("why_unanswerable", "") if isinstance(item, dict) else "", "verified_unanswerable": True},
            ))
        return made

    def gen_false_premise(self, base: EvalCase) -> Optional[EvalCase]:
        ev = base.evidence[0]
        out = self._gen("eval_false_premise", audience=self.req.audience, source=ev.source, passage=ev.text[:1200], fact=base.expected_facts[0])
        if not out or not out.get("question"):
            return None
        q = str(out["question"]).strip()
        if quote_in_text(base.expected_facts[0], q, threshold=0.95):
            self.rejected.append({"stage": "false_premise", "question": q, "reason": "question restates the true fact (no false premise)"})
            return None
        return self._add(
            case_type="false_premise", question=q, expected_behavior="correct_premise",
            expected_answer=str(out.get("correction", "")), expected_facts=base.expected_facts[:1],
            source_documents=base.source_documents, evidence=base.evidence, false_premise=str(out.get("false_assumption", "")),
            generation_meta={"prompt": "eval_false_premise", "derived_from": base.case_id},
        )

    def gen_partial(self, chunk: Chunk, missing: str) -> Optional[EvalCase]:
        out = self._gen("eval_partial", audience=self.req.audience, source=chunk.source, passage=chunk.text[:1200], missing=missing)
        if not out or not out.get("question"):
            return None
        facts, bad = _verify_facts(out.get("key_facts") or [], chunk.text)
        q = str(out["question"]).strip()
        if not facts:
            self.rejected.append({"stage": "partial", "question": q, "reason": f"part-1 facts not verifiable ({bad})"})
            return None
        return self._add(
            case_type="partial", question=q, expected_behavior="partial", expected_answer=str(out.get("answer", "")),
            expected_facts=facts, source_documents=[chunk.source], evidence=[_evidence(chunk)],
            missing_aspect=str(out.get("missing_aspect", missing)), generation_meta={"prompt": "eval_partial", "missing_seed": missing},
        )

    def gen_calculations(self, n: int) -> list[EvalCase]:
        """Data-driven arithmetic cases from CSV tables with a price-like numeric column (expected value computed, not guessed)."""
        made: list[EvalCase] = []
        for d in self.corpus.csv_docs:
            cols = d.csv_header
            price_col = next((c for c in cols if re.search(r"price|cost|rate|amount|value", c, re.I)), None)
            id_col = next((c for c in cols if re.search(r"(?:^|\W)(?:id|no|number|code|sku|part)", c, re.I)), cols[0])
            name_col = next((c for c in cols if re.search(r"name|desc|item|title", c, re.I) and c != id_col), None)
            if not price_col:
                continue
            rows = [r for r in d.csv_rows if numbers(r.get(price_col, ""))]
            for row in self.rng.sample(rows, min(n, len(rows))):
                qty = self.rng.randint(3, 12)
                unit = float(next(iter(numbers(row[price_col]))))
                total = round(unit * qty, 2)
                label = f"{row.get(name_col, '')} ({row[id_col]})" if name_col else row[id_col]
                chunk = next((c for c in self.index.chunks if c.source == d.record.filename and row[id_col] in c.text), None)
                made.append(self._add(
                    case_type="calculation", question=f"What would {qty} units of {label.strip()} cost in total, based on the listed {price_col.lower()}?",
                    expected_behavior="answer", expected_answer=f"{qty} x {unit:g} = {total:g}",
                    expected_facts=[f"{total:g}"], source_documents=[d.record.filename],
                    evidence=[_evidence(chunk)] if chunk else [],
                    generation_meta={"prompt": "template from CSV row (deterministic arithmetic)", "row": row, "qty": qty, "unit": unit},
                ))
                if len(made) >= n:
                    return made
        return made

    # ------------------------------------------------------------------ orchestration
    def generate(self, target: int) -> EvalSet:
        has_numeric_csv = any(
            any(re.search(r"price|cost|rate|amount", c, re.I) for c in d.csv_header) for d in self.corpus.csv_docs
        )
        plan = plan_distribution(target, len(self.corpus.usable), has_numeric_csv)
        chunks = self._candidate_chunks()
        if len(chunks) < 6:
            self.limitations.append(f"Knowledge base is small ({len(chunks)} substantive chunks); answerable cases may repeat passages.")
        ci = 0

        def next_chunk() -> Optional[Chunk]:
            nonlocal ci
            if not chunks:
                return None
            c = chunks[ci % len(chunks)]
            ci += 1
            return c

        from functools import partial as bind

        answer_chunks = [c for c in (next_chunk() for _ in range(plan["answerable"] * 2 + 4)) if c is not None]
        self._fill("answerable", [bind(self.gen_answerable, c) for c in answer_chunks], plan["answerable"])
        base = [c for c in self.cases if c.case_type == "answerable"]
        if len(base) < plan["answerable"]:
            self.limitations.append(f"Only {len(base)} of {plan['answerable']} planned answerable cases passed fact verification.")

        # derived edge cases come from disjoint seeds, so paraphrased and ambiguous cases test different facts
        self._fill("paraphrased", [bind(self.gen_rewrite, b, "paraphrased") for b in base[0::2]], plan["paraphrased"])
        self._fill("ambiguous", [bind(self.gen_rewrite, b, "ambiguous") for b in base[1::2]], plan["ambiguous"])
        premise_seeds = [b for b in reversed(base) if numbers(b.expected_facts[0]) or len(b.expected_facts[0].split()) >= 5]
        self._fill("false_premise", [bind(self.gen_false_premise, b) for b in premise_seeds], plan["false_premise"])
        self._fill("multi_doc", [bind(self.gen_multidoc, a, b) for a, b in self._pairs(plan["multi_doc"] + 2)], plan["multi_doc"])

        gaps = [r.requirement for r in self.report.rows if r.status in (GroundStatus.UNSUPPORTED, GroundStatus.PARTIAL)]
        gaps = gaps or ["specific named people, contact numbers or figures that the documents do not list"]
        partial_chunks = [c for c in (next_chunk() for _ in range(plan["partial"] + 2)) if c is not None]
        self._fill("partial", [bind(self.gen_partial, c, gaps[i % len(gaps)]) for i, c in enumerate(partial_chunks)], plan["partial"])

        self.gen_out_of_scope(plan["out_of_scope"])
        if plan["calculation"]:
            self.gen_calculations(plan["calculation"])

        # top up with more answerable cases until the minimum size is met (bounded attempts)
        short = max(20, target) - len(self.cases)
        if short > 0:
            extra = [c for c in (next_chunk() for _ in range(min(14, short * 2))) if c is not None]
            self._fill("answerable", [bind(self.gen_answerable, c) for c in extra], self._count("answerable") + short)
        if len(self.cases) < 20:
            self.limitations.append(
                f"Only {len(self.cases)} verified cases could be generated (< 20). The corpus or model limited generation; "
                "no unverified cases were added to pad the set."
            )
        dist: dict[str, int] = {}
        for c in self.cases:
            dist[c.case_type] = dist.get(c.case_type, 0) + 1
        missing_types = [k for k, v in plan.items() if v and not dist.get(k)]
        if missing_types:
            self.limitations.append(f"No verified cases of type(s): {', '.join(missing_types)}.")
        return EvalSet(cases=self.cases, target_size=target, distribution=dist, rejected_candidates=self.rejected, limitations=self.limitations)

    def prompts_used(self) -> str:
        parts = ["# Evaluation generation prompts", "Templates (verbatim) followed by one rendered example per template.\n"]
        for name in GENERATION_PROMPTS:
            parts.append(f"\n===== TEMPLATE: {name} =====\n{load(name)}")
        for name, rendered in self.examples.items():
            parts.append(f"\n===== RENDERED EXAMPLE: {name} =====\n{rendered}")
        return "\n".join(parts)
