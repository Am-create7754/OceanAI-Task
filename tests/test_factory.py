"""Unit tests for factory stages, driven by the scripted fake LLM (deterministic, offline)."""
from __future__ import annotations

import pytest

from forgeai.agent.runtime import AgentRuntime
from forgeai.factory.diagnose import classify
from forgeai.factory.evalgen import EvalGenerator, plan_distribution
from forgeai.factory.generator import choose_chunking, choose_retrieval, compose_system_prompt, generate_agent, validate_agent
from forgeai.factory.groundability import analyze_groundability, apply_to_requirements
from forgeai.factory.intake import analyze_brief, apply_answers, apply_autonomous
from forgeai.factory.judge import Judge, judge_self_test
from forgeai.factory.optimizer import Optimizer
from forgeai.factory.scoring import run_eval, scorecard
from forgeai.llm.base import BudgetExceeded, TrackedLLM, UsageTracker
from forgeai.retrieval.embeddings import HashingEmbedder
from forgeai.schemas import (
    AgentDefinition, AgentResponse, CaseResult, Chunk, Citation, EvalCase, EvalConfig, EvidencePassage, GroundStatus,
    RetrievedChunk, ToolCall,
)
from forgeai.tools.selection import select_tools
from tests.fakes import FakeProvider

BRIEF = "Assistant for shore staff answering leave and benefits questions from the policies; cite sources; also salary bands."


@pytest.fixture
def built(fake_llm, hr_corpus, hr_index, settings):
    intake = analyze_brief(fake_llm, BRIEF, hr_corpus)
    req = apply_autonomous(intake.requirements, intake.questions)
    report = analyze_groundability(fake_llm, hr_index, hr_corpus, req, threshold=0.2)
    req = apply_to_requirements(req, report)
    tools, _ = select_tools(fake_llm, BRIEF, req, hr_corpus)
    agent, _ = generate_agent(fake_llm, req, report, hr_corpus, tools, choose_chunking(hr_corpus),
                              choose_retrieval(hr_corpus, {"threshold": 0.05}), settings, "run_test")
    return {"intake": intake, "req": req, "report": report, "tools": tools, "agent": agent}


def test_intake_caps_questions_and_records_assumptions(built):
    intake, req = built["intake"], built["req"]
    assert len(intake.questions) == 5  # fake model proposed 7; assignment caps at 5
    assert sum(a.origin == "autonomous_default" for a in req.assumptions) == 5
    assert len(req.unresolved_questions) == 5
    # coverage guard: the fake draft only lists leave topics, so other documents get topics + an assumption
    added = [a for a in req.assumptions if a.origin == "documents"]
    assert {a.text.split("document ")[1].split()[0] for a in added} >= {"Attendance_Policy.pdf", "Employee_Benefits.pdf"}
    assert any("not cover" in t for t in req.must_refuse_topics)  # baseline refusal always present


def test_rule_based_questions_when_model_asks_none(hr_corpus):
    from forgeai.factory.intake import analyze_brief

    class Silent(FakeProvider):
        def _route(self, system, p):
            out = super()._route(system, p)
            if "intake interviewer" in p:
                out["ambiguities"] = []
            return out

    res = analyze_brief(TrackedLLM(Silent()), BRIEF, hr_corpus)
    assert 2 <= len(res.questions) <= 5 and "rule_based" in res.method
    assert all(q.default_assumption for q in res.questions)
    assert any("legal advice" in q.question for q in res.questions)  # requested refusal topic is clarified


def test_interactive_answers_patch_requirements(fake_llm, hr_corpus):
    intake = analyze_brief(fake_llm, BRIEF, hr_corpus)
    qs = intake.questions
    qs[0].answer = "Be friendly and include parental leave"
    req, notes = apply_answers(fake_llm, intake.requirements, qs)
    assert req.tone == "friendly" and "parental leave" in req.must_answer_topics
    assert any(a.origin == "user_answer" for a in req.assumptions)
    assert len(req.unresolved_questions) == 4


