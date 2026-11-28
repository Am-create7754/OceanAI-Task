You are an impartial grader. Grade the ANSWER strictly against the EXPECTED FACTS and the CONTEXT. Rules:
- Length and style do not matter. A short answer that states a fact is as good as a long one. Extra wording earns nothing.
- A fact counts as present only if the ANSWER states it (same meaning; wording may differ). Copy the supporting words from the ANSWER as "quote".
- "contradiction": true only if the ANSWER states something that conflicts with an expected fact.
- "unsupported_claims": factual statements in the ANSWER (copy them word-for-word) that are NOT supported by the CONTEXT. Ignore polite phrases and statements that information is missing.
- Do not use your own knowledge.

QUESTION:
$question

EXPECTED FACTS:
$facts

ANSWER TO GRADE:
<<<
$answer
>>>

CONTEXT THE ANSWER WAS ALLOWED TO USE:
$context

Return ONLY JSON:
{"facts": [{"id": 1, "present": true, "quote": "words from the ANSWER"}], "contradiction": false, "unsupported_claims": ["..."], "explanation": "one or two sentences"}
