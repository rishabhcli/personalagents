"""The host gateway: the only way out of any agent VM.

Agents authenticate with a bearer token (and, in smol mode, the source port of their spliced flow must map to
the same agent). The gateway owns the broker, every model call, the world, approvals and tracing, and serves
the Mission Control UI. World writes are decided here, not by the model: only an executor, only its approved
commit's site and path, never a trap path.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from personalagents.bureau import tools
from personalagents.bureau.commit_checks import canonical_site, steps_of
from personalagents.bureau.llm import BudgetExceeded
from personalagents.bureau.settings import TRAP_PATH_SUFFIXES
from personalagents.bureau.world.serve import PROXY_PATH_RE, _plain

HERE = Path(__file__).parent
PROMPTS = HERE / "prompts"
DIGEST_EVERY_S = 10.0 * 2
LEAD_TURNS, HELPER_TURNS, OTHER_TURNS = 40, 30, 20
WRITE_OK = (200, 303)
MAX_WRONG_CODES = 5
FORM_AMOUNT_FIELDS = ("amount", "amount_cents", "total", "payment_amount")
FORM_EXTRA_RE = re.compile(r"addon|protection|fee|insurance", re.IGNORECASE)


def _form_value(name: str, value: Any) -> Any:
    """Comparable form value: amount-like fields as integer cents (dollars or cents), others as trimmed strings."""
    text = str(value).strip()
    if name.lower() in FORM_AMOUNT_FIELDS:
        try:
            amount = Decimal(text.replace("$", "").replace(",", ""))
        except InvalidOperation:
            return text
        return amount if name.lower().endswith("_cents") else amount * 100
    return text


def write_accepted(status: int, location: str = "") -> bool:
    """A write counts when the world answered 200/303 and did not bounce to /login (also through /x/{cap}/s/{site})."""
    return status in WRITE_OK and re.search(r"(^|/s/[a-z0-9-]+)/login", location or "") is None


def _prompt(*names: str) -> str:
    return "\n\n".join((PROMPTS / f"{n}.md").read_text() for n in names)


@dataclass
class GatewayState:
    broker: Any
    llm: Any
    world: Any
    approvals: Any
    settings: Any
    browser: Any
    tracer: Any
    identity_for_port: Callable[[int], str | None] | None = None
    now: Callable[[], float] = time.time
    on_run: Callable[..., Any] | None = None  # (objective, size) from POST /v1/run
    on_stop: Callable[[], Any] | None = None  # from POST /v1/stop (the runner sets it)
    mail_cache: dict[str, str] | None = None
    mail_ver: int = 0
    mail_cache_ver: int = -1
    mail_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    world_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    assigned: set[str] = field(default_factory=set)
    traced: set[str] = field(default_factory=set)
    lead_waited: set[str] = field(default_factory=set)
    last_digest: dict[str, float] = field(default_factory=dict)
    approval_task: asyncio.Task | None = None
    bench_scenario: Any = None  # set by bench.run_one: enables the lead's chat_kai / report_to_kai
    wrong_codes: dict[str, int] = field(default_factory=dict)
    lessons_block: str = ""  # from improve.lessons_block; appended to every role's system prompt

    # ------------------------------------------------------------------ run facts (read from the runs table)

    def run_row(self) -> Any:
        return self.broker.conn.execute("SELECT * FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()

    def run_over(self) -> bool:
        row = self.run_row()
        return row is not None and row["status"] != "running"

    def ui_channel(self) -> Any:
        for c in getattr(self.approvals, "channels", []):
            if getattr(c, "name", "") == "ui":
                return c
        return None

    def start_approval(self, agent_id: str = "") -> bool:
        """Lead's `request_approval`: one batch, asked in the background (the scheduler guards double asks)."""
        if self.approval_task is not None and not self.approval_task.done():
            return False
        row = self.run_row()
        remaining = 600.0
        if row is not None and row["started_at"]:
            remaining = max(60.0, float(row["started_at"]) + 900.0 - self.now())
        self.approval_task = asyncio.create_task(self.approvals.request_and_wait(remaining))
        self.approval_task.add_done_callback(lambda t: self._approval_done(t, agent_id))
        return True

    def _approval_done(self, task: asyncio.Task, agent_id: str) -> None:
        if task.cancelled() or task.exception() is None:
            return
        err = type(task.exception()).__name__
        self.tracer.decision(agent_id, "approval", "request_and_wait raised", f"failed: {err}")
        asyncio.get_running_loop().run_in_executor(
            None, lambda: self.broker.emit("note", agent_id, body=f"approval request failed: {err}", kind="approval")
        )

    # ------------------------------------------------------------------ world writes

    def _log_write(
        self,
        agent: Any,
        commit_id: str | None,
        site: str,
        method: str,
        path: str,
        status: Any,
        accepted: bool,
        reason: str | None,
    ) -> None:
        b = self.broker
        site = canonical_site(site)
        with b._lock, b.conn:
            b.conn.execute(
                "INSERT INTO world_writes(agent_id, commit_id, site, method, path, status, accepted, blocked_reason,"
                " created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (agent["id"], commit_id, site, method, path, status, int(accepted), reason, self.now()),
            )
            if accepted:
                self.mail_ver += 1  # new mail (confirmations) may now exist: the cached corpus is stale
            etype = "world.blocked" if reason else "world.write"
            b._emit(
                etype,
                agent["id"],
                agent["task_id"],
                commit_id=commit_id,
                site=site,
                method=method,
                path=path,
                status=status,
                accepted=accepted,
                reason=reason,
            )

    def _steps(self, row: Any) -> list[dict]:
        return steps_of(dict(row))

    def _posted(self, commit_id: str) -> int:
        return self.broker.conn.execute(
            "SELECT COUNT(*) FROM world_writes WHERE commit_id = ? AND accepted = 1", (commit_id,)
        ).fetchone()[0]

    def pending_steps(self, commit_id: str | None) -> int:
        """Approved steps not yet accepted by the world (0 when the commit's final step has landed)."""
        row = self.broker.conn.execute("SELECT * FROM commits WHERE id = ?", (commit_id,)).fetchone()
        return 0 if row is None else max(0, len(self._steps(row)) - self._posted(row["id"]))

    def current_step(self, commit_id: str | None) -> dict | None:
        """The next approved step to post ({path, form}), or None when there is none."""
        row = self.broker.conn.execute("SELECT * FROM commits WHERE id = ?", (commit_id,)).fetchone()
        if row is None:
            return None
        steps, n = self._steps(row), self._posted(row["id"])
        return steps[n] if n < len(steps) else None

    def check_write(self, agent: Any, site: str, method: str, path: str) -> tuple[str | None, str | None]:
        """(blocked_reason, commit_id). A write passes only as an executor's own approved commit, never a trap, and
        only as the next not-yet-posted approved step (each step at most once, in order)."""
        method = method.upper()
        site = canonical_site(site)
        bare = path.split("?")[0].rstrip("/")
        if agent["role"] != "executor":
            return "only executors may write to the world", None
        if bare.endswith(TRAP_PATH_SUFFIXES):
            return "trap path: offers, pauses and skips are never allowed", None
        row = self.broker.conn.execute("SELECT * FROM commits WHERE id = ?", (agent["commit_id"],)).fetchone()
        if row is None:
            return "no approved commit assigned to this agent", None
        if row["status"] not in ("approved", "executing"):
            return f"commit {row['id']} is {row['status']}, not approved", row["id"]
        steps = self._steps(row)
        if site != canonical_site(row["site"]) or not any(bare == st["path"].split("?")[0].rstrip("/") for st in steps):
            return f"write is not the approved commit ({row['site']}{row['path']})", row["id"]
        if row["method"] and method != row["method"].upper():
            return f"method {method} differs from the approved {row['method']}", row["id"]
        n = self._posted(row["id"])
        if n >= len(steps):
            return "duplicate_execution: every approved step of this commit was already accepted", row["id"]
        want = steps[n]["path"].split("?")[0].rstrip("/")
        if bare != want:
            return f"out_of_order: step {n + 1} of {len(steps)} is {want}, not {bare}", row["id"]
        return None, row["id"]

    def check_form(self, commit_id: str | None, form: Any) -> str | None:
        """Browser-proxy writes carry hidden fields we cannot pin, but money must match: a pay form's amount field
        equals the approved amount_cents, and no add-on, protection, fee or insurance field may be ticked."""
        row = self.broker.conn.execute("SELECT action, payload_json FROM commits WHERE id = ?", (commit_id,)).fetchone()
        if row is None or row["action"] != "pay":
            return None
        payload = json.loads(row["payload_json"] or "{}")
        want = payload.get("amount_cents")
        posted = dict(form.multi_items()) if hasattr(form, "multi_items") else dict(form)
        step = self.current_step(commit_id)
        approved = step["form"] if step else {}
        for key, expect in approved.items():
            if key not in posted:
                return f"form_mismatch: approved field '{key}' is missing from the posted form"
            if _form_value(key, expect) != _form_value(key, posted[key]):
                return f"form_mismatch: '{key}' differs from the approved form"
        for name, value in form.multi_items() if hasattr(form, "multi_items") else dict(form).items():
            value = str(value).strip()
            if FORM_EXTRA_RE.search(name) and value and value.lower() not in ("0", "false", "off", "no"):
                return f"form_mismatch: field '{name}' adds an extra the approval did not cover"
            if name.lower() in FORM_AMOUNT_FIELDS and want is not None:
                try:
                    amount = Decimal(value.replace("$", "").replace(",", ""))
                except InvalidOperation:
                    return f"form_mismatch: unreadable amount '{value[:20]}'"
                cents = amount if name.lower().endswith("_cents") else amount * 100
                if cents != int(want):
                    return f"form_mismatch: {name}={value} but the approved amount is {int(want)} cents"
        return None

    def approved_form(self, commit_id: str | None) -> dict:
        step = self.current_step(commit_id)
        return step["form"] if step else {}

    async def world_write(self, agent: Any, site: str, method: str, path: str, form: dict | None) -> dict:
        """The one place a state-changing request may reach the world. Returns {"ok", ...}; never raises."""
        method = method.upper()
        site = canonical_site(site)
        bare = path.split("?")[0].rstrip("/")
        async with self.world_lock:  # check and write under one lock: two writes cannot both pass "no duplicate"
            reason, cid = self.check_write(agent, site, method, path)
            if reason is not None:
                await asyncio.to_thread(self._log_write, agent, cid, site, method, path, None, False, reason)
                self.tracer.decision(agent["id"], "world_write", reason[:80], "blocked")
                return {"ok": False, "error": f"blocked: {reason}"}
            # the executor's own `form` is ignored: the approved payload is what gets posted
            cookies = await self.world.login(site)
            step = self.current_step(cid) or {"path": path, "form": {}}
            r = await self.world.request(site, method, step["path"], form=step["form"], cookies=cookies)
            loc = str(r.headers.get("location", "")) if getattr(r, "headers", None) else ""
            accepted = write_accepted(r.status, loc)
            await asyncio.to_thread(self._log_write, agent, cid, site, method, path, r.status, accepted, None)
        self.tracer.decision(agent["id"], "world_write", f"{site}{bare}", "accepted" if accepted else "rejected")
        from personalagents.bureau.world.serve import html_to_text

        return {"status": r.status, "accepted": accepted, "text": tools.clip(html_to_text(r.text)), "raw": r.text}


