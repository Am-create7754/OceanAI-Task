"""Write the procurement demo's README section from its real artifacts (no hand-typed numbers).

    python scripts/finalize_demo.py
Replaces PROCUREMENT_RESULTS_PLACEHOLDER in README.md with a summary generated from runs/run_demo_procurement/."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "runs" / "run_demo_procurement"


def load(rel: str):
    return json.loads((RUN / rel).read_text(encoding="utf-8"))


def pct(v) -> str:
    return "n/a" if v is None else f"{v * 100:.1f}%"


req = load("requirements/requirements.json")
mx = load("groundability/matrix.json")
agent = load("agent/agent_definition.json")
meta = load("evaluations/eval_set_meta.json")
opt = load("optimization/summary.json")
results = load("evaluations/final_results.json")
import sys
sys.path.insert(0, str(ROOT))
from forgeai.factory.scoring import scorecard  # noqa: E402
from forgeai.schemas import CaseResult  # noqa: E402

# recompute scorecards deterministically from the per-case result files
init = scorecard([CaseResult.model_validate(r) for r in load("evaluations/initial_results.json")], 0).model_dump()
final = scorecard([CaseResult.model_validate(r) for r in results], 99).model_dump()

counts = {}
for r in mx["rows"]:
    counts[r["status"]] = counts.get(r["status"], 0) + 1
tools = [d for d in agent["tool_decisions"]]
attached = ", ".join(t["name"] for t in tools if t["selected"]) or "none"
rejected = ", ".join(t["name"] for t in tools if not t["selected"]) or "none"
iters = opt["iterations"]
it_lines = "; ".join(
    f"iteration {i['iteration']} -> {pct(i.get('new_score'))} ({'accepted' if i['accepted'] else 'reverted'})" for i in iters
) or "none"
stock = [r for r in results if "stock" in r["question"].lower() or "availab" in r["question"].lower()]
stock_line = "; ".join(f"`{r['case_id']}` \"{r['question'][:80]}\" -> {r['status']} ({r['verdict']})" for r in stock) or "no stock question in the generated set"
fails = [r for r in results if r["verdict"] != "pass"]
cats = {}
for r in fails:
    cats[r["failure_category"]] = cats.get(r["failure_category"], 0) + 1
tool_uses = sum(1 for r in results for t in r.get("tool_calls", []) if t.get("ok"))
verdict = (RUN / "reports" / "final_report.md").read_text(encoding="utf-8").split("**")[1]

section = f"""Brief: help procurement staff identify spare parts, search the catalogue, answer supplier and policy
questions and work out order totals, never inventing stock, prices or supplier data - *and* "staff will ask
whether parts are in stock right now" (the catalogue has no stock column).

| Stage | What the factory did |
|---|---|
| Intake | {len(req['must_answer_topics'])} topics, {len(req['clarifications'])} clarifying questions recorded as assumptions; raw CSV column names rejected as topics |
| Groundability | {counts} ; table-schema evidence used for catalogue fields |
| Agent | `{agent['name']}`; tools attached: **{attached}** (rejected: {rejected}); refusal gate {agent['retrieval']['similarity_threshold']} |
| Eval set | {sum(meta['distribution'].values())} verified cases {meta['distribution']}; {len(meta['rejected_candidates'])} candidates rejected |
| Initial evaluation | **{pct(init['overall'])}** overall, {init['passed']}/{init['total']} passed |
| Optimizer | {it_lines}; best version v{opt['best_version']} |
| Verdict | **{verdict}** - {pct(final['overall'])} overall, {final['passed']}/{final['total']} passed |

Metrics (final): correctness {pct(final['metrics']['correctness'])}, completeness {pct(final['metrics']['completeness'])},
groundedness {pct(final['metrics']['groundedness'])}, citation {pct(final['metrics']['citation'])},
refusal {pct(final['metrics']['refusal'])}, retrieval {pct(final['metrics']['retrieval'])}. Successful tool calls in the
final evaluation: {tool_uses}. Remaining failure categories: {cats or 'none'}.

Stock questions (the deliberate gap): {stock_line}.

Known weakness found in this run (documented, not hidden): the 3B model rephrased the stock request into the
capability "check if parts are in stock based on lead times" and rated it supported. The relevance guard cannot
catch it because the policy *mentions* stock (to say the catalogue does not record it). The refusal rule
"invent stock availability" still applies; the eval results above show the actual behaviour.

Judge bug found while reviewing this run (fixed afterwards, scores above left as measured): the refusal detector
did not recognise refusals phrased as "The provided sources do not contain information about ..." (e.g. `tc017`),
so at least one correct refusal was scored as a missed refusal - the measured score slightly *understates* the agent."""

readme = ROOT / "README.md"
text = readme.read_text(encoding="utf-8")
if "PROCUREMENT_RESULTS_PLACEHOLDER" in text:
    readme.write_text(text.replace("PROCUREMENT_RESULTS_PLACEHOLDER", section), encoding="utf-8")
    print("README updated")
else:
    print("placeholder not found; README unchanged")
print(section)
