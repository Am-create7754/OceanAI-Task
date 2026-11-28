"""Agent Playground: chat with any generated agent through the generic runtime."""
from __future__ import annotations

import html
import uuid
from pathlib import Path

import streamlit as st

from forgeai.agent.runtime import AgentRuntime
from forgeai.config import ROOT_DIR, get_settings
from ui import data, theme

theme.header("Runtime", "Agent Playground", "The same generic runtime the evaluations use: retrieval, authorised tools, relevance gate, grounded answer, real citations.")
agents = data.db().list_agents()
if not agents:
    theme.empty("No agents yet.")
    st.stop()
ids = [a["agent_id"] for a in agents]
active = st.session_state.get("active_run")
default = next((i for i, a in enumerate(agents) if a["run_id"] == active), 0)
aid = st.sidebar.selectbox("Agent", ids, index=default, format_func=lambda i: next(f"{a['name']} ({i}, v{a['version']})" for a in agents if a["agent_id"] == i))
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
st.caption(f"**{rt.agent.name}** · tools: {', '.join(rt.allowed_tools) or 'none'} · top-k {rt.agent.retrieval.top_k} · gate {rt.agent.retrieval.similarity_threshold:.3f} · model {rt.agent.generation.model}")

key = f"chat_{aid}"
st.session_state.setdefault(key, [])
st.session_state.setdefault(f"sess_{aid}", uuid.uuid4().hex[:8])
if st.sidebar.button("Clear conversation"):
    st.session_state[key] = []


def render_details(resp: dict) -> None:
    if resp.get("citations"):
        for c in resp["citations"]:
            st.markdown(f'<div class="fg-cite"><b>[{c["marker"]}]</b> {html.escape(c["source"])}{" p." + str(c["page"]) if c.get("page") else ""}'
                        f'{" - " + html.escape(c["section"]) if c.get("section") else ""}<br><span style="color:{theme.MUTED}">{html.escape(c["snippet"][:220])}</span></div>', unsafe_allow_html=True)
    with st.expander("Debug: retrieval, tools, gate"):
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


for m in st.session_state[key]:
    with st.chat_message(m["role"]):
        if m["role"] == "assistant":
            st.markdown(theme.pill(m["resp"]["status"]), unsafe_allow_html=True)
        st.markdown(m["content"])
        if m["role"] == "assistant":
            render_details(m["resp"])

if prompt := st.chat_input("Ask the agent..."):
    with st.chat_message("user"):
        st.markdown(prompt)
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state[key]]
    with st.chat_message("assistant"):
        with st.spinner("Retrieving and answering (local model, may take ~20-60 s)..."):
            resp = rt.answer(prompt, history).model_dump(mode="json")
        st.markdown(theme.pill(resp["status"]), unsafe_allow_html=True)
        st.markdown(resp["answer"])
        render_details(resp)
    st.session_state[key] += [{"role": "user", "content": prompt}, {"role": "assistant", "content": resp["answer"], "resp": resp}]
    sid = st.session_state[f"sess_{aid}"]
    data.db().add_message(aid, sid, "user", prompt)
    data.db().add_message(aid, sid, "assistant", resp["answer"], {k: resp[k] for k in ("status", "citations", "tool_calls", "gate")})
