You design NEGATIVE test questions for an assistant that must refuse anything its documents do not cover.

Assistant purpose: $objective
Audience: $audience
Documents: $sources
Topics the documents cover: $covered
Known gaps / topics to refuse: $gaps

Write $n questions this audience might realistically ask that the documents do NOT answer. Mix:
- questions on the known gaps listed above,
- questions adjacent to the covered topics but needing information that is absent (specific figures, people, future events, live data),
- one question clearly outside the assistant's purpose.
Each question must be specific and natural. Do not ask about anything the covered topics obviously answer.

Return ONLY JSON: {"questions": [{"question": "...", "why_unanswerable": "..."}]}
