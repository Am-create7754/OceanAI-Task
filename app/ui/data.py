"""Read-side helpers for the UI: everything comes from SQLite + the run's artifact folder."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import streamlit as st

from forgeai.config import ROOT_DIR, get_settings
from forgeai.storage.db import Database


@st.cache_resource
def db() -> Database:
    settings = get_settings()
    database = Database(settings.db_path)
    # Fresh machine / cloud deploy: the database is not committed, so rebuild it from the committed run folders.
    from forgeai.storage.importer import import_committed_runs

    import_committed_runs(settings)
    return database


def runs() -> list[dict[str, Any]]:
    return db().list_runs()


def run_dir(run: dict[str, Any]) -> Path:
    p = Path(run["run_dir"])
    return p if p.is_absolute() else ROOT_DIR / p


def read_json(run: dict[str, Any], rel: str) -> Any:
    p = run_dir(run) / rel
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def read_text(run: dict[str, Any], rel: str) -> Optional[str]:
    p = run_dir(run) / rel
    return p.read_text(encoding="utf-8") if p.exists() else None


def run_label(r: dict[str, Any]) -> str:
    name = r.get("agent_name") or "(unnamed)"
    score = f" - {r['overall_score'] * 100:.0f}%" if r.get("overall_score") is not None else ""
    return f"{name} - {r['run_id']}{score}"


def select_run(key: str = "run_select") -> Optional[dict[str, Any]]:
    """Sidebar run picker shared by all run-scoped pages (selection kept in session state)."""
    all_runs = runs()
    if not all_runs:
        return None
    ids = [r["run_id"] for r in all_runs]
    current = st.session_state.get("active_run")
    idx = ids.index(current) if current in ids else 0
    chosen = st.sidebar.selectbox("Showing run", ids, index=idx, format_func=lambda i: run_label(next(r for r in all_runs if r["run_id"] == i)), key=key)
    st.session_state["active_run"] = chosen
    run = next(r for r in all_runs if r["run_id"] == chosen)
    score = f" &middot; final score {run['overall_score'] * 100:.1f}%" if run.get("overall_score") is not None else ""
    st.markdown(f'<div class="fg-showing">Showing: <b>{run.get("agent_name") or run["run_id"]}</b>{score} '
                f'&middot; <span style="color:#8b9ab4">to switch, open the menu (top-left) and pick another under "Showing run"</span></div>', unsafe_allow_html=True)
    return run
