"""A scripted, deterministic stand-in for an LLM, used ONLY by tests.

It produces plausible structured outputs derived from the prompt text itself (e.g. it quotes the
first sentence of a passage), so the full pipeline can be exercised offline in seconds. It is never
used by the application."""
from __future__ import annotations

import json
import re

from forgeai.llm.base import LLMResponse


def _first_sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    m = re.search(r"[^.]{20,200}\.", text)
    return (m.group(0) if m else text[:120]).strip()


def _section(prompt: str, header: str) -> str:
    m = re.search(re.escape(header) + r"[^\n]*\n(.*?)(?:\n## |\Z)", prompt, re.S)
    return m.group(1).split("\n\n")[0].strip() if m else ""


class FakeProvider:
    name = "fake"

    def __init__(self, model: str = "fake-1", behaviour: str = "good"):
        self.model = model
        self.behaviour = behaviour
        self.calls: list[str] = []

    def complete(self, messages, *, json_mode=False, temperature=0.1, max_tokens=800, seed=None) -> LLMResponse:
        system = messages[0]["content"] if messages[0]["role"] == "system" else ""
        prompt = messages[-1]["content"]
        if "previous reply was not valid" in prompt:
            prompt = next(m["content"] for m in messages if m["role"] == "user")
        out = self._route(system, prompt)
        self.calls.append(str(out)[:60])
        return LLMResponse(text=json.dumps(out) if not isinstance(out, str) else out, model=self.model, tokens_in=len(prompt) // 4, tokens_out=40)

    def _route(self, system: str, p: str):
        if "intake interviewer" in p:
            return {
                "agent_name": "Policy Helper", "objective": "Answer staff questions from the policy documents.",
                "audience": "shore staff", "scope": "Company policies", "tone": "clear",
                "capabilities": ["answer policy questions with citations"],
                "must_answer_topics": ["annual leave entitlement", "sick leave", "salary bands"],
                "must_refuse_topics": ["legal advice"], "constraints": ["cite sources"],
                "output_requirements": ["cite the source"], "knowledge_requirements": ["policies"], "tool_requirements": [],
                "ambiguities": [{"question": f"Should the assistant handle case {i}?", "why": "x", "field": "scope", "default_assumption": "assume x"} for i in range(7)],
            }
        if "updating an assistant's requirements" in p:
            return {"tone": "friendly", "add_must_answer_topics": ["parental leave"], "notes": "added"}
        if "strict auditor" in p:
            req = re.search(r'## REQUIREMENT\n"(.*?)"', p).group(1)
            passages = _section(p, "## RETRIEVED PASSAGES")
            if "salary" in req.lower():
                return {"status": "unsupported", "evidence": [], "missing": "no salary data", "conflict": "", "rationale": "not in docs"}
            body = re.sub(r"^\[1\] \([^)]*\)\n", "", passages.split("\n\n[2]")[0])
            return {"status": "supported", "evidence": [{"passage": 1, "quote": _first_sentence(body.split("\n", 1)[-1])}], "missing": "", "conflict": "", "rationale": "found"}
        if "decide which tools an assistant needs" in p:
            return {"decisions": [{"tool": "weather", "needed": True, "reason": "over-eager", "evidence": ""},
                                  {"tool": "calculator", "needed": False, "reason": "no", "evidence": ""}]}
        if "persona and style part of a system prompt" in p:
            return {"name": "Policy Helper", "description": "Answers policy questions", "role": "You are Policy Helper for shore staff.",
                    "audience_and_tone": "Be clear.", "scope": "Company policies.", "style_rules": ["Be brief"]}
        if "Write ONE realistic question" in p:
            passage = _section(p, "## PASSAGE")
            lines = passage.split("\n")
            body = " ".join(lines[1:]) if len(lines) > 1 else passage
            fact = _first_sentence(body)
            return {"question": f"What is the rule regarding {lines[0][:60].lower()}?", "answer": fact, "key_facts": [fact]}
        if "Rewrite a test question" in p:
            q = re.search(r"ORIGINAL QUESTION: (.*)", p).group(1)
            return {"question": "hey, quick one - " + q.lower()}
        if "combining TWO passages" in p:
            a = _section(p, "## PASSAGE A")
            b = _section(p, "## PASSAGE B")
            return {"question": "What do both documents say?", "answer": "both", "facts_a": [_first_sentence(a.split("\n", 1)[-1])], "facts_b": [_first_sentence(b.split("\n", 1)[-1])]}
        if "NEGATIVE test questions" in p:
            return {"questions": [{"question": q, "why_unanswerable": "absent"} for q in [
                "What is the salary band for a grade G3 analyst?", "When will I be promoted to senior?",
                "What is the CEO's mobile phone number?", "What will the bonus be in 2031?",
                "Which stock exchange lists the company shares?", "How many parking spaces are at the Oslo office?",
                "What is the dress code for the Christmas party?", "Who won the 2010 company chess tournament?"]]}
        if "Can the question below be answered" in p:
            return {"answerable": False, "quote": ""}
        if "FALSE ASSUMPTION" in p:
            return {"question": "Since the limit is 99 days, can I take all of it at once?", "false_assumption": "99 days", "correction": "no"}
        if "answer only PARTLY" in p:
            passage = _section(p, "## PASSAGE")
            fact = _first_sentence(" ".join(passage.split("\n")[1:]) or passage)
            return {"question": "What is the rule, and what is the salary band?", "answer": fact, "key_facts": [fact], "missing_aspect": "salary band"}
        if "impartial grader" in p:
            return {"facts": [{"id": 1, "present": True, "quote": "this quote is not in the answer at all"}], "contradiction": False,
                    "unsupported_claims": ["The moon is made of cheese."], "explanation": "graded"}
        if "improving the system prompt" in p:
            return {"rule": "Always read all sources carefully before deciding whether to refuse a question.", "reason": "fewer wrong refusals"}
        if "Decide whether any tool must be called" in p:
            return {"calls": []}
        if "## ROLE" in system:
            src = re.search(r"\[S1\][^\n]*\n(.*?)(?:\n\n\[S2\]|\n\nQUESTION:)", p, re.S)
            if self.behaviour == "refuse_all" or not src:
                return {"status": "refused", "answer": "I can't answer that from the documents.", "citations": []}
            return {"status": "answered", "answer": _first_sentence(src.group(1).split("\n", 1)[-1]) + " [S1] [S9]", "citations": ["S1"]}
        return {}
