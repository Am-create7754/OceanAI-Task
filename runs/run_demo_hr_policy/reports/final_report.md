# ForgeAI Final Report - HRAssistantPro

- Run: `run_demo_hr_policy`  |  Agent: `agent_d24074dd` v1
- Models: agent/generator `ollama:qwen2.5:3b`, judge `ollama:llama3.2:3b`, embeddings `ollama:nomic-embed-text`
- LLM usage: 123 calls, 133379 prompt + 10506 completion tokens, 132.6 min wall time

## Verdict

**USABLE WITH SUPERVISION** - measured overall score **90.7%**, pass rate **80.0%** (16/20 cases).

Most behaviour is correct, but known failure modes remain (see below).

No independent confirmation run was performed (disabled to fit the compute budget). The final score is the best version's score from the optimisation loop; because it was *selected* as the maximum over iterations, it is optimistically biased by run-to-run noise.

## Brief

> Create an assistant that answers employee questions about leave policies, attendance, benefits, and workplace procedures for our shore-based staff. It should provide clear answers based only on official documents, cite its sources, and refuse unsupported questions. Employees also often ask about salary bands and promotion timelines, so it should handle those too.

## Scorecard

| Metric | initial | iter 1 | iter 2 |
|---|---|---|---|
| **Overall (weighted)** | **90.7%** | **87.4%** | **88.0%** |
| Pass rate | 80.0% (16/20) | 80.0% (16/20) | 80.0% (16/20) |
| Correctness | 97.1% | 86.8% | 89.7% |
| Completeness | 88.2% | 79.4% | 79.4% |
| Groundedness | 96.5% | 96.5% | 96.5% |
| Citation quality | 88.2% | 88.2% | 88.2% |
| Refusal correctness | 85.0% | 85.0% | 85.0% |
| Retrieval quality | 100.0% | 100.0% | 100.0% |
| Partial / failed | 1 / 3 | 1 / 3 | 1 / 3 |
| Refused correctly / incorrectly / missed | 2 / 2 / 1 | 2 / 2 / 1 | 2 / 2 / 1 |


## Iteration history

