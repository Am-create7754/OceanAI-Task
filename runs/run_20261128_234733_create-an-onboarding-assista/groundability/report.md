# Groundability Report

Coverage ratio: **86%** (supported = 1, partial = 0.5)
Status counts: {'supported': 10, 'partially_supported': 1, 'unsupported': 3, 'requires_clarification': 0}

| Requirement | Kind | Status | Top sim. | Evidence (verified?) | Action | Rationale |
|---|---|---|---|---|---|---|
| probation | topic | SUPPORTED | 0.77 | Workplace_Guidelines.pdf p.2: "New employees serve a probation period of 3 months. A probation review meeting takes place" (verified) | answer | The passage provides all concrete facts about the probation requirement. |
| health insurance enrolment | topic | PARTIAL | 0.70 | Employee_Benefits.pdf p.1: "The company provides private medical insurance through its group health plan. Cover starts" (verified) | answer_with_caveat | The passage contains all necessary facts about enrollment timing, coverage, and family addition. [guard: key term(s) ['enrolment'] not found in the passages - downgraded to partial] |
| pension plan enrolment | topic | SUPPORTED | 0.69 | Employee_Benefits.pdf p.1: "Employees are enrolled in the company pension plan after completing their 3-month probatio" (verified) | answer | The passage provides all key facts about pension plan enrolment, contributions, and vesting. |
| standard working hours | topic | SUPPORTED | 0.82 | Attendance_Policy.pdf p.1: "The standard working week is 40 hours, Monday to Friday. Core hours are 10:00 to 15:00, du" (verified) | answer | The passage provides the required details about standard working hours. |
| core hours | topic | SUPPORTED | 0.72 | Attendance_Policy.pdf p.1: "Core hours are 10:00 to 15:00, during which all full-time employees must be available unle" (verified) | answer | The policy explicitly defines core hours and availability requirements. |
| remote working rules | topic | SUPPORTED | 0.70 | Attendance_Policy.pdf p.1: "Employees may work remotely up to 2 days per week with their line manager's agreement, onc" (verified) | answer | The passage provides all key details for remote working rules. |
| IT and data protection rules | topic | SUPPORTED | 0.71 | Workplace_Guidelines.pdf p.2: "Employees must lock their screens when leaving their desk and must not share passwords. Co" (verified) | answer | The passage provides concrete IT and data protection rules required to answer typical questions. |
| raising a grievance | topic | SUPPORTED | 0.70 | Workplace_Guidelines.pdf p.1: "Employees should first try to resolve concerns informally with their line manager. If this" (verified) | answer | The passage provides all necessary details for raising a grievance. |
| annual leave entitlement | topic | SUPPORTED | 0.77 | Leave_Policy.pdf p.1: "Full-time shore employees accrue 22 working days of paid annual leave per calendar year. E" (verified) | answer | The passages provide the required details about annual leave entitlement. |
| requesting annual leave | topic | SUPPORTED | 0.72 | Leave_Policy.pdf p.1: "Annual leave must be requested through the HR self-service portal. Requests of up to three" (verified) | answer | The passage provides all necessary details for requesting annual leave. |
| refuse out‑of‑scope salary or payroll questions | capability | UNSUPPORTED | 0.65 | none | refuse | The retrieved passages contain no salary or payroll details, so they cannot support the requirement to refuse out‑of‑scope salary or payroll questions. Missing: Information about salary or payroll policies to determine when to refuse such questions. |
| individual salaries | refusal | UNSUPPORTED | 0.59 | none | refuse | The passages provide only salary grade references and contribution percentages, not specific individual salary figures. Missing: No information on individual salary amounts or ranges. |
| payroll problems | refusal | UNSUPPORTED | 0.60 | none | refuse | The passages only cover learning allowances and attendance policies, with no mention of payroll matters. Missing: Information about payroll processes, payroll issues, or how to resolve payroll problems is not present in the retrieved passages. |
| non‑policy questions | refusal | SUPPORTED | 0.55 | Attendance_Policy.pdf p.1: "Employees who are unable to attend work must inform their line manager by phone or the HR " (verified)<br>Leave_Policy.pdf p.1: "Harbourline Shore Services - Leave Policy Document HR-POL-01, version 3.2, effective 1 Apr" (verified) | refuse | The passages provide concrete policy details that can be used to answer new employees’ questions about attendance, leave, and whistleblowing. |

## Knowledge gaps
- health insurance enrolment - The passage contains all necessary facts about enrollment timing, coverage, and family addition. [guard: key term(s) ['enrolment'] not found in the passages - downgraded to partial]
- refuse out‑of‑scope salary or payroll questions - The retrieved passages contain no salary or payroll details, so they cannot support the requirement to refuse out‑of‑scope salary or payroll questions. Missing: Information about salary or payroll policies to determine when to refuse such questions.
- individual salaries - The passages provide only salary grade references and contribution percentages, not specific individual salary figures. Missing: No information on individual salary amounts or ranges.
- payroll problems - The passages only cover learning allowances and attendance policies, with no mention of payroll matters. Missing: Information about payroll processes, payroll issues, or how to resolve payroll problems is not present in the retrieved passages.

## Conflicting evidence
- 'non‑policy questions' is marked must-refuse, but the documents appear to cover it (supported); kept as a refusal - review.

## Hallucination risks
- 'health insurance enrolment' is only partly documented; answers must state what is missing.
- Users may ask about 'refuse out‑of‑scope salary or payroll questions'; the documents cannot answer, so the agent must refuse rather than guess.
- Users may ask about 'individual salaries'; the documents cannot answer, so the agent must refuse rather than guess.
- Users may ask about 'payroll problems'; the documents cannot answer, so the agent must refuse rather than guess.
