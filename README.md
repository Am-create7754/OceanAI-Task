# ForgeAI - the agent that builds agents

ForgeAI takes a one-paragraph brief plus a folder of documents and, unattended, produces a **working,
tested agent**: requirements, a groundability matrix, a declarative agent definition (system prompt,
chunking/retrieval parameters, tools, output contract), an auto-generated evaluation set, a judged
scorecard, up to three targeted optimisation iterations, and an honest final report. A generic runtime
(CLI and web UI) runs any agent the factory produces.

It is built to run on **small local open models** (default `qwen2.5:3b` worker, `llama3.2:3b` judge,
`nomic-embed-text` embeddings via Ollama, CPU-only is fine) and therefore treats every model output as
untrusted: evidence quotes, test expectations, judge verdicts and citations are all verified
deterministically.

> Two complete demo runs are committed under [`runs/`](runs/) - see [Demonstrations](#demonstrations).

---

## Quick start

```powershell
# 1. Python 3.10+ environment
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

# 2. Local models (https://ollama.com)
ollama pull qwen2.5:3b
ollama pull llama3.2:3b
ollama pull nomic-embed-text

# 3. Optional: copy and edit settings
copy .env.example .env

# 4a. Web console
.venv\Scripts\python -m streamlit run app/main.py

# 4b. ...or the CLI
.venv\Scripts\python -m forgeai run --brief demos/hr_policy/brief.md --docs demos/hr_policy/documents
.venv\Scripts\python -m forgeai run --brief "your brief text" --docs path\to\folder --mode interactive
.venv\Scripts\python -m forgeai chat runs/run_demo_hr_policy/agent/agent_definition.json
.venv\Scripts\python -m forgeai list
```

On Linux/macOS use `.venv/bin/python`. A full run on a CPU-only laptop with 3B models takes roughly
1-2 hours (about 24 cases x up to 5 evaluation rounds); with an API model it takes minutes.

### Model configuration
Everything is set through environment variables (see [`.env.example`](.env.example)):

| Variable | Default | Meaning |
|---|---|---|
| `FORGE_LLM_PROVIDER` / `FORGE_LLM_MODEL` | `ollama` / `qwen2.5:3b` | Worker model: intake, generation, eval generation, the generated agent |
| `FORGE_JUDGE_PROVIDER` / `FORGE_JUDGE_MODEL` | `ollama` / `llama3.2:3b` | Judge + verifier; a different family limits self-preference |
| `FORGE_EMBED_PROVIDER` / `FORGE_EMBED_MODEL` | `ollama` / `nomic-embed-text` | Embeddings; `fastembed` / `BAAI/bge-small-en-v1.5` runs in-process (no server) and is much faster on CPU |
| `OPENAI_BASE_URL`, `OPENAI_API_KEY` | - | Any OpenAI-compatible endpoint (OpenAI, Groq, Together, OpenRouter, vLLM, LM Studio) with provider `openai` |
| `FORGE_VECTOR_BACKEND` | `chroma` | `chroma` (needs `pip install chromadb`) or `numpy` (exact search, used when chromadb is absent) |
| `FORGE_EVAL_CASES` | 24 | Target eval-set size (minimum 20) |
| `FORGE_MAX_LLM_CALLS`, `FORGE_MAX_RUN_MINUTES`, `FORGE_MIN_GAIN` | 1500, 480, 0.005 | Per-run budget and early stopping |
| `FORGE_CONFIRM_RUN` | 1 | Independent confirmation re-run of the selected version (set 0 on slow CPUs; the report then states the score is best-of-iterations) |

**Fast free option - Groq (open-weight models, OpenAI-compatible API).** On CPU-only machines a run takes
hours; via Groq it takes minutes. Verified with `openai/gpt-oss-20b` (worker) + `qwen/qwen3.8-27b` (judge):

```
FORGE_LLM_PROVIDER=openai
FORGE_LLM_MODEL=openai/gpt-oss-20b
FORGE_JUDGE_PROVIDER=openai
FORGE_JUDGE_MODEL=qwen/qwen3.8-27b
OPENAI_BASE_URL=https://api.groq.com/openai/v1
OPENAI_API_KEY=gsk_...
```

Free tiers rate-limit; the client honours HTTP 429 / `Retry-After` and waits instead of failing. Values in the
project's `.env` take priority over machine-wide environment variables. Embeddings stay local (Ollama).

Missing models, unreachable providers, invalid JSON and corrupted files are handled explicitly: the
affected stage either uses a recorded fallback or fails visibly with the reason in the run monitor.

---

## Live demo (hosted)

The hosted app opens on a **Start here** guide: read a finished report, chat with a ready agent (suggested
questions included), or build a new agent from a one-click sample in **Quick mode** (20 test cases, one
improvement round, no confirmation re-run - roughly 10-15 minutes on Groq's free tier; the free tier's rate
limits, not the code, set the pace). The committed demo runs are imported automatically on first start.

**Deploy your own copy on Streamlit Community Cloud (free):**
1. Fork/push this repo to GitHub, then go to share.streamlit.io -> *Create app* -> pick the repo, branch `main`,
   main file `app/main.py`, Python 3.11.
2. *Advanced settings -> Secrets*: paste `.streamlit/secrets.toml.example` with your Groq key
   (free at console.groq.com). Cloud deployments use Groq for the models and `fastembed` for embeddings - no Ollama needed.
3. Deploy. Agents built locally with Ollama still run there: the runtime switches to the hosted models,
   rebuilds the index with the hosted embedder and recalibrates the refusal gate, and the Playground says so.

## How the nine requirements are met

| # | Requirement | Implementation | Evidence artifact |
|---|---|---|---|
| 1 | Intake interviewer | `factory/intake.py`: brief + document digest -> structured requirements and <=5 clarifying questions (hard cap). Interactive: CLI dialogue (`--mode interactive`) or UI form with editable requirements (human checkpoint). Autonomous: each open question becomes a recorded low-confidence assumption. | `intake/clarifying_questions.json`, `intake/assumptions.json`, `requirements/requirements.{json,md}` |
| 2 | Groundability guard | `factory/groundability.py`: every requested topic/capability is checked against retrieved evidence; model verdicts need verbatim quotes, which are verified; unsupported topics become knowledge gaps **and** refusal rules before generation. | `groundability/matrix.json`, `groundability/report.md` |
| 3 | Agent generator | `factory/generator.py`: complete declarative `AgentDefinition` (Pydantic-validated before execution); persona written by the model, grounding/citation/refusal/tools/output sections composed from requirements + matrix; chunking from corpus structure; refusal threshold calibrated per corpus; tools from `tools/selection.py` with guarded selection and recorded reasons. | `agent/agent_definition.{json,md}`, `agent/system_prompt.txt`, `agent/tool_selection.json` |
| 4 | Eval generator | `factory/evalgen.py`: >=20 cases generated from sampled passages - answerable, paraphrased, ambiguous, multi-document, out-of-scope, false-premise, partial, calculation (CSV). Every expected fact is verified in its source passage; out-of-scope questions are verified unanswerable; rejected candidates are kept. Prompts committed. | `evaluations/generated_test_set.json`, `evaluations/generation_prompt.txt`, `evaluations/rejected_candidates.json` |
| 5 | Judge | `factory/judge.py`: deterministic checks first, LLM grader only when inconclusive; defences against verbosity, position, self-preference bias and judge hallucination (verified quotes); gold/fabricated self-test. | `evaluations/*_results.json`, `evaluations/judge_self_test.json` |
| 6 | Critic-optimizer | `factory/diagnose.py` + `factory/optimizer.py`: one root cause per failure, targeted fix (parameters or one prompt section), full re-eval, keep-best, regressions logged, max 3 iterations, early stop. | `optimization/iteration_N.json`, `optimization/summary.json` |
| 7 | Honest reporting | `factory/report.py`: per-iteration scorecard, results by case type, remaining failures with reasons, judge reliability, limitations, a verdict from fixed thresholds, plus an independent confirmation run that exposes run-to-run noise. | `reports/final_report.md`, `reports/scorecard.{json,md}` |
| 8 | Runnable product | `agent/runtime.py` loads any definition: hybrid retrieval, permitted tools only, deterministic relevance gate, grounded JSON answer, citations mapped to real chunks. CLI `forgeai chat` + UI Agent Playground. | `python -m forgeai chat <definition>` |
| 9 | Two demonstrations | HR policy assistant (4 PDFs) and ship-spares procurement assistant (catalogue CSV + 2 PDFs), both run end to end by the same code. | `runs/run_demo_hr_policy/`, `runs/run_demo_procurement/` |

Stretch goals implemented: **human checkpoint** (approve/edit requirements in the UI), **budget
enforcement** (call/time budget + early stopping when an iteration stops paying), **UI** (9-page Streamlit
console). Not implemented: prompt tournament, human baseline, regression mode, hosting.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design and the full list of deterministic checks.

---

## Demonstrations

Both demos were run **unattended in autonomous mode** by `scripts/run_demos.py` on a CPU-only laptop
(i5-1235U, 16 GB) with `qwen2.5:3b` (worker/agent), `llama3.2:3b` (judge) and `nomic-embed-text`.
To fit the machine, the demos used `FORGE_EVAL_CASES=20` and `FORGE_CONFIRM_RUN=0`; the reports state the
consequence (the final score is best-of-iterations, hence slightly optimistic). The briefs deliberately ask for
something the documents cannot support, to exercise the groundability guard. Documents are synthetic
([demos/SYNTHESIS.md](demos/SYNTHESIS.md)).

### Demo 1 - HR policy assistant ([`runs/run_demo_hr_policy/`](runs/run_demo_hr_policy/))

Brief: answer employee questions on leave, attendance, benefits and workplace procedures from 4 policy PDFs,
cite sources, refuse unsupported questions - *and* "handle salary bands and promotion timelines".

| Stage | What the factory did |
|---|---|
| Intake | 14 topics covering all 4 documents (the coverage guard added Attendance + Benefits topics the model missed); clarifying questions recorded as assumptions (autonomous) |
| Groundability | 18 supported with verified quotes; **salary bands** and **promotion timelines** flagged **unsupported** - for salary bands the model said "supported" (quoting a pension sentence containing "salary") and the relevance guard overruled it |
| Agent | `HRAssistantPro`; **no tools attached** (calculator, CSV lookup, date and weather all rejected with reasons); calibrated refusal gate 0.618 |
| Eval set | 20 verified cases: 7 answerable, 2 paraphrased, 2 ambiguous, 2 false-premise, 2 multi-document, 2 partial, 3 out-of-scope; 6 candidates rejected by verification |
| Initial evaluation | **90.7%** overall, 16/20 passed, retrieval 100%, groundedness 96.5% |
| Optimizer | Iteration 1 (refusal rule + higher gate) -> 87.4%, reverted. Iteration 2 (refusal rules) -> 88.0%, reverted. Early stop; best version (v1) kept |
| Verdict | **USABLE WITH SUPERVISION** - 90.7% (refusal correctness 85% is below the 90% "ready" bar) |

What still fails, from the report: both false-premise cases (the agent *corrected* the premise with citations
but labelled its own status `refused` - a contract defect a prompt rule could not fix; the runtime now
reconciles this, see below), one out-of-scope question answered partially instead of refused, one incomplete
answer. Honest caveat: the generated eval set is fairly easy; plain look-ups dominate.

Found by this demo and fixed in the factory afterwards (each with a regression test): irrelevant-but-real
evidence quotes accepted by the groundability guard; topics skewed to the first documents; copied
prompt examples turning into tool needs; mislabelled `refused` status.

### Extra run - unseen brief on a different provider ([`runs/run_20261128_234733_create-an-onboarding-assista/`](runs/run_20261128_234733_create-an-onboarding-assista/))

Started by a user from the web console with a brief the factory had never seen (a new-joiner onboarding helper
over the HR documents), on Groq's free tier with open-weight models (`openai/gpt-oss-20b` worker,
`qwen/qwen3.8-27b` judge). Result: `OnboardBuddy`, **92.0%**, 21/24 cases, READY FOR PILOT, in **15.1 minutes**
end to end (24 cases, 2 optimizer iterations, confirmation re-run) - most of that time was Groq rate-limit waits.

