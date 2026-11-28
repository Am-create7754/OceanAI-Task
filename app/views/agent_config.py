from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from forgeai.tools.registry import REGISTRY
from ui import data, theme

theme.header("Generated agent", "Agent Configuration", "The declarative definition the factory produced - exactly what the runtime loads.")
run = data.select_run()
if run is None:
    theme.empty("No runs yet.")
    st.stop()
a = data.read_json(run, "agent/agent_definition.json")
if not a:
    theme.empty("No agent definition yet for this run.")
    st.stop()

theme.kpi_row([
    ("Agent", a["name"], f"{a['agent_id']} · v{a['version']}"),
    ("Model", a["generation"]["model"], f"{a['generation']['provider']} · temp {a['generation']['temperature']}"),
    ("Tools attached", str(len(a["tools"])), ", ".join(t["name"] for t in a["tools"]) or "none"),
    ("Knowledge", f"{len(a['knowledge_sources'])} docs", f"{sum(k['chunks'] for k in a['knowledge_sources'])} chunks"),
])
st.write("")
tabs = st.tabs(["Overview", "System prompt", "Knowledge", "Retrieval", "Tools", "Safety", "Output contract", "Raw JSON"])
with tabs[0]:
    st.markdown(f"**Description** - {a['description']}")
    st.markdown(f"**Objective** - {a['objective']}")
    st.markdown(f"**Audience** - {a['audience']}")
    st.markdown(f"**Scope** - {a['scope']}")
    c1, c2, c3 = st.columns(3)
    c1.markdown("**Supported topics**\n" + ("\n".join(f"- {t}" for t in a["supported_topics"]) or "- none"))
    c2.markdown("**Partially supported**\n" + ("\n".join(f"- {t}" for t in a["partially_supported_topics"]) or "- none"))
    c3.markdown("**Refusal topics**\n" + "\n".join(f"- {t}" for t in a["refusal_topics"]))
    if a.get("changelog"):
        st.markdown("**Change log (optimizer)**")
        st.dataframe(pd.DataFrame([{"iteration": c["iteration"], "target": c["target"], "reason": c["reason"], "addresses": ", ".join(c["addresses"])} for c in a["changelog"]]),
                     hide_index=True, use_container_width=True)
with tabs[1]:
    st.caption("Composed from named sections; the optimizer patches individual sections instead of regenerating the prompt.")
    st.code(a["system_prompt"], language="markdown", wrap_lines=True)
with tabs[2]:
    st.dataframe(pd.DataFrame(a["knowledge_sources"]), hide_index=True, use_container_width=True)
    st.json(a["chunking"])
    st.json(a["embedding"])
with tabs[3]:
    r = a["retrieval"]
    theme.kpi_row([("Mode", r["mode"], ""), ("Top-k", str(r["top_k"]), ""), ("Refusal gate", f"{r['similarity_threshold']:.3f}", "cosine similarity"),
                   ("Lexical weight", f"{r['lexical_weight']:.2f}", "BM25 share in fusion")])
    st.markdown("**Threshold calibration** (from in-domain probes built from the documents vs generic off-domain probes)")
    st.json(r.get("threshold_calibration", {}))
with tabs[4]:
    st.caption("The registry offers four tools; the factory attaches only those the brief needs and records why each was accepted or rejected.")
    for d in a["tool_decisions"]:
        with st.container(border=True):
            x, y = st.columns([5, 1])
            x.markdown(f"**{d['name']}** - {REGISTRY[d['name']].description}")
            y.markdown(f"<div style='text-align:right'>{theme.pill('completed' if d['selected'] else 'skipped', 'Attached' if d['selected'] else 'Not attached')}</div>", unsafe_allow_html=True)
            st.caption(d["rationale"])
            st.caption(d.get("evidence", ""))
            if d["selected"]:
                st.json({"permissions": d["permissions"], "input_schema": REGISTRY[d["name"]].input_schema})
with tabs[5]:
    st.markdown(f"**Grounding policy** - {a['grounding_policy']}")
    st.markdown(f"**Citation policy** - {a['citation_policy']}")
    st.markdown("**Refusal rules (prompt section)**")
    st.write(a["prompt_sections"]["refusal"])
    if a["prompt_sections"].get("refinements"):
        st.markdown("**Rules added by the optimizer**\n" + "\n".join(f"- {x}" for x in a["prompt_sections"]["refinements"]))
with tabs[6]:
    st.json(a["output_contract"])
with tabs[7]:
    raw = json.dumps(a, indent=2)
    st.download_button("Download agent_definition.json", raw, file_name=f"{a['agent_id']}.json", mime="application/json")
    st.code(raw, language="json", height=500)
