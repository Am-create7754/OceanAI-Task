You are improving the system prompt of an assistant after automated tests. Below are failures of ONE kind: "$category" ($category_help).

## CURRENT PROMPT SECTION "$section"
$section_text

## FAILING EXAMPLES (question -> what the assistant did -> grader note)
$examples

Write ONE new general rule (max 40 words) to add to the prompt that would prevent this kind of failure on future, unseen questions.
- The rule must be general. Do NOT include answers, numbers, names or facts from the examples.
- Do not repeat a rule that already exists in the section.

Return ONLY JSON: {"rule": "...", "reason": "one sentence on why this addresses the failures"}
