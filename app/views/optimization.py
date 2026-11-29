from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui import data, theme

theme.header("Critic-optimizer", "Optimization History", "Each iteration: diagnose -> one or two targeted changes -> full re-evaluation -> keep only if the score improves.")
run = data.select_run()
if run is None:
    theme.empty("No runs yet.")
    st.stop()
summary = data.read_json(run, "optimization/summary.json")
diag = data.read_json(run, "optimization/initial_diagnosis.json")
if not summary:
    theme.empty("Optimization has not run for this run yet.")
    if diag:
        st.json(diag)
    st.stop()

iters = summary["iterations"]
init = summary["initial_score"]
accepted_n = sum(i["accepted"] for i in iters)
regress_n = sum(len(i["regressions"]) for i in iters)
gain = summary["best_score"] - init
with st.container(key="focus_opt"):
    theme.focus_head("Did self-improvement help?",
                     "After the first test, ForgeAI diagnoses why answers failed, makes one or two small targeted fixes, and re-runs every test. "
                     "A fix is kept only if the score really goes up - otherwise the better version is kept and the attempt is reported.")
    o1, o2, o3 = st.columns(3, gap="large")
    o1.markdown(theme.big_stat("Score", f"{init * 100:.1f}% → {summary['best_score'] * 100:.1f}%",
                               (f"+{gain * 100:.1f} pts kept" if gain > 0.0005 else "first version kept - no fix beat it")), unsafe_allow_html=True)
    o2.markdown(theme.big_stat("Fix attempts", f"{len(iters)} of max 3", f"{accepted_n} accepted &middot; {len(iters) - accepted_n} rejected"),
                unsafe_allow_html=True)
    o3.markdown(theme.big_stat("New failures caused", str(regress_n), "cases that passed before and failed after (always disclosed)"),
                unsafe_allow_html=True)
    xs, ys, colors, texts = ["Initial"], [init], [theme.SERIES[0]], ["start"]
    for i in iters:
        if i.get("new_score") is None:
            continue
        xs.append(f"Iter {i['iteration']}")
        ys.append(i["new_score"])
        texts.append("accepted" if i["accepted"] else "reverted")
    fig = go.Figure()
    fig.add_scatter(x=xs, y=ys, mode="lines+markers+text", line=dict(color=theme.SERIES[0], width=2),
                    marker=dict(size=10, color=[theme.STATUS["good"] if t == "accepted" else theme.STATUS["bad"] if t == "reverted" else theme.SERIES[0] for t in texts],
                                line=dict(color=theme.SURFACE, width=2)),
                    text=texts, textposition="top center", textfont=dict(color=theme.MUTED, size=11), hovertemplate="%{x}: %{y:.1%} (%{text})<extra></extra>", name="Overall score")
    fig.update_yaxes(tickformat=".0%", range=[0, 1.05])
    fig.update_layout(title="Overall score per evaluation round (reverted rounds do not replace the best version)")
    st.plotly_chart(theme.style_fig(fig, 300, legend=False), use_container_width=True)

if diag:
    with st.expander("Initial failure diagnosis"):
        st.dataframe(pd.DataFrame(diag["failures"]), hide_index=True, use_container_width=True)

for i in iters:
    status = "completed" if i["accepted"] else ("failed" if i.get("new_score") is not None else "skipped")
    with st.container(border=True):
        a, b = st.columns([4, 2])
        a.markdown(f"### Iteration {i['iteration']}")
        b.markdown(f"<div style='text-align:right;margin-top:12px'>{theme.pill(status, 'Accepted' if i['accepted'] else ('Reverted' if i.get('new_score') is not None else 'Stopped'))}</div>", unsafe_allow_html=True)
        c1, c2, c3 = st.columns(3)
        c1.metric("Score before", theme.pct(i["previous_score"]))
        c2.metric("Score after", theme.pct(i.get("new_score")), f"{(i.get('score_delta') or 0) * 100:+.1f} pts" if i.get("score_delta") is not None else None)
        c3.metric("Failures targeted", len(set(i["targeted_cases"])))
        st.markdown(f"**Failure categories before:** {i['failure_categories']}")
        st.markdown(f"**Root cause:** {i['root_cause'] or '-'}")
        if i["changes"]:
            st.markdown("**Changes applied**")
            st.dataframe(pd.DataFrame([{"target": c["target"], "before": str(c["before"])[:120], "after": str(c["after"])[:160], "reason": c["reason"]} for c in i["changes"]]),
                         hide_index=True, use_container_width=True)
        st.markdown(f"**Fixed:** {', '.join(i['fixed_cases']) or 'none'}  \n**Regressions:** {', '.join(i['regressions']) or 'none'}")
        st.caption(i["decision"])
