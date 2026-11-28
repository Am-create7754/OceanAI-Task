"""Rebuild reports/scorecard.json for a run from its per-case result files.

Runs produced before the ArtifactStore fix stored nested Scorecard objects as repr strings. The scorecards
are a deterministic aggregation of the committed per-case results, so they are recomputed, not edited.

    python scripts/repair_scorecards.py runs/run_demo_hr_policy
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from forgeai.factory.scoring import scorecard  # noqa: E402
from forgeai.schemas import CaseResult  # noqa: E402


def cases(path: Path) -> list[CaseResult]:
    return [CaseResult.model_validate(r) for r in json.loads(path.read_text(encoding="utf-8"))]


def repair(run: Path) -> None:
    out = run / "reports" / "scorecard.json"
    current = json.loads(out.read_text(encoding="utf-8"))
    if isinstance(current.get("initial"), dict):
        print(f"{run.name}: scorecard.json already valid")
        return
    initial = scorecard(cases(run / "evaluations" / "initial_results.json"), 0, "initial")
    iters = [scorecard(cases(p), int(p.name.split("_")[1]), f"iter {p.name.split('_')[1]}")
             for p in sorted((run / "optimization").glob("iteration_*_results.json"))]
    final = scorecard(cases(run / "evaluations" / "final_results.json"), 99, "final")
    summary = json.loads((run / "optimization" / "summary.json").read_text(encoding="utf-8"))
    best = max([initial] + iters, key=lambda c: c.overall) if summary else initial
    data = {"initial": initial.model_dump(mode="json"), "iterations": [c.model_dump(mode="json") for c in iters],
            "best_during_optimization": best.model_dump(mode="json"), "final": final.model_dump(mode="json"),
            "confirmation_run": current.get("confirmation_run", False),
            "note": "recomputed from per-case result files (repair of an earlier serialisation bug)"}
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"{run.name}: scorecard.json rebuilt (initial {initial.overall:.3f}, final {final.overall:.3f})")


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        repair(Path(arg))
