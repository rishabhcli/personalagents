"""Wires one Bureau run: world + broker + gateway (uvicorn) + sandbox + scheduler. Used by `bureau run`."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from personalagents.bureau.scheduler import Scheduler
from personalagents.bureau.settings import BureauSettings

log = logging.getLogger("bureau.runner")

DEADLINES_S = {"small": 300.0, "stage": 150.0, "full": 900.0}


class AutoChannel:
    """Eval-mode approver: answers `YES <code>` for the pending batch. Every use is labelled in the events."""

    name = "auto"

    def __init__(self, broker: Any):
        self.broker = broker
        self._sent = asyncio.Event()

    def drain(self) -> None:
        self._sent.clear()

    async def send(self, text: str) -> None:
        self.broker.emit("note", body="AUTO-APPROVE (eval mode): no human in the loop", channel="auto")
        self._sent.set()

    async def replies(self) -> AsyncIterator[tuple[str, str]]:
        await self._sent.wait()
        row = self.broker.conn.execute(
            "SELECT code FROM approvals WHERE status = 'pending' ORDER BY id DESC"
        ).fetchone()
        if row is not None:
            yield ("auto", f"YES {row[0]}")
        await asyncio.Event().wait()


def local_midnight(ts: float) -> float:
    t = time.localtime(ts)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


class DayLedger:
    """OpenAI spend across runs. This db's rows count directly; runs in other dbs are appended to
    `<dir>/spend-<YYYY-MM-DD>.json` at run end, so the day ceiling holds across separate run directories."""

    def __init__(self, spend_dir: str | Path, db_id: str, now: Callable[[], float] = time.time):
        self.dir, self.db_id, self.now = Path(spend_dir), db_id, now

    def _file(self, ts: float | None = None) -> Path:
        return self.dir / f"spend-{time.strftime('%Y-%m-%d', time.localtime(ts or self.now()))}.json"

    def _entries(self) -> list[dict]:
        try:
            return json.loads(self._file().read_text())
        except (OSError, ValueError):
            return []

    def others_today(self) -> float:
        floor = local_midnight(self.now())
        return sum(
            float(e.get("openai_usd", 0))
            for e in self._entries()
            if e.get("db") != self.db_id and float(e.get("ts", 0)) >= floor
        )

    def record_run(self, run_id: str | None, openai_usd: float) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        entries = [e for e in self._entries() if not (e.get("db") == self.db_id and e.get("run") == run_id)]
        entries.append({"db": self.db_id, "run": run_id, "openai_usd": round(openai_usd, 6), "ts": self.now()})
        self._file().write_text(json.dumps(entries))


def make_ledger(broker: Any, day: DayLedger | None = None, now: Callable[[], float] = time.time):
    cols = (
        "agent_id",
        "role",
        "provider",
        "model",
        "tokens_in",
        "tokens_cached",
        "tokens_out",
        "cost_usd",
        "latency_ms",
        "effort",
        "tier",
        "team_id",
    )

    def ledger(row: dict) -> None:
        with broker._lock, broker.conn:
            agent = broker.conn.execute("SELECT role,team_id FROM agents WHERE id=?", (row["agent_id"],)).fetchone()
            if agent:
                row = {**row, "role": agent["role"], "team_id": agent["team_id"]}
            broker.conn.execute(
                f"INSERT INTO llm_usage({', '.join(cols)}, created_at) VALUES ({', '.join('?' * len(cols))}, ?)",
                (*(row.get(c) for c in cols), now()),
            )

    def _openai_since(floor: float) -> float:
        r = broker.conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0) FROM llm_usage WHERE provider LIKE 'openai%' AND created_at >= ?",
            (floor,),
        )
        return float(r.fetchone()[0])

    def spent_usd(scope: str) -> float:
        """'openai_run': this run's OpenAI spend; 'openai_day': since local midnight across all recorded runs."""
        if scope == "openai_day":
            return _openai_since(local_midnight(now())) + (day.others_today() if day else 0.0)
        run = broker.conn.execute("SELECT started_at FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()
        return _openai_since(float(run[0]) if run and run[0] else 0.0)

    return ledger, spent_usd


def budget_hit(spent: Callable[[str], float], settings: BureauSettings) -> bool:
    """True when the run ceiling or the day ceiling is reached (the gateway already answers 402 to agents)."""
    return spent("openai_run") >= settings.run_ceiling_usd or spent("openai_day") >= settings.openai_day_ceiling_usd


def send_run_receipt(s: Any, run_dir: Path, summary: dict, trace_url: str | None) -> dict:
    """Email the receipt when APPROVER_EMAIL is set. Never raises: a failure is logged and recorded."""
    import os

    to = os.environ.get("APPROVER_EMAIL", "").strip()
    if not to:
        return {"sent": False, "reason": "APPROVER_EMAIL not set"}
    try:
        from personalagents.bureau import email_channel as ec

        data, landed = ec.run_receipt_data(run_dir / "bureau.db", summary.get("run_id"))
        return {"sent": True, **ec.send_receipt(ec.PrimitiveClient(s), to, data, landed, trace_url)}
    except Exception as e:
        log.warning("receipt failed: %s", e)
        return {"sent": False, "error": f"{type(e).__name__}: {e}"[:300]}


async def run_bureau(
    objective: str | None,
    *,
    size: str = "small",
    sandbox: str = "host",
    approval: str = "ui",
    eval_mode: bool = False,
    tunnel: bool = False,
    bill_id: str | None = None,
    statement_cents: int | None = None,
    eval_amounts: list[int] | None = None,
    suppress_receipt: bool = False,
    seed: int = 1,
    deadline_s: float | None = None,
    run_dir: str | Path | None = None,
    resume: bool = False,
    settings: BureauSettings | None = None,
    llm: Any = None,
    spend_dir: str | Path = "runs",
    lessons_path: str | None = None,
    receipt: bool = False,
    swarm_policy: str | None = None,
    photon_fd: int | None = None,
    on_run_id: Callable[[str], None] | None = None,
) -> dict:
    names = [n.strip() for n in approval.split(",") if n.strip()]
    if "auto" in names and (names != ["auto"] or not eval_mode):
        raise SystemExit("--approval auto is eval-only and cannot be combined with other channels")
    bad = set(names) - {"ui", "photon", "email", "auto"}
    if bad or not names:
        raise SystemExit(f"unknown --approval channel(s): {sorted(bad) or approval!r}")
    import uvicorn
    import yaml

    from personalagents.bureau import db, improve
    from personalagents.bureau.approval import ApprovalService, PhotonChannel, UIChannel
    from personalagents.bureau.broker import Broker
    from personalagents.bureau.gateway import GatewayState, create_app
    from personalagents.bureau.llm import LLMRouter
    from personalagents.bureau.tracing import Tracer
    from personalagents.bureau.world import generate, serve

    s = settings or BureauSettings.from_env()
    s = replace(s, sandbox=sandbox, swarm_policy=swarm_policy or s.swarm_policy, run_mode="eval" if eval_mode else size)
    if bill_id:
        sandbox = "smol"
        tunnel = tunnel or s.executor_mode != "browser-payments"
        if s.swarm_policy != "flat":
            raise SystemExit("--bill uses a fixed two-reader assignment. Select --swarm-policy flat")
        if min(s.max_vms, s.max_agents_alive) < 3 or s.max_browsers < 1:
            raise SystemExit("--bill needs room for a lead, two readers and a browser")
        if not s.traceroot_api_key or not s.openai_api_key or not s.bedrock_api_key:
            raise SystemExit("--bill requires traceroot, OpenAI and Bedrock configuration")
        s = replace(s, sandbox=sandbox)
    if (tunnel or s.executor_mode == "browser-payments") and not s.notte_api_key:
        raise SystemExit("Notte browser mode requires NOTTE_API_KEY")
    if tunnel:
        s = replace(s, executor_mode="browser")
    elif s.executor_mode == "browser":
        raise SystemExit("browser mode requires --tunnel")
    elif s.executor_mode not in ("http", "browser-payments"):
        raise SystemExit("unknown BUREAU_EXECUTOR_MODE")
    if eval_mode and set(names) & {"email", "photon"}:
        raise SystemExit("evaluation runs use ui or auto approval only")
    run_id = f"bureau-{size}-{seed}-{time.strftime('%Y%m%d-%H%M%S')}"
    if s.swarm_policy!="flat":
        import secrets
        run_id+=f"-{s.swarm_policy}-{secrets.token_hex(3)}"
    if resume and (not run_dir or bill_id or eval_amounts or s.executor_mode != "http" or set(names) - {"ui", "auto"}):
        raise SystemExit("resume requires --run-dir and simulated accounts with UI or eval approval")
    run_dir = Path(run_dir or Path("runs") / run_id).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)

    import fcntl

    lock = (run_dir / ".writer").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise SystemExit("another scheduler owns this run") from None
    scenario_path = run_dir / "scenario.yaml"
    if resume:
        if not all((run_dir / f).is_file() for f in ("bureau.db", "world.db", "scenario.yaml")):
            raise SystemExit("missing run files")
        conn = db.connect(run_dir / "bureau.db")
        row = conn.execute("SELECT * FROM runs WHERE status='running'").fetchone()
        prior = json.loads(row["config_json"]) if row else {}
        if (
            not prior.get("deadline")
            or prior.get("approval") != names
            or prior.get("bill_id")
            or row["mode"] != s.run_mode
            or (objective and objective != row["objective"])
            or swarm_policy
            and swarm_policy != prior["swarm_policy"]
        ):
            raise SystemExit("only interrupted runs with the original scope, policy and approval mode can resume")
        budget = conn.execute("SELECT * FROM budget").fetchone()
        key = {"cap_cents": budget["cap_cents"], "do_not_touch": json.loads(budget["do_not_touch_json"])}
        objective, run_id = row["objective"], row["id"]
        s = replace(s, swarm_policy=prior["swarm_policy"])
        conn.close()
    else:
        if (run_dir / "bureau.db").exists() or (run_dir / "world.db").exists():
            raise SystemExit("run directory already contains a run. Choose a new --run-dir")
        scenario, key = generate.generate(seed, size)
    if eval_amounts:
        if not eval_mode or bill_id != "bill_baypower_dec":
            raise SystemExit("--eval-amounts requires --eval --bill bill_baypower_dec")
        generate.vary_power_bill(scenario, key, *eval_amounts)
    if not resume:
        scenario_path.write_text(yaml.safe_dump(scenario))
        (run_dir / "answer_key.json").write_text(json.dumps(key, indent=2))
    world = serve.WorldClient(scenario_path, run_dir / "world.db", resume=resume)
    from .bill_flow import BillFlow

    bill_flow = BillFlow(world, bill_id) if bill_id else None
    if statement_cents is not None:
        from .outcomes import cents, record

        if not bill_flow or cents(record(world, "bill", bill_id)["amount"]) != statement_cents:
            await world.aclose()
            raise SystemExit("forwarded statement does not match the portal")
    objective = objective or (bill_flow.objective if bill_flow else key["objective"])

    if on_run_id:
        on_run_id(run_id)
    conn = db.connect(run_dir / "bureau.db")
    db.init(conn)
    from .objectives import spending_limit

    cap = spending_limit(objective, min(s.cap_cents, key.get("cap_cents", s.cap_cents)))
    broker = Broker(conn, cap_cents=cap, do_not_touch=key.get("do_not_touch", []))
    day = DayLedger(spend_dir, str(run_dir / "bureau.db"))
    ledger, spent = make_ledger(broker, day)
    from .compute import ComputeLedger

    llm = llm or LLMRouter(
        s,
        ledger,
        spent,
        compute=ComputeLedger(spend_dir, str(run_dir / "bureau.db"), s, day.others_today()),
        broker=broker,
    )
    tracer = Tracer.from_settings(s)

    photon = None
    if names == ["auto"]:
        channels: list[Any] = [AutoChannel(broker)]
    else:
        channels = []
        for n in names:  # one channel per name, in the order given
            if n == "ui":
                channels.append(UIChannel())
            elif n == "photon":
                if photon_fd is not None:
                    from .photon_relay import RelayedPhotonChannel

                    photon = RelayedPhotonChannel(photon_fd)
                else:
                    photon = PhotonChannel(s)
                    photon.run_active = True
                channels.append(photon)
            elif n == "email":
                from personalagents.bureau import email_channel as ec

                channels.append(ec.EmailChannel(s, ec.PrimitiveClient(s)))
        if not any(isinstance(c, UIChannel) for c in channels):
            channels.append(UIChannel())  # the operator UI is always available
    approvals = ApprovalService(broker, channels)

    sb: Any = None
    identity = None
    tunnel_proc = None
    portal = None
    browser = None
    server = None
    server_task: asyncio.Task | None = None
    sched: Scheduler | None = None
    started_photon = False
    bridge: Any = None
    summary: dict = {}
    try:
        if bill_flow and not tracer.enabled:
            raise RuntimeError("traceroot is unavailable. Cannot start a bill run")
        if sandbox == "smol":
            import hashlib

            from personalagents.bureau.smol_sandbox import SmolSandbox

            prefix = "sw-" + hashlib.sha256(str(run_dir).encode()).hexdigest()[:12] + "-"
            sb = SmolSandbox(s, run_dir, prefix=prefix, interceptor_port=0)
            await sb.start()
            identity = sb.identity_for_port
        else:
            from personalagents.bureau.sandbox import HostSandbox

            sb = HostSandbox(run_dir)

        state = GatewayState(
            broker, llm, world, approvals, s, browser, tracer, identity_for_port=identity, bill_flow=bill_flow
        )
        if tunnel:
            from personalagents.bureau import browser as browser_mod

            portal, tunnel_proc, url = await browser_mod.open_portal(state, s)
            s = replace(s, public_base_url=url)
            browser = browser_mod.BrowserPool(s, url)
            if hasattr(llm, "settings"):
                llm.settings = s

            state.browser, state.settings = browser, s
        elif s.executor_mode == "browser-payments":
            from .browser import BrowserPool
            from .gateway import ProxyGate

            browser = state.browser = BrowserPool(s, "https://bureau.test", payment_portal=ProxyGate(state))
        lessons_used: list[str] = []
        if lessons_path and Path(lessons_path).exists():
            lessons = improve.load_lessons(lessons_path)
            state.lessons_block = improve.lessons_block(lessons)
            lessons_used = [le.id for le in lessons]
        app = create_app(state)
        server = uvicorn.Server(
            uvicorn.Config(app, host=s.gateway_host, port=s.gateway_port, log_level="warning", lifespan="on")
        )
        server_task = asyncio.create_task(server.serve())
        while not server.started:
            if server_task.done():
                server_task.result()
                raise RuntimeError("gateway server exited before starting")
            await asyncio.sleep(0.05)
        gateway_url = f"http://{s.gateway_host}:{s.gateway_port}"

        run_s = s
        sched = Scheduler(
            broker,
            sb,
            run_s,
            approvals,
            gateway_url,
            run_id=run_id,
            bill_flow=bill_flow,
            budget_exceeded=lambda: budget_hit(spent, run_s),
        )
        if hasattr(state, "on_stop"):
            state.on_stop = lambda: sched.stop("user")
        if photon is not None:
            await photon.start()
            started_photon = True
        bridge = improve.TraceBridge(broker, tracer)
        bridge.start()
        tracer.start_run(run_id, objective)
        summary = await sched.run(
            objective,
            {
                "cap_cents": broker.cap_cents,
                "lessons_used": lessons_used,
                "bill_id": bill_id,
                "statement_cents": statement_cents,
                "approval": names,
            },
            deadline_s or DEADLINES_S.get(size, 300.0),
            **({"resume": True} if resume else {}),
        )
        summary["lessons_used"] = lessons_used
        if bill_flow:
            summary["bill_id"] = bill_id
            summary["approval_channels"] = names
            from .bill_report import bill_report

            report = bill_report(run_dir)
            summary["payment"] = report["payment"]
            if summary["status"] == "done" and not report["trusted_completion"]:
                summary["status"] = "done: unverified"
            (run_dir / "bill-report.json").write_text(json.dumps(report, indent=2))
    finally:
        if bridge is not None:
            with contextlib.suppress(Exception):
                await bridge.stop()
        if photon is not None:
            if started_photon:
                with contextlib.suppress(Exception):
                    await photon.stop()
        with contextlib.suppress(Exception):
            day.record_run(run_id, spent("openai_run"))
        with contextlib.suppress(Exception):
            await world.aclose()
        if sb is not None:
            with contextlib.suppress(Exception):
                await sb.shutdown()
        if browser is not None:
            with contextlib.suppress(Exception):
                await browser.close_all()
        if tunnel_proc is not None:
            with contextlib.suppress(Exception):
                browser_mod.stop_tunnel(tunnel_proc)
        if portal is not None:
            with contextlib.suppress(Exception):
                await portal.close()
        if server is not None:
            server.should_exit = True
        if server_task is not None:
            if not server_task.done():
                with contextlib.suppress(Exception, asyncio.CancelledError):
                    await asyncio.wait_for(server_task, 10)
            elif not server_task.cancelled():
                server_task.exception()  # retrieve, so it is never "never retrieved"
        if (
            not eval_mode
            and not suppress_receipt
            and summary.get("run_id")
            and (receipt or summary.get("landed"))
            and (not bill_flow or summary.get("payment"))
        ):
            summary["receipt"] = send_run_receipt(s, run_dir, summary, getattr(tracer, "trace_url", None))
        with contextlib.suppress(Exception):
            tracer.flush()
        lock.close()
    summary["run_dir"] = str(run_dir)
    return summary
