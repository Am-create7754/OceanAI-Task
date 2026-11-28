You are updating an assistant's requirements after the requester answered clarifying questions.

## CURRENT REQUIREMENTS (JSON)
$requirements

## QUESTIONS AND ANSWERS
$qa

Translate the answers into a minimal patch. Only include fields the answers actually change. Use short noun phrases for topics.

Return ONLY this JSON object (omit or leave empty anything unchanged):
{
  "audience": "",
  "scope": "",
  "tone": "",
  "add_must_answer_topics": [],
  "add_must_refuse_topics": [],
  "remove_topics": [],
  "add_constraints": [],
  "add_output_requirements": [],
  "add_tool_requirements": [],
  "notes": "one sentence summary of what changed"
}
