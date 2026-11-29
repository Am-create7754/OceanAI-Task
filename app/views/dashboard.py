"""Home: what ForgeAI is, the agents it already built (one click to chat or read the report), and how to try it."""
from __future__ import annotations

import html
import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui import data, theme

# ---------------------------------------------------------------- hero
st.markdown(
    """
<div class="fg-hero">
  <div class="fg-eyebrow">OceanAI assignment &middot; the agent that builds agents</div>
  <h1>ForgeAI</h1>
  <div class="lead">Write a few sentences about the assistant you need and give it some documents.
  ForgeAI <b>builds</b> the assistant, <b>tests</b> it like a QA engineer, <b>improves</b> it, and
  <b>tells you honestly</b> how good it is.</div>
  <div class="fg-chips">
    <span class="fg-chip"><b>Small open models</b> &middot; runs on 3B models or free Groq</span>
    <span class="fg-chip"><b>Checks its own work</b> &middot; every claim verified against the documents</span>
    <span class="fg-chip"><b>Honest reports</b> &middot; never claims 100%</span>
  </div>
</div>
""",
    unsafe_allow_html=True,
)
b1, b2, b3, _ = st.columns([1.2, 1, 1, 2.2])
b1.page_link("views/playground.py", label="Chat with a ready agent", icon=":material/forum:")
b2.page_link("views/create.py", label="Build your own", icon=":material/add_circle:")
b3.page_link("views/artifacts.py", label="Read a report", icon=":material/description:")
st.write("")

runs = data.runs()
if not runs:
    theme.empty("No agents built yet. Open 'Build an agent' to create your first one.")
    st.stop()

done = [r for r in runs if r["status"] == "completed"]
scores = [r["overall_score"] for r in done if r["overall_score"] is not None]
gains = [r["overall_score"] - r["initial_score"] for r in done if r["overall_score"] is not None and r["initial_score"] is not None]
agents = data.db().list_agents()
theme.kpi_row([
    ("Agents built", str(len(agents)), f"{len(done)} complete factory runs"),
    ("Average final score", theme.pct(sum(scores) / len(scores)) if scores else "-", "measured on generated test sets"),
    ("Best improvement", f"+{max(gains) * 100:.1f} pts" if gains else "-", "from the critic-optimizer loop"),
    ("Test cases written", str(sum(len(data.read_json(r, "evaluations/generated_test_set.json") or []) for r in done)), "all generated from the documents"),
])
st.write("")

# ---------------------------------------------------------------- agent cards
st.markdown("### Agents ForgeAI has built")
st.caption("Each one was built end to end by the same factory - nothing is hand-written per demo. Open one to chat with it or read its report.")


def _docs_label(run_id: str) -> str:
    docs = data.db().query("SELECT doc_type FROM documents WHERE run_id=? AND status IN ('ok','warning')", (run_id,))
    counts: dict[str, int] = {}
    for d in docs:
        counts[d["doc_type"].upper()] = counts.get(d["doc_type"].upper(), 0) + 1
    return " + ".join(f"{n} {k}{'s' if n > 1 else ''}" for k, n in sorted(counts.items())) or "documents"


order = {"run_demo_procurement": 0, "run_demo_hr_policy": 1}
cards = sorted([r for r in done if r.get("agent_id")], key=lambda r: (order.get(r["run_id"], 2), r["created_at"] or ""))
cols = st.columns(min(3, max(1, len(cards))), gap="medium")
for i, r in enumerate(cards):
    agent = next((a for a in agents if a["agent_id"] == r["agent_id"]), None)
    tools = (agent or {}).get("tools") or ""
    model = (json.loads(r["settings_json"] or "{}").get("llm", "") or "").split(":", 1)[-1]
    score, init = r["overall_score"] or 0, r["initial_score"]
    if init is None:
        delta = ""
    elif abs(score - init) < 0.001:
        delta = "first version kept - no fix beat it"
    else:
        delta = f"{(score - init) * 100:+.1f} pts after self-improvement"
    tags = [_docs_label(r["run_id"])] + ([f"tools: {tools.replace(',', ', ')}"] if tools else ["no tools needed"]) + ([model] if model else [])
    brief = html.escape((r["brief"] or "").strip())
    with cols[i % len(cols)]:
        st.markdown(
            f"""<div class="fg-agent">
  <div class="top"><div><div class="name">{html.escape(r['agent_name'] or 'Agent')}</div>
  <div class="kind">{'Demo' if r['run_id'].startswith('run_demo') else 'Built from a new brief'}</div></div>
  {theme.pill('completed', (r['verdict'] or 'done').title())}</div>
  <div class="score">{score * 100:.1f}%<span class="delta">{delta}</span></div>
  <div class="fg-bar"><span style="width:{score * 100:.0f}%"></span></div>
  <div class="brief">{brief}</div>
  <div class="tags">{''.join(f'<span class="fg-tag">{html.escape(t)}</span>' for t in tags)}</div>
</div>""",
            unsafe_allow_html=True,
        )
        c1, c2 = st.columns(2)
        if c1.button("Chat with it", key=f"chat_{r['run_id']}", type="primary", use_container_width=True):
            st.session_state["active_run"] = r["run_id"]
            st.switch_page("views/playground.py")
        if c2.button("Read report", key=f"rep_{r['run_id']}", use_container_width=True):
            st.session_state["active_run"] = r["run_id"]
            st.switch_page("views/artifacts.py")
        st.write("")

