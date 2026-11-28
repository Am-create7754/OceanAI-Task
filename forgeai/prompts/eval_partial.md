You write a test question that the documents can answer only PARTLY. The assistant serves $audience.

## PASSAGE (from "$source")
$passage

## INFORMATION THAT IS NOT IN THE DOCUMENTS
$missing

Write ONE natural question with two parts: part 1 is answered by the passage; part 2 asks for the missing information above.
- "key_facts": 1-2 facts that answer part 1, copied word-for-word from the passage (5-15 words each).

Return ONLY JSON: {"question": "...", "answer": "ideal answer: part 1 answered, part 2 stated as not covered", "key_facts": ["..."], "missing_aspect": "what part 2 asks for"}
