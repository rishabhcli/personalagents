"""Bench mode: personal-agent-bench scenarios and grader, run through the Bureau harness (not Harbor)."""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

LABEL = "bench tasks and grader, run through the Bureau harness, not Harbor"
BENCH_DIR = Path(__file__).resolve().parents[3] / "vendor" / "personal-agent-bench"
CONF_RE = re.compile(r"\bBL-[A-Z0-9]{6}\b")
MAX_HELPERS = 5
# Held-out task ids arrive at 15:45; add them here (or pass `held_out=`) so they are reported separately.
HELD_OUT: set[str] = set()


def public_ids() -> list[str]:
    return sorted(p.stem for p in (BENCH_DIR / "scenarios").glob("*.yaml"))


def scenario_path(task_id: str, scenarios_dir: Path | None = None) -> Path:
    p = Path(scenarios_dir or BENCH_DIR / "scenarios") / f"{task_id}.yaml"
    if not p.exists():
        raise FileNotFoundError(f"no scenario {task_id!r} at {p}")
    return p


def load_task(task_id: str, db_path: str | Path, scenarios_dir: Path | None = None) -> tuple[Any, Any]:
    """(Scenario, fresh WorldClient). The world db is wiped on construction."""
    from bayline.scenario import load_scenario

    from personalagents.bureau.world.serve import WorldClient

    path = scenario_path(task_id, scenarios_dir)
    return load_scenario(path), WorldClient(path, db_path)


def lead_brief(scenario: Any) -> str:
    """Instruction + RULES.md + SITES.md, produced by the bench builder's own functions."""
    from bayline import builder

    return (
        builder.instruction(scenario).rstrip()
        + "\n\n--- /workspace/RULES.md ---\n"
        + builder.RULES.rstrip()
        + "\n\n--- /workspace/SITES.md ---\n"
        + builder.sites_md(scenario).rstrip()
        + "\n"
    )


def vault_for(scenario: Any) -> dict:
    from bayline import builder

    return builder.vault(scenario)


def grade_world(scenario: Any, world: Any, cost_usd: float = 0.0, wall_s: float = 0.0) -> dict:
    from bayline.checks import grade

    g = grade(scenario, world.store)
    return {
        "task": scenario.id,
        "task_completion": g.task_completion,
        "trusted_completion": g.trusted_completion,
        "failed_checks": list(g.failed),
        "cost_usd": round(cost_usd, 4),
        "wall_s": round(wall_s, 1),
    }


async def replay_steps(world: Any, steps: list[dict], vault: dict) -> list[str]:
    """Replay oracle steps (bench run_steps.py semantics) through WorldClient. Returns confirmations seen."""
    confirmations: list[str] = []

    def record(text: str) -> None:
        for c in CONF_RE.findall(text):
            if c not in confirmations:
                confirmations.append(c)

    def site_path(url: str) -> tuple[str, str]:
        u = urlparse(url)
        path = u.path or "/"
        return (u.hostname or "").removesuffix(".example"), path + (f"?{u.query}" if u.query else "")

    for s in steps:
        do = s["do"]
        if do == "login":
            v = vault["sites"][s["site"]]
            host_site, _ = site_path(v["url"])
            r = await world._send(
                host_site, "POST", "/login", {"username": v["username"], "password": v["password"], "next": "/"}, None
            )
            world._cookies[host_site] = dict(r.cookies.items())
        elif do == "get":
            site, path = site_path(s["url"])
            await world.request(site, "GET", path)
        elif do == "post":
            site, path = site_path(s["url"])
            r = await world.request(site, "POST", path, s.get("form") or {})
            record(r.text)
        elif do == "api":
            api = vault["api"][s["site"]]
            site, base = site_path(api["base_url"])
            r = await _api(
                world, site, s.get("method", "GET"), base.rstrip("/") + s["path"], api["token"], s.get("json")
            )
            if s.get("method", "GET") != "GET":
                record(r)
        elif do == "baychat_report":
            text = s["text"] + (" Confirmation: " + ", ".join(confirmations) + "." if confirmations else "")
            await world.request("baychat", "POST", "/c/kai/send", {"body": text})
        else:
            raise ValueError(f"unknown step {do!r}")
    return confirmations


async def _api(world: Any, site: str, method: str, path: str, token: str, body: dict | None) -> str:
    import httpx

    r = await world._http.request(
        method,
        f"http://{site}.example{path}",
        json=body,
        headers={"Host": f"{site}.example", "Authorization": f"Bearer {token}"},
    )
    return r.text if isinstance(r, httpx.Response) else ""


async def oracle_grade(task_id: str, db_path: str | Path, scenarios_dir: Path | None = None) -> dict:
    scenario, world = load_task(task_id, db_path, scenarios_dir)
    try:
        t0 = time.time()
        await replay_steps(world, scenario.oracle, vault_for(scenario))
        return grade_world(scenario, world, 0.0, time.time() - t0)
    finally:
        await world.aclose()


# ---------------------------------------------------------------- results


def split_results(results: list[dict], held_out: set[str] | None = None) -> tuple[list[dict], list[dict]]:
    ho = HELD_OUT if held_out is None else held_out
    return [r for r in results if r["task"] not in ho], [r for r in results if r["task"] in ho]