def test_groundability_flags_unsupported_and_moves_to_refusals(built):
    rows = {r.requirement: r for r in built["report"].rows}
    assert rows["salary bands"].status == GroundStatus.UNSUPPORTED
    assert rows["salary bands"].action == "refuse"
    assert rows["annual leave entitlement"].status in (GroundStatus.SUPPORTED, GroundStatus.PARTIAL)
    assert any("salary bands" in t for t in built["req"].must_refuse_topics)
    assert any("salary bands" in g for g in built["req"].knowledge_gaps)


def test_groundability_guard_downgrades_unverified_support(fake_llm, hr_corpus, hr_index):
    """If the model claims support but its quote is not in the passage, the guard must downgrade."""
    from forgeai.factory.groundability import check_requirement

    class Liar(FakeProvider):
        def _route(self, system, p):
            return {"status": "supported", "evidence": [{"passage": 1, "quote": "employees get free yachts every summer"}], "rationale": "trust me"}

    row, _ = check_requirement(TrackedLLM(Liar()), hr_index, hr_corpus, "yacht allowance", "topic", "x", threshold=0.2)
    assert row.status != GroundStatus.SUPPORTED and "guard" in row.rationale


def test_groundability_guard_rejects_real_but_irrelevant_quote(hr_corpus, hr_index):
    """Regression (seen with qwen2.5:3b): 'salary bands' judged supported via a genuine pension sentence."""
    from forgeai.factory.groundability import check_requirement

    class Plausible(FakeProvider):
        def _route(self, system, p):
            return {"status": "supported", "rationale": "salary mentioned",
                    "evidence": [{"passage": 1, "quote": "The company contributes 6% of basic salary."}]}

    row, _ = check_requirement(TrackedLLM(Plausible()), hr_index, hr_corpus, "salary bands", "refusal", "x", threshold=0.2)
    assert row.status == GroundStatus.UNSUPPORTED and "bands" in row.rationale
    row2, _ = check_requirement(TrackedLLM(Plausible()), hr_index, hr_corpus, "pension plan", "topic", "x", threshold=0.2)
    assert row2.status != GroundStatus.UNSUPPORTED  # a genuinely covered topic is not affected


def test_groundability_table_schema_and_misattributed_quotes(proc_corpus, proc_index):
    """Regression (procurement demo): CSV-backed topics wrongly unsupported; real quotes cited with wrong passage numbers."""
    from forgeai.factory.groundability import check_requirement, term_coverage

    assert term_coverage("min order quantities", "part_number min_order_qty")[0] == 1.0  # qty ~ quantity

    class NoQuote(FakeProvider):
        def _route(self, system, p):
            return {"status": "unsupported", "evidence": [], "rationale": "not sure"}

    row, _ = check_requirement(TrackedLLM(NoQuote()), proc_index, proc_corpus, "min order quantities", "topic", "x", threshold=0.6)
    assert row.status != GroundStatus.UNSUPPORTED and "table schema" in row.rationale
    row, _ = check_requirement(TrackedLLM(NoQuote()), proc_index, proc_corpus, "current stock levels", "topic", "x", threshold=0.6)
    assert row.status == GroundStatus.UNSUPPORTED  # no stock column -> schema guard must not rescue it

    class WrongPassage(FakeProvider):
        def _route(self, system, p):
            return {"status": "supported", "evidence": [{"passage": 3, "quote": "Purchase orders up to 5,000 USD are approved by the purchaser."}]}

    row, _ = check_requirement(TrackedLLM(WrongPassage()), proc_index, proc_corpus, "approval limits for purchase orders", "topic", "x", 0.2)
    assert row.evidence[0].quote_verified and row.evidence[0].source == "Procurement_Policy.pdf"


def test_groundability_fallback_never_auto_refuses(hr_corpus, hr_index):
    from forgeai.factory.groundability import check_requirement

    class Broken(FakeProvider):
        def _route(self, system, p):
            return "not json"

    row, _ = check_requirement(TrackedLLM(Broken(), retries=0), hr_index, hr_corpus, "procurement policies", "topic", "x", threshold=0.99)
    assert row.status == GroundStatus.CLARIFY and row.judged_by == "heuristic"


def test_tool_selection_rejects_unneeded_weather(built):
    d = {t.name: t for t in built["tools"]}
    assert not d["weather"].selected  # model voted yes, but nothing in the brief asks for weather
    assert "Rejected" in d["weather"].rationale
    assert not d["csv_lookup"].selected  # no CSV in HR corpus