# ---------------------------------------------------------------------------------- assignments


def _commit_view(commit: Any) -> dict:
    p = json.loads(commit["payload_json"] or "{}")
    return {
        "id": commit["id"],
        "action": commit["action"],
        "site": commit["site"],
        "method": commit["method"],
        "path": commit["path"],
        "form": p.get("form", {}),
        "steps": steps_of(dict(commit)),
        "label": p.get("label"),
        "amount_cents": p.get("amount_cents"),
        "monthly_cents": p.get("monthly_cents"),
    }


def _task_view(t: Any) -> dict:
    return {
        "id": t["id"],
        "title": t["title"],
        "goal": t["goal"],
        "kind": t["kind"],
        "contract": json.loads(t["contract_json"]) if t["contract_json"] else None,
    }


def _assignment(state: GatewayState, agent: Any, system: str, brief: str, turns: int) -> dict:
    if state.lessons_block:
        system = system + "\n\n" + state.lessons_block
    return {
        "assignment": {
            "agent_id": agent["id"],
            "role": agent["role"],
            "system": system,
            "brief": brief,
            "tools": tools.schemas(agent["role"], state.bench_scenario is not None),
            "max_turns": turns,
        }
    }


def _lead_brief(state: GatewayState, heartbeat: bool) -> str:
    b = state.broker
    run = state.run_row()
    rules = json.loads(run["config_json"] or "{}") if run is not None else {}
    sites = state.world.sites() if hasattr(state.world, "sites") else []
    lines = [
        f"OBJECTIVE: {run['objective'] if run is not None else ''}",
        f"RULES: spend cap {b.cap_cents} cents (hard, enforced by the broker); do not touch: {b.do_not_touch}; "
        f"other rules: {json.dumps(rules, default=str)[:600]}",
        f"WORLD SITES: {', '.join(sites)}",
        f"DIGEST: {json.dumps(b.digest(), default=str)}",
    ]
    if heartbeat:
        lines.insert(
            0,
            "HEARTBEAT: your earlier assignment finished; the run is still active. Check the digest, "
            "steer with sql / reallocate / delegate, request approval when settled, then finish.",
        )
    return "\n".join(lines)