### Demo 2 - Ship-spares procurement assistant ([`runs/run_demo_procurement/`](runs/run_demo_procurement/))

Brief: help procurement staff identify spare parts, search the catalogue, answer supplier and policy
questions and work out order totals, never inventing stock, prices or supplier data - *and* "staff will ask
whether parts are in stock right now" (the catalogue has no stock column).

| Stage | What the factory did |
|---|---|
| Intake | 9 topics, 5 clarifying questions recorded as assumptions; raw CSV column names rejected as topics |
| Groundability | {'requires_clarification': 1, 'supported': 11, 'partially_supported': 4} ; table-schema evidence used for catalogue fields |
| Agent | `PartProAssist`; tools attached: **calculator, csv_lookup** (rejected: current_date, weather); refusal gate 0.661 |
| Eval set | 20 verified cases {'answerable': 5, 'paraphrased': 2, 'ambiguous': 1, 'false_premise': 2, 'multi_doc': 2, 'partial': 2, 'out_of_scope': 4, 'calculation': 2}; 2 candidates rejected |
| Initial evaluation | **84.8%** overall, 16/20 passed |
| Optimizer | iteration 1 -> 95.1% (accepted); best version v2 |
| Verdict | **READY FOR PILOT** - 95.1% overall, 19/20 passed |

