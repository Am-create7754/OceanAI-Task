You decide which tools an assistant needs. Attaching a tool the assistant does not need is a defect (for example, an HR policy assistant with a weather tool). Attach a tool only when the brief or requirements clearly imply the operation.

## BRIEF
$brief

## REQUIREMENTS
Objective: $objective
Capabilities: $capabilities
Tool needs stated by intake: $tool_requirements

## DATA AVAILABLE
$tables

## TOOL REGISTRY
$catalogue

For EVERY tool in the registry give a decision. "evidence" must be a short phrase copied from the brief or requirements that shows the need (empty if not needed).

Return ONLY JSON:
{"decisions": [{"tool": "name", "needed": true, "reason": "one sentence", "evidence": "phrase from brief"}]}