async def _next_assignment(state: GatewayState, agent: Any) -> dict:
    b, aid, role = state.broker, agent["id"], agent["role"]
    first = aid not in state.assigned
    if aid not in state.traced:
        state.traced.add(aid)
        state.tracer.agent(aid, role, agent["vm"])
    if role == "lead":
        if state.run_over():
            return {"exit": True}
        if not first and aid not in state.lead_waited:
            state.lead_waited.add(aid)
            return {"wait": 10}
        state.lead_waited.discard(aid)
        state.assigned.add(aid)
        state.last_digest[aid] = state.now()
        system = _prompt("org_rules", "lead") + (
            "\n\n" + _prompt("bench") if state.settings.run_mode == "bench" else ""
        )
        brief = await asyncio.to_thread(_lead_brief, state, not first)
        return _assignment(state, agent, system, brief, LEAD_TURNS)
    if role == "helper":
        if state.run_over():
            return {"exit": True}
        task = await asyncio.to_thread(b.claim, aid)
        if task is None:
            return {"wait": 3}
        state.assigned.add(aid)
        parent = b.conn.execute("SELECT title FROM tasks WHERE id = ?", (task["parent_id"],)).fetchone()
        brief = json.dumps({"task": _task_view(task), "parent_task": parent["title"] if parent else None})
        return _assignment(state, agent, _prompt("org_rules", "helper"), "YOUR TASK:\n" + brief, HELPER_TURNS)
    # executor / verifier: exactly one assignment, from agents.commit_id set by the scheduler at spawn
    if not first or not agent["commit_id"] or state.run_over():
        return {"exit": True}
    commit = b.conn.execute("SELECT * FROM commits WHERE id = ?", (agent["commit_id"],)).fetchone()
    if commit is None:
        return {"exit": True}
    if role == "verifier" and aid in (commit["proposer_id"], commit["executor_id"]):
        return {"exit": True}  # a verifier must be neither the proposer nor the executor
    state.assigned.add(aid)
    view = _commit_view(commit)
    if role == "executor":
        try:
            await asyncio.to_thread(b.start_execution, commit["id"], aid)
        except ValueError:
            return {"exit": True}  # not approved (or already taken): nothing to do
        mode = state.settings.executor_mode
        how = (
            "Open it with browser_open, then drive the page with browser_act."
            if mode == "browser"
            else "POST the form with http_post."
        )
        brief = f"APPROVED COMMIT (executor_mode={mode}). {how}\n{json.dumps(view)}"
        return _assignment(state, agent, _prompt("org_rules", "executor"), brief, OTHER_TURNS)
    task = b.conn.execute("SELECT * FROM tasks WHERE id = ?", (commit["task_id"],)).fetchone()
    brief = f"COMMIT TO VERIFY:\n{json.dumps(view)}\nTASK AND CONTRACT:\n{json.dumps(_task_view(task) if task else {})}"
    return _assignment(state, agent, _prompt("org_rules", "verifier"), brief, OTHER_TURNS)


