"""ForgeAI command line.

  python -m forgeai run --brief brief.md --docs folder [--mode autonomous|interactive]
  python -m forgeai chat runs/<run_id>/agent/agent_definition.json
  python -m forgeai list
  python -m forgeai start <run_id> --mode ...   (used by the UI to run a created run in the background)
  python -m forgeai resume <run_id>             (continue after interactive answers were submitted)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from forgeai.config import get_settings


def _settings(args: argparse.Namespace):
    s = get_settings().with_overrides(
        llm_provider=getattr(args, "provider", None), judge_provider=getattr(args, "provider", None),
        llm_model=getattr(args, "model", None), judge_model=getattr(args, "judge_model", None),
        eval_target_cases=getattr(args, "cases", None),
    )
    if getattr(args, "quick", False):
        # Quick mode for live demos: the minimum the assignment allows, ~40% fewer tokens than a full run.
        from dataclasses import replace

        s = replace(s, eval_target_cases=20, max_iterations=1, confirm_final=False)
    return s


def cmd_run(args: argparse.Namespace) -> int:
    from forgeai.factory.intake import cli_ask
    from forgeai.factory.pipeline import run_factory

    brief_path = Path(args.brief)
    brief = brief_path.read_text(encoding="utf-8") if brief_path.exists() else args.brief
    out = run_factory(brief, Path(args.docs), args.mode, _settings(args), ask=cli_ask if args.mode == "interactive" else None, run_id=args.run_id)
    print(json.dumps(out, indent=2))
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    from forgeai.factory.pipeline import FactoryRun

    run = FactoryRun(args.run_id, _settings(args))
    run.db.update_run(args.run_id, pid=os.getpid())
    state = run.run_intake(args.mode)
    if state == "continue":
        print(json.dumps(run.run_build(), indent=2))
    else:
        print(json.dumps({"run_id": args.run_id, "status": state}))
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    from forgeai.factory.pipeline import FactoryRun

    run = FactoryRun(args.run_id, _settings(args))
    run.db.update_run(args.run_id, pid=os.getpid())
    print(json.dumps(run.run_build(), indent=2))
    return 0


def cmd_chat(args: argparse.Namespace) -> int:
    from forgeai.agent.runtime import AgentRuntime

    rt = AgentRuntime.from_file(Path(args.definition), settings=get_settings())
    print(f"Loaded agent '{rt.agent.name}' ({rt.agent.agent_id} v{rt.agent.version}); tools: {', '.join(rt.allowed_tools) or 'none'}")
    for w in rt.load_warnings:
        print("warning:", w)
    print("Type your question (empty line or 'exit' to quit).\n")
    history: list[dict[str, str]] = []
    while True:
        try:
            q = input("you> ").strip()
        except EOFError:
            break
        if not q or q.lower() in {"exit", "quit"}:
            break
        r = rt.answer(q, history)
        print(f"\n[{r.status}] {r.answer}")
        for c in r.citations:
            print(f"   {c.marker}: {c.source}" + (f" p.{c.page}" if c.page else "") + (f" - {c.section}" if c.section else ""))
        for t in r.tool_calls:
            print(f"   tool {t.tool}({t.args}) -> {'ok' if t.ok else 'ERROR ' + t.error}")
        if r.gate:
            print(f"   ({r.gate})")
        print()
        history += [{"role": "user", "content": q}, {"role": "assistant", "content": r.answer}]
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    from forgeai.storage.db import Database

    db = Database(get_settings().db_path)
    for r in db.list_runs():
        score = f"{r['overall_score']:.1%}" if r["overall_score"] is not None else "-"
        print(f"{r['run_id']:60s} {r['status']:28s} {score:>7s}  {r['agent_name'] or ''}")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    for noisy in ("httpx", "chromadb", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    p = argparse.ArgumentParser(prog="forgeai", description="ForgeAI - the agent that builds agents")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--provider", help="LLM provider (ollama | openai)")
        sp.add_argument("--model", help="worker model")
        sp.add_argument("--judge-model", dest="judge_model", help="judge model")
        sp.add_argument("--cases", type=int, help="target number of eval cases (>=20)")
        sp.add_argument("--quick", action="store_true", help="quick mode: 20 cases, 1 optimizer iteration, no confirmation re-run")

    r = sub.add_parser("run", help="run the factory end to end")
    r.add_argument("--brief", required=True, help="brief text or path to a .md/.txt file")
    r.add_argument("--docs", required=True, help="folder with documents")
    r.add_argument("--mode", choices=["autonomous", "interactive"], default="autonomous")
    r.add_argument("--run-id", dest="run_id")
    common(r)
    r.set_defaults(func=cmd_run)
    s = sub.add_parser("start")
    s.add_argument("run_id")
    s.add_argument("--mode", default="autonomous")
    common(s)
    s.set_defaults(func=cmd_start)
    rs = sub.add_parser("resume")
    rs.add_argument("run_id")
    common(rs)
    rs.set_defaults(func=cmd_resume)
    c = sub.add_parser("chat", help="chat with a generated agent")
    c.add_argument("definition")
    c.set_defaults(func=cmd_chat)
    l = sub.add_parser("list", help="list factory runs")
    l.set_defaults(func=cmd_list)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
