Decide whether any tool must be called to answer the user's question. Call a tool only when it is clearly needed; most questions need no tool.

## AUTHORISED TOOLS
$tools

## TABLE COLUMNS
$tables

## SOURCES ALREADY RETRIEVED (excerpt)
$sources

## QUESTION
$question

Rules:
- csv_lookup: use to find specific records (an ID, part number, name, supplier, or a filter like price below X). Put identifiers or key words in "query"; use "column"/"value"/"op" for filters.
- calculator: use only if the answer needs arithmetic; write the expression with the actual numbers from the sources (e.g. "4 * 182.50").
- current_date: use only if the answer depends on today's date.
- weather: use only if the question asks about weather conditions for a place.
At most 2 calls.

Return ONLY JSON: {"calls": [{"tool": "name", "args": {}}]}   (use {"calls": []} when no tool is needed)
