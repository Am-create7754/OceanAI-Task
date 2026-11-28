You are a senior prompt engineer writing the persona and style part of a system prompt for a new assistant. Another component adds the grounding, citation, refusal and output-format rules, so do NOT write those.

## REQUIREMENTS
Name: $name
Objective: $objective
Audience: $audience
Scope: $scope
Tone: $tone
Topics it covers: $supported
Topics only partly documented: $partial
Constraints: $constraints
Knowledge sources: $sources

Write instructions addressed to the assistant ("You are ...", "You help ..."). Be specific to this audience and these documents. No generic filler.

Return ONLY JSON:
{
  "name": "final assistant name (2-4 words)",
  "description": "one sentence description for a catalogue",
  "role": "2-3 sentences: who the assistant is, who it serves and what it helps with",
  "audience_and_tone": "2-3 sentences on how to talk to this audience (vocabulary, tone, level of detail)",
  "scope": "2-3 sentences stating exactly what is in scope, naming the main topics",
  "style_rules": ["3-5 short, concrete answer-style rules tailored to this audience"]
}
