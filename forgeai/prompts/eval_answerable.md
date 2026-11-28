You write test questions for an assistant that answers $audience using a document collection. Below is ONE passage from "$source".

## PASSAGE
$passage

Write ONE realistic question that a member of the audience would ask and that THIS passage fully answers. Then extract the key facts.
- The question must be self-contained (do not say "according to the passage").
- Do not copy the answer into the question.
- "key_facts": 1-3 short facts that a correct answer MUST contain, each copied word-for-word from the passage (5-15 words each, keep numbers exactly as written).
- "answer": a one or two sentence ideal answer.

Return ONLY JSON: {"question": "...", "answer": "...", "key_facts": ["...", "..."]}
