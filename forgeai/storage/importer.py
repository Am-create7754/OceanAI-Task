"""Rebuild database records from committed run folders (runs/<run_id>/...).

The SQLite database is local state and is not committed. On a fresh machine or a cloud deployment the
committed demo runs are imported from their artifacts so the dashboard, evaluation lab and playground show
them immediately. Import is idempotent and never overwrites runs that already exist in the database."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from forgeai.config import Settings
from forgeai.factory.pipeline import STAGES, portable
from forgeai.schemas import AgentDefinition, CaseResult, EvalCase, GroundabilityRow, IterationLog, ToolDecision
from forgeai.storage.db import Database

log = logging.getLogger(__name__)


def _read(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except Exception:
        return None


def import_run(db: Database, run_dir: Path) -> bool:
    run_id = run_dir.name
    report = run_dir / "reports" / "final_report.md"
    agent_file = run_dir / "agent" / "agent_definition.json"
    if not report.exists() or not agent_file.exists() or db.get_run(run_id):
        return False
    agent = AgentDefinition.model_validate_json(agent_file.read_text(encoding="utf-8"))
    brief = (run_dir / "input" / "brief.md").read_text(encoding="utf-8") if (run_dir / "input" / "brief.md").exists() else ""
    cfg = _read(run_dir / "input" / "run_config.json") or {}
    text = report.read_text(encoding="utf-8")
    m = re.search(r"\*\*([A-Z][A-Z ]+)\*\* - measured overall score \*\*([\d.]+)%\*\*, pass rate \*\*([\d.]+)%", text)
    verdict, overall, pass_rate = (m.group(1), float(m.group(2)) / 100, float(m.group(3)) / 100) if m else ("", None, None)
    initial = None
    init_results = _read(run_dir / "evaluations" / "initial_results.json") or []
    if init_results:
        initial = round(sum(r["score"] for r in init_results) / len(init_results), 4)

    db.create_run(run_id, brief, cfg.get("mode", "autonomous"), cfg, portable(run_dir))
    db.init_stages(run_id, STAGES)
    for s in STAGES:
        db.set_stage(run_id, s, "completed", "imported from committed run artifacts")
    usage = _read(run_dir / "reports" / "usage.json") or {}
    db.update_run(run_id, status="completed", agent_name=agent.name, agent_id=agent.agent_id, overall_score=overall,
                  initial_score=initial, pass_rate=pass_rate, verdict=verdict, usage_json=usage)

    from forgeai.schemas import DocumentRecord

    docs = [DocumentRecord.model_validate(d) for d in (_read(run_dir / "intake" / "documents.json") or [])]
    db.save_documents(run_id, docs)
    req = _read(run_dir / "requirements" / "requirements.json")
    if req:
        db.save_requirements(run_id, json.dumps(req))
    mx = _read(run_dir / "groundability" / "matrix.json")
    if mx:
        db.save_groundability(run_id, [GroundabilityRow.model_validate(r) for r in mx["rows"]])
    db.save_tool_decisions(run_id, [ToolDecision.model_validate(d) for d in agent.tool_decisions])
    cases = _read(run_dir / "evaluations" / "generated_test_set.json") or []
    db.save_cases(run_id, [EvalCase.model_validate(c) for c in cases])
    if init_results:
        db.save_results(run_id, 0, [CaseResult.model_validate(r) for r in init_results])
    for p in sorted((run_dir / "optimization").glob("iteration_*_results.json")):
        db.save_results(run_id, int(p.name.split("_")[1]), [CaseResult.model_validate(r) for r in _read(p)])
    for p in sorted((run_dir / "optimization").glob("iteration_?.json")):
        db.save_iteration(run_id, IterationLog.model_validate(_read(p)))
    final = _read(run_dir / "evaluations" / "final_results.json")
    if final:
        db.save_results(run_id, 99, [CaseResult.model_validate(r) for r in final])
    db.save_agent(agent, portable(agent_file), overall, 99)
    for p in sorted((run_dir).rglob("*")):
        if p.is_file():
            db.register_artifact(run_id, p.relative_to(run_dir).as_posix(), p.parts[len(run_dir.parts)] if len(p.relative_to(run_dir).parts) > 1 else "root", p.stat().st_size)
    log.info("imported committed run %s", run_id)
    return True


def import_committed_runs(settings: Settings) -> list[str]:
    db = Database(settings.db_path)
    done = []
    for d in sorted(settings.runs_dir.glob("run_*")):
        try:
            if d.is_dir() and import_run(db, d):
                done.append(d.name)
        except Exception as exc:  # one broken folder must not stop the app
            log.warning("could not import %s: %s", d.name, exc)
    return done