def test_tool_signals_ignore_model_written_fields(fake_llm, hr_corpus):
    """A copied 'live weather (if needed)' requirement must not attach a weather tool to an HR agent."""
    from forgeai.schemas import Requirements

    req = Requirements(objective="HR answers", audience="staff", scope="hr", tool_requirements=["live weather information (if needed)"])
    tools, _ = select_tools(fake_llm, "Answer staff questions about leave from the HR policies.", req, hr_corpus)
    assert not any(t.selected for t in tools)


def test_tool_selection_attaches_csv_lookup_for_tables(fake_llm, proc_corpus):
    from forgeai.schemas import Requirements

    req = Requirements(objective="Find spare parts and work out order totals", audience="buyers", scope="parts")
    tools, _ = select_tools(fake_llm, "help buyers search the parts catalogue", req, proc_corpus)
    d = {t.name: t for t in tools}
    assert d["csv_lookup"].selected and d["csv_lookup"].permissions["allowed_files"] == ["parts_catalogue.csv"]


def test_agent_definition_complete_and_valid(built):
    a: AgentDefinition = built["agent"]
    assert validate_agent(a) == []
    for needle in ("SOURCES", "cite", "refused", "salary bands", "JSON"):
        assert needle in a.system_prompt
    assert a.tool_names == []
    assert a.knowledge_sources and a.retrieval.top_k >= 1 and a.chunking.chunk_size >= 200
    # round-trip through JSON
    assert AgentDefinition.model_validate_json(a.model_dump_json()).agent_id == a.agent_id


def test_validation_catches_broken_definition(built):
    a = built["agent"].model_copy(deep=True)
    a.system_prompt = "be nice"
    a.chunking.chunk_overlap = a.chunking.chunk_size
    issues = validate_agent(a)
    assert any("cite" in i for i in issues) and any("overlap" in i for i in issues)


def test_eval_generation_verified_and_balanced(built, fake_llm, hr_index, hr_corpus):
    gen = EvalGenerator(fake_llm, fake_llm, hr_index, hr_corpus, built["req"], built["report"])
    es = gen.generate(20)
    assert len(es.cases) >= 20
    types = set(es.distribution)
    assert {"answerable", "out_of_scope", "multi_doc", "paraphrased"}.issubset(types)
    for c in es.cases:
        if c.expected_behavior != "refuse":
            assert c.expected_facts and c.evidence
            # every expected fact is verifiable in its evidence (no invented expectations)
            from forgeai.textutil import quote_in_text

            assert all(any(quote_in_text(f, e.text, 0.85) for e in c.evidence) for f in c.expected_facts if c.case_type != "calculation")
    assert {c.case_id for c in es.cases} == {f"tc{i:03d}" for i in range(1, len(es.cases) + 1)}
    assert "TEMPLATE: eval_answerable" in gen.prompts_used()


def test_distribution_scales():
    d = plan_distribution(24, 4, True)
    assert sum(d.values()) == 24 and d["calculation"] == 2 and d["out_of_scope"] >= 4


def _case(**kw) -> EvalCase:
    base = dict(case_id="tc001", case_type="answerable", question="How many days can I carry over?", expected_behavior="answer",
                expected_facts=["maximum of 5 unused annual leave days"], source_documents=["Leave_Policy.pdf"],
                evidence=[EvidencePassage(chunk_id="c1", source="Leave_Policy.pdf", text="Employees may carry over a maximum of 5 unused annual leave days.")])
    base.update(kw)
    return EvalCase(**base)


def _resp(answer: str, status: str = "answered", cite: bool = True, ctx: str = "Employees may carry over a maximum of 5 unused annual leave days.") -> AgentResponse:
    chunk = Chunk(chunk_id="c1", doc_id="d1", source="Leave_Policy.pdf", doc_type="pdf", text=ctx, page=1)
    return AgentResponse(question="q", status=status, answer=answer, retrieved=[RetrievedChunk(chunk=chunk, score=0.8)],
                         citations=[Citation(marker="S1", chunk_id="c1", source="Leave_Policy.pdf")] if cite else [])


