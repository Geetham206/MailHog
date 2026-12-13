"""CLI entry point for the demo tooling (see package docstring)."""

from __future__ import annotations

import argparse
import json

from resolve.core.logging import configure_logging
from resolve.seed.demo.loaders import SCENARIOS, load
from resolve.seed.demo.reset import reset


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    p = argparse.ArgumentParser(prog="python -m resolve.seed.demo", description="Resolve demo tooling")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("reset", help="start a new demo epoch (closes open cases; deletes nothing)")
    r.add_argument("--skip-gitea", action="store_true", help="do not touch Gitea branches/PRs")
    r.add_argument("--skip-config", action="store_true", help="do not reset CollectPro config")
    ld = sub.add_parser("load", help="load a demo scenario")
    ld.add_argument("scenario", choices=sorted(SCENARIOS))
    ld.add_argument("--no-agent", action="store_true", help="create the case but leave the agent turn deferred")
    sub.add_parser("list", help="list scenarios")
    args = p.parse_args(argv)

    if args.cmd == "list":
        for key, sc in sorted(SCENARIOS.items()):
            print(f"{key:5} {sc.title}")
        return 0
    if args.cmd == "reset":
        out = reset(skip_gitea=args.skip_gitea, skip_config=args.skip_config)
    else:
        out = load(args.scenario, run_agent=not args.no_agent)
    print(json.dumps(out, indent=2, default=str))
    return 0