Metrics (final): correctness 100.0%, completeness 93.8%,
groundedness 96.5%, citation 100.0%,
refusal 95.0%, retrieval 100.0%. Successful tool calls in the
final evaluation: 13. Remaining failure categories: {'missed_refusal': 1}.

Stock questions (the deliberate gap): no stock question in the generated set.

Known weakness found in this run (documented, not hidden): the 3B model rephrased the stock request into the
capability "check if parts are in stock based on lead times" and rated it supported. The relevance guard cannot
catch it because the policy *mentions* stock (to say the catalogue does not record it). The refusal rule
"invent stock availability" still applies; the eval results above show the actual behaviour.

Judge bug found while reviewing this run (fixed afterwards, scores above left as measured): the refusal detector
did not recognise refusals phrased as "The provided sources do not contain information about ..." (e.g. `tc017`),
so at least one correct refusal was scored as a missed refusal - the measured score slightly *understates* the agent.

---

## Web console

`streamlit run app/main.py` - every page reads persisted state; nothing is simulated.

| Page | Shows |
|---|---|
| Dashboard | Runs, agents, average score, runs needing improvement, initial vs final scores, agent registry |
| Create Agent | Brief, multi-file upload, autonomous/interactive, model selection, eval size; starts a detached factory process |
| Run Monitor | Live stage states (pending/running/completed/failed/skipped), timings, logs, LLM usage; interactive questions + requirements approval |
| Requirements & Groundability | Requirements, matrix with verified evidence, gaps, risks, assumptions |
| Agent Configuration | Overview, system prompt, knowledge, retrieval + calibration, tools with selection reasons, safety, output contract, raw JSON download |
| Evaluation Lab | Scorecards per round, metric comparison, failure categories, filterable cases, per-case evidence, judge explanation |
| Optimization History | Score per round, changes, reasons, fixed cases and regressions |
| Agent Playground | Chat with any agent: citations, retrieved chunks with scores, tool calls, gate decisions |
| Reports & Artifacts | Final report, every artifact viewable/downloadable, zip export |

