"""Agent Playground: chat with any generated agent through the generic runtime."""
from __future__ import annotations

import html
import uuid
from pathlib import Path

import streamlit as st

from forgeai.agent.runtime import AgentRuntime
from forgeai.config import ROOT_DIR, get_settings
from ui import data, theme

theme.header("Chat", "Chat with an agent", "Pick an agent ForgeAI built and ask it anything about its documents. Every answer shows where it came from.")
agents = data.db().list_agents()
if not agents:
    theme.empty("No agents yet.")
    st.stop()
ids = [a["agent_id"] for a in agents]
active = st.session_state.get("active_run")
default = next((i for i, a in enumerate(agents) if a["run_id"] == active), next((i for i, a in enumerate(agents) if a["run_id"] == "run_demo_procurement"), 0))


def _label(i: str) -> str:
    a = next(x for x in agents if x["agent_id"] == i)
    score = f" - {a['score'] * 100:.0f}%" if a.get("score") is not None else ""
    return f"{a['name']}{score}"


aid = st.segmented_control("Agent", ids, default=ids[default], format_func=_label, key="agent_pick", label_visibility="collapsed") or ids[default]
st.session_state["active_run"] = next(a["run_id"] for a in agents if a["agent_id"] == aid)
meta = next(a for a in agents if a["agent_id"] == aid)
path = Path(meta["definition_path"])
path = path if path.is_absolute() else ROOT_DIR / path


@st.cache_resource(show_spinner="Loading agent and knowledge index...")
def load_runtime(p: str, mtime: float) -> AgentRuntime:
    return AgentRuntime.from_file(Path(p), settings=get_settings())


try:
    rt = load_runtime(str(path), path.stat().st_mtime)
except Exception as exc:
    st.error(f"Could not load agent: {exc}")
    st.stop()
for w in rt.load_warnings:
    st.warning(w)
st.markdown(
    f'<div class="fg-showing"><b>{html.escape(rt.agent.name)}</b> &middot; {html.escape(rt.agent.description[:160])}<br>'
    f'<span style="color:{theme.MUTED}">Knows: {", ".join(k.filename for k in rt.agent.knowledge_sources)} &middot; '
    f'tools: {", ".join(rt.allowed_tools) or "none"} &middot; model: {html.escape(rt.llm.model)}</span></div>',
    unsafe_allow_html=True,
)
if rt.substitutions:
    with st.expander("Note: this agent is running on the server's cloud models"):
        st.caption("It was built with local models that aren't available on this server, so it runs with the server's models instead. "
                   "Its instructions, documents and tools are unchanged. Details: " + "; ".join(rt.substitutions))

# Suggested questions come from this agent's own generated test set (not hand-written): 3 it should answer, 1 it should refuse.
run_row = data.db().get_run(meta["run_id"]) if meta.get("run_id") else None
test_set = (data.read_json(run_row, "evaluations/generated_test_set.json") if run_row else None) or []
calc = [c["question"] for c in test_set if c["case_type"] == "calculation"]
answerable = [c["question"] for c in test_set if c["case_type"] in ("answerable", "multi_doc")]
refusable = [c["question"] for c in test_set if c["case_type"] == "out_of_scope"]
picks = list(dict.fromkeys(calc[:1] + answerable[:3]))[:3] + refusable[:1] if answerable else []
st.markdown(
    """<style>
[data-testid="stChatInput"] { border: 1px solid rgba(56,189,248,.55) !important; border-radius: 14px !important;
    box-shadow: 0 0 0 4px rgba(56,189,248,.08), 0 8px 30px rgba(0,0,0,.35) !important; }
[data-testid="stChatInput"] textarea { font-size: 1rem !important; }
.st-key-focus_chat div.stButton > button { text-align: left; min-height: 64px; white-space: normal; line-height: 1.35;
    background: rgba(15,24,48,.85); border: 1px solid #22355c; }
.st-key-focus_chat div.stButton > button:hover { border-color: #38bdf8; }
</style>""",
    unsafe_allow_html=True,
)
if picks:
    with st.container(key="focus_chat"):
        theme.focus_head("Try a question", "Click one to ask it, or type your own in the box at the bottom. "
                         "The last one is something the documents don't cover - watch it refuse politely.")
        qcols = st.columns(len(picks))
        for n, (qc, q) in enumerate(zip(qcols, picks)):
            label = ("🚫 " if n == len(picks) - 1 and refusable else "💬 ") + q[:95] + ("..." if len(q) > 95 else "")
            if qc.button(label, key=f"sugg_{aid}_{n}", use_container_width=True):
                st.session_state["pending_q"] = q
    st.write("")

