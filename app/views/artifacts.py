from __future__ import annotations

import io
import zipfile

import streamlit as st

from ui import data, theme

theme.header("Deliverables", "Reports & Artifacts", "Every artifact the run produced, stored under runs/<run_id>/ and registered in the database.")
run = data.select_run()
if run is None:
    theme.empty("No runs yet.")
    st.stop()
root = data.run_dir(run)
report = data.read_text(run, "reports/final_report.md")

# Focal point: the verdict, in plain words, before the full report.
if report and run.get("overall_score") is not None:
    import html
    import re

    still_fails = re.findall(r"^### ([a-z_]+) - (\d+) case", report, re.M)
    with st.container(key="focus_report"):
        theme.focus_head("The verdict", "ForgeAI's honest summary of this agent. It never claims 100% - it tells you what still fails and why.")
        v1, v2, v3 = st.columns([1.3, 1, 1.4], gap="large")
        v1.markdown(theme.big_stat("Quality rating", (run.get("verdict") or "-").title(), "from fixed, published thresholds"), unsafe_allow_html=True)
        v2.markdown(theme.big_stat("Final score", theme.pct(run["overall_score"]),
                                   f"{theme.pct(run.get('pass_rate'))} of test questions fully passed"), unsafe_allow_html=True)
        fails = ", ".join(f"{n} &times; {html.escape(c.replace('_', ' '))}" for c, n in still_fails) or "nothing"
        v3.markdown(theme.big_stat("Still failing", str(sum(int(n) for _, n in still_fails)), f"{fails} - explained in the report below"),
                    unsafe_allow_html=True)
        st.download_button("Download the full report", report, file_name=f"{run['run_id']}_final_report.md", icon=":material/download:")
    st.write("")

tab1, tab2 = st.tabs(["Final report", "All artifacts"])
with tab1:
    if report:
        st.download_button("Download final_report.md", report, file_name=f"{run['run_id']}_final_report.md")
        st.markdown(report)
    else:
        theme.empty("The final report is written in the last stage.")
with tab2:
    files = sorted(p for p in root.rglob("*") if p.is_file())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(root))
    st.download_button("Download all artifacts (.zip)", buf.getvalue(), file_name=f"{run['run_id']}.zip", type="primary")
    groups: dict[str, list] = {}
    for p in files:
        rel = p.relative_to(root)
        groups.setdefault(rel.parts[0] if len(rel.parts) > 1 else "(root)", []).append(p)
    for g in ["input", "intake", "requirements", "groundability", "agent", "retrieval", "evaluations", "optimization", "reports", "logs"]:
        if g not in groups:
            continue
        with st.expander(f"{g}/  ({len(groups[g])} files)", expanded=g in ("reports",)):
            for p in groups[g]:
                rel = p.relative_to(root).as_posix()
                c1, c2, c3 = st.columns([5, 1, 1])
                c1.markdown(f"<span class='mono'>{rel}</span>", unsafe_allow_html=True)
                c2.caption(f"{p.stat().st_size / 1024:.1f} KB")
                c3.download_button("Download", p.read_bytes(), file_name=p.name, key=f"dl_{rel}")
            pick = st.selectbox("Preview", ["-"] + [p.relative_to(root).as_posix() for p in groups[g] if p.suffix in (".md", ".txt", ".json", ".log", ".csv")], key=f"prev_{g}")
            if pick != "-":
                txt = (root / pick).read_text(encoding="utf-8", errors="replace")
                if pick.endswith(".md"):
                    st.markdown(txt)
                else:
                    st.code(txt[:60000], language="json" if pick.endswith(".json") else None, height=420)