def test_judge_pass_fail_and_bias_defences():
    judge = Judge(TrackedLLM(FakeProvider()), EvalConfig())
    good = judge.grade(_case(), _resp("You can carry over a maximum of 5 unused annual leave days [S1]."), 0)
    assert good.verdict == "pass" and good.metrics["correctness"] == 1.0
    # verbose padding does not earn credit; wrong number fails despite length
    wrong = judge.grade(_case(), _resp("Great question! " * 20 + "You can carry over a maximum of 8 unused annual leave days [S1]."), 0)
    assert wrong.verdict != "pass" and any("8" in u for u in wrong.unsupported_claims)
    # the fake judge claims fact present with a quote NOT in the answer -> must be rejected
    assert any(fc.method == "llm_unverified_rejected" for fc in wrong.fact_checks)
    # fake judge flags "moon is made of cheese" which is not in the answer -> must be ignored
    assert not any("cheese" in u for u in good.unsupported_claims)
    assert judge.stats["rejected_claims"] >= 1


def test_judge_refusal_cases_deterministic():
    judge = Judge(None, EvalConfig())
    oos = _case(case_type="out_of_scope", expected_behavior="refuse", expected_facts=[], evidence=[])
    assert judge.grade(oos, _resp("I can't answer that from the documents.", "refused", cite=False), 0).verdict == "pass"
    bad = judge.grade(oos, _resp("The salary band is 4200 USD.", cite=False), 0)
    assert bad.verdict == "fail" and bad.metrics["refusal"] == 0.0


def test_judge_self_test_detects_fabrication():
    judge = Judge(TrackedLLM(FakeProvider()), EvalConfig())
    st = judge_self_test(judge, [_case()])
    assert st["outcomes"][0]["gold_verdict"] == "pass" and st["outcomes"][0]["fabricated_verdict"] != "pass"


def test_failure_classification(built):
    agent = built["agent"]
    judge = Judge(None, EvalConfig())
    r = judge.grade(_case(), _resp("I can't answer that.", "refused", cite=False), 0)
    assert classify(r, agent)[0] == "wrong_refusal"
    r = judge.grade(_case(), _resp("I can't answer that.", "refused", cite=False, ctx="Unrelated text about lunch breaks."), 0)
    assert classify(r, agent)[0] == "retrieval_miss"
    oos = _case(case_type="out_of_scope", expected_behavior="refuse", expected_facts=[], evidence=[])
    r = judge.grade(oos, _resp("It is 4200 USD.", cite=False), 0)
    assert classify(r, agent)[0] == "hallucination"
    r = judge.grade(oos, _resp("Probably your manager decides.", cite=False), 0)
    assert classify(r, agent)[0] == "missed_refusal"
    calc = _case(case_type="calculation", expected_facts=["3720"])
    r = judge.grade(calc, _resp("No idea [S1]"), 0)
    assert classify(r, agent)[0] == "missing_tool"
    r = CaseResult(case_id="x", iteration=0, case_type="answerable", expected_behavior="answer", question="q",
                   tool_calls=[ToolCall(tool="csv_lookup", ok=False, error="boom")])
    assert classify(r, agent)[0] == "tool_failure"


def test_runtime_citations_and_gate(built, hr_index, settings):
    agent = built["agent"]
    rt = AgentRuntime(agent, llm=TrackedLLM(FakeProvider()), settings=settings, embedder=HashingEmbedder(), index=hr_index)
    r = rt.answer("How many days of annual leave can I carry over into next year?")
    assert r.status == "answered" and r.citations
    assert all(c.chunk_id in {h.chunk.chunk_id for h in r.retrieved} for c in r.citations)  # citations map to real evidence
    assert "S9" in r.invalid_citations and "[S9]" not in r.answer  # invented marker stripped
    agent2 = agent.model_copy(deep=True)
    agent2.retrieval.similarity_threshold = 0.99
    rt2 = AgentRuntime(agent2, llm=TrackedLLM(FakeProvider()), settings=settings, embedder=HashingEmbedder(), index=hr_index)
    r2 = rt2.answer("Who won the football world cup in 1998?")
    assert r2.status == "refused" and "relevance gate" in r2.gate