key = f"chat_{aid}"
st.session_state.setdefault(key, [])
st.session_state.setdefault(f"sess_{aid}", uuid.uuid4().hex[:8])
if st.session_state[key] and st.button("Clear conversation", icon=":material/delete_sweep:"):
    st.session_state[key] = []
    st.rerun()


def render_details(resp: dict) -> None:
    if resp.get("citations"):
        for c in resp["citations"]:
            st.markdown(f'<div class="fg-cite"><b>[{c["marker"]}]</b> {html.escape(c["source"])}{" p." + str(c["page"]) if c.get("page") else ""}'
                        f'{" - " + html.escape(c["section"]) if c.get("section") else ""}<br><span style="color:{theme.MUTED}">{html.escape(c["snippet"][:220])}</span></div>', unsafe_allow_html=True)
    with st.expander("How it answered: passages it read, tools it used, safety checks"):
        if resp.get("gate"):
            st.info(resp["gate"])
        if resp.get("invalid_citations"):
            st.warning(f"Model cited markers that do not exist (stripped): {resp['invalid_citations']}")
        for t in resp.get("tool_calls", []):
            st.markdown(f"**Tool** `{t['tool']}` args `{t['args']}` -> {'ok' if t['ok'] else 'error: ' + t['error']}")
            if t.get("output"):
                st.json(t["output"], expanded=False)
        for x in resp.get("retrieved", []):
            ch = x["chunk"]
            st.markdown(f'<div class="fg-cite"><b>{html.escape(ch["source"])}</b>{" p." + str(ch["page"]) if ch.get("page") else ""} · cosine {x["score"]:.3f} · bm25 {x["lexical_score"]:.2f} · <span class="mono">{ch["chunk_id"]}</span><br>{html.escape(ch["text"][:400])}</div>', unsafe_allow_html=True)
        st.caption(f"latency {resp.get('latency_s', 0):.1f}s")


if not st.session_state[key]:
    theme.empty("Ask a question below, or click one of the suggestions above. Answers take a few seconds.")
for m in st.session_state[key]:
    with st.chat_message(m["role"]):
        if m["role"] == "assistant":
            st.markdown(theme.pill(m["resp"]["status"]), unsafe_allow_html=True)
        st.markdown(m["content"])
        if m["role"] == "assistant":
            render_details(m["resp"])

if prompt := (st.chat_input("Ask the agent anything about its documents...") or st.session_state.get("pending_q")):
    with st.chat_message("user"):
        st.markdown(prompt)
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state[key]]
    with st.chat_message("assistant"):
        with st.spinner("Searching the documents and writing an answer..."):
            resp = rt.answer(prompt, history).model_dump(mode="json")
        st.markdown(theme.pill(resp["status"]), unsafe_allow_html=True)
        st.markdown(resp["answer"])
        render_details(resp)
    st.session_state[key] += [{"role": "user", "content": prompt}, {"role": "assistant", "content": resp["answer"], "resp": resp}]
    st.session_state.pop("pending_q", None)  # cleared only after the answer is stored, so an interrupted run retries
    sid = st.session_state[f"sess_{aid}"]
    data.db().add_message(aid, sid, "user", prompt)
    data.db().add_message(aid, sid, "assistant", resp["answer"], {k: resp[k] for k in ("status", "citations", "tool_calls", "gate")})