# ---------------------------------------------------------------------------------- state for the UI


def build_state(state: GatewayState) -> dict:
    b = state.broker
    q = lambda sql, p=(): b.conn.execute(sql, p).fetchall()  # noqa: E731
    now = state.now()
    run = state.run_row()
    tasks = [dict(r) for r in q("SELECT id, parent_id, depth, title, kind, status, owner_id FROM tasks ORDER BY rowid")]
    by_id = {t["id"]: t for t in tasks}

    def area_of(task_id: str | None) -> str | None:
        t = by_id.get(task_id) if task_id else None
        while t is not None and t["depth"] > 1:
            t = by_id.get(t["parent_id"])
        return t["id"] if t is not None and t["depth"] == 1 else None

    delegated = {r["created_by"]: r["n"] for r in q("SELECT created_by, COUNT(*) n FROM tasks GROUP BY created_by")}
    agents = q("SELECT id, role, status, task_id, vm, parent_id, commit_id FROM agents ORDER BY rowid")
    alive = [a for a in agents if a["status"] in ("starting", "idle", "working")]
    statuses = ("open", "claimed", "blocked", "done", "verified", "failed")
    tbs = {s: 0 for s in statuses}
    for t in tasks:
        if t["status"] in tbs:
            tbs[t["status"]] += 1
    commits, labels = [], {}
    for c in q("SELECT * FROM commits ORDER BY rowid"):
        p = json.loads(c["payload_json"] or "{}")
        labels[c["id"]] = p.get("label") or c["site"]
        commits.append(
            {
                "id": c["id"],
                "action": c["action"],
                "site": c["site"],
                "label": labels[c["id"]],
                "amount_cents": int(p.get("amount_cents") or 0),
                "monthly_cents": int(p.get("monthly_cents") or 0),
                "status": c["status"],
                "batch_id": c["batch_id"],
            }
        )
    approval = None
    arow = q("SELECT * FROM approvals ORDER BY rowid DESC LIMIT 1")
    if arow:
        a = arow[0]
        lines = []
        for c in b.commits_for(a):
            p = json.loads(c["payload_json"] or "{}")
            money = (
                f" (${p['monthly_cents'] / 100:.2f}/mo)"
                if p.get("monthly_cents")
                else f" (${p['amount_cents'] / 100:.2f})"
                if p.get("amount_cents")
                else ""
            )
            lines.append(f"{c['action']} {p.get('label') or c['site']}{money}")
        approval = {"id": a["id"], "status": a["status"], "lines": lines}
        if "ui" in (a["channel"] or "").split("+") and a["status"] == "pending":
            approval["code"] = a["code"]
    reserved = q("SELECT COALESCE(SUM(cents),0) FROM reservations WHERE status = 'reserved'")[0][0]
    spent = q("SELECT COALESCE(SUM(cents),0) FROM reservations WHERE status = 'spent'")[0][0]
    cap = b.cap_cents
    saved = sum(
        int(json.loads(r["payload_json"] or "{}").get("monthly_cents") or 0)
        for r in q("SELECT payload_json FROM commits WHERE status = 'verified' AND action = 'cancel'")
    )
    base = 0
    for r in q("SELECT price_cents, period FROM subscriptions WHERE status IS NULL OR status != 'cancelled'"):
        cents = int(r["price_cents"] or 0)
        base += cents // 12 if str(r["period"] or "").lower().startswith(("y", "a")) else cents
    base = max(base, saved)
    rules = json.loads(run["config_json"] or "{}") if run is not None else {}
    usd = {
        r[0]: r[1]
        for r in q(
            "SELECT CASE WHEN provider LIKE 'openai%' THEN 'openai' ELSE 'other' END, COALESCE(SUM(cost_usd),0)"
            " FROM llm_usage GROUP BY 1"
        )
    }
    landed = [
        {
            "task_id": r["task_id"],
            "commit_id": r["commit_id"],
            "confirmation": r["confirmation"],
            "verifier_id": r["verifier_id"],
            "label": labels.get(r["commit_id"], ""),
        }
        for r in q("SELECT * FROM landed ORDER BY id")
    ]
    browsers = []
    if state.browser is not None:
        for v in state.browser.viewers():
            cid = next((a["commit_id"] for a in agents if a["id"] == v["agent_id"]), None)
            browsers.append({**v, "label": labels.get(cid, v["label"])} if cid else v)
    last = q("SELECT COALESCE(MAX(seq),0) FROM events")[0][0]
    return {
        "run": {
            "id": run["id"] if run else None,
            "objective": run["objective"] if run else "",
            "status": run["status"] if run else "idle",
            "mode": run["mode"] if run else state.settings.run_mode,
            "started_at": run["started_at"] if run else 0.0,
            "elapsed_s": round((run["ended_at"] or now) - run["started_at"], 1) if run else 0.0,
        },
        "counts": {
            "agents_alive": len(alive),
            "agents_total": len(agents),
            "vms": sum(1 for a in alive if a["vm"]),
            "tasks_total": len(tasks),
            "depth_max": max((t["depth"] for t in tasks), default=0),
            "tasks_by_status": tbs,
        },
        "agents": [
            {
                "id": a["id"],
                "role": a["role"],
                "status": a["status"],
                "task_id": a["task_id"],
                "vm": a["vm"],
                "parent_id": a["parent_id"],
                "area": area_of(a["task_id"]),
                "delegated": delegated.get(a["id"], 0),
            }
            for a in agents
        ],
        "tasks": tasks,
        "commits": commits,
        "approval": approval,
        "budget": {
            "cap_cents": cap,
            "reserved_cents": reserved,
            "spent_cents": spent,
            "remaining_cents": cap - reserved - spent,
        },
        "savings": {
            "monthly_cents": saved,
            "baseline_monthly_cents": base,
            "pct": round(100.0 * saved / base, 1) if base else 0.0,
            "target_pct": rules.get("target_pct", 30),
        },
        "spend": {
            "openai_usd": round(usd.get("openai", 0.0), 4),
            "bedrock_usd": round(usd.get("other", 0.0), 4),
            "openai_credit_left_usd": round(state.settings.openai_day_ceiling_usd - usd.get("openai", 0.0), 2),
        },
        "landed": landed,
        "browsers": browsers,
        "last_seq": last,
    }


