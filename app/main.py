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

ASSETS = ROOT / "app" / "assets"
st.set_page_config(page_title="ForgeAI - the agent that builds agents", page_icon=str(ASSETS / "icon.svg"), layout="wide",
                   initial_sidebar_state="collapsed")
theme.apply()
st.logo(str(ASSETS / "logo.svg"), icon_image=str(ASSETS / "icon.svg"), size="large")

V = ROOT / "app" / "views"
pages = {
    "Start here": [
        st.Page(V / "dashboard.py", title="Home", icon=":material/home:", default=True),
        st.Page(V / "playground.py", title="Chat with an agent", icon=":material/forum:"),
        st.Page(V / "create.py", title="Build an agent", icon=":material/add_circle:"),
        st.Page(V / "monitor.py", title="Run Monitor", icon=":material/monitoring:"),
    ],
    "Look inside a run": [
        st.Page(V / "requirements.py", title="Requirements & Groundability", icon=":material/fact_check:"),
        st.Page(V / "agent_config.py", title="Agent Configuration", icon=":material/tune:"),
        st.Page(V / "eval_lab.py", title="Evaluation Lab", icon=":material/science:"),
        st.Page(V / "optimization.py", title="Optimization History", icon=":material/timeline:"),
        st.Page(V / "artifacts.py", title="Reports & Artifacts", icon=":material/folder_open:"),
    ],
}
nav = st.navigation(pages)
st.sidebar.markdown(
    '<div class="fg-side-note">ForgeAI turns a short brief and a few documents into a tested AI assistant, '
    "then reports honestly how good it is.<br><br>"
    '<a href="https://github.com/Am-create7754/OceanAI-Task" target="_blank">Source code on GitHub &rarr;</a></div>',
    unsafe_allow_html=True,
)
# Floating menu behaviour: close the sidebar after a page is picked, or when clicking outside it.
# (Installed once on the parent page; the tiny component iframe itself is hidden by CSS.)
import streamlit.components.v1 as components  # noqa: E402

components.html(
    """<script>
const doc = window.parent.document;
if (!window.parent.__fgFloatingMenu) {
  window.parent.__fgFloatingMenu = true;
  const close = () => {
    const sb = doc.querySelector('section[data-testid="stSidebar"]');
    const btn = doc.querySelector('[data-testid="stSidebarCollapseButton"] button');
    if (sb && btn && sb.getBoundingClientRect().left >= 0 && sb.getBoundingClientRect().width > 50) btn.click();
  };
  doc.addEventListener('click', (e) => {
    const sb = doc.querySelector('section[data-testid="stSidebar"]');
    if (!sb) return;
    const inNav = e.target.closest('[data-testid="stSidebarNav"] a');
    const outside = !sb.contains(e.target) && !e.target.closest('[data-testid="stExpandSidebarButton"], [data-baseweb="popover"], [role="listbox"], [role="option"]');
    if (inNav) setTimeout(close, 200);
    else if (outside) close();
  }, true);
}
</script>""",
    height=0,
)
nav.run()
