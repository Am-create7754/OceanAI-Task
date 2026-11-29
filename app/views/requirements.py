from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from ui import data, theme

theme.header("Requirements stage", "Requirements & Groundability", "What the requester asked for, what the documents can actually support, and what was assumed.")
run = data.select_run()
if run is None:
    theme.empty("No runs yet.")
    st.stop()
req = data.read_json(run, "requirements/requirements.json") or data.read_json(run, "requirements/requirements_stage1.json") or data.read_json(run, "requirements/requirements_draft.json")
if not req:
    theme.empty("Requirements have not been produced for this run yet.")
    st.stop()

st.markdown(f'<div class="fg-quote"><b>The brief:</b> {html.escape(data.read_text(run, "input/brief.md") or "")}</div>', unsafe_allow_html=True)
st.write("")

# Focal point: what the documents can and cannot support (the groundability guard's verdict).
mx = data.read_json(run, "groundability/matrix.json")
if mx:
    rows = mx["rows"]
    sup = [r for r in rows if r["status"] == "supported"]
    part = [r for r in rows if r["status"] in ("partially_supported", "requires_clarification")]
    uns = [r for r in rows if r["status"] == "unsupported"]
    with st.container(key="focus_ground"):
        theme.focus_head("Can the documents really support this agent?",
                         "Before building anything, ForgeAI checked every requested topic against the documents. "
                         "Anything the documents can't support becomes a topic the agent must refuse - so it can't make things up.")
        g1, g2, g3 = st.columns(3, gap="large")
        g1.markdown(theme.big_stat("Supported", str(len(sup)), "backed by quotes found in the documents"), unsafe_allow_html=True)
        g2.markdown(theme.big_stat("Partly supported", str(len(part)), "answered with a note on what's missing"), unsafe_allow_html=True)
        g3.markdown(theme.big_stat("Not supported", str(len(uns)), "the agent will refuse these"), unsafe_allow_html=True)
        if uns:
            st.markdown("**Flagged as not supported:** " + " ".join(
                f'<span class="fg-pill" style="color:{theme.STATUS["bad"]};border-color:{theme.STATUS["bad"]}55;background:{theme.STATUS["bad"]}14">'
                f'{html.escape(r["requirement"])}</span>' for r in uns), unsafe_allow_html=True)
        st.caption("Full evidence for every topic is in the 'Groundability matrix' tab below.")
    st.write("")
theme.kpi_row([
    ("Agent", req.get("agent_name", "-"), "approved by human" if req.get("approved_by_human") else "autonomous / not reviewed"),
    ("Must-answer topics", str(len(req.get("must_answer_topics", []))), ""),
    ("Must-refuse topics", str(len(req.get("must_refuse_topics", []))), ""),
    ("Knowledge gaps", str(len(req.get("knowledge_gaps", []))), "flagged by the groundability guard"),
])
st.write("")
tab1, tab2, tab3 = st.tabs(["Requirements", "Groundability matrix", "Assumptions & questions"])
with tab1:
    c1, c2 = st.columns(2, gap="large")
    with c1:
        st.markdown(f"**Objective** - {req.get('objective', '')}")
        st.markdown(f"**Audience** - {req.get('audience', '')}")
        st.markdown(f"**Scope** - {req.get('scope', '')}")
        st.markdown(f"**Tone** - {req.get('tone', '')}")
        st.markdown("**Capabilities**\n" + "\n".join(f"- {x}" for x in req.get("capabilities", [])))
        st.markdown("**Constraints**\n" + "\n".join(f"- {x}" for x in req.get("constraints", [])))
    with c2:
        st.markdown("**Must-answer topics**\n" + "\n".join(f"- {x}" for x in req.get("must_answer_topics", [])))
        st.markdown("**Must-refuse topics**\n" + "\n".join(f"- {x}" for x in req.get("must_refuse_topics", [])))
        st.markdown("**Tool requirements**\n" + ("\n".join(f"- {x}" for x in req.get("tool_requirements", [])) or "- none"))
        st.markdown("**Output requirements**\n" + "\n".join(f"- {x}" for x in req.get("output_requirements", [])))
with tab2:
    mx = data.read_json(run, "groundability/matrix.json")
    if not mx:
        theme.empty("Groundability analysis not available yet.")
    else:
        st.caption(f"Coverage ratio {theme.pct(mx.get('coverage_ratio'))}. Evidence quotes are verified against the retrieved passages; "
                   "'supported' without a verifiable quote is automatically downgraded.")
        for r in mx["rows"]:
            ev = r["evidence"][0] if r["evidence"] else None
            with st.container(border=True):
                a, b = st.columns([5, 2])
                a.markdown(f"**{r['requirement']}** &nbsp; <span style='color:{theme.MUTED};font-size:.8rem'>{r['kind']} · top similarity {r['max_similarity']:.2f} · action: {r['action']}</span>", unsafe_allow_html=True)
                b.markdown(f"<div style='text-align:right'>{theme.pill(r['status'])}</div>", unsafe_allow_html=True)
                st.caption(r["rationale"])
                if ev:
                    tag = "verified quote" if ev["quote_verified"] else "unverified (closest passage)"
                    st.markdown(f'<div class="fg-cite"><b>{html.escape(ev["source"])}</b>{" p." + str(ev["page"]) if ev.get("page") else ""} · {tag}<br>{html.escape(ev["quote"][:300])}</div>', unsafe_allow_html=True)
        c1, c2 = st.columns(2)
        c1.markdown("**Knowledge gaps**\n" + ("\n".join(f"- {g}" for g in mx.get("knowledge_gaps", [])) or "- none"))
        c2.markdown("**Hallucination risks**\n" + ("\n".join(f"- {g}" for g in mx.get("hallucination_risks", [])) or "- none"))
        if mx.get("conflicts"):
            st.warning("Conflicting evidence: " + "; ".join(mx["conflicts"]))
with tab3:
    st.markdown("**Assumptions**")
    if req.get("assumptions"):
        st.dataframe(pd.DataFrame(req["assumptions"]), hide_index=True, use_container_width=True)
    st.markdown("**Clarifying questions** (max 5)")
    for q in req.get("clarifications", []):
        st.markdown(f"- **{q['question']}**  \n  _why:_ {q.get('why', '')}  \n  _answer:_ {q.get('answer') or 'unanswered - default: ' + q.get('default_assumption', '')}")
    if req.get("unresolved_questions"):
        st.markdown("**Unresolved**\n" + "\n".join(f"- {u}" for u in req["unresolved_questions"]))
