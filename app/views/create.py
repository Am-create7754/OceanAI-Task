"""Build an agent: the visitor's own brief + documents are the focus; ready-made samples are a small fallback."""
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

theme.header("Build an agent", "Build your own agent",
             "Describe the assistant you want in a few sentences and upload the documents it should know. ForgeAI builds it, tests it and improves it for you.")
settings = get_settings()
samples = json.loads((ROOT_DIR / "demos" / "samples.json").read_text(encoding="utf-8"))

# The brief/upload card is the focal point of the page.
st.markdown(
    f"""<style>
.st-key-brief_box {{ background: linear-gradient(135deg, rgba(56,189,248,.10), rgba(17,26,46,.9) 55%);
    border: 1px solid {theme.ACCENT}66; border-radius: 16px; padding: 24px 26px 20px;
    box-shadow: 0 0 0 4px rgba(56,189,248,.06), 0 12px 40px rgba(0,0,0,.35); }}
.st-key-brief_box textarea {{ font-size: 1.05rem !important; line-height: 1.55 !important; min-height: 190px; }}
.st-key-brief_box .fg-big {{ font-size: 1.25rem; font-weight: 700; color: {theme.TEXT}; margin: 0 0 2px; }}
.st-key-brief_box .fg-big .n {{ display: inline-flex; width: 30px; height: 30px; border-radius: 50%; align-items: center; justify-content: center;
    background: {theme.ACCENT}; color: #06101f; font-size: .95rem; margin-right: 10px; }}
.st-key-brief_box .fg-hint {{ color: #aab6cc; font-size: .88rem; margin: 2px 0 8px 40px; }}
.st-key-brief_box div.stButton > button[kind="primary"] {{ font-size: 1.05rem; padding: 10px 0; }}
.st-key-options_box {{ background: {theme.PANEL}; border: 1px solid {theme.BORDER}; border-radius: 14px; padding: 18px 18px 8px; }}
</style>""",
    unsafe_allow_html=True,
)


def _use_sample(smp: dict) -> None:  # runs before the rerun, so it may set the text area's value
    st.session_state["brief_text"] = smp["brief"]
    st.session_state["sample_docs"] = smp["docs"]


def _clear_sample() -> None:
    st.session_state.pop("sample_docs", None)
    st.session_state["brief_text"] = ""


main, side = st.columns([5, 2], gap="large")
with main:
    with st.container(key="brief_box"):
        st.markdown('<div class="fg-big"><span class="n">1</span>Describe your assistant</div>'
                    '<div class="fg-hint">Who will use it, what should it answer, and what should it refuse? Plain English is fine.</div>',
                    unsafe_allow_html=True)
        brief = st.text_area("Agent brief", height=190, key="brief_text", label_visibility="collapsed",
                             placeholder="e.g. An assistant for our sales team that answers questions about our product price list and "
                                         "warranty policy. It should quote the exact price, cite the document, and refuse anything "
                                         "the documents don't cover, like future discounts.")
        st.markdown('<div class="fg-big" style="margin-top:10px"><span class="n">2</span>Upload its documents</div>'
                    '<div class="fg-hint">The files the assistant should learn from - PDF, Word (DOCX), TXT, Markdown or CSV, up to 25 MB each.</div>',
                    unsafe_allow_html=True)
        sample_docs = st.session_state.get("sample_docs")
        files = st.file_uploader("Knowledge documents", type=sorted({k.lstrip(".") for k in SUPPORTED}), accept_multiple_files=True,
                                 label_visibility="collapsed")
        if files:
            st.caption(f"{len(files)} file(s) ready: " + ", ".join(f"{f.name} ({f.size / 1024:.0f} KB)" for f in files))
        elif sample_docs:
            names = sorted(p.name for p in (ROOT_DIR / sample_docs).iterdir() if p.is_file())
            st.success(f"**Using the example's {len(names)} documents - nothing to upload:** {', '.join(names)}.  \n"
                       "Upload your own files above to use them instead.", icon=":material/check_circle:")
            st.button("Clear example", on_click=_clear_sample)
        ready = bool(brief.strip()) and bool(files or sample_docs)
        build = st.button("Build my agent", type="primary", disabled=not ready, use_container_width=True, icon=":material/rocket_launch:")
        if not ready:
            st.caption("Write a brief and upload at least one document to enable the button.")

with side:
    with st.container(key="options_box"):
        st.markdown("**Options** - the defaults are fine")
        speed = st.radio("Speed", ["Quick (about 10-15 min)", "Thorough (about 15-25 min)"],
                         help="Quick: 20 test cases, 1 improvement round. Thorough: 24 test cases, up to 3 improvement rounds and a final re-check run.")
        quick = speed.startswith("Quick")
        mode = st.radio("Ask me questions before building?", ["autonomous", "interactive"],
                        format_func=lambda m: "No - decide on its own" if m == "autonomous" else "Yes - ask me first",
                        help="'Ask me first' pauses after reading the brief and shows up to 5 questions on the Run Monitor page; you can also edit the requirements.")
        with st.expander("Model settings"):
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
    st.write("")
    st.markdown(
        f'<div class="fg-step"><span class="t">What happens next?</span><p>You go to the <b>Run Monitor</b> and watch each step light up: '
        "it reads your documents, turns your brief into requirements, checks what the documents can and cannot answer, builds the agent, "
        "writes test questions, tests and improves it, and writes an honest report. Then chat with it under <b>Chat with an agent</b>.</p></div>",
        unsafe_allow_html=True,
    )

if build:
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

# ---------------------------------------------------------------- small fallback: ready-made examples
st.write("")
st.markdown("##### No documents handy? Try a ready-made example")
st.caption("Fills in the brief above and uses example documents that are already on the server - you can edit the brief before building.")
ecols = st.columns(len(samples), gap="medium")
for col, smp in zip(ecols, samples):
    with col:
        docs = sorted(p.name for p in (ROOT_DIR / smp["docs"]).iterdir() if p.is_file())
        with st.container(border=True):
            st.markdown(f"**{smp['title']}**")
            st.caption(f"{smp['brief'][:150]}...  \nDocuments: {', '.join(docs)}")
            st.button("Use this example", key=f"sample_{smp['title']}", on_click=_use_sample, args=(smp,), use_container_width=True)