# ---------------------------------------------------------------- 3-minute tour
st.markdown("### New here? A 3-minute tour")
s1, s2, s3 = st.columns(3, gap="medium")
for col, n, title, t, body in (
    (s1, 1, "Chat with a ready agent", "1 min",
     "Click <b>Chat with it</b> on an agent above, then click a suggested question. Every answer shows its sources. "
     "The last suggestion is something the documents don't cover - watch it politely refuse."),
    (s2, 2, "Read an honest report", "1 min",
     "Click <b>Read report</b>. You'll see the score, what still fails and why, and the limitations. "
     "A 90% that explains its 10% beats a fake 100%."),
    (s3, 3, "Build your own", "10-15 min",
     "Open <b>Build an agent</b>, describe the assistant you want and upload its documents (no files handy? try a ready-made example at the bottom), then press <b>Build my agent</b>. "
     "Each step lights up on the Run Monitor as it finishes."),
):
    col.markdown(f'<div class="fg-step"><span class="num">{n}</span><span class="t">{title}</span><span class="time">{t}</span><p>{body}</p></div>',
                 unsafe_allow_html=True)
st.write("")

# ---------------------------------------------------------------- how it works
st.markdown("### How ForgeAI works")
steps = [
    ("Understand", "Turns the brief into requirements: what to answer, what to refuse"),
    ("Check", "Verifies the documents really support each topic"),
    ("Build", "Writes the agent: instructions, search settings, only the tools it needs"),
    ("Test", "Writes 20+ test questions from the documents, incl. tricky ones"),
    ("Grade", "Automatic checks plus a second AI model as judge"),
    ("Improve", "Targeted fixes, up to 3 rounds; keeps only real gains"),
    ("Report", "Score, remaining failures and limitations"),
]
st.markdown('<div class="fg-flow">' + "".join(
    f'<div class="s"><div class="n">STEP {i}</div><div class="l">{l}</div><div class="d">{d}</div></div>' for i, (l, d) in enumerate(steps, 1)
) + "</div>", unsafe_allow_html=True)
with st.expander("Why can it be trusted when it uses small, imperfect models?"):
    st.markdown(
        "- **Evidence must be real.** When the model says a topic is covered, its quote must exist in the documents *and* be about that topic - "
        "the HR run caught the model calling *salary bands* \"supported\" because a pension sentence contained the word *salary*.\n"
        "- **Tests can't be made up.** Every expected answer in the generated test set is checked word-for-word against its source passage.\n"
        "- **The judge is checked too.** It must quote the answer it grades; a judge claim that can't be found in the answer is thrown away.\n"
        "- **Citations are real.** The agent's source markers are mapped to the exact passages it was given; invented ones are removed.\n"
        "- **Improvements must be earned.** A change is kept only if the whole test set scores higher, and any case that got worse is reported."
    )
st.write("")

# ---------------------------------------------------------------- details
with st.expander("All factory runs - details and score chart"):
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.dataframe(pd.DataFrame([{
            "Agent": r["agent_name"] or "-", "Status": r["status"], "First test": r["initial_score"], "Final": r["overall_score"],
            "Verdict": r["verdict"] or "-", "Run": r["run_id"], "Created": (r["created_at"] or "")[:16].replace("T", " "),
        } for r in runs[:15]]), hide_index=True, use_container_width=True,
            column_config={"First test": st.column_config.ProgressColumn("First test", format="percent", min_value=0, max_value=1),
                           "Final": st.column_config.ProgressColumn("Final", format="percent", min_value=0, max_value=1)})
    with right:
        chart = [r for r in done if r["initial_score"] is not None][:8]
        if chart:
            labels = [(r["agent_name"] or r["run_id"])[:28] for r in chart]
            fig = go.Figure()
            fig.add_bar(name="First test", x=labels, y=[r["initial_score"] for r in chart], marker=dict(color=theme.SERIES[0], cornerradius=4),
                        hovertemplate="%{x}<br>First test: %{y:.1%}<extra></extra>")
            fig.add_bar(name="Final", x=labels, y=[r["overall_score"] for r in chart], marker=dict(color=theme.SERIES[1], cornerradius=4),
                        hovertemplate="%{x}<br>Final: %{y:.1%}<extra></extra>")
            fig.update_yaxes(tickformat=".0%", range=[0, 1])
            st.plotly_chart(theme.style_fig(fig, 280), use_container_width=True)
