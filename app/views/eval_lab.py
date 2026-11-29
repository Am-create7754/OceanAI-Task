from __future__ import annotations

import html
import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from forgeai.factory.report import METRIC_LABELS
from forgeai.factory.scoring import scorecard
from forgeai.schemas import CaseResult
from ui import data, theme

theme.header("Evidence", "Evaluation Lab", "Auto-generated test cases, per-case judge evidence, and metric scores per iteration.")
run = data.select_run()
if run is None:
    theme.empty("No runs yet.")
    st.stop()

rows = data.db().query("SELECT iteration, json FROM eval_results WHERE run_id=? ORDER BY iteration, case_id", (run["run_id"],))
if not rows:
    cases = data.read_json(run, "evaluations/generated_test_set.json")
    if cases:
        st.info("Test set generated; evaluation has not finished yet.")
        st.dataframe(pd.DataFrame([{"id": c["case_id"], "type": c["case_type"], "question": c["question"], "expected": c["expected_behavior"]} for c in cases]), hide_index=True, use_container_width=True)
    else:
        theme.empty("No evaluation results for this run yet.")
    st.stop()

by_iter: dict[int, list[CaseResult]] = {}
for r in rows:
    by_iter.setdefault(r["iteration"], []).append(CaseResult.model_validate_json(r["json"]))
label = {0: "Initial", 99: "Final (confirmation)"}
iters = sorted(by_iter)
names = [label.get(i, f"Iteration {i}") for i in iters]
pick = st.segmented_control("Evaluation round", names, default=names[-1])
it = iters[names.index(pick)] if pick else iters[-1]
results = by_iter[it]
card = scorecard(results, it)
base = scorecard(by_iter[iters[0]], iters[0])

types = sorted({r.case_type.replace("_", " ") for r in results})
with st.container(key="focus_eval"):
    theme.focus_head("How well did the agent do on its own exam?",
                     f"ForgeAI wrote {card.total} test questions from the documents ({', '.join(types)}), "
                     "had the agent answer them, and graded every answer against the source text.")
    e1, e2, e3, e4 = st.columns(4, gap="large")
    e1.markdown(theme.big_stat("Overall score", theme.pct(card.overall),
                               f"{(card.overall - base.overall) * 100:+.1f} pts vs first test" if it != iters[0] else "weighted across 6 checks"),
                unsafe_allow_html=True)
    e2.markdown(theme.big_stat("Questions passed", f"{card.passed}/{card.total}", f"{card.partial} partial &middot; {card.failed} failed"),
                unsafe_allow_html=True)
    e3.markdown(theme.big_stat("Refused correctly", f"{card.refused_correctly}", f"{card.missed_refusals} missed &middot; {card.refused_incorrectly} refused wrongly"),
                unsafe_allow_html=True)
    e4.markdown(theme.big_stat("Real citations", theme.pct(card.metrics.get("citation")), "sources mapped to the passages it read"),
                unsafe_allow_html=True)
    st.caption("Click any question in the table below to see the expected answer, the agent's answer, the evidence, and the judge's reasoning.")
st.write("")
c1, c2 = st.columns([3, 2], gap="large")
with c1:
    keys = list(METRIC_LABELS)
    fig = go.Figure()
    if it != iters[0]:
        fig.add_bar(name="Initial", y=[METRIC_LABELS[k] for k in keys], x=[base.metrics.get(k) or 0 for k in keys], orientation="h",
                    marker=dict(color=theme.SERIES[0], cornerradius=4), hovertemplate="%{y}: %{x:.1%}<extra>Initial</extra>")
    fig.add_bar(name=pick or "Selected", y=[METRIC_LABELS[k] for k in keys], x=[card.metrics.get(k) or 0 for k in keys], orientation="h",
                marker=dict(color=theme.SERIES[1] if it != iters[0] else theme.SERIES[0], cornerradius=4), hovertemplate="%{y}: %{x:.1%}<extra>" + (pick or "") + "</extra>")
    fig.update_xaxes(tickformat=".0%", range=[0, 1])
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(title="Metric scorecard", barmode="group")
    st.plotly_chart(theme.style_fig(fig, 330, legend=it != iters[0]), use_container_width=True)
with c2:
    cats = card.failure_categories
    if cats:
        items = sorted(cats.items(), key=lambda kv: kv[1])
        fig2 = go.Figure(go.Bar(x=[v for _, v in items], y=[k.replace("_", " ") for k, _ in items], orientation="h",
                                marker=dict(color=theme.SERIES[0], cornerradius=4), text=[v for _, v in items], textposition="outside",
                                hovertemplate="%{y}: %{x} case(s)<extra></extra>"))
        fig2.update_layout(title="Failure categories")
        st.plotly_chart(theme.style_fig(fig2, 330, legend=False), use_container_width=True)
    else:
        theme.empty("No failures in this round.")

