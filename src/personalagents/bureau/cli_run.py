"""`bureau run`: start the gateway, the scheduler and the sandbox, then print the run summary."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from pathlib import Path


def register(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("run", help="run a swarm against a generated world")
    p.add_argument("--size", choices=["small", "stage", "full"], default="small")
    p.add_argument("--sandbox", choices=["host", "smol"], default="host")
    p.add_argument("--objective", default=None, help="default: the generated scenario's objective")
    p.add_argument("--approval", help="default: photon. Use auto only with --eval")
    p.add_argument("--eval", action="store_true", help="eval mode (required for --approval auto)")
    p.add_argument("--eval-amounts", nargs=2, type=int, metavar=("TOTAL_CENTS", "PENDING_CENTS"))
    p.add_argument("--statement-cents", type=int, help="require the forwarded statement to match the portal")
    p.add_argument("--bill", help="one simulated bill ID, with smol, Notte and traceroot required")
    p.add_argument("--no-receipt", action="store_true", help="caller owns receipt delivery")
    p.add_argument("--tunnel", action="store_true", help="cloudflared quick tunnel + Notte browsers")
    p.add_argument("--swarm-policy", choices=["flat", "tree", "adaptive"], default=None)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--deadline", type=float, default=None, help="seconds (default by size)")
    p.add_argument("--run-dir", default=None)
    p.add_argument("--resume", action="store_true", help="recover an interrupted simulated run in --run-dir")
    p.add_argument("--lessons", default=None, help="lessons.json for agent prompts; auto = runs/lessons.json")
    p.add_argument("--receipt", action="store_true", help="email a receipt at run end even if nothing landed")
    p.set_defaults(func=cmd_run)


def cmd_run(args: argparse.Namespace) -> int:
    from personalagents.bureau.runner import run_bureau

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    lessons = args.lessons
    if lessons == "auto":
        lessons = "runs/lessons.json" if Path("runs/lessons.json").exists() else None
    photon_fd = os.environ.pop("BUREAU_PHOTON_FD", None)
    summary = asyncio.run(
        run_bureau(
            args.objective,
            size=args.size,
            swarm_policy=args.swarm_policy,
            sandbox=args.sandbox,
            approval=args.approval or ("ui" if args.eval or args.resume else "photon"),
            eval_mode=args.eval,
            tunnel=args.tunnel,
            bill_id=args.bill,
            statement_cents=args.statement_cents,
            eval_amounts=args.eval_amounts,
            suppress_receipt=args.no_receipt,
            seed=args.seed,
            deadline_s=args.deadline,
            run_dir=args.run_dir,
            resume=args.resume,
            lessons_path=lessons,
            receipt=args.receipt,
            photon_fd=int(photon_fd) if photon_fd is not None else None,
            on_run_id=lambda rid: print(f"run_id: {rid}", flush=True),
        )
    )
    print(json.dumps(summary, indent=2))
    print(f"run_id: {summary['run_id']}  (next: bureau improve --run {summary['run_id']})")
    return 0 if summary["status"] == "done" else 1
