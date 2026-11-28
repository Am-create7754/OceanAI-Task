"""Create Agent: brief + uploads + mode + model settings -> a real factory run in a background process."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

import streamlit as st

from forgeai.config import ROOT_DIR, get_settings
from forgeai.documents.loader import SUPPORTED
from forgeai.factory.pipeline import FactoryRun
from forgeai.llm import check_ollama
from ui import theme

theme.header("New factory run", "Create Agent", "Describe the assistant in one paragraph and upload its knowledge. ForgeAI does the rest and reports honestly.")
settings = get_settings()

c1, c2 = st.columns([3, 2], gap="large")
with c1:
    brief = st.text_area("Agent brief", height=150, placeholder="e.g. I need an assistant that answers HR policy questions for shore staff using our internal documents. It should cite the documents and refuse questions the policies don't cover.")
    files = st.file_uploader("Knowledge documents", type=sorted({k.lstrip(".") for k in SUPPORTED}), accept_multiple_files=True,
                             help="PDF, TXT, Markdown, CSV, DOCX. Duplicates, empty and unreadable files are reported and skipped, not fatal.")
    if files:
        st.caption(f"{len(files)} file(s) ready: " + ", ".join(f"{f.name} ({f.size / 1024:.0f} KB)" for f in files))
with c2:
    mode = st.radio("Intake mode", ["autonomous", "interactive"], horizontal=True,
                    help="Autonomous: never blocks - open questions become recorded assumptions. Interactive: up to 5 questions are shown on the Run Monitor, and you can edit/approve the requirements before generation.")
    health = check_ollama(settings)
    provider = st.selectbox("Model provider", ["ollama", "openai"], index=0 if settings.llm_provider == "ollama" else 1,
                            help="'openai' means any OpenAI-compatible endpoint configured via OPENAI_BASE_URL / OPENAI_API_KEY in .env")
    if provider == "ollama":
        if not health["ok"]:
            st.error(f"Ollama is not reachable: {health['error']}")
        models = health["models"] or [settings.llm_model]
        model = st.selectbox("Agent / generator model", models, index=models.index(settings.llm_model) if settings.llm_model in models else 0)
        jm_opts = models
        judge = st.selectbox("Judge model (different family recommended)", jm_opts, index=jm_opts.index(settings.judge_model) if settings.judge_model in jm_opts else 0)
    else:
        model = st.text_input("Agent / generator model", value=settings.llm_model)
        judge = st.text_input("Judge model", value=settings.judge_model)
    with st.expander("Optional settings"):
        cases = st.slider("Target evaluation cases", 20, 40, settings.eval_target_cases)
        st.caption("Optimizer iterations are capped at 3 (assignment rule). Budget: "
                   f"{settings.max_llm_calls} LLM calls / {settings.max_run_minutes} min per run.")

ready = bool(brief.strip()) and bool(files)
if st.button("Start factory run", type="primary", disabled=not ready, use_container_width=False):
    tmp = Path(tempfile.mkdtemp(prefix="forge_upload_"))
    for f in files:
        (tmp / Path(f.name).name).write_bytes(f.getbuffer())
    s = settings.with_overrides(llm_provider=provider, llm_model=model, judge_provider=provider, judge_model=judge, eval_target_cases=cases)
    run = FactoryRun.create(brief, tmp, mode, s)
    (run.dir / "logs").mkdir(parents=True, exist_ok=True)
    log = open(run.dir / "logs" / "process.log", "a", encoding="utf-8")
    cmd = [sys.executable, "-m", "forgeai", "start", run.run_id, "--mode", mode, "--provider", provider, "--model", model,
           "--judge-model", judge, "--cases", str(cases)]
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(cmd, cwd=str(ROOT_DIR), stdout=log, stderr=subprocess.STDOUT, creationflags=flags, close_fds=True)
    st.session_state["active_run"] = run.run_id
    st.success(f"Started {run.run_id}. It runs in a separate process, so you can close this tab - progress is persisted.")
    st.switch_page(str(ROOT_DIR / "app" / "views" / "monitor.py"))
elif not ready:
    st.caption("Enter a brief and upload at least one document to start.")

st.divider()
st.markdown("**Try the bundled demos** - same factory, no special-casing:")
d1, d2 = st.columns(2)
for col, demo in ((d1, "hr_policy"), (d2, "procurement")):
    b = (ROOT_DIR / "demos" / demo / "brief.md").read_text(encoding="utf-8")
    docs = sorted(p.name for p in (ROOT_DIR / "demos" / demo / "documents").iterdir())
    col.markdown(f'<div class="fg-card"><div class="fg-kpi-label">{demo.replace("_", " ")}</div><div style="margin-top:6px">{b}</div>'
                 f'<div class="fg-kpi-note" style="margin-top:8px">Documents: {", ".join(docs)}</div></div>', unsafe_allow_html=True)