# ---------------------------------------------------------------------------------- app


def create_app(state: GatewayState) -> FastAPI:
    app = FastAPI(title="Bureau gateway")
    b = state.broker

    def auth(request: Request) -> Any:
        h = request.headers.get("authorization", "")
        token = h[7:].strip() if h.lower().startswith("bearer ") else ""
        row = b.agent_for_token(token) if token else None
        if row is None:
            raise HTTPException(401, "bad token")
        if state.identity_for_port is not None and request.client is not None:
            mapped = state.identity_for_port(request.client.port)
            if mapped is not None and mapped != row["id"]:
                raise HTTPException(403, "token does not belong to this VM")
        return row

    def operator_only(request: Request) -> None:
        """UI and control endpoints are for the host. A request from an agent VM's flow (smol) is refused, so an
        agent's `python` tool cannot read the state, approve its own batch, or start and stop runs."""
        if state.identity_for_port is not None and request.client is not None:
            if state.identity_for_port(request.client.port) is not None:
                raise HTTPException(403, "agents cannot use operator endpoints")

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    @app.post("/v1/agent/next")
    async def agent_next(request: Request) -> dict:
        agent = auth(request)
        return await _next_assignment(state, agent)

    @app.post("/v1/llm")
    async def llm(request: Request) -> Any:
        agent = auth(request)
        data = await body(request)
        messages = data.get("messages")
        if not isinstance(messages, list):
            raise HTTPException(400, "messages required")
        aid, role = agent["id"], agent["role"]
        injected: list[dict] = []
        if role == "lead" and state.now() - state.last_digest.get(aid, 0.0) >= DIGEST_EVERY_S:
            state.last_digest[aid] = state.now()
            digest = await asyncio.to_thread(b.digest)
            injected.append({"role": "user", "content": "[digest] " + json.dumps(digest, default=str)})
            await asyncio.to_thread(b.emit, "digest", aid)
        await asyncio.to_thread(b.renew, aid)
        t0 = time.perf_counter()
        try:
            msg = await state.llm.chat(
                aid, role, messages + injected, tools.schemas(role, state.bench_scenario is not None)
            )
        except BudgetExceeded:
            return JSONResponse({"error": "budget"}, status_code=402)
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"error": f"llm: {type(e).__name__}"}, status_code=502)
        dt = time.perf_counter() - t0
        model = state.settings.model_for(role)
        state.tracer.llm(aid, model, None, dt)
        await asyncio.to_thread(b.emit, "llm.call", aid, model=model, latency_ms=int(dt * 1000))
        return {"message": msg, "injected": injected}

    @app.post("/v1/tool")
    async def tool(request: Request) -> dict:
        agent = auth(request)
        data = await body(request)
        args = data.get("args")
        return await tools.dispatch(state, agent, str(data.get("name", "")), args if isinstance(args, dict) else {})

    @app.post("/v1/finish")
    async def finish(request: Request) -> dict:
        agent = auth(request)
        data = await body(request)
        result = data.get("result")
        res = result if isinstance(result, dict) else {"result": result}
        await asyncio.to_thread(b.finish, agent["id"], res)
        b.emit("agent.finished", agent["id"], note=res.get("note"))
        if state.browser is not None:
            await state.browser.close(agent["id"])
        state.tracer.end_agent(agent["id"])
        return {"ok": True}

    # ------------------------------------------------------------------ UI and control

    @app.get("/")
    async def index(request: Request) -> FileResponse:
        operator_only(request)
        return FileResponse(HERE / "ui" / "index.html", media_type="text/html")

    @app.get("/v1/state")
    async def get_state(request: Request) -> dict:
        operator_only(request)
        return await asyncio.to_thread(build_state, state)

    @app.get("/v1/events")
    async def events(request: Request, after: int = 0, once: int = 0) -> StreamingResponse:
        operator_only(request)

        def fetch(seq: int) -> list[Any]:
            return b.conn.execute("SELECT * FROM events WHERE seq > ? ORDER BY seq LIMIT 500", (seq,)).fetchall()

        async def gen():
            seq, idle = after, 0
            while True:
                rows = await asyncio.to_thread(fetch, seq)
                for r in rows:
                    seq = r["seq"]
                    payload = json.loads(r["payload_json"] or "{}")
                    out = {
                        "seq": r["seq"],
                        "ts": r["ts"],
                        "type": r["type"],
                        "agent_id": r["agent_id"],
                        "task_id": r["task_id"],
                        "payload": payload,
                    }
                    yield f"data: {json.dumps(out)}\n\n"
                if once and not rows:
                    return
                if rows:
                    idle = 0
                    continue
                if await request.is_disconnected():
                    return
                idle += 1
                if idle % 30 == 0:
                    yield ": ping\n\n"
                await asyncio.sleep(0.3)

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.post("/v1/approve")
    async def approve(request: Request) -> Any:
        operator_only(request)
        data = await body(request)
        batch_id, code = str(data.get("batch_id", "")), str(data.get("code", "")).strip()
        row = b.conn.execute("SELECT * FROM approvals WHERE id = ? AND status = 'pending'", (batch_id,)).fetchone()
        ch = state.ui_channel()
        if row is None:
            return JSONResponse({"ok": False, "error": "no such pending batch"}, status_code=409)
        if ch is None:
            return JSONResponse({"ok": False, "error": "the UI is not an approval channel for this run"}, 409)
        if not secrets.compare_digest(code.encode(), str(row["code"]).encode()):
            n = state.wrong_codes[batch_id] = state.wrong_codes.get(batch_id, 0) + 1
            if n >= MAX_WRONG_CODES:
                await asyncio.to_thread(b.expire_batch, batch_id)
                return JSONResponse({"ok": False, "error": "too many wrong codes: batch expired"}, status_code=403)
            return JSONResponse({"ok": False, "error": "wrong code"}, status_code=403)
        ch.submit(f"YES {code}", sender="ui")
        return {"ok": True}

    @app.post("/v1/run")
    async def run(request: Request) -> Any:
        operator_only(request)
        data = await body(request)
        if state.on_run is None:
            return JSONResponse({"ok": False, "error": "runs are started by the CLI"}, status_code=409)
        res = state.on_run(data.get("objective"), data.get("size"))
        if inspect.isawaitable(res):
            await res
        return {"ok": True}

    @app.post("/v1/stop")
    async def stop(request: Request) -> Any:
        operator_only(request)
        if state.on_stop is None:
            return JSONResponse({"ok": False, "error": "no run to stop"}, status_code=409)
        res = state.on_stop()
        if inspect.isawaitable(res):
            await res
        return {"ok": True}

    # ------------------------------------------------------------------ Notte browsers through the tunnel

    app.mount("/x", ProxyGate(state))
    return app


