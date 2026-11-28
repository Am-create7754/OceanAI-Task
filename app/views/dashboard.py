from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui import data, theme

theme.header("Factory overview", "Dashboard", "Every number on this page is read from the run database - nothing is simulated.")

st.markdown(
    '<div class="fg-pipe">' + '<span class="arrow">&rarr;</span>'.join(
        f'<span class="step">{s}</span>' for s in ["Brief + documents", "Intake", "Groundability", "Requirements", "Agent generator",
                                                   "Eval generator", "Judge", "Critic-optimizer (max 3)", "Honest report", "Runtime"]
    ) + "</div>", unsafe_allow_html=True)
st.write("")

runs = data.runs()
if not runs:
    theme.empty("No factory runs yet. Open 'Create Agent' to build your first agent.")
    st.stop()

done = [r for r in runs if r["status"] == "completed"]
scores = [r["overall_score"] for r in done if r["overall_score"] is not None]
needs = [r for r in done if (r["overall_score"] or 0) < 0.7]
agents = data.db().list_agents()
theme.kpi_row([
    ("Factory runs", str(len(runs)), f"{len(done)} completed, {sum(r['status'].startswith('running') for r in runs)} running"),
    ("Agents created", str(len(agents)), "with a stored definition"),
    ("Average final score", theme.pct(sum(scores) / len(scores)) if scores else "-", "confirmation-run score"),
    ("Need improvement", str(len(needs)), "completed runs below 70%"),
])
st.write("")

left, right = st.columns([3, 2], gap="large")
with left:
    st.subheader("Recent factory runs")
    rows = []
    for r in runs[:15]:
        rows.append({
            "Run": r["run_id"], "Agent": r["agent_name"] or "-", "Status": r["status"], "Mode": r["mode"],
            "Initial": r["initial_score"], "Final": r["overall_score"], "Verdict": r["verdict"] or "-", "Created": (r["created_at"] or "")[:16].replace("T", " "),
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                 column_config={"Initial": st.column_config.ProgressColumn("Initial", format="percent", min_value=0, max_value=1),
                                "Final": st.column_config.ProgressColumn("Final", format="percent", min_value=0, max_value=1)})
with right:
    st.subheader("Initial vs final score")
    chart = [r for r in done if r["initial_score"] is not None][:8]
    if chart:
        labels = [(r["agent_name"] or r["run_id"])[:28] for r in chart]
        fig = go.Figure()
        fig.add_bar(name="Initial", x=labels, y=[r["initial_score"] for r in chart], marker=dict(color=theme.SERIES[0], cornerradius=4),
                    hovertemplate="%{x}<br>Initial: %{y:.1%}<extra></extra>")
        fig.add_bar(name="Final", x=labels, y=[r["overall_score"] for r in chart], marker=dict(color=theme.SERIES[1], cornerradius=4),
                    hovertemplate="%{x}<br>Final: %{y:.1%}<extra></extra>")
        fig.update_yaxes(tickformat=".0%", range=[0, 1])
        st.plotly_chart(theme.style_fig(fig, 300), use_container_width=True)
    else:
        theme.empty("Scores appear once a run completes.")

st.subheader("Agent registry")
if agents:
    st.dataframe(pd.DataFrame([{
        "Agent ID": a["agent_id"], "Name": a["name"], "Version": a["version"], "Tools": a["tools"] or "none",
        "Score": a["score"], "Run": a["run_id"], "Definition": a["definition_path"]} for a in agents]),
        hide_index=True, use_container_width=True,
        column_config={"Score": st.column_config.ProgressColumn("Score", format="percent", min_value=0, max_value=1)})
else:
    theme.empty("No agents generated yet.")
