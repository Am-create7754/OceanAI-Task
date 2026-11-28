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
    done = sum(s["status"] == "completed" for s in stages)
    theme.kpi_row([
        ("Status", r["status"].split(":")[-1].replace("_", " "), r["run_id"]),
        ("Stages complete", f"{done}/{len(stages)}", ""),
        ("LLM calls", str(usage.get("calls", 0)), f"{usage.get('tokens_in', 0):,} in / {usage.get('tokens_out', 0):,} out tokens"),
        ("Final score", theme.pct(r["overall_score"]), r["verdict"] or "pending"),
    ])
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


live()

# ---------------------------------------------------------------- interactive checkpoint
r = data.db().get_run(run["run_id"])
if r["status"] == "awaiting_input":
    st.divider()
    st.subheader("Clarifying questions and requirements approval")
    st.caption("Answer what you can (blank keeps the stated default assumption). You may edit the drafted requirements before the agent is generated.")
    qs = data.read_json(run, "intake/clarifying_questions.json") or []
    draft = data.read_json(run, "requirements/requirements_draft.json") or {}
    with st.form("answers"):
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
