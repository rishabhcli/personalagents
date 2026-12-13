"""`bureau bench`: run personal-agent-bench tasks through the Bureau harness. Self-registers on import."""

from __future__ import annotations

import argparse
import asyncio

from personalagents.bureau.cli import register_group


@register_group
def _bench_group(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "bench", help="run bench tasks through Bureau (not Harbor); public and held-out reported separately"
    )
    p.add_argument("--task", action="append", help="task id (repeatable); default: all public")
    p.add_argument("--all", action="store_true", help="all public tasks")
    p.add_argument("--held-out", action="append", default=[], help="task id(s) to report as held-out (repeatable)")
    p.add_argument("--k", type=int, default=1)
    p.set_defaults(func=_bench)


def _bench(a: argparse.Namespace) -> int:
    from personalagents.bureau import bench

    ids = list(dict.fromkeys([*(a.task or bench.public_ids()), *a.held_out]))
    held = set(a.held_out) | bench.HELD_OUT
    results = asyncio.run(bench.run_bench(ids, a.k, held))
    print(bench.render_markdown(results, held))
    return 0
