"""`bureau run`: start the gateway, the scheduler and the sandbox, then print the run summary."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging


def register(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("run", help="run a swarm against a generated world")
    p.add_argument("--size", choices=["small", "stage", "full"], default="small")
    p.add_argument("--sandbox", choices=["host", "smol"], default="host")
    p.add_argument("--objective", default=None, help="default: the generated scenario's objective")
    p.add_argument("--approval", choices=["ui", "photon", "auto"], default="ui")
    p.add_argument("--eval", action="store_true", help="eval mode (required for --approval auto)")
    p.add_argument("--tunnel", action="store_true", help="cloudflared quick tunnel + Notte browsers")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--deadline", type=float, default=None, help="seconds (default by size)")
    p.add_argument("--run-dir", default=None)
    p.set_defaults(func=cmd_run)


def cmd_run(args: argparse.Namespace) -> int:
    from personalagents.bureau.runner import run_bureau

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    summary = asyncio.run(
        run_bureau(
            args.objective,
            size=args.size,
            sandbox=args.sandbox,
            approval=args.approval,
            eval_mode=args.eval,
            tunnel=args.tunnel,
            seed=args.seed,
            deadline_s=args.deadline,
            run_dir=args.run_dir,
        )
    )
    print(json.dumps(summary, indent=2))
    print(f"run_id: {summary['run_id']}  (next: bureau improve --run {summary['run_id']})")
    return 0 if summary["status"] == "done" else 1
