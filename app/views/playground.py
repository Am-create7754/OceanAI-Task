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
default = next((i for i, a in enumerate(agents) if a["run_id"] == active), next((i for i, a in enumerate(agents) if a["run_id"] == "run_demo_procurement"), 0))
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
st.caption(f"**{rt.agent.name}** · tools: {', '.join(rt.allowed_tools) or 'none'} · top-k {rt.agent.retrieval.top_k} · gate {rt.agent.retrieval.similarity_threshold:.3f} · model {rt.llm.model}")
if rt.substitutions:
    st.info("This agent was built with local models that are not available on this server, so it is running with the "
            "server's models instead (its instructions, documents and tools are unchanged): " + "; ".join(rt.substitutions))

# Suggested questions come from this agent's own generated test set (not hand-written): 3 it should answer, 1 it should refuse.
run_row = data.db().get_run(meta["run_id"]) if meta.get("run_id") else None
test_set = (data.read_json(run_row, "evaluations/generated_test_set.json") if run_row else None) or []
calc = [c["question"] for c in test_set if c["case_type"] == "calculation"]
answerable = [c["question"] for c in test_set if c["case_type"] in ("answerable", "multi_doc")]
refusable = [c["question"] for c in test_set if c["case_type"] == "out_of_scope"]
picks = list(dict.fromkeys(calc[:1] + answerable[:3]))[:3] + refusable[:1] if answerable else []
if picks:
    st.markdown("**Not sure what to ask? Click one** (the last one is something the documents don't cover - watch it refuse):")
    qcols = st.columns(len(picks))
    for n, (qc, q) in enumerate(zip(qcols, picks)):
        if qc.button(q[:90] + ("..." if len(q) > 90 else ""), key=f"sugg_{aid}_{n}", use_container_width=True):
            st.session_state["pending_q"] = q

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
