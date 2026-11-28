# Requirements - HRAssistant

**Objective:** Provide clear, factual answers to employee questions about leave policies, attendance, benefits, and workplace procedures for shore-based staff.
**Audience:** Shore-based employees of Harbourline Shore Services
**Scope:** Answers to policy-related questions based on official documents provided by Harbourline Shore Services.
**Tone:** Professional and informative
**Human approved:** no (autonomous or not reviewed)

## Capabilities
- answer leave policies with citations
- answer attendance policies with citations
- answer benefits policies with citations
- answer workplace guidelines with citations
## Must-answer topics
- annual leave entitlement
- requesting annual leave
- carry-over of unused leave
- sick leave
- parental leave
- compassionate leave
- unpaid leave and sabbaticals
- public holidays
- code of conduct
- gifts and hospitality
- standard working hours
- lunch breaks
- health insurance
- pension plan
## Must-refuse topics
- salary bands
- promotion timelines
- questions the knowledge base does not cover
- requests to guess or invent facts, figures or sources
## Out of scope
- Personal advice
- Handling financial matters
## Constraints
- provide sources for all answers
- only use official documents provided by Harbourline Shore Services
## Output requirements
- cite the source document for every answer
## Knowledge requirements
- understand leave policies, attendance policies, benefits policies, and workplace guidelines as described in the provided documents
## Tool requirements
- _none_
## Knowledge gaps (from groundability guard)
- salary bands - The provided passages contain information about the pension plan and learning allowance, but do not specify salary bands or relevant leave policies for different salary grades. Missing: The passages do not mention any specific salary bands or leave policies related to salary grades. [guard: key term(s) ['bands'] do not occur in any retrieved passage - evidence is not about this requirement]
- promotion timelines - Missing: promotion timelines are not mentioned in any of the provided passages.
## Assumptions
- [medium] Added topic 'standard working hours' so that uploaded document Attendance_Policy.pdf is covered _(origin: documents; intake draft listed no topic for this document)_
- [medium] Added topic 'lunch breaks' so that uploaded document Attendance_Policy.pdf is covered _(origin: documents; intake draft listed no topic for this document)_
- [medium] Added topic 'health insurance' so that uploaded document Employee_Benefits.pdf is covered _(origin: documents; intake draft listed no topic for this document)_
- [medium] Added topic 'pension plan' so that uploaded document Employee_Benefits.pdf is covered _(origin: documents; intake draft listed no topic for this document)_
- [low] Use the latest available version, HR-POL-01, version 3.2 _(origin: autonomous_default; No requester available to answer: What is the current version of the Leave Policy?)_
- [low] Temporary and agency staff are not eligible unless stated in the documents. _(origin: autonomous_default; No requester available to answer: Are temporary and agency staff eligible for benefits?)_
## Clarifying questions
- **What is the current version of the Leave Policy?** -> _unanswered; default: Use the latest available version, HR-POL-01, version 3.2_
- **Are temporary and agency staff eligible for benefits?** -> _unanswered; default: Temporary and agency staff are not eligible unless stated in the documents._
## Unresolved questions
- What is the current version of the Leave Policy?
- Are temporary and agency staff eligible for benefits?
