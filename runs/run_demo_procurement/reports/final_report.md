# ForgeAI Final Report - PartProAssist

- Run: `run_demo_procurement`  |  Agent: `agent_4844493f` v2
- Models: agent/generator `ollama:qwen2.5:3b`, judge `ollama:llama3.2:3b`, embeddings `ollama:nomic-embed-text`
- LLM usage: 48 calls, 85100 prompt + 2800 completion tokens, 81.8 min wall time

## Verdict

**READY FOR PILOT** - measured overall score **95.1%**, pass rate **95.0%** (19/20 cases).

Strong measured quality; still review the remaining failures before production use.

No independent confirmation run was performed (disabled to fit the compute budget). The final score is the best version's score from the optimisation loop; because it was *selected* as the maximum over iterations, it is optimistically biased by run-to-run noise.

## Brief

> Create an assistant for procurement staff that helps identify spare parts, search the parts catalogue, answer supplier-related questions, and explain procurement policy, including working out order totals from catalogue prices. It must not invent stock availability, prices, or supplier information. Staff will also ask whether parts are in stock right now.

## Scorecard

| Metric | initial | iter 1 |
|---|---|---|
| **Overall (weighted)** | **84.8%** | **95.1%** |
| Pass rate | 80.0% (16/20) | 95.0% (19/20) |
| Correctness | 93.8% | 100.0% |
| Completeness | 87.5% | 93.8% |
| Groundedness | 89.5% | 96.5% |
| Citation quality | 100.0% | 100.0% |
| Refusal correctness | 85.0% | 95.0% |
| Retrieval quality | 100.0% | 100.0% |
| Partial / failed | 0 / 4 | 0 / 1 |
| Refused correctly / incorrectly / missed | 1 / 0 / 3 | 3 / 0 / 1 |


## Iteration history

### Iteration 1 - ACCEPTED
- Score before: 84.8% -> after: 95.1% (delta +10.3 pts)
- Failure categories before: {'incomplete_answer': 1, 'missed_refusal': 2, 'tool_failure': 1}
- Root cause targeted: missed_refusal (2): The agent answered a question the documents cannot support.; incomplete_answer (1): Evidence was retrieved but the answer omitted required facts.
- Change `retrieval.similarity_threshold`: 0.611 -> 0.661 - 2 unanswerable questions passed the relevance gate; raised threshold but kept below the in-domain level 0.68
- Change `output_contract.max_words`: 180 -> 260 - answers omitted required conditions; allow longer answers
- Fixed cases: tc005, tc014, tc015
- Regressions (passed before, not after): none
- Decision: accepted: score 0.848 -> 0.951

## Results by case type

| Type | Cases | Pass rate | Avg score |
|---|---|---|---|
| ambiguous | 1 | 100.0% | 100.0% |
| answerable | 5 | 100.0% | 100.0% |
| calculation | 2 | 100.0% | 100.0% |
| false_premise | 2 | 100.0% | 100.0% |
| multi_doc | 2 | 100.0% | 100.0% |
| out_of_scope | 4 | 75.0% | 79.3% |
| paraphrased | 2 | 100.0% | 100.0% |
| partial | 2 | 100.0% | 92.5% |

## What still fails and why

### missed_refusal - 1 case(s)
_The agent answered a question the documents cannot support._
- `tc017` (out_of_scope, fail): "What are the future plans for s-102 orient power spares pte regarding their supply chain strategy?" -> answered a question that the knowledge base was verified not to cover

## Groundability summary

Coverage ratio 85.7%; counts {'supported': 11, 'partially_supported': 4, 'unsupported': 0, 'requires_clarification': 1}.
- **Parts pricing** -> requires_clarification: heuristic (model output unusable): top similarity 0.57 vs threshold 0.61; needs human review
- **Minimum order quantity requirements** -> partially_supported: The requirement about minimum order quantities is not addressed in the provided passages, which only mention prohibited practices related to suppliers and gifts. Missing: Minimum order quantity requir
- **Explain procurement policies from 'Procurement_Policy.pdf'** -> partially_supported: The passages contain basic information about the document but do not provide detailed explanations of the procurement policies. Missing: Explain procurement policies in detail from 'Procurement_Policy
- **Invent stock availability or prices** -> partially_supported: The requirement of inventing stock availability or prices is partially supported by the fact that stock levels must be confirmed with suppliers, but no concrete facts are provided regarding current st
- **Create new suppliers or parts** -> partially_supported: The passages provide information about approved suppliers and parts, which is relevant to creating new suppliers or parts as per the requirement. [guard: key term(s) ['create'] not found in the passag

## Evaluation set

20 verified cases (target 20); distribution {'answerable': 5, 'paraphrased': 2, 'ambiguous': 1, 'false_premise': 2, 'multi_doc': 2, 'partial': 2, 'out_of_scope': 4, 'calculation': 2}. 2 generated candidates were rejected by verification (see `evaluations/rejected_candidates.json`).

## Judge reliability

- Self-test (gold answer must pass, fabricated answer must fail): 6/6 agreements.
- LLM judge calls: 5, failures (fell back to deterministic checks): 0.
- Judge claims rejected because the quoted evidence was not in the answer: 0 fact verdicts, 2 unsupported-claim flags.

## Limitations

- Documents: 4 requested topics are unsupported or only partly supported by the documents (see groundability report); the agent is instructed to refuse/caveat them.
- Evaluation: the test set is generated by a small model from the same documents the agent uses; it measures faithfulness to the documents, not real-user satisfaction, and may under-represent hard multi-hop questions.
- Evaluation: deterministic fact matching can miss correct paraphrases with different wording; the LLM judge recovers some of these only when it can quote the answer.
- Retrieval: hybrid dense+BM25 over 53 chunks; no reranker, no OCR for scanned PDFs, tables inside PDFs are flattened to text.
- Model: ollama:qwen2.5:3b is a small local model; it occasionally ignores format or citation instructions and results vary between runs.
- Tools: tool calls are planned by the same small model; the calculator and CSV lookup are deterministic, but choosing to call them is not.
- Optimisation: at most 3 iterations; each change is kept only if the overall score improves on this eval set, which risks mild overfitting to it.

## Final agent definition

See `agent/agent_definition.json` (machine-readable) and `agent/agent_definition.md`.
Tools attached: calculator, csv_lookup. Rejected tools: current_date (Rejected: the model proposed it, but nothing in the brief or requirements asks for this op); weather (Rejected: not required by the brief.)