---

## Tests

```powershell
.venv\Scripts\python -m pytest -q
```

The suite (documents, retrieval, tools, intake, groundability, tool selection, generator validation,
eval generation, judge and its bias defences, failure classification, optimizer cap/keep-best/leakage
guard, runtime citations and gate, budget, persistence, full pipeline end to end, interactive
pause/resume) runs offline in under a minute. LLM-dependent stages are driven by a scripted fake model
in `tests/fakes.py` that is never used by the application; the real-model behaviour is demonstrated by
the committed demo runs.

---

## Repository layout

```
forgeai/            core package (see docs/ARCHITECTURE.md)
  prompts/          every prompt template as a .md file
app/                Streamlit console (main.py + views/ + ui/)
demos/              demo briefs, synthetic source docs, rendered documents, synthesis prompts
runs/               committed artifacts of the two demo runs
scripts/            run_demos.py, probe_llm.py (latency diagnostics)
tests/              pytest suite
docs/               architecture
```

## Known limitations

- Small local models are slow on CPU and noisy: scores move a few points between identical runs (the
  report measures this with a confirmation run).
- The eval set is generated by the same small model family from the same documents; it measures
  faithfulness to the documents, not real-user satisfaction, and can be easier than real traffic.
- Deterministic fact matching can miss correct paraphrases; the LLM judge only recovers them when it can
  quote the answer.
- No OCR (scanned PDFs are reported as unusable), no reranker, tables inside PDFs are flattened to text.
- The optimizer accepts a change only if the score improves on the same eval set, which risks mild
  overfitting; leakage of expected answers into prompts is blocked, but the set is not split.
