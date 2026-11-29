"""Run Monitor: live stage states from SQLite, logs, and the interactive intake checkpoint."""
from __future__ import annotations

import html
import json
import subprocess
import sys
from datetime import datetime

import streamlit as st

from forgeai.config import ROOT_DIR, get_settings
from forgeai.factory.pipeline import STAGE_LABELS, FactoryRun
from ui import data, theme

theme.header("Execution", "Factory Run Monitor", "Stage states are written by the factory process itself; this page only reads them.")
run = data.select_run()
if run is None:
    theme.empty("No runs yet.")
    st.stop()

ICON = {"completed": ("good", "&#10003;"), "running": ("run", "&#8226;"), "failed": ("bad", "!"), "skipped": ("idle", "-"), "pending": ("idle", "")}


def _dur(a: str | None, b: str | None) -> str:
    if not a:
        return ""
    try:
        t0 = datetime.fromisoformat(a)
        t1 = datetime.fromisoformat(b) if b else datetime.now(t0.tzinfo)
        s = int((t1 - t0).total_seconds())
        return f"{s // 60}m {s % 60:02d}s"
    except Exception:
        return ""


def _local(ts: str | None) -> str:
    if not ts:
        return ""
    try:
        return datetime.fromisoformat(ts).astimezone().strftime("%H:%M:%S")
    except Exception:
        return ts[11:19]


@st.fragment(run_every=4)
def live() -> None:
    r = data.db().get_run(run["run_id"])
    stages = data.db().stages(run["run_id"])
    usage = json.loads(r["usage_json"]) if r.get("usage_json") else {}
    done = sum(s["status"] in ("completed", "skipped") for s in stages)
    current = next((s for s in stages if s["status"] == "running"), None)
    status = r["status"]
    with st.container(key="focus_progress"):
        a, b = st.columns([3, 2], gap="large")
        with a:
            if status == "completed":
                headline, note = "Your agent is ready", f"{r['agent_name'] or 'Agent'} finished all {len(stages)} steps."
            elif status == "failed":
                headline, note = "The build stopped", "See the error below and the log on the right."
            elif status == "awaiting_input":
                headline, note = "Waiting for your answers", "Answer the questions below to continue."
            else:
                label = STAGE_LABELS.get(current["stage"], current["stage"]) if current else "Starting"
                headline, note = f"Now: {label}", html.escape((current or {}).get("summary") or "working...")
            st.markdown(theme.big_stat("Build progress", headline, note), unsafe_allow_html=True)
            st.markdown(f'<div class="fg-progress"><span style="width:{done / max(1, len(stages)) * 100:.0f}%"></span></div>'
                        f'<div class="fg-big-note">{done} of {len(stages)} steps done &middot; {usage.get("calls", 0)} model calls</div>',
                        unsafe_allow_html=True)
        with b:
            if r["overall_score"] is not None:
                st.markdown(theme.big_stat("Final score", theme.pct(r["overall_score"]), html.escape(r["verdict"] or "")), unsafe_allow_html=True)
            else:
                st.markdown(theme.big_stat("Final score", "-", "appears when the report is written"), unsafe_allow_html=True)
            if status == "completed":
                c1, c2 = st.columns(2)
                if c1.button("Chat with it", type="primary", use_container_width=True, key="mon_chat"):
                    st.session_state["active_run"] = run["run_id"]
                    st.switch_page("views/playground.py")
                if c2.button("Read report", use_container_width=True, key="mon_report"):
                    st.session_state["active_run"] = run["run_id"]
                    st.switch_page("views/artifacts.py")
    if r.get("error"):
        st.error(r["error"])
    st.write("")
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("Pipeline")
        rows = []
        for s in stages:
            tone, ico = ICON.get(s["status"], ("idle", ""))
            col = theme.STATUS[tone]
            rows.append(
                f'<div class="fg-stage"><div class="fg-stage-ico" style="background:{col}">{ico}</div>'
                f'<div><div class="fg-stage-name">{STAGE_LABELS.get(s["stage"], s["stage"])} &nbsp;{theme.pill(s["status"])}</div>'
                f'<div class="fg-stage-sum">{html.escape(s["summary"] or "")}</div></div>'
                f'<div class="fg-stage-time">{_local(s["started_at"])}<br>{_dur(s["started_at"], s["ended_at"])}</div></div>')
        st.markdown('<div class="fg-card">' + "".join(rows) + "</div>", unsafe_allow_html=True)
    with right:
        st.subheader("Log")
        logs = data.db().logs(run["run_id"], 120)
        txt = "\n".join(f"{_local(l['ts'])} {l['level'][:4]} [{l['stage']}] {l['message']}" for l in logs)
        st.code(txt or "(no log lines yet)", language=None, height=520)
        if usage.get("by_purpose"):
            with st.expander("LLM usage by purpose"):
                st.json(usage["by_purpose"])


# ---------------------------------------------------------------- interactive checkpoint
r = data.db().get_run(run["run_id"])
if r["status"] == "awaiting_input":
    qs = data.read_json(run, "intake/clarifying_questions.json") or []
    draft = data.read_json(run, "requirements/requirements_draft.json") or {}
    focus_box = st.container(key="focus_answers")
    focus_box.markdown('<div class="fg-focus-title">ForgeAI has a few questions before it builds</div>'
                       '<div class="fg-focus-sub">Answer what you can - a blank answer keeps the default shown in the (?) help. '
                       'You can also edit the drafted requirements, then press Approve.</div>', unsafe_allow_html=True)
    with focus_box.form("answers", border=False):
        answers = {}
        for q in qs:
            answers[q["id"]] = st.text_input(q["question"], help=f"Why: {q.get('why', '')}. Default: {q.get('default_assumption', '')}")
        st.markdown("**Requirements (editable)**")
        c1, c2 = st.columns(2)
        audience = c1.text_input("Audience", draft.get("audience", ""))
        tone = c2.text_input("Tone", draft.get("tone", ""))
        scope = st.text_area("Scope", draft.get("scope", ""), height=80)
        mat = st.text_area("Must-answer topics (one per line)", "\n".join(draft.get("must_answer_topics", [])), height=140)
        mrt = st.text_area("Must-refuse topics (one per line)", "\n".join(draft.get("must_refuse_topics", [])), height=100)
        approve = st.form_submit_button("Approve and continue", type="primary")
    if approve:
        edited = {"audience": audience, "tone": tone, "scope": scope,
                  "must_answer_topics": [x.strip() for x in mat.splitlines() if x.strip()],
                  "must_refuse_topics": [x.strip() for x in mrt.splitlines() if x.strip()]}
        cfg = json.loads(r["settings_json"] or "{}")
        fr = FactoryRun(run["run_id"], get_settings())
        fr.submit_answers({k: v for k, v in answers.items() if v.strip()}, edited)
        prov, model = (cfg.get("llm", "ollama:qwen2.5:3b").split(":", 1) + [""])[:2]
        judge = cfg.get("judge", "").split(":", 1)[-1]
        log = open(data.run_dir(run) / "logs" / "process.log", "a", encoding="utf-8")
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen([sys.executable, "-m", "forgeai", "resume", run["run_id"], "--provider", prov, "--model", model, "--judge-model", judge,
                          "--cases", str(cfg.get("eval_cases", 24))], cwd=str(ROOT_DIR), stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        st.success("Requirements approved - generation continues in the background.")
        st.rerun()

st.write("")
live()
