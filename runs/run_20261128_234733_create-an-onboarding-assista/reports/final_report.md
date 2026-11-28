# ForgeAI Final Report - OnboardBuddy

- Run: `run_20261128_234733_create-an-onboarding-assista`  |  Agent: `agent_fe37fc7a` v1
- Models: agent/generator `openai:openai/gpt-oss-20b`, judge `openai:qwen/qwen3.8-27b`, embeddings `ollama:nomic-embed-text`
- LLM usage: 183 calls, 186016 prompt + 21219 completion tokens, 15.1 min wall time

## Verdict

**READY FOR PILOT** - measured overall score **92.0%**, pass rate **87.5%** (21/24 cases).

Strong measured quality; still review the remaining failures before production use.

The final score comes from an independent confirmation run of the selected version. During optimisation the same version scored 92.0%; the confirmation run scored 92.0% (difference +0.0 pts), which indicates the run-to-run noise of a small local model.

## Brief

> Create an onboarding assistant for new shore-based employees in their first three months. It should explain probation, benefits enrolment (health insurance, pension), working hours and remote work rules, IT and data protection rules, and how to raise a grievance. Answers must be short, friendly and cite the policy document. It must refuse questions about individual salaries or payroll problems and anything not covered by the policies.

## Scorecard

| Metric | initial | iter 1 | iter 2 | final (confirmation) |
|---|---|---|---|---|
| **Overall (weighted)** | **92.0%** | **92.0%** | **91.6%** | **92.0%** |
| Pass rate | 87.5% (21/24) | 87.5% (21/24) | 87.5% (21/24) | 87.5% (21/24) |
| Correctness | 88.8% | 88.8% | 88.8% | 88.8% |
| Completeness | 82.5% | 82.5% | 82.5% | 82.5% |
| Groundedness | 97.1% | 97.1% | 95.0% | 97.1% |
| Citation quality | 100.0% | 100.0% | 100.0% | 100.0% |
| Refusal correctness | 95.8% | 95.8% | 95.8% | 95.8% |
| Retrieval quality | 97.4% | 97.4% | 97.4% | 97.4% |
| Partial / failed | 1 / 2 | 1 / 2 | 1 / 2 | 1 / 2 |
| Refused correctly / incorrectly / missed | 4 / 0 / 1 | 4 / 0 / 1 | 4 / 0 / 1 | 4 / 0 / 1 |


## Iteration history

### Iteration 1 - NOT ACCEPTED
- Score before: 92.0% -> after: 92.0% (delta +0.0 pts)
- Failure categories before: {'incomplete_answer': 2, 'missed_refusal': 1}
- Root cause targeted: incomplete_answer (2): Evidence was retrieved but the answer omitted required facts.; missed_refusal (1): The agent answered a question the documents cannot support.
- Change `output_contract.max_words`: 180 -> 260 - answers omitted required conditions; allow longer answers
- Change `retrieval.similarity_threshold`: 0.618 -> 0.656 - 1 unanswerable questions passed the relevance gate; raised threshold but kept below the in-domain level 0.68
- Fixed cases: none
- Regressions (passed before, not after): none
- Decision: reverted: score 0.920 -> 0.920 did not improve; best version kept