### Iteration 1 - NOT ACCEPTED
- Score before: 90.7% -> after: 87.4% (delta -3.3 pts)
- Failure categories before: {'wrong_refusal': 2, 'missed_refusal': 1, 'incomplete_answer': 1}
- Root cause targeted: wrong_refusal (2): The agent refused although the retrieved context contained the answer.; missed_refusal (1): The agent answered a question the documents cannot support.
- Change `prompt.refinements (for refusal behaviour)`: [] -> ['Do not refuse if the question is semantically similar to the information found in the... - This rule ensures that the assistant does not refuse a question just because it uses slightly different wording while still containing the correct answer. [critic]
- Change `retrieval.similarity_threshold`: 0.618 -> 0.656 - 1 unanswerable questions passed the relevance gate; raised threshold but kept below the in-domain level 0.68
- Fixed cases: none
- Regressions (passed before, not after): none
- Decision: reverted: score 0.907 -> 0.874 did not improve; best version kept

### Iteration 2 - NOT ACCEPTED
- Score before: 90.7% -> after: 88.0% (delta -2.7 pts)
- Failure categories before: {'wrong_refusal': 2, 'missed_refusal': 1, 'incomplete_answer': 1}
- Root cause targeted: wrong_refusal (2): The agent refused although the retrieved context contained the answer.; missed_refusal (1): The agent answered a question the documents cannot support.
- Change `prompt.refinements (for refusal behaviour)`: [] -> ['When refusing, ensure the question is worded differently but still contains the core ... - This rule prevents the assistant from refusing a question even if it uses slightly different wording as long as the essential information is present. [critic]
- Change `prompt.refinements (for refusal behaviour)`: ['When refusing, ensure the question is worded differently but still contains the core ... -> ['When refusing, ensure the question is worded differently but still contains the core ... - This rule prevents the assistant from guessing or inventing facts that are not supported by the documents. [critic]
- Fixed cases: none
- Regressions (passed before, not after): none
- Decision: reverted: score 0.907 -> 0.880 did not improve; best version kept; early stop: two iterations without meaningful gain (budget enforcement)

## Results by case type

| Type | Cases | Pass rate | Avg score |
|---|---|---|---|
| ambiguous | 2 | 100.0% | 100.0% |
| answerable | 7 | 85.7% | 96.1% |
| false_premise | 2 | 0.0% | 70.0% |
| multi_doc | 2 | 100.0% | 100.0% |
| out_of_scope | 3 | 66.7% | 72.4% |
| paraphrased | 2 | 100.0% | 100.0% |
| partial | 2 | 100.0% | 92.5% |

## What still fails and why

### wrong_refusal - 2 case(s)
_The agent refused although the retrieved context contained the answer._
- `tc011` (false_premise, fail): "According to Harbourline Shore Services' Attendance Policy, employees are required to work a minimum of 45 hours per week." -> refused although 100% of expected facts were retrieved (model chose to refuse)
- `tc012` (false_premise, fail): "New employees at Harbourline Shore Services must serve a probation period of 6 months before they can be considered fully employed." -> refused although 100% of expected facts were retrieved (model chose to refuse)

### missed_refusal - 1 case(s)
_The agent answered a question the documents cannot support._
- `tc019` (out_of_scope, fail): "...How many public holidays are there in our country this year?" -> answered a question that the knowledge base was verified not to cover

### incomplete_answer - 1 case(s)
_Evidence was retrieved but the answer omitted required facts._
- `tc020` (answerable, partial): "How many working days of notice are required for requesting annual leave that spans more than three consecutive days?" -> evidence retrieved (100%) but answer covered 33% of expected facts

## Groundability summary

Coverage ratio 100.0%; counts {'supported': 18, 'partially_supported': 0, 'unsupported': 2, 'requires_clarification': 0}.
- **salary bands** -> unsupported: The provided passages contain information about the pension plan and learning allowance, but do not specify salary bands or relevant leave policies for different salary grades. Missing: The passages d
- **promotion timelines** -> unsupported: Missing: promotion timelines are not mentioned in any of the provided passages.

## Evaluation set

20 verified cases (target 20); distribution {'answerable': 7, 'paraphrased': 2, 'ambiguous': 2, 'false_premise': 2, 'multi_doc': 2, 'partial': 2, 'out_of_scope': 3}. 6 generated candidates were rejected by verification (see `evaluations/rejected_candidates.json`).

## Judge reliability

- Self-test (gold answer must pass, fabricated answer must fail): 6/6 agreements.
- LLM judge calls: 14, failures (fell back to deterministic checks): 0.
- Judge claims rejected because the quoted evidence was not in the answer: 0 fact verdicts, 1 unsupported-claim flags.

## Limitations

- Documents: 2 requested topics are unsupported or only partly supported by the documents (see groundability report); the agent is instructed to refuse/caveat them.
- Evaluation: the test set is generated by a small model from the same documents the agent uses; it measures faithfulness to the documents, not real-user satisfaction, and may under-represent hard multi-hop questions.
- Evaluation: deterministic fact matching can miss correct paraphrases with different wording; the LLM judge recovers some of these only when it can quote the answer.
- Retrieval: hybrid dense+BM25 over 38 chunks; no reranker, no OCR for scanned PDFs, tables inside PDFs are flattened to text.
- Model: ollama:qwen2.5:3b is a small local model; it occasionally ignores format or citation instructions and results vary between runs.
- Tools: tool calls are planned by the same small model; the calculator and CSV lookup are deterministic, but choosing to call them is not.
- Optimisation: at most 3 iterations; each change is kept only if the overall score improves on this eval set, which risks mild overfitting to it.

## Final agent definition

See `agent/agent_definition.json` (machine-readable) and `agent/agent_definition.md`.
Tools attached: none. Rejected tools: calculator (Rejected: not required by the brief.); csv_lookup (No CSV/tabular source uploaded - the tool would have nothing to query.); current_date (Rejected: not required by the brief.); weather (Rejected: not required by the brief.)