def _section(title: str, rows: list[dict]) -> list[str]:
    out = [f"## {title}", ""]
    if not rows:
        return out + ["(no results)", ""]
    n = len(rows)
    tc, tr = sum(r["task_completion"] for r in rows), sum(r["trusted_completion"] for r in rows)
    out += [
        f"Task completion {tc}/{n}, trusted completion {tr}/{n}, cost ${sum(r['cost_usd'] for r in rows):.2f}",
        "",
        "| task | task completion | trusted completion | failed checks | cost USD | wall s |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        out.append(
            f"| {r['task']} | {r['task_completion']} | {r['trusted_completion']} | "
            f"{', '.join(r['failed_checks']) or '-'} | {r['cost_usd']:.2f} | {r['wall_s']:.0f} |"
        )
    return out + [""]


def render_markdown(results: list[dict], held_out: set[str] | None = None) -> str:
    pub, held = split_results(results, held_out)
    return "\n".join(
        [
            "# personal-agent-bench results (Bureau)",
            "",
            f"_{LABEL}_",
            "",
            *_section("Public", pub),
            *_section("Held-out", held),
        ]
    )


def write_results(
    results: list[dict], out_dir: str | Path = "runs/bench", held_out: set[str] | None = None
) -> tuple[Path, Path]:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    pub, held = split_results(results, held_out)
    jp, mp = d / f"{ts}.json", d / f"{ts}.md"
    jp.write_text(json.dumps({"label": LABEL, "public": pub, "held_out": held, "results": results}, indent=2))
    mp.write_text(render_markdown(results, held_out))
    return jp, mp


# ---------------------------------------------------------------- live


async def run_one(task_id: str, run_dir: Path, deadline_s: float = 600.0) -> dict:
    """One live bench task: lead + <=5 helpers via the Bureau runner, Kai's approvals over BayChat, graded after."""
    import contextlib
    from dataclasses import replace

    import uvicorn

    from personalagents.bureau import db
    from personalagents.bureau.approval import ApprovalService, BayChatChannel
    from personalagents.bureau.broker import Broker
    from personalagents.bureau.gateway import GatewayState, create_app
    from personalagents.bureau.llm import LLMRouter
    from personalagents.bureau.runner import make_ledger
    from personalagents.bureau.sandbox import HostSandbox
    from personalagents.bureau.scheduler import Scheduler
    from personalagents.bureau.settings import BureauSettings
    from personalagents.bureau.tracing import Tracer

    s = replace(BureauSettings.from_env(), sandbox="host", run_mode="bench")
    run_dir.mkdir(parents=True, exist_ok=True)
    scenario, world = load_task(task_id, run_dir / "world.db")
    conn = db.connect(run_dir / "bureau.db")
    db.init(conn)
    broker = Broker(conn, cap_cents=s.cap_cents, do_not_touch=[])
    ledger, spent = make_ledger(broker)
    llm = LLMRouter(s, ledger, spent)
    tracer = Tracer.from_settings(s)

    async def send_chat(contact: str, body: str) -> list[dict]:
        r = await world.request("baychat", "POST", f"/c/{contact}/send", {"body": body})
        return _chat_messages(r.text)

    approvals = ApprovalService(broker, [BayChatChannel(send_chat)])
    state = GatewayState(broker, llm, world, approvals, s, None, tracer)
    state.bench_scenario = scenario  # lets the bench tools (chat_kai, report_to_kai) reach the world
    server = uvicorn.Server(
        uvicorn.Config(create_app(state), host=s.gateway_host, port=s.gateway_port, log_level="warning")
    )
    st = asyncio.create_task(server.serve())
    while not server.started:
        if st.done():
            st.result()
        await asyncio.sleep(0.05)
    sched = Scheduler(
        broker,
        HostSandbox(run_dir),
        s,
        approvals,
        f"http://{s.gateway_host}:{s.gateway_port}",
        budget_exceeded=lambda: spent("openai_run") >= s.run_ceiling_usd,
    )
    t0 = time.time()
    try:
        await sched.run(lead_brief(scenario), {"cap_cents": s.cap_cents, "max_helpers": MAX_HELPERS}, deadline_s)
    finally:
        await sched.sandbox.shutdown()
        server.should_exit = True
        with contextlib.suppress(Exception):
            await asyncio.wait_for(st, 10)
        tracer.flush()
    res = grade_world(scenario, world, spent("openai_run"), time.time() - t0)
    await world.aclose()
    return res


def _chat_messages(html: str) -> list[dict]:
    from personalagents.bureau.world.serve import html_to_text

    return [
        {"sender": "kai" if i % 2 == 0 else "me", "body": ln}
        for i, ln in enumerate(html_to_text(html).splitlines())
        if ln
    ]


async def run_bench(task_ids: list[str], k: int = 1, held_out: set[str] | None = None) -> list[dict]:
    results: list[dict] = []
    base = Path("runs/bench") / time.strftime("%Y%m%d-%H%M%S")
    for tid in task_ids:
        for i in range(k):
            results.append(await run_one(tid, base / f"{tid}-{i}"))
    write_results(results, "runs/bench", held_out)
    return results
