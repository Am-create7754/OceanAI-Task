# ForgeAI architecture

ForgeAI is a pipeline of small, single-purpose stages. Each stage reads validated inputs, writes
validated artifacts, and records its state in SQLite. The governing design principle: **every stage
runs on a small, imperfect model, so every model output is either validated deterministically or
treated as untrusted.**

```
brief + documents
  -> document analysis   (validate, extract, clean, chunk, embed, index, calibrate the refusal threshold)
  -> intake interviewer  (requirements draft + <=5 clarifying questions; answers or recorded assumptions)
  -> groundability guard (each requirement vs. retrieved evidence; quotes verified; gaps become refusal rules)
  -> requirements        (final spec, knowledge gaps flagged; optional human approval/edit)
  -> agent generator     (persona by model + safety sections composed by the factory; tool selection; validation)
  -> eval generator      (>=20 cases from the documents; every expectation verified; rejects kept for audit)
  -> judge self-test     (gold answer must pass, fabricated answer must fail)
  -> initial evaluation  (generic runtime + hybrid judge)
  -> failure diagnosis   (one root cause per failure)
  -> critic-optimizer    (<=3 iterations, targeted fixes, full re-eval, keep-best, regressions disclosed)
  -> final evaluation    (independent confirmation run of the selected version)
  -> report              (scorecards, iteration history, remaining failures, limitations, verdict)
```

## Module map

| Module | Responsibility |
|---|---|
| `forgeai/config.py` | All settings from env / `.env` (models, budgets, storage). |
| `forgeai/schemas.py` | Pydantic contracts for every artifact (requirements, matrix, agent definition, eval case, results, iterations, scorecards). |
| `forgeai/llm/` | Provider abstraction (Ollama, any OpenAI-compatible API), usage tracking and budget enforcement, JSON generation with validation + repair turns, early stop of runaway JSON-mode generations. |
| `forgeai/prompts/*.md` | Every prompt template, versioned as files (`$variable` placeholders). |
| `forgeai/documents/` | Loader (PDF/TXT/MD/CSV/DOCX, per-file error isolation, duplicates), section-aware chunker, corpus profile. |
| `forgeai/retrieval/` | Embedders, persistent hybrid index (ChromaDB dense + BM25, reciprocal-rank fusion), threshold calibration. |
| `forgeai/tools/` | Tool registry (calculator, CSV lookup, current date, Open-Meteo weather) with schemas and permissions; guarded tool selection. |
| `forgeai/factory/` | Intake, groundability, generator, eval generator, judge, diagnosis, optimizer, scoring, report, pipeline orchestration. |
| `forgeai/agent/runtime.py` | Generic runtime that executes any agent definition. |
| `forgeai/storage/` | SQLite persistence and the artifact store (`runs/<run_id>/...`). |
| `app/` | Streamlit console (9 pages) reading only persisted state. |

## Key design decisions

### Model output is never trusted on its own
| Model output | Deterministic check |
|---|---|
| Groundability "supported" + evidence quote | Quote must be found in the retrieved passage, otherwise downgraded; very low retrieval similarity overrides optimism. |
| Generated eval case key facts | Each fact must appear (near-)verbatim in the source passage, else the candidate is rejected. Questions that contain their own answer are rejected. |
| Generated out-of-scope question | Must be confirmed unanswerable by retrieval + an independent verifier model; a verifier "answerable" claim also needs a verified quote. |
| Judge "fact present" | The judge must quote the answer; the quote is verified, otherwise the verdict is discarded. |
| Judge "unsupported claim" | The claim must actually occur in the answer, and must not occur in the context. |
| Agent citations | `[S#]` markers are mapped to real retrieved chunks; unknown markers are stripped and counted. |
| Optimizer prompt patch | Rejected if it contains expected facts or numbers from the test set (eval-leakage guard). |
| Tool selection | A tool is attached only if the model's vote and an independent keyword signal in the requester's words agree (CSV lookup: hard data dependency). |

### Safety-critical prompt sections are composed, not generated
The model writes the role, audience/tone, scope and style rules. Grounding, citation, refusal, tool and
output-contract sections are composed by the factory from the requirements and the groundability
matrix, so they always exist and always name this agent's actual sources, partially supported topics
and refusal topics. The prompt is stored as named sections, which lets the optimizer patch one section.

### Refusal is defence in depth
1. Groundability moves unsupported requested topics into the refusal list.
2. The runtime has a deterministic relevance gate: if the top dense similarity is below a threshold
   **calibrated per corpus** (in-domain probes built from the documents vs. generic off-domain probes)
   and no exact identifier or tool result matched, it refuses without calling the model.
3. The prompt instructs refusal / partial answers for anything not in the sources.

### Retrieval
Section-aware chunking (chunk size derived from the corpus' median section length), CSV rows become
self-describing records (`column: value; ...`), nomic embeddings with task prefixes, ChromaDB
(cosine HNSW) for dense search, BM25 that keeps identifiers like `MP-4480` intact, weighted reciprocal
rank fusion. Every result carries the exact cosine score for the gate and the inspector.

### Judge
Deterministic checks first (refusal, fact matching with numbers decisive, numbers-in-context
grounding, citation validity, retrieval coverage). The LLM grader is consulted only when those are
inconclusive. Defences: per-fact binary grading (verbosity), seeded shuffling of facts (position),
different model family + anonymised answer (self-preference), verified quotes (hallucination),
plus a gold/fabricated self-test before evaluation.

Metrics per case: correctness (no contradiction, key facts), completeness (fact recall; per-document
for multi-doc; acknowledgement of the gap for partial cases), groundedness (unsupported claims and
ungrounded numbers), citation (valid markers, expected source cited), refusal correctness, retrieval
(expected facts present in retrieved context). Overall = weighted composite (weights in the agent
definition's `evaluation` block).

### Optimizer
Root causes: retrieval_miss, wrong_refusal, missed_refusal, hallucination, incomplete_answer,
incorrect_citation, prompt_defect, missing_tool, tool_failure, ambiguous_case. Each iteration applies
at most two targeted changes for the most frequent untried causes (parameter fixes first: top-k,
chunk size/re-index, lexical weight, gate threshold bounded by the calibration, temperature, answer
length, attaching a missing tool; otherwise one critic-written rule for the relevant prompt section).
The full eval set is re-run; the candidate is kept only if the overall score improves, otherwise the
best version is restored. Regressions (pass -> not pass) are always logged. Hard cap: 3 iterations;
early stop after two iterations without meaningful gain (budget enforcement).

### Persistence and process model
SQLite (WAL) stores runs, stages, logs, documents, requirements, groundability rows, agents and
versions, tool decisions, eval cases, eval results per iteration, iterations, conversations and the
artifact registry. Factory runs started from the UI execute in a detached process
(`python -m forgeai start <run_id>`), so they survive UI reruns and restarts; the UI only reads state.
