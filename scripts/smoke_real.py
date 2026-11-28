"""Real-model smoke test of the downstream stages on a few cases (diagnostics; not part of the factory).

    python scripts/smoke_real.py runs/run_demo_hr_policy
Reuses that run's requirements + groundability matrix, then: generate the agent, 2 answerable + 2 out-of-scope
cases, answer them with the runtime, judge them. Prints everything so prompt/format problems are visible early."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import logging  # noqa: E402

from forgeai.agent.runtime import AgentRuntime  # noqa: E402
from forgeai.config import get_settings  # noqa: E402
from forgeai.documents.corpus import ingest_folder  # noqa: E402
from forgeai.factory.evalgen import EvalGenerator  # noqa: E402
from forgeai.factory.generator import choose_chunking, choose_retrieval, generate_agent  # noqa: E402
from forgeai.factory.judge import Judge  # noqa: E402
from forgeai.llm import UsageTracker, build_llms  # noqa: E402
from forgeai.retrieval.calibration import calibrate_threshold  # noqa: E402
from forgeai.retrieval.embeddings import make_embedder  # noqa: E402
from forgeai.retrieval.index import KnowledgeIndex  # noqa: E402
from forgeai.schemas import GroundabilityReport, Requirements  # noqa: E402
from forgeai.tools.selection import select_tools  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
run = Path(sys.argv[1])
s = get_settings()
t0 = time.time()
corpus = ingest_folder(run / "input" / "documents")
emb = make_embedder(s.embed_provider, s.embed_model, s)
chunking = choose_chunking(corpus)
index = KnowledgeIndex.build_or_load(corpus.chunks(chunking), emb, s.index_dir, s.vector_backend)
cal = calibrate_threshold(index)
req = Requirements.model_validate_json((run / "requirements" / "requirements_stage1.json").read_text(encoding="utf-8"))
ground = GroundabilityReport.model_validate_json((run / "groundability" / "matrix.json").read_text(encoding="utf-8"))
worker, judge_llm = build_llms(s, UsageTracker())
brief = (run / "input" / "brief.md").read_text(encoding="utf-8")
tools, _ = select_tools(worker, brief, req, corpus)
print("TOOLS:", [(t.name, t.selected) for t in tools])
agent, _ = generate_agent(worker, req, ground, corpus, tools, chunking, choose_retrieval(corpus, cal), s, "smoke")
print("CALIBRATION:", cal)
print("SYSTEM PROMPT (head):\n", agent.system_prompt[:1200])
gen = EvalGenerator(worker, judge_llm, index, corpus, req, ground)
chunks = gen._candidate_chunks()
cases = [c for c in (gen.gen_answerable(chunks[0]), gen.gen_answerable(chunks[3])) if c]
cases += gen.gen_out_of_scope(2)
print("REJECTED:", gen.rejected)
rt = AgentRuntime(agent, llm=worker, settings=s, embedder=emb, index=index)
judge = Judge(judge_llm, agent.evaluation)
for c in cases:
    r = rt.answer(c.question)
    g = judge.grade(c, r, 0)
    print(json.dumps({"case": c.case_type, "q": c.question, "facts": c.expected_facts, "status": r.status, "answer": r.answer,
                      "cites": [x.marker + ":" + x.source for x in r.citations], "invalid": r.invalid_citations, "gate": r.gate,
                      "verdict": g.verdict, "metrics": g.metrics, "judge": g.judge_explanation[:300], "latency": r.latency_s}, indent=1))
print(f"DONE in {(time.time() - t0) / 60:.1f} min; usage {worker.tracker.snapshot()['by_purpose']}")
