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
