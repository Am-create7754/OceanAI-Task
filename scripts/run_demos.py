"""Run both demonstration scenarios end to end through the real factory (autonomous mode).

    python scripts/run_demos.py            # both
    python scripts/run_demos.py hr_policy  # one

Artifacts land in runs/run_demo_<name>/ and are committed to the repository as evidence."""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import logging  # noqa: E402

from forgeai.config import get_settings  # noqa: E402
from forgeai.factory.pipeline import run_factory  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
for noisy in ("httpx", "chromadb", "urllib3"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

resume = "--resume" in sys.argv
demos = [a for a in sys.argv[1:] if not a.startswith("--")] or ["hr_policy", "procurement"]
settings = get_settings()
if resume:  # continue an interrupted demo from its saved checkpoint (generation stages reused)
    from forgeai.factory.pipeline import FactoryRun

    for name in demos:
        run = FactoryRun(f"run_demo_{name}", settings)
        run.resume = True
        t0 = time.time()
        out = run.run_build()
        out["minutes"] = round((time.time() - t0) / 60, 1)
        print(json.dumps(out, indent=2))
    raise SystemExit(0)
for name in demos:
    run_id = f"run_demo_{name}"
    target = settings.runs_dir / run_id
    if target.exists():
        shutil.rmtree(target)
    from forgeai.storage.db import Database

    db = Database(settings.db_path)
    for table in ("runs", "stages", "logs", "documents", "requirements", "groundability", "tool_decisions", "eval_cases", "eval_results", "iterations", "artifacts"):
        db.execute(f"DELETE FROM {table} WHERE run_id=?", (run_id,))
    db.execute("DELETE FROM agents WHERE run_id=?", (run_id,))
    t0 = time.time()
    brief = (ROOT / "demos" / name / "brief.md").read_text(encoding="utf-8")
    out = run_factory(brief, ROOT / "demos" / name / "documents", "autonomous", settings, run_id=run_id)
    out["minutes"] = round((time.time() - t0) / 60, 1)
    print(json.dumps(out, indent=2))
