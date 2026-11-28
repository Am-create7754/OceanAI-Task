"""Data-driven relevance threshold for the runtime's refusal gate.

In-domain probes come from the uploaded documents themselves (section headings, sentence openings,
table records); off-domain probes are generic questions unrelated to any business domain. The
threshold sits between the two similarity distributions, so it adapts to each corpus and embedder
instead of being a magic number."""
from __future__ import annotations

import random
import re

import numpy as np

from forgeai.prompts import load
from forgeai.retrieval.index import KnowledgeIndex


def offdomain_probes() -> list[str]:
    return [l.strip("- ").strip() for l in load("offdomain_probes").splitlines() if l.strip().startswith("-")]


def indomain_probes(index: KnowledgeIndex, n: int = 16, seed: int = 7) -> list[str]:
    rng = random.Random(seed)
    probes: list[str] = []
    sections = list(dict.fromkeys(c.section for c in index.chunks if c.section and c.doc_type != "csv"))
    probes += [f"What does the policy say about {s.lower()}?" for s in rng.sample(sections, min(len(sections), n // 2))]
    sample = rng.sample(index.chunks, min(len(index.chunks), n))
    for c in sample:
        body = c.text.split("\n", 1)[-1]
        words = re.findall(r"[A-Za-z][A-Za-z\-]+", body)[:9]
        if len(words) >= 4:
            probes.append(" ".join(words))
        if len(probes) >= n:
            break
    return probes[:n]


def calibrate_threshold(index: KnowledgeIndex, seed: int = 7) -> dict:
    ins = indomain_probes(index, seed=seed)
    outs = offdomain_probes()
    if not ins or not index.chunks:
        return {"threshold": 0.45, "method": "default (no probes)"}
    in_s = np.array([index.top_similarity(q) for q in ins])
    out_s = np.array([index.top_similarity(q) for q in outs])
    lo, hi = float(np.percentile(in_s, 15)), float(np.percentile(out_s, 90))
    # midpoint, but bias toward recall (answering) - the LLM + prompt handle the borderline cases
    thr = hi + 0.4 * (lo - hi) if lo > hi else (lo + hi) / 2 - 0.02
    thr = float(min(0.75, max(0.25, thr)))
    return {
        "threshold": round(thr, 3),
        "method": "midpoint between in-domain p15 and off-domain p90 top-1 cosine",
        "in_domain_p15": round(lo, 3),
        "off_domain_p90": round(hi, 3),
        "in_domain_mean": round(float(in_s.mean()), 3),
        "off_domain_mean": round(float(out_s.mean()), 3),
        "separable": lo > hi,
        "n_in": len(ins),
        "n_out": len(outs),
    }