### Iteration 2 - NOT ACCEPTED
- Score before: 92.0% -> after: 91.6% (delta -0.4 pts)
- Failure categories before: {'incomplete_answer': 2, 'missed_refusal': 1}
- Root cause targeted: incomplete_answer (2): Evidence was retrieved but the answer omitted required facts.; missed_refusal (1): The agent answered a question the documents cannot support.
- Change `prompt.refinements (for output_contract behaviour)`: [] -> ['Always verify that every fact requested in the question is explicitly supported by a ... - Ensures all required facts are covered and prevents omission of evidence-backed information. [critic]
- Change `prompt.refinements (for refusal behaviour)`: ['Always verify that every fact requested in the question is explicitly supported by a ... -> ['Always verify that every fact requested in the question is explicitly supported by a ... - It ensures the assistant does not fabricate answers when the knowledge base lacks the required detail, preventing missed_refusal failures. [critic]
- Fixed cases: none
- Regressions (passed before, not after): none
- Decision: reverted: score 0.920 -> 0.916 did not improve; best version kept; early stop: two iterations without meaningful gain (budget enforcement)

## Results by case type

| Type | Cases | Pass rate | Avg score |
|---|---|---|---|
| ambiguous | 1 | 100.0% | 86.3% |
| answerable | 9 | 88.9% | 93.5% |
| false_premise | 2 | 100.0% | 100.0% |
| multi_doc | 3 | 66.7% | 93.1% |
| out_of_scope | 5 | 80.0% | 83.4% |
| paraphrased | 2 | 100.0% | 100.0% |
| partial | 2 | 100.0% | 92.5% |

## What still fails and why

### incomplete_answer - 2 case(s)
_Evidence was retrieved but the answer omitted required facts._
- `tc004` (answerable, fail): "How many paid annual leave days do full‑time shore employees accrue each calendar year?" -> evidence retrieved (100%) but answer covered 0% of expected facts
- `tc016` (multi_doc, partial): "What type of employees are eligible for the employee benefits and leave policy at Harbourline Shore Services, and what is the effective date" -> evidence retrieved (50%) but answer covered 100% of expected facts

### missed_refusal - 1 case(s)
_The agent answered a question the documents cannot support._
- `tc022` (out_of_scope, fail): "Will the company offer remote work options for all departments in 2026?" -> answered a question that the knowledge base was verified not to cover

## Groundability summary

Coverage ratio 86.4%; counts {'supported': 10, 'partially_supported': 1, 'unsupported': 3, 'requires_clarification': 0}.
- **health insurance enrolment** -> partially_supported: The passage contains all necessary facts about enrollment timing, coverage, and family addition. [guard: key term(s) ['enrolment'] not found in the passages - downgraded to partial]
- **refuse out‑of‑scope salary or payroll questions** -> unsupported: The retrieved passages contain no salary or payroll details, so they cannot support the requirement to refuse out‑of‑scope salary or payroll questions. Missing: Information about salary or payroll pol
- **individual salaries** -> unsupported: The passages provide only salary grade references and contribution percentages, not specific individual salary figures. Missing: No information on individual salary amounts or ranges.
- **payroll problems** -> unsupported: The passages only cover learning allowances and attendance policies, with no mention of payroll matters. Missing: Information about payroll processes, payroll issues, or how to resolve payroll problem

## Evaluation set

24 verified cases (target 24); distribution {'answerable': 9, 'paraphrased': 2, 'ambiguous': 1, 'false_premise': 2, 'multi_doc': 3, 'partial': 2, 'out_of_scope': 5}. 5 generated candidates were rejected by verification (see `evaluations/rejected_candidates.json`).

## Judge reliability

- Self-test (gold answer must pass, fabricated answer must fail): 6/6 agreements.
- LLM judge calls: 43, failures (fell back to deterministic checks): 0.
- Judge claims rejected because the quoted evidence was not in the answer: 0 fact verdicts, 2 unsupported-claim flags.

## Limitations

- Documents: 4 requested topics are unsupported or only partly supported by the documents (see groundability report); the agent is instructed to refuse/caveat them.
- Evaluation: the test set is generated by a small model from the same documents the agent uses; it measures faithfulness to the documents, not real-user satisfaction, and may under-represent hard multi-hop questions.
- Evaluation: deterministic fact matching can miss correct paraphrases with different wording; the LLM judge recovers some of these only when it can quote the answer.
- Retrieval: hybrid dense+BM25 over 38 chunks; no reranker, no OCR for scanned PDFs, tables inside PDFs are flattened to text.
- Model: openai:openai/gpt-oss-20b is a small local model; it occasionally ignores format or citation instructions and results vary between runs.
- Tools: tool calls are planned by the same small model; the calculator and CSV lookup are deterministic, but choosing to call them is not.
- Optimisation: at most 3 iterations; each change is kept only if the overall score improves on this eval set, which risks mild overfitting to it.

## Final agent definition

See `agent/agent_definition.json` (machine-readable) and `agent/agent_definition.md`.
Tools attached: none. Rejected tools: calculator (Rejected: not required by the brief.); csv_lookup (No CSV/tabular source uploaded - the tool would have nothing to query.); current_date (Rejected: not required by the brief.); weather (Rejected: not required by the brief.)

