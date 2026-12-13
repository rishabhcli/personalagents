"""`python -m personalagents.bureau.cli <group> ...`. Each task registers its own group via `GROUPS`."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from pathlib import Path

import yaml

GROUPS: list[Callable[[argparse._SubParsersAction], None]] = []


def register_group(fn: Callable[[argparse._SubParsersAction], None]) -> Callable:
    GROUPS.append(fn)
    return fn


@register_group
def _world_group(sub: argparse._SubParsersAction) -> None:
    world = sub.add_parser("world", help="generate / serve the simulated world")
    ws = world.add_subparsers(dest="world_cmd", required=True)
    g = ws.add_parser("gen", help="write runs/world/<size>-<seed>.yaml and .answer_key.json")
    g.add_argument("--seed", type=int, default=7)
    g.add_argument("--size", choices=["small", "stage", "full"], default="small")
    g.add_argument("--out", type=Path, default=Path("runs/world"))
    g.set_defaults(func=_world_gen)
    s = ws.add_parser("serve", help="serve a generated world on 127.0.0.1 (path proxy /x/<cap>/s/<site>/)")
    s.add_argument("scenario", type=Path)
    s.add_argument("--port", type=int, default=8792)  # 8791 is the smol egress interceptor
    s.add_argument("--cap", default="dev")
    s.set_defaults(func=_world_serve)


def _world_gen(a: argparse.Namespace) -> int:
    from personalagents.bureau.world.generate import generate

    scenario, key = generate(a.seed, a.size)
    a.out.mkdir(parents=True, exist_ok=True)
    sp = a.out / f"{a.size}-{a.seed}.yaml"
    kp = a.out / f"{a.size}-{a.seed}.answer_key.json"
    sp.write_text(yaml.safe_dump(scenario, sort_keys=False, allow_unicode=True, width=160))
    kp.write_text(json.dumps(key, indent=2))
    print(f"wrote {sp} and {kp} ({len(key['items'])} key items)")
    return 0


def _world_serve(a: argparse.Namespace) -> int:
    import uvicorn

    from personalagents.bureau.world.serve import WorldClient

    wc = WorldClient(a.scenario, a.scenario.with_suffix(".db"))
    print(f"world on http://127.0.0.1:{a.port}/x/{a.cap}/s/<site>/ sites={wc.sites()}")
    uvicorn.run(wc.proxy_app(lambda c: c == a.cap), host="127.0.0.1", port=a.port, log_level="warning")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bureau")
    sub = p.add_subparsers(dest="group", required=True)
    # Later groups register on import. Read the registry from the canonical module: under `python -m`
    # this file runs as __main__, while cli_bench registers into personalagents.bureau.cli.
    from personalagents.bureau import cli as canonical
    from personalagents.bureau import cli_bench, cli_improve, cli_inbox, cli_personal, cli_run, cli_serve  # noqa: F401

    for reg in canonical.GROUPS:
        reg(sub)
    cli_run.register(sub)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
