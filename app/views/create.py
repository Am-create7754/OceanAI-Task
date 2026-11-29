"""Create Agent: brief + documents (or a one-click sample) -> a real factory run in a background process."""
from __future__ import annotations

import json
import shutil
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

theme.header("New factory run", "Create Agent", "Describe the assistant you want in a few sentences, give it some documents, and ForgeAI builds, tests and improves it for you.")
settings = get_settings()
samples = json.loads((ROOT_DIR / "demos" / "samples.json").read_text(encoding="utf-8"))

# ---------------------------------------------------------------- one-click samples
st.markdown("**Two ways to start:** upload your own documents below, or click **Use this sample** - it fills in the brief and uses example documents that are already on the server, so you don't need to upload anything.")
cols = st.columns(len(samples))
for col, smp in zip(cols, samples):
    with col:
        docs = sorted(p.name for p in (ROOT_DIR / smp["docs"]).iterdir())
        st.markdown(f'<div class="fg-card"><div class="fg-kpi-label">{smp["title"]}</div>'
                    f'<div style="margin-top:6px;font-size:.88rem">{smp["brief"]}</div>'
                    f'<div class="fg-kpi-note" style="margin-top:8px">Documents: {", ".join(docs)}</div></div>', unsafe_allow_html=True)
        if st.button(f"Use this sample", key=f"sample_{smp['title']}", use_container_width=True):
            st.session_state["brief_text"] = smp["brief"]
            st.session_state["sample_docs"] = smp["docs"]
            st.rerun()
st.write("")

# ---------------------------------------------------------------- brief + documents
c1, c2 = st.columns([3, 2], gap="large")
with c1:
    brief = st.text_area("1. Agent brief - what should the assistant do?", height=150, key="brief_text",
                         placeholder="e.g. I need an assistant that answers HR policy questions for shore staff using our documents. It should cite the documents and refuse questions the policies don't cover.")
    sample_docs = st.session_state.get("sample_docs")
    files = st.file_uploader("2. Knowledge documents - upload files from your computer", type=sorted({k.lstrip(".") for k in SUPPORTED}),
                             accept_multiple_files=True,
                             help="PDF, TXT, Markdown, CSV or DOCX. Empty, duplicate or unreadable files are skipped with a warning.")
    if files:
        st.caption(f"{len(files)} file(s) uploaded: " + ", ".join(f"{f.name} ({f.size / 1024:.0f} KB)" for f in files))
    elif sample_docs:
        names = sorted(p.name for p in (ROOT_DIR / sample_docs).iterdir() if p.is_file())
        st.success(
            f"**The sample's {len(names)} documents are ready - nothing to upload.** They are already on the server: "
            + ", ".join(names)
            + ".  \nWant to try your own instead? Just upload your files above and they will be used instead of the sample.",
            icon=":material/check_circle:",
        )
        if st.button("Clear sample"):
            st.session_state.pop("sample_docs", None)
            st.session_state["brief_text"] = ""
            st.rerun()
with c2:
    speed = st.radio("3. Speed", ["Quick (about 10-15 min)", "Thorough (about 15-25 min)"],
                     help="Quick: 20 test cases, 1 improvement round. Thorough: 24 test cases, up to 3 improvement rounds and a final re-check run.")
    quick = speed.startswith("Quick")
    mode = st.radio("4. Questions before building?", ["autonomous", "interactive"], horizontal=True,
                    format_func=lambda m: "No - decide on its own" if m == "autonomous" else "Yes - ask me first",
                    help="'Ask me first' pauses after reading the brief and shows up to 5 questions on the Run Monitor page; you can also edit the requirements.")
    with st.expander("Model settings (optional)"):
        provider = st.selectbox("Model provider", ["openai", "ollama"], index=0 if settings.llm_provider != "ollama" else 1,
                                help="'openai' = any OpenAI-compatible API (Groq, OpenAI, ...) from the app's settings; 'ollama' = local models")
        if provider == "ollama":
            health = check_ollama(settings)
            if not health["ok"]:
                st.error("Ollama is not reachable here. Use the API provider.")
            models = health["models"] or [settings.llm_model]
            model = st.selectbox("Agent / generator model", models)
            judge = st.selectbox("Judge model", models, index=min(1, len(models) - 1))
        else:
            model = st.text_input("Agent / generator model", value=settings.llm_model if settings.llm_provider != "ollama" else "openai/gpt-oss-20b")
            judge = st.text_input("Judge model", value=settings.judge_model if settings.judge_provider != "ollama" else "qwen/qwen3.8-27b")
        cases = st.slider("Test cases (Thorough mode)", 20, 40, max(20, settings.eval_target_cases), disabled=quick)

ready = bool(brief.strip()) and bool(files or sample_docs)
if st.button("Build my agent", type="primary", disabled=not ready):
    tmp = Path(tempfile.mkdtemp(prefix="forge_upload_"))
    if files:
        for f in files:
            (tmp / Path(f.name).name).write_bytes(f.getbuffer())
    else:
        for p in (ROOT_DIR / sample_docs).iterdir():
            if p.is_file():
                shutil.copy2(p, tmp / p.name)
    n_cases = 20 if quick else cases
    s = settings.with_overrides(llm_provider=provider, llm_model=model, judge_provider=provider, judge_model=judge, eval_target_cases=n_cases)
    run = FactoryRun.create(brief, tmp, mode, s)
    (run.dir / "logs").mkdir(parents=True, exist_ok=True)
    log = open(run.dir / "logs" / "process.log", "a", encoding="utf-8")
    cmd = [sys.executable, "-m", "forgeai", "start", run.run_id, "--mode", mode, "--provider", provider, "--model", model,
           "--judge-model", judge, "--cases", str(n_cases)] + (["--quick"] if quick else [])
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(cmd, cwd=str(ROOT_DIR), stdout=log, stderr=subprocess.STDOUT, creationflags=flags, close_fds=True)
    st.session_state["active_run"] = run.run_id
    st.session_state.pop("sample_docs", None)
    st.switch_page(str(ROOT_DIR / "app" / "views" / "monitor.py"))
elif not ready:
    st.caption("Add a brief and documents (or click 'Use this sample' above) to enable the button.")

st.markdown("""
**What happens after you click "Build my agent"?** You are taken to the **Run Monitor**, where each step lights up as it finishes:
it reads your documents, turns your brief into requirements, checks what the documents can and cannot answer,
writes the agent, invents test questions from the documents, tests the agent, fixes what it can, and writes an honest report.
When it says *Completed*, open **Agent Playground** to chat with your new agent.
""")
