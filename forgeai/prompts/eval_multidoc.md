You write a test question that can only be answered by combining TWO passages from different documents. The assistant serves $audience.

## PASSAGE A (from "$source_a")
$passage_a

## PASSAGE B (from "$source_b")
$passage_b

Write ONE natural question whose complete answer needs at least one fact from passage A AND one fact from passage B. If the passages are unrelated, ask a two-part question that a real user might plausibly ask in one message.
- "facts_a": 1-2 facts copied word-for-word from passage A (5-15 words each).
- "facts_b": 1-2 facts copied word-for-word from passage B (5-15 words each).

Return ONLY JSON: {"question": "...", "answer": "...", "facts_a": ["..."], "facts_b": ["..."]}