st.subheader("Test cases")
f1, f2, f3 = st.columns(3)
types = sorted({r.case_type for r in results})
tsel = f1.multiselect("Case type", types, default=types)
vsel = f2.multiselect("Verdict", ["pass", "partial", "fail"], default=["pass", "partial", "fail"])
q = f3.text_input("Search question")
view = [r for r in results if r.case_type in tsel and r.verdict in vsel and q.lower() in r.question.lower()]
df = pd.DataFrame([{
    "case": r.case_id, "type": r.case_type, "verdict": r.verdict, "score": r.score, "status": r.status,
    "failure": r.failure_category if r.failure_category != "none" else "", "question": r.question,
} for r in view])
sel = st.dataframe(df, hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-row", key=f"cases_{it}",
                   column_config={"score": st.column_config.ProgressColumn("score", format="percent", min_value=0, max_value=1)})
st.download_button("Download results (JSON)", json.dumps([r.model_dump(mode="json") for r in results], indent=2), file_name=f"{run['run_id']}_results_{it}.json")

picked = sel.selection.rows[0] if sel and sel.selection and sel.selection.rows else None
if picked is None:
    st.caption("Select a row to inspect the case.")
    st.stop()
r = view[picked]
case = next((c for c in data.read_json(run, "evaluations/generated_test_set.json") or [] if c["case_id"] == r.case_id), {})
st.divider()
st.markdown(f"### {r.case_id} &nbsp; {theme.pill(r.verdict)} &nbsp; <span style='color:{theme.MUTED};font-size:.9rem'>{r.case_type} · expected: {r.expected_behavior}</span>", unsafe_allow_html=True)
st.markdown(f'<div class="fg-quote">{html.escape(r.question)}</div>', unsafe_allow_html=True)
a, b = st.columns(2, gap="large")
with a:
    st.markdown("**Expected answer**")
    st.write(r.expected_answer or "-")
    st.markdown("**Expected facts** (verified verbatim in the source when the case was generated)")
    for fc in r.fact_checks or [{"fact": f, "present": None, "method": "", "quote": ""} for f in r.expected_facts]:
        fc = fc if isinstance(fc, dict) else fc.model_dump()
        mark = "found" if fc["present"] else ("missing" if fc["present"] is False else "")
        st.markdown(f"- {fc['fact']}  \n  <span style='color:{theme.MUTED};font-size:.8rem'>{mark} · {fc['method']}{' · quote: ' + html.escape(fc['quote'][:120]) if fc.get('quote') else ''}</span>", unsafe_allow_html=True)
    if case.get("false_premise"):
        st.markdown(f"**False premise planted:** {case['false_premise']}")
    st.markdown("**Metric scores**")
    st.dataframe(pd.DataFrame([{"metric": METRIC_LABELS.get(k, k), "score": v} for k, v in r.metrics.items()]), hide_index=True, use_container_width=True,
                 column_config={"score": st.column_config.ProgressColumn("score", format="percent", min_value=0, max_value=1)})
with b:
    st.markdown(f"**Actual answer** &nbsp; {theme.pill(r.status)}", unsafe_allow_html=True)
    st.write(r.answer)
    if r.citations:
        st.markdown("**Citations**")
        for c in r.citations:
            st.markdown(f'<div class="fg-cite"><b>[{c.marker}]</b> {html.escape(c.source)}{" p." + str(c.page) if c.page else ""}{" - " + html.escape(c.section or "") if c.section else ""}</div>', unsafe_allow_html=True)
    st.markdown("**Judge explanation**")
    st.write(r.judge_explanation or "-")
    if r.failure_category != "none":
        st.markdown(f"**Failure category:** `{r.failure_category}` - {r.failure_detail}")
    if r.unsupported_claims:
        st.markdown("**Unsupported claims (verified to appear in the answer)**\n" + "\n".join(f"- {u}" for u in r.unsupported_claims))
with st.expander(f"Retrieved evidence ({len(r.retrieved)} chunks)"):
    for x in r.retrieved:
        st.markdown(f'<div class="fg-cite"><b>{html.escape(x["source"])}</b>{" p." + str(x["page"]) if x.get("page") else ""} · score {x["score"]:.3f} · <span class="mono">{x["chunk_id"]}</span><br>{html.escape(x["text"][:500])}</div>', unsafe_allow_html=True)
if r.tool_calls:
    with st.expander("Tool calls"):
        st.json([t.model_dump() for t in r.tool_calls])
if r.judge_raw:
    with st.expander("Raw judge output"):
        st.code(r.judge_raw, language="json")
