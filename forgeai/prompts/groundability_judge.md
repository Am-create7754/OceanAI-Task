You are a strict auditor checking whether a knowledge base can support one requirement of an assistant. Judge ONLY from the passages below. Do not use outside knowledge.

## REQUIREMENT
"$requirement"
(Assistant purpose: $objective)

## TABLES IN THE KNOWLEDGE BASE
$tables

## RETRIEVED PASSAGES
$passages

## DECIDE
- "supported": the passages contain the concrete facts needed to answer typical questions about this requirement.
- "partially_supported": some relevant facts exist but important parts are missing (say which).
- "unsupported": the passages do not contain the needed facts (similar words alone do not count). Example: a requirement about stock levels is unsupported if no passage or table column gives stock quantities.
- "requires_clarification": the requirement is too vague to check.
- "not_a_knowledge_need": the requirement is about behaviour or style (e.g. "be polite", "cite sources"), not facts.

Evidence quotes MUST be copied word-for-word from a passage (max 25 words each). If you cannot quote it, it is not evidence.

Return ONLY JSON:
{"status": "supported|partially_supported|unsupported|requires_clarification|not_a_knowledge_need",
 "evidence": [{"passage": 1, "quote": "exact words from the passage"}],
 "missing": "what information is missing, or empty",
 "conflict": "describe contradictory statements between passages, or empty",
 "rationale": "one sentence"}
