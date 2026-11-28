from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui import data, theme

theme.header("Welcome", "ForgeAI - the agent that builds agents",
             "You describe an assistant in a few sentences and give it some documents. ForgeAI builds it, tests it like a QA engineer, improves it, and tells you honestly how good it is.")

with st.container(border=True):
    st.markdown("### 👋 Start here - a 3-minute tour")
    st.markdown(
        "Thanks for taking a look! You don't need to set anything up. A few assistants have **already been built** "
        "by ForgeAI, so you can see results straight away. Pick whichever step you have time for:"
    )
    t1, t2, t3 = st.columns(3, gap="medium")
    with t1:
        st.markdown("**1. See what was built** *(1 min)*")
        st.markdown(
            "Open **Reports & Artifacts** and read a final report. It shows the score, what still fails and why. "
            "Nothing is hidden - a 90% that explains its 10% beats a fake 100%."
        )
        st.page_link("views/artifacts.py", label="Open a final report", icon=":material/description:")
    with t2:
        st.markdown("**2. Chat with a ready agent** *(1 min)*")
        st.markdown(
            "Open **Agent Playground**, pick an agent and click one of the suggested questions. Every answer shows "
            "its sources. Try asking something the documents don't cover - it should politely refuse."
        )
        st.page_link("views/playground.py", label="Chat with an agent", icon=":material/forum:")
    with t3:
        st.markdown("**3. Build your own** *(about 10-15 min)*")
        st.markdown(
            "Open **Create Agent**, click **Use this sample** (no upload needed) or write your own brief and upload "
            "files, then press **Build my agent** and watch every step on the Run Monitor."
        )
        st.page_link("views/create.py", label="Build an agent", icon=":material/add_circle:")
    with st.expander("What is ForgeAI doing behind the scenes? (plain-English version)"):
        st.markdown(
            "1. **Reads your brief and documents** and writes down exactly what the assistant must answer and refuse.\n"
            "2. **Checks the documents can really support it.** If you ask for something the documents don't contain "
            "(like salary bands or live stock levels), it flags it and makes the assistant refuse instead of making things up.\n"
            "3. **Builds the assistant**: its instructions, how it searches the documents, and only the tools it really needs "
            "(for example a calculator for a parts catalogue, but none for an HR assistant).\n"
            "4. **Writes its own exam** - 20+ test questions taken from the documents, including tricky ones - and double-checks every expected answer against the source.\n"
            "5. **Grades the assistant** with automatic checks plus a second AI model, then **fixes the weak spots** (up to 3 rounds) and keeps a change only if the score really improves.\n"
            "6. **Writes an honest report**: the score, what still fails, and why.\n\n"
            "Everything it produces is saved and can be downloaded. The two demo assistants: an **HR policy helper** "
            "(4 policy PDFs) and a **ship spare-parts buying helper** (a parts catalogue spreadsheet plus 2 PDFs)."
        )
st.write("")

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