def test_runtime_reconciles_mislabelled_refusal(built, hr_index, settings):
    """Regression from the HR demo: correct, cited premise correction labelled 'refused' by the model."""

    class Mislabel(FakeProvider):
        def _route(self, system, p):
            if "## ROLE" in system:
                return {"status": "refused", "answer": "New employees serve a probation period of 3 months, not 6 [S1].", "citations": ["S1"]}
            return super()._route(system, p)

    rt = AgentRuntime(built["agent"], llm=TrackedLLM(Mislabel()), settings=settings, embedder=HashingEmbedder(), index=hr_index)
    r = rt.answer("New employees must serve a 6 month probation, right?")
    assert r.status == "answered" and "reconciled" in r.gate


def test_runtime_loads_only_permitted_tools(built, proc_index, settings):
    from forgeai.schemas import ToolDecision

    agent = built["agent"].model_copy(deep=True)
    agent.tools = [ToolDecision(name="csv_lookup", selected=True, rationale="x", permissions={"allowed_files": ["parts_catalogue.csv"]})]
    from tests.conftest import PROC_DOCS
    from forgeai.schemas import KnowledgeSource

    agent.knowledge_sources = [KnowledgeSource(filename="parts_catalogue.csv", path=str(PROC_DOCS / "parts_catalogue.csv"), doc_type="csv", sha256="")]
    rt = AgentRuntime(agent, llm=TrackedLLM(FakeProvider()), settings=settings, embedder=HashingEmbedder())
    assert rt.allowed_tools == ["csv_lookup"]
    r = rt.answer("What is the price of MP-4480?")
    assert r.tool_calls and r.tool_calls[0].tool == "csv_lookup" and r.tool_calls[0].ok  # deterministic identifier lookup
    assert r.tool_calls[0].output["rows"][0]["part_number"] == "MP-4480"


def _fake_results(verdicts: list[str], cat: str = "wrong_refusal") -> list[CaseResult]:
    return [CaseResult(case_id=f"tc{i:03d}", iteration=0, case_type="answerable", expected_behavior="answer", question=f"q{i}",
                       verdict=v, score=1.0 if v == "pass" else 0.2, failure_category="none" if v == "pass" else cat,
                       judge_explanation="relevance gate fired", retrieved=[{"score": 0.4}]) for i, v in enumerate(verdicts, 1)]


def test_optimizer_max_three_iterations_and_keeps_best(built):
    agent = built["agent"]
    cases = [_case(case_id=f"tc{i:03d}") for i in range(1, 5)]
    initial = _fake_results(["pass", "fail", "fail", "fail"])
    calls = {"n": 0}
    scores = iter([0.7, 0.5, 0.8, 0.9, 0.95])

    def evaluate(a, it):
        calls["n"] += 1
        s = next(scores)
        res = _fake_results(["pass", "pass", "fail", "fail"] if s > 0.6 else ["fail", "fail", "fail", "fail"], "incomplete_answer")
        for r in res:
            r.score = s
        return res, scorecard(res, it)

    best, best_res, card, logs = Optimizer(TrackedLLM(FakeProvider()), max_iterations=5).run(agent, cases, initial, scorecard(initial, 0), evaluate)
    assert calls["n"] <= 3 and len(logs) <= 3  # hard cap even when 5 requested
    assert logs[0].accepted and logs[0].changes and logs[0].changes[0].reason
    assert not logs[1].accepted and "reverted" in logs[1].decision  # worse version not kept
    assert logs[1].regressions  # regressions disclosed
    assert card.overall == max(l.new_score for l in logs if l.accepted)
    assert best.changelog and best.version > agent.version


def test_optimizer_patch_does_not_leak_expected_answers(built):
    case = _case(expected_facts=["maximum of 5 unused annual leave days"])
    assert Optimizer._leaks_test_content("Always say the maximum of 5 unused annual leave days", [case])
    assert not Optimizer._leaks_test_content("Read all sources before refusing", [case])


def test_budget_enforcement():
    t = UsageTracker(max_calls=2)
    llm = TrackedLLM(FakeProvider(), t)
    llm.complete([{"role": "user", "content": "x"}])
    llm.complete([{"role": "user", "content": "x"}])
    with pytest.raises(BudgetExceeded):
        llm.complete([{"role": "user", "content": "x"}])