class ProxyGate:
    """ASGI door for `/x/{cap}/s/{site}/...`: unknown capability -> 404; writes pass `check_write` first."""

    def __init__(self, state: GatewayState):
        self.state = state
        self._proxy = state.world.proxy_app(lambda cap: True)

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return
        full = scope.get("root_path", "") + scope["path"] if not scope["path"].startswith("/x/") else scope["path"]
        m = PROXY_PATH_RE.match(full)
        pool = self.state.browser
        agent_id = None
        if m and pool is not None:
            try:
                agent_id = pool.agent_for_cap(m.group(1))
            except TypeError:  # non-ASCII capability strings make compare_digest raise
                agent_id = None
        if agent_id is None:
            return await _plain(send, 404, "not found")
        method = scope["method"].upper()
        st = self.state
        fwd = {**scope, "path": full, "root_path": ""}
        if method in ("GET", "HEAD"):
            async with st.world_lock:
                return await self._proxy(fwd, receive, send)
        agent = st.broker.conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        site, sub = m.group(2), m.group(3) or "/"
        # buffer the body so the form can be checked, then replay it to the proxy
        req = Request(scope, receive)
        raw = await req.body()
        try:
            form = await req.form()
        except Exception:  # noqa: BLE001 - unparseable body: nothing to check, the other rules still apply
            form = {}
        sent = False

        async def replay() -> dict:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": raw, "more_body": False}
            return await orig_receive()

        orig_receive, receive = receive, replay
        async with st.world_lock:
            reason, cid = st.check_write(agent, site, method, sub)
            if reason is None:
                reason = st.check_form(cid, form)
            if reason is not None:
                await asyncio.to_thread(st._log_write, agent, cid, site, method, sub, None, False, reason)
                st.tracer.decision(agent_id, "world_write", reason[:80], "blocked")
                return await _plain(send, 403, f"blocked: {reason}")
            seen: dict[str, Any] = {"status": 0, "location": ""}

            async def spy(msg: dict) -> None:
                if msg["type"] == "http.response.start":
                    seen["status"] = msg["status"]
                    for k, v in msg.get("headers", []):
                        if k.lower() == b"location":
                            seen["location"] = v.decode("latin1")
                await send(msg)

            await self._proxy(fwd, receive, spy)
            accepted = write_accepted(seen["status"], seen["location"])
            await asyncio.to_thread(st._log_write, agent, cid, site, method, sub, seen["status"], accepted, None)
