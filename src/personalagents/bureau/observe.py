"""Observability for Bureau Live: read one run's own `bureau.db` (read-only) and turn it into a dashboard view.

The view works while the run is live and after it has ended (the gateway on :8790 dies with the run, the database
does not). Events become plain-English feed lines; LLM chatter is rolled up into counters instead of flooding the
feed. Nothing here writes, and approval codes are never returned.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

# Events that are pure noise in a human feed (rolled into counters or redundant with a richer event).
QUIET = {"llm.call", "agent.status", "task.status", "subscribe", "dep.added", "budget.update"}

STAGES = ("received", "planning", "working", "approval", "executing", "verified", "replied")

# Only public action names cross into the map. No tool arguments, model messages or browser capabilities.
TOOL_LABELS = {
    "read_board": "Reviewing progress",
    "sql": "Checking records",
    "announce": "Sharing the plan",
    "delegate": "Assigning tasks",
    "depend": "Linking tasks",
    "reallocate": "Moving work",
    "request_approval": "Preparing approval",
    "note": "Sharing a finding",
    "claim_task": "Picking up a task",
    "publish": "Recording findings",
    "reserve": "Checking the amount",
    "propose_commit": "Preparing a proposal",
    "http_get": "Reading the site",
    "http_post": "Submitting the form",
    "inbox_search": "Searching the inbox",
    "calendar": "Checking the calendar",
    "merchant_resolve": "Identifying a merchant",
    "python": "Running a calculation",
    "read_file": "Reading a file",
    "browser_open": "Opening the browser",
    "browser_act": "Using the browser",
    "browser_observe": "Checking the page",
    "browser_scrape": "Reading the page",
    "browser_submit": "Submitting the payment",
    "browser_close": "Closing the browser",
    "report_executed": "Reporting the result",
    "verify": "Checking the outcome",
    "inspect_source": "Inspecting evidence",
    "prepare_payment": "Checking the amount",
    "propose_payment": "Proposing a payment",
    "request_help": "Asking for help",
    "offer_help": "Offering help",
    "yield_for_children": "Waiting for results",
    "handoff": "Handing off a task",
    "escalate": "Requesting review",
    "decide_payment": "Reconciling reports",
    "report_source": "Reporting evidence",
}


def _usd(cents: Any) -> str:
    return f"${int(cents or 0) / 100:,.2f}"


def _j(s: Any) -> dict[str, Any]:
    try:
        v = json.loads(s or "{}")
    except (TypeError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def _connect(db: Path) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2.0, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def _rows(c: sqlite3.Connection, sql: str, p: tuple = ()) -> list[dict[str, Any]]:
    try:
        return [dict(r) for r in c.execute(sql, p).fetchall()]
    except sqlite3.Error:  # an older run without a table or column: show what there is
        return []


def _short(text: Any, n: int = 160) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def describe(ev: dict[str, Any], ctx: dict[str, Any]) -> tuple[str, str] | None:
    """(tone, text) for one event, or None to hide it. tone: info|plan|act|gate|good|bad|warn."""
    t, p, aid = ev["type"], _j(ev.get("payload_json")), ev.get("agent_id") or ""
    who = ctx["who"](aid) if aid else "Beehive Bureau"
    label = ctx["label"]
    if t in QUIET:
        return None
    if t == "run.started":
        return "plan", f"Run started: “{_short(p.get('objective'), 120)}”"
    if t == "run.finished":
        st = p.get("status") or "finished"
        return (
            "good" if st == "done" else "bad"
        ), f"Run {st}: {int(p.get('landed') or 0)} chore(s) landed and verified"
    if t == "agent.spawned":
        if "vm" not in p:  # spawned is emitted twice; the second one carries the sandbox
            return None
        vm = str(p.get("vm") or "")
        where = "on the host" if vm.startswith("host-") or not vm else f"in smol microVM {vm}"
        model = ctx["models"].get(aid, "")
        return "info", f"{who} started {where}" + (f" · {model}" if model else "")
    if t == "agent.finished":
        note = p.get("note") or p.get("summary")
        return ("info", f"{who} finished" + (f": {_short(note)}" if note else ""))
    if t in ("announce", "note", "digest"):
        body = _short(p.get("body"), 220)
        if not body:
            return None
        return ("plan" if t == "announce" else "info"), f"{who}: {body}"
    if t == "task.created":
        if not aid and p.get("parent_id") is None and p.get("kind") == "objective":
            return None  # the run.started line already says it
        return "plan", f"{who} opened task “{_short(p.get('title'), 90)}”"
    if t == "task.claimed":
        return "info", f"{who} picked up “{_short(p.get('title') or ctx['task'](ev.get('task_id')), 90)}”"
    if t == "task.reused":
        return "info", f"{who} reused earlier work on “{_short(ctx['task'](ev.get('task_id')), 90)}”"
    if t == "fact.published":
        return "info", f"{who} recorded {p.get('count', '')} {p.get('kind', 'facts')}".replace("  ", " ")
    if t == "evidence.observed":
        return "info", f"{who} read evidence from {p.get('source') or 'the site'}"
    if t == "world.write":
        return "act", f"{who} wrote to {p.get('site', '')}{p.get('path', '')} · {p.get('status', '')}"
    if t == "world.blocked":
        why = _short(p.get("reason") or p.get("blocked_reason"), 120)
        return "warn", f"Gateway blocked {who} writing to {p.get('site', '')}" + (f": {why}" if why else "")
    if t == "reserve.ok":
        return "gate", f"Spend cap: reserved {_usd(p.get('cents'))} for {p.get('payee', '')}"
    if t == "reserve.rejected":
        return "warn", (
            f"Spend cap refused {_usd(p.get('cents'))} for {p.get('payee', '')} "
            f"(only {_usd(p.get('remaining_cents'))} left)"
        )
    if t == "commit.proposed":
        return "act", f"{who} proposed: {label(p.get('commit_id'))}"
    if t == "commit.checks_failed":
        return "warn", f"Pre-checks rejected a proposal from {who}" + (
            f": {', '.join(map(str, p.get('rules') or []))}" if p.get("rules") else ""
        )
    if t == "approval.requested":
        ch = str(p.get("channel") or "")
        if ch == "auto":
            return "gate", "Approval auto-granted (eval mode, no human)"
        via = " / ".join({"photon": "iMessage", "email": "email", "ui": "dashboard"}.get(x, x) for x in ch.split("+"))
        n = len(p.get("commits") or [])
        return "gate", f"Asked you to approve {n} action(s) via {via or 'approval channel'}. Paused until you reply"
    if t == "approval.decided":
        if p.get("expired"):
            return "bad", "Approval expired: nothing was executed"
        if ctx["approval_channel"](p.get("batch_id")) == "auto":
            return "gate", "Auto-approved (eval mode)"
        return ("good", "You approved. Resuming") if p.get("approved") else ("bad", "You declined. Nothing executed")
    if t == "approval.stale":
        return "warn", "Approval went stale: the world changed, asking again"
    if t == "commit.executing":
        return "act", f"{who} executing: {label(p.get('commit_id'))}"
    if t == "commit.executed":
        ok = p.get("ok", True)
        return ("act" if ok else "bad"), f"{'Executed' if ok else 'Execution failed'}: {label(p.get('commit_id'))}"
    if t == "commit.uncertain":
        return "warn", f"Outcome uncertain for {label(p.get('commit_id'))}: {_short(p.get('reason'), 100)}"
    if t == "browser.checked":
        return "act", f"{who} drove a Notte browser (step {p.get('step', '?')}) for {label(p.get('commit_id'))}"
    if t == "browser.failed":
        return "bad", f"Notte browser step {p.get('step', '?')} failed: {p.get('reason', '')}"
    if t == "verify.ok":
        return "good", f"{who} re-checked the world: {label(p.get('commit_id'))} really happened"
    if t == "verify.failed":
        return "bad", f"{who} could not verify {label(p.get('commit_id'))}: {_short(p.get('details'), 100)}"
    if t == "landed":
        return "good", f"Landed {label(p.get('commit_id'))} · confirmation {p.get('confirmation', '')}"
    if t in ("payment.source", "payment.decision", "payment.hold"):
        rest = ", ".join(
            f"{k} {v}" for k, v in p.items() if k not in ("commit_id",) and not isinstance(v, (dict, list))
        )
        return "act", f"{who} · {t.split('.')[1]}" + (f": {_short(rest, 120)}" if rest else "")
    if t.startswith("team.") or t in ("lead.review", "swarm.recovered", "route.fallback", "tier.unavailable"):
        rest = ", ".join(f"{k} {v}" for k, v in p.items() if not isinstance(v, (dict, list)))
        return "info", f"{t.replace('.', ' ')}" + (f": {_short(rest, 120)}" if rest else "")
    return "info", f"{t}" + (f" · {who}" if aid else "")


def agent_activity(c: sqlite3.Connection, tasks: dict, labels: dict) -> dict[str, dict]:
    """A bounded, per-agent timeline independent of the global feed's pagination.

    A worker releases task_id between assignments, so keep its most recent claim for inspection.
    The two dashboards share the same projection, including for runs predating tool labels.
    """
    details = {}
    leads = {r["id"] for r in _rows(c, "SELECT id FROM agents WHERE role='lead'")}
    for r in _rows(
        c,
        """SELECT agent_id, count(*) calls, sum(tokens_in) input_tokens,
                         sum(tokens_out) output_tokens FROM llm_usage GROUP BY agent_id""",
    ):
        details[r.pop("agent_id")] = r

    unavailable = c.execute("SELECT payload_json FROM events WHERE type='tier.unavailable' ORDER BY seq DESC LIMIT 1")
    event = unavailable.fetchone()
    if event:
        reason = _j(event[0]).get("reason")
        reason = {
            "local retry": "The specialist could not verify the source. Luna took over the read-only check.",
            "no Bedrock route or capacity": "GLM-5 has no available Bedrock route or specialist slot.",
            "route or time budget": "The specialist check exceeded the routing, call or time allowance.",
        }.get(reason, "A specialist check was unavailable. Review the recorded evidence.")
        for lead in leads:
            details.setdefault(lead, {})["review_limit"] = reason

    # Explain an adjustment only when verified numbers reconcile. Keep the
    # underlying account IDs and confirmation references out of the summary.
    for row in _rows(c, "SELECT predicate FROM commits WHERE status='verified' ORDER BY rowid DESC"):
        predicate = _j(row["predicate"])
        pending = predicate.get("pending")
        if predicate.get("type") != "payment_posted" or not isinstance(pending, dict):
            continue
        due, amount = predicate.get("due_cents"), predicate.get("amount_cents")
        if not all(type(n) is int and n > 0 for n in (due, amount, *pending.values())):
            continue
        credit = sum(pending.values())
        if credit and due - credit == amount:
            for lead in leads:
                details.setdefault(lead, {})["reconciliation"] = (
                    f"Of the {_usd(due)} on the bill, {_usd(credit)} was already on the way. "
                    f"That left {_usd(amount)} to pay."
                )
            break

    # Walk newest first. Stop decoding payloads for an agent once we have its history and last task.
    for event in c.execute(
        """SELECT agent_id, ts, type, task_id, payload_json FROM events
           WHERE agent_id IS NOT NULL AND type NOT IN ('agent.status','agent.spawned','agent.finished',
           'task.status','subscribe','budget.update','digest') ORDER BY seq DESC"""
    ):
        aid, ts, kind, tid, raw = event
        detail = details.setdefault(aid, {})
        history = detail.setdefault("history", [])
        # The sidebar contains only the lead's public plan and decisions. Keep them
        # independent of the recent action window so tool activity can't bury the plan.
        if aid in leads and kind in (
            "announce",
            "note",
            "task.created",
            "lead.review",
            "payment.decision",
            "payment.hold",
        ):
            p = _j(raw)
            brief = detail.setdefault("brief", [])
            if kind in ("announce", "note"):
                text = _short(p.get("body"), 360)
            elif kind == "task.created":
                text = _short(p.get("title"), 120)
            elif kind == "lead.review":
                text = _short(p.get("reason"))
            elif kind == "payment.decision":
                text = f"After accounting for pending payments, {_usd(p.get('amount_cents'))} remains due."
            else:
                text = "The payment is on hold."
            entry = {"kind": kind, "text": text}
            if text and entry not in brief and len(brief) < 12:
                brief.append(entry)
        if kind == "task.claimed" and "last_task" not in detail:
            detail["last_task"] = tasks.get(tid, {}).get("title")
            detail["task_status"] = tasks.get(tid, {}).get("status")
        if len(history) >= 8 and "route" in detail:
            continue
        p = _j(raw)
        if kind == "llm.call" and p.get("model"):
            detail.setdefault("route", str(p["model"]).split(":")[-1])
        if len(history) >= 8:
            continue
        if kind == "llm.call":
            text = TOOL_LABELS.get(str(p.get("action")))
        elif kind == "task.claimed":
            text = tasks.get(tid, {}).get("title") or p.get("title")
        elif kind == "task.created":
            text = f"Delegated · {p.get('title') or 'New task'}"
        elif kind in ("note", "announce"):
            text = p.get("body")
        elif kind in ("commit.proposed", "commit.executing", "commit.executed", "verify.ok", "verify.failed"):
            verb = {
                "commit.proposed": "Proposed",
                "commit.executing": "Executing",
                "commit.executed": "Submitted",
                "verify.ok": "Verified",
                "verify.failed": "Verification failed",
            }[kind]
            if kind == "commit.executed" and not p.get("ok", True):
                verb = "Execution failed"
            text = f"{verb} · {labels.get(p.get('commit_id'), 'action')}"
        elif kind == "landed":
            text = f"Confirmed · {p.get('confirmation') or 'verified'}"
        elif kind == "evidence.observed":
            text = f"Read {p.get('source') or 'site'} evidence"
        elif kind == "lead.review":
            text = f"Review · {p.get('reason') or 'progress'}"
        else:
            text = {
                "browser.checked": "Checked the page",
                "browser.failed": "Browser action failed",
                "reserve.ok": "Reserved funds",
                "reserve.rejected": "Reservation refused",
                "world.blocked": "Write blocked",
                "world.write": "Sent site request",
                "fact.published": "Recorded findings",
                "payment.decision": "Reconciled payment",
                "payment.hold": "Held payment",
                "payment.source": "Read payment source",
                "team.moved": "Changed teams",
                "team.split": "Split the work",
                "team.escalated": "Requested review",
                "task.reused": "Reused prior work",
                "commit.checks_failed": "Proposal refused",
                "commit.uncertain": "Checking uncertain result",
            }.get(kind)
        if text and (not history or history[-1]["text"] != _short(text)):
            history.append({"ts": ts, "text": _short(text)})
    return details


def run_view(db: Path, after: int = 0, limit: int = 400, now: float | None = None) -> dict[str, Any]:
    """Everything the dashboard shows for one run. `after` returns only feed lines with seq > after."""
    now = time.time() if now is None else now
    c = _connect(db)
    try:
        run = (_rows(c, "SELECT * FROM runs ORDER BY rowid LIMIT 1") or [{}])[0]
        agents = _rows(c, "SELECT * FROM agents ORDER BY rowid")
        tasks = {t["id"]: t for t in _rows(c, "SELECT id, title, status, depth FROM tasks")}
        commits = _rows(c, "SELECT * FROM commits ORDER BY rowid")
        usage = _rows(c, "SELECT agent_id, model, tokens_in, tokens_out, cost_usd, latency_ms FROM llm_usage")
        approvals = _rows(
            c, "SELECT id, summary, status, channel, created_at, decided_at FROM approvals ORDER BY rowid"
        )
        landed = _rows(c, "SELECT * FROM landed ORDER BY id")
        res = {r["status"]: r["n"] for r in _rows(c, "SELECT status, SUM(cents) n FROM reservations GROUP BY status")}
        cap = (_rows(c, "SELECT cap_cents FROM budget WHERE id = 1") or [{"cap_cents": 0}])[0]["cap_cents"] or 0
        writes = _rows(c, "SELECT accepted, blocked_reason, site FROM world_writes")
        evs = _rows(c, "SELECT * FROM events WHERE seq > ? ORDER BY seq LIMIT ?", (after, limit))
        counts = {r["type"]: r["n"] for r in _rows(c, "SELECT type, COUNT(*) n FROM events GROUP BY type")}
        max_seq = (_rows(c, "SELECT COALESCE(MAX(seq), 0) m FROM events") or [{"m": 0}])[0]["m"]
        activity = agent_activity(c, tasks, {cm["id"]: cm.get("site") for cm in commits})
    finally:
        c.close()

    labels = {}
    for cm in commits:
        p = _j(cm.get("payload_json"))
        money = (
            f" ({_usd(p['monthly_cents'])}/mo)"
            if p.get("monthly_cents")
            else f" ({_usd(p['amount_cents'])})"
            if p.get("amount_cents")
            else ""
        )
        cm["_label"] = f"{cm.get('action')} {p.get('label') or cm.get('site') or ''}".strip()
        cm["_money"] = money
        cm["_amount"] = int(p.get("amount_cents") or 0)
        cm["_monthly"] = int(p.get("monthly_cents") or 0)
        labels[cm["id"]] = cm["_label"] + money

    roles = {a["id"]: a.get("role") or "agent" for a in agents}
    models = {a["id"]: str(a.get("model") or "").split(":")[-1] for a in agents}

    def who(aid: str) -> str:
        return f"{roles.get(aid, 'agent')} {aid}"

    ctx = {
        "who": who,
        "models": models,
        "label": lambda cid: labels.get(cid or "", cid or "an action"),
        "approval_channel": lambda bid: next((a.get("channel") for a in approvals if a.get("id") == bid), None),
        "task": lambda tid: (tasks.get(tid or "") or {}).get("title") or "a task",
    }
    feed = []
    for e in evs:
        d = describe(e, ctx)
        if d:
            feed.append({"seq": e["seq"], "ts": e["ts"], "tone": d[0], "text": d[1], "agent": e.get("agent_id")})

    calls: dict[str, int] = {}
    cost = 0.0
    tok_in = tok_out = 0
    by_model: dict[str, int] = {}
    for u in usage:
        aid = u.get("agent_id") or ""
        calls[aid] = calls.get(aid, 0) + 1
        cost += float(u.get("cost_usd") or 0)
        tok_in += int(u.get("tokens_in") or 0)
        tok_out += int(u.get("tokens_out") or 0)
        m = str(u.get("model") or "?").split(":")[-1]
        by_model[m] = by_model.get(m, 0) + 1
    if not usage and counts.get("llm.call"):  # older runs: only the event count is known
        calls = {}

    alive = {"starting", "idle", "working"}
    vms = [a for a in agents if a.get("vm") and not str(a["vm"]).startswith("host-")]
    approval = approvals[-1] if approvals else None
    if approval:
        approval = {k: approval.get(k) for k in ("id", "summary", "status", "channel", "created_at", "decided_at")}

    # Stage: the furthest point the run has reached.
    status = run.get("status") or "running"
    stage = "planning" if run else "received"
    if any(r != "lead" for r in roles.values()) or counts.get("task.claimed"):
        stage = "working"
    if approval:
        stage = "approval"
    if (
        approval
        and approval.get("status") == "approved"
        and (counts.get("commit.executing") or counts.get("commit.executed"))
    ):
        stage = "executing"
    if landed:
        stage = "verified"

    started = run.get("started_at") or now
    ended = run.get("ended_at")
    return {
        "run": {
            "id": run.get("id"),
            "objective": run.get("objective") or "",
            "status": status,
            "mode": run.get("mode"),
            "started_at": started,
            "ended_at": ended,
            "elapsed_s": round((ended or now) - started, 1),
        },
        "stage": stage,
        "feed": feed,
        "last_seq": evs[-1]["seq"] if evs else after,
        "max_seq": max_seq,
        "llm": {
            "calls": sum(calls.values()) or counts.get("llm.call", 0),
            "cost_usd": round(cost, 4),
            "tokens_in": tok_in,
            "tokens_out": tok_out,
            "by_model": by_model,
        },
        "agents": [
            {
                "id": a["id"],
                "parent_id": a.get("parent_id"),
                "manager_id": a.get("manager_id"),
                "team_id": a.get("team_id"),
                "role": a.get("role"),
                "tier": a.get("tier"),
                "status": a.get("status"),
                "model": models.get(a["id"], ""),
                "vm": a.get("vm"),
                "sandbox": "host" if not a.get("vm") or str(a["vm"]).startswith("host-") else "smol",
                "task": (tasks.get(a.get("task_id") or "") or {}).get("title") or labels.get(a.get("commit_id")),
                "calls": calls.get(a["id"], 0),
                **activity.get(a["id"], {}),
            }
            for a in agents
        ],
        "counts": {
            "agents_alive": sum(1 for a in agents if a.get("status") in alive),
            "agents_total": len(agents),
            "smol_vms": len(vms),
            "tasks_total": len(tasks),
            "tasks_verified": sum(1 for t in tasks.values() if t.get("status") == "verified"),
            "writes_accepted": sum(1 for w in writes if w.get("accepted")),
            "writes_blocked": sum(1 for w in writes if not w.get("accepted")),
            "browser_steps": counts.get("browser.checked", 0),
            "browser_failures": counts.get("browser.failed", 0),
            "checks_failed": counts.get("commit.checks_failed", 0) + counts.get("reserve.rejected", 0),
        },
        "commits": [
            {
                "id": cm["id"],
                "action": cm.get("action"),
                "site": cm.get("site"),
                "label": cm["_label"],
                "money": cm["_money"].strip(" ()"),
                "status": cm.get("status"),
            }
            for cm in commits
        ],
        "approval": approval,
        "budget": {
            "cap_cents": cap,
            "reserved_cents": int(res.get("reserved") or 0),
            "spent_cents": int(res.get("spent") or 0),
        },
        "landed": [
            {
                "confirmation": x.get("confirmation"),
                "label": labels.get(x.get("commit_id") or "", x.get("commit_id")),
                "verifier": who(x.get("verifier_id") or ""),
                "ts": x.get("created_at"),
            }
            for x in landed
        ],
    }
