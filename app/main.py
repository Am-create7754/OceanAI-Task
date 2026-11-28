"""ForgeAI console - run with:  streamlit run app/main.py"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "app")):
    if p not in sys.path:
        sys.path.insert(0, p)

import streamlit as st  # noqa: E402

from ui import theme  # noqa: E402

st.set_page_config(page_title="ForgeAI - the agent that builds agents", page_icon=":material/precision_manufacturing:", layout="wide")
theme.apply()

V = ROOT / "app" / "views"
pages = {
    "Factory": [
        st.Page(V / "dashboard.py", title="Dashboard", icon=":material/space_dashboard:", default=True),
        st.Page(V / "create.py", title="Create Agent", icon=":material/add_circle:"),
        st.Page(V / "monitor.py", title="Run Monitor", icon=":material/monitoring:"),
    ],
    "Inspect a run": [
        st.Page(V / "requirements.py", title="Requirements & Groundability", icon=":material/fact_check:"),
        st.Page(V / "agent_config.py", title="Agent Configuration", icon=":material/tune:"),
        st.Page(V / "eval_lab.py", title="Evaluation Lab", icon=":material/science:"),
        st.Page(V / "optimization.py", title="Optimization History", icon=":material/timeline:"),
        st.Page(V / "playground.py", title="Agent Playground", icon=":material/forum:"),
        st.Page(V / "artifacts.py", title="Reports & Artifacts", icon=":material/folder_open:"),
    ],
}
st.sidebar.markdown("**ForgeAI** &nbsp;·&nbsp; agent factory")
nav = st.navigation(pages)
nav.run()
