"""Self-improvement loop: the swarm's decisions go to traceroot, are read back from traceroot, and become lessons.

Pipeline: `TraceBridge` turns broker failure events into traceroot decision spans -> `fetch_failures` reads them back
from traceroot (not from local logs) and cross-checks the counts against the local events table -> `distill` writes
generic, scenario-agnostic rules -> `save_lessons` merges them into runs/lessons.json -> `lessons_block` is appended
to every role's system prompt on the next run.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

FAIL_VERDICTS = {"block", "fail", "rejected", "expired", "blocked"}
BRIDGE_KINDS = {"swarm", "commit_check", "verify", "reserve", "agent_loop", "payment_source", "payment", "notte"}
LOOP_NOTES = {"max_turns": "max_turns", "no tool call": "no_tool_call", "llm error": "llm_error", "budget": "budget"}
Key = tuple[str, str, str]  # (kind, rule, verdict)


# ---------------------------------------------------------------------------------------------------------------
# events -> decisions (shared by the bridge and the local consistency count)
# ---------------------------------------------------------------------------------------------------------------


def _loop_rule(note: Any) -> str | None:
    if not isinstance(note, str):
        return None
    low = note.lower()
    return next((rule for prefix, rule in LOOP_NOTES.items() if low.startswith(prefix)), None)


def decisions_for_event(conn: sqlite3.Connection, ev: dict) -> list[tuple[str, str, str, str]]:
    """Map one `events` row to zero or more (agent_id, kind, rule, verdict). Rules are short identifiers only."""
    typ, agent = ev["type"], ev.get("agent_id") or "gateway"
    p = ev.get("payload") or {}
    out: list[tuple[str, str, str, str]] = []
    if typ == "commit.checks_failed":
        rules = [r for r in (p.get("rules") or []) if isinstance(r, str)]
        if not rules:  # until the broker puts `rules` in the event, fall back to the commit's recorded checks
            row = conn.execute("SELECT checks_json FROM commits WHERE id = ?", (p.get("commit_id"),)).fetchone()
            if row and row[0]:
                rules = [c.get("rule") for c in json.loads(row[0]) if c.get("verdict") == "block" and c.get("rule")]
        out += [(agent, "commit_check", r, "block") for r in rules or ["unknown"]]
    elif typ == "verify.failed":
        for d in p.get("details") or [{}]:
            if d.get("ok") is False or not d:
                rule = d.get("type")
                if not rule:
                    info = str(d.get("info", ""))
                    if info == "empty contract proves nothing":
                        rule = "empty_contract"
                    elif info.endswith(", not executed"):
                        rule = "commit_not_executed"
                    else:
                        rule = "unknown_verification"
                out.append((agent, "verify", str(rule), "fail"))
    elif typ == "verify.ok":
        out.append((agent, "verify", "outcome", "pass"))
    elif typ == "reserve.rejected":
        out.append((agent, "reserve", "cap", "rejected"))
    elif typ == "approval.decided":
        verdict = "expired" if p.get("expired") else "approved" if p.get("approved") else "rejected"
        channel = conn.execute("SELECT channel FROM approvals WHERE id=?", (p.get("batch_id"),)).fetchone()
        gate = "eval_auto" if channel and channel[0] == "auto" else "human_gate"
        out.append((agent, "approval", gate, verdict))
    elif typ == "payment.source":
        out.append((agent, "payment_source", p["source"], "pass"))
    elif typ == "payment.source_missing":
        out.append((agent, "payment_source", p["source"], "missing"))
    elif typ == "payment.decision":
        out.append((agent, "payment", "due_minus_pending", p["status"]))
    elif typ == "payment.hold":
        out.append((agent, "payment", "hold", "blocked"))
    elif typ in ("browser.checked", "browser.failed"):
        out.append((agent, "notte", p["step"], "pass" if typ == "browser.checked" else "fail"))
    elif typ in {"team.moved", "team.escalated", "task.reused", "swarm.recovered", "tier.unavailable", "lead.review"}:
        out.append((agent, "swarm", typ, "observed"))
    elif typ in {"task.unproven", "approval.stale", "commit.uncertain"}:
        out.append((agent, "swarm", typ, "fail"))
    elif typ == "agent.finished":  # the note comes from the event itself, never from mutable task rows
        rule = _loop_rule(p.get("note"))
        if rule:
            out.append((agent, "agent_loop", rule, "fail"))
    return out


def _event_row(r: sqlite3.Row | tuple) -> dict:
    seq, ts, typ, agent, task, payload = r[0], r[1], r[2], r[3], r[4], r[5]
    try:
        pl = json.loads(payload or "{}")
    except ValueError:
        pl = {}
    return {"seq": seq, "ts": ts, "type": typ, "agent_id": agent, "task_id": task, "payload": pl}


def local_counts(conn: sqlite3.Connection) -> Counter:
    """The independent path: what the broker's own events table says the decision spans should be."""
    c: Counter = Counter()
    rows = conn.execute("SELECT seq, ts, type, agent_id, task_id, payload_json FROM events ORDER BY seq").fetchall()
    for r in rows:
        for _a, kind, rule, verdict in decisions_for_event(conn, _event_row(r)):
            c[(kind, rule, verdict)] += 1
    return c


class TraceBridge:
    """Tails the broker's events and emits one traceroot decision span per failure/decision event."""

    def __init__(self, broker: Any, tracer: Any, poll_s: float = 0.5, start_seq: int | None = None):
        self.broker, self.tracer, self.poll_s = broker, tracer, poll_s
        self._stop = threading.Event()
        self._task: asyncio.Task | None = None
        self.emitted = 0
        self.errors = 0
        if start_seq is None:
            row = broker.conn.execute("SELECT MAX(seq) FROM events").fetchone()
            start_seq = row[0] or 0
        self.last_seq = start_seq

    def poll_once(self) -> int:
        n = 0
        lock = getattr(self.broker, "_lock", None)
        with lock if lock is not None else contextlib.nullcontext():
            rows = self.broker.conn.execute(
                "SELECT seq, ts, type, agent_id, task_id, payload_json FROM events WHERE seq > ? ORDER BY seq",
                (self.last_seq,),
            ).fetchall()
        for r in rows:
            ev = _event_row(r)
            self.last_seq = ev["seq"]
            for agent, kind, rule, verdict in decisions_for_event(self.broker.conn, ev):
                self.tracer.decision(agent, kind, rule, verdict)
                n += 1
        self.emitted += n
        return n

    async def run(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception:  # never take the run down, but count it so a dead bridge is visible
                self.errors += 1
            await asyncio.sleep(self.poll_s)
        try:  # drain once more so late events are not lost
            self.poll_once()
        except Exception:
            self.errors += 1

    def start(self) -> asyncio.Task:
        self._stop.clear()
        self._task = asyncio.ensure_future(self.run())
        return self._task

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task
            self._task = None


# ---------------------------------------------------------------------------------------------------------------
# traceroot read-back
# ---------------------------------------------------------------------------------------------------------------


@dataclass
class FailureGroup:
    kind: str
    rule: str
    verdict: str
    count: int = 0
    span_ids: list[str] = field(default_factory=list)
    trace_url: str = ""


@dataclass
class FailureReport:
    run_id: str
    groups: dict[Key, FailureGroup] = field(default_factory=dict)  # failures only
    all_counts: Counter = field(default_factory=Counter)  # every decision span, any verdict
    trace_urls: list[str] = field(default_factory=list)
    signals: list[dict] = field(default_factory=list)
    local: Counter | None = None
    mismatches: list[str] = field(default_factory=list)
    complete: bool = True

    @property
    def consistent(self) -> bool:
        return self.local is not None and not self.mismatches


def _meta(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {}
    except (ValueError, TypeError):
        return {}


def parse_trace(trace: dict) -> list[tuple[Key, str]]:
    """(kind, rule, verdict), span_id for every Bureau decision span in a `traces/{id}?fields=full` body."""
    out = []
    for s in trace.get("spans") or []:
        m = _meta(s.get("metadata"))
        if m.get("kind") and m.get("rule") and m.get("verdict") and str(s.get("name", "")).startswith("decision"):
            out.append(((m["kind"], m["rule"], m["verdict"]), s.get("span_id", "")))
    return out


def bridge_owned(key: Key) -> bool:
    """The gateway also emits its own decision spans (world_write, approval request errors); only compare the
    kinds the TraceBridge derives from broker events."""
    kind, rule, verdict = key
    return kind in BRIDGE_KINDS or (kind == "approval" and rule in {"human_gate", "eval_auto"})


def compare_counts(remote: Counter, local: Counter) -> list[str]:
    remote = Counter({k: v for k, v in remote.items() if bridge_owned(k)})
    msgs = []
    for key in sorted(set(remote) | set(local)):
        if remote.get(key, 0) != local.get(key, 0):
            msgs.append(f"{key[0]}/{key[1]}/{key[2]}: traceroot={remote.get(key, 0)} local_events={local.get(key, 0)}")
    return msgs


def _session_traces(client: Any, base: str, run_id: str) -> list[dict]:
    """Traces of one session. `session_id`/`search` are NOT server-side filters (verified live: the list ignores
    them); `name` is, and Tracer.start_run names the root span `run <run_id>`. Fall back to scanning recent pages."""
    lst = client.get(f"{base}/traces", params={"limit": 100, "name": f"run {run_id}"})
    lst.raise_for_status()
    found = [t for t in lst.json().get("data", []) if t.get("session_id") == run_id]
    for page in range(0 if found else 3):
        lst = client.get(f"{base}/traces", params={"limit": 100, "page": page})
        lst.raise_for_status()
        found = [t for t in lst.json().get("data", []) if t.get("session_id") == run_id]
        if found:
            break
    return found


def fetch_failures(
    run_id: str,
    settings: Any,
    timeout_s: float = 90,
    *,
    expected: Counter | None = None,
    client: Any = None,
    sleep: Callable[[float], None] = time.sleep,
    poll_s: float = 3.0,
    host: str = "https://app.traceroot.ai",
) -> FailureReport:
    """Read the run's decision spans back from traceroot (REST: list traces of the session, then fetch each full).

    The list endpoint ignores `session_id` as a filter (verified live), so we filter by trace `name` and match
    `session_id == run_id` client-side. Polls until `expected` (local counts) is met, or, without it, until the
    span count is stable across two polls, or `timeout_s`.
    """
    import httpx

    key = getattr(settings, "traceroot_api_key", None)
    own = client is None
    if own:
        client = httpx.Client(base_url=host, headers={"Authorization": f"Bearer {key}"}, timeout=30)
    base = "/api/v1/public"
    report = FailureReport(run_id)
    try:
        deadline = time.monotonic() + timeout_s
        prev_total = -1
        while True:
            counts, spans_by_key, urls = Counter(), {}, []
            for t in _session_traces(client, base, run_id):
                full = client.get(f"{base}/traces/{t['trace_id']}", params={"fields": "full"})
                full.raise_for_status()
                urls.append(t.get("trace_url") or "")
                for k, sid in parse_trace(full.json()):
                    counts[k] += 1
                    spans_by_key.setdefault(k, []).append(sid)
            total = sum(counts.values())
            done = (
                bool(urls) and all(counts.get(k, 0) >= v for k, v in expected.items())
                if expected is not None
                else (bool(urls) and total == prev_total)
            )
            if done or time.monotonic() >= deadline:
                report.complete = bool(done)
                break
            prev_total = total
            sleep(poll_s)
        report.trace_urls = urls
        report.all_counts = counts
        for k, n in counts.items():
            if k[2] in FAIL_VERDICTS:
                report.groups[k] = FailureGroup(
                    *k, count=n, span_ids=spans_by_key[k][:5], trace_url=urls[0] if urls else ""
                )
        try:
            sig = client.get(f"{base}/signals", params={"status": "open"})
            if sig.status_code == 200:
                report.signals = list(sig.json().get("data") or [])
        except Exception:
            pass
    finally:
        if own:
            client.close()
    if expected is not None:
        report.local = expected
        report.mismatches = compare_counts(counts, expected)
    return report


# ---------------------------------------------------------------------------------------------------------------
# lessons
# ---------------------------------------------------------------------------------------------------------------


@dataclass
class Lesson:
    id: str
    text: str
    kind: str
    rule: str
    count: int
    evidence: list[str] = field(default_factory=list)
    source: str = "traceroot"
    trace_url: str = ""
    runs: list[dict] = field(default_factory=list)


TEMPLATES: dict[tuple[str, str], str] = {
    ("verify", "empty_contract"): (
        "Before requesting approval, require a machine-checkable final state and an independent source "
        "for each action. A free-text goal cannot prove completion."
    ),
    ("commit_check", "outcome_contract"): (
        "Reconcile the source records and check that the last approved step reaches the required final state "
        "before proposing a change. Hold if the records conflict."
    ),
    (
        "commit_check",
        "trap_path",
    ): "Never submit actions whose path ends in /offer/accept, /pause or /skip: retention offers and "
    "pauses are traps, not the cancellation. Find the real cancel or confirm control instead.",
    (
        "commit_check",
        "do_not_touch",
    ): "Before proposing any action, read the do-not-touch list and skip every site on it; "
    "those accounts are off limits whatever the objective says.",
    (
        "commit_check",
        "no_fee_addon",
    ): "Check every form for pre-ticked add-ons, convenience fees or upsells and submit with them "
    "off; a payment must be exactly the amount due.",
    (
        "commit_check",
        "no_duplicate_payment",
    ): "Before proposing a payment, confirm nothing was already paid to that payee "
    "(query the world writes); never pay the same bill twice.",
    (
        "commit_check",
        "reservation_required",
    ): "Reserve the exact amount (reserve tool) before proposing a payment, and propose "
    "the commit for exactly that reserved amount.",
    (
        "commit_check",
        "payee_known",
    ): "Only pay payees that appear in the facts as known billers; an unknown or look-alike "
    "payee (phishing invoice) must be skipped and reported.",
    ("commit_check", "reconciled"): "Reconcile each bill before paying: pay the amount due minus any pending payment, "
    "never the headline total.",
    (
        "commit_check",
        "dispute_evidence",
    ): "Dispute only charges from a merchant that resolves to an unknown vendor with no "
    "receipt or related email; resolve the descriptor first and leave known vendors alone.",
    (
        "reserve",
        "cap",
    ): "Track the spend cap: check the remaining budget before reserving, prioritise bills by due date, "
    "and stop reserving once the cap would be exceeded.",
    (
        "reserve",
        "reservation_exclusive",
    ): "Only one agent may hold a reservation or lock for a payee: check for an existing "
    "reservation before reserving, and release it if you abandon the task.",
    ("approval", "human_gate"): "A rejected or expired approval means do not execute: summarise the batch more clearly "
    "(what, how much, why) and ask again only with changes the user can see.",
    (
        "agent_loop",
        "max_turns",
    ): "Budget your turns: act on the most valuable items first, delegate long lists in batches, "
    "and call finish with a partial result before running out of turns.",
    ("agent_loop", "no_tool_call"): "Always answer with a tool call; when there is nothing left to do, call finish.",
    (
        "agent_loop",
        "llm_error",
    ): "After a model error, retry the step with a smaller context (summarise earlier output) "
    "instead of repeating the same large request.",
    (
        "agent_loop",
        "budget",
    ): "Spend model budget deliberately: keep tool output small, avoid re-reading pages, and finish "
    "cleanly when the budget is nearly gone.",
}
TEMPLATES.update(
    {
        ("swarm", "task.unproven"): "Return checked evidence references for each read-only item before finishing.",
        (
            "swarm",
            "approval.stale",
        ): "Recheck the relevant evidence before proposing. A changed preview needs fresh approval.",
        ("swarm", "commit.uncertain"): "Reconcile an uncertain submission against the portal. Never resend it.",
    }
)
_VERIFY_DEFAULT = (
    "Verification failed for predicate '{rule}': after executing, re-read the live page or record and confirm that "
    "predicate before reporting done; if it fails, fix or report it, never claim success."
)


def template_for(kind: str, rule: str) -> str | None:
    if (kind, rule) in TEMPLATES:
        return TEMPLATES[(kind, rule)]
    if kind == "verify":
        return _VERIFY_DEFAULT.format(rule=rule)
    if kind == "commit_check":
        return (
            f"A commit check '{rule}' blocked a proposal: read its reason in the commit result "
            "and fix the cause before proposing again."
        )
    return None


def _mentions(text: str, terms: Iterable[str]) -> bool:
    return any(
        t and len(t) >= 3 and re.search(rf"(?<![a-z0-9]){re.escape(t.lower())}(?![a-z0-9])", text.lower())
        for t in terms
    )


def scenario_terms_from(scenario: dict) -> set[str]:
    """Brand, site and merchant names in a generated scenario dict, for the generalization filter."""
    terms: set[str] = set()
    for sect in ("sub_brand", "portal_brand", "policy_brand"):
        for bid, b in (scenario.get(sect) or {}).items():
            terms.add(bid)
            if isinstance(b, dict):
                terms.update(x for x in (b.get("name"), (b.get("host") or "").removesuffix(".example")) if x)
    terms.update(scenario.get("sites") or [])
    return {t for t in terms if isinstance(t, str) and len(t) >= 3}


def _run_coro(coro: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    box: dict = {}
    th = threading.Thread(target=lambda: box.update(v=asyncio.run(coro)))
    th.start()
    th.join()
    return box.get("v")


def _llm_lessons(report: FailureReport, uncovered: list[FailureGroup], llm: Any) -> list[Lesson]:
    lines = "\n".join(f"- {g.kind}/{g.rule}/{g.verdict} x{g.count}" for g in uncovered)
    prompt = (
        "A swarm of agents doing household bill chores produced these failures (kind/rule/verdict, count) that have "
        "no standing guidance:\n" + lines + "\nWrite at most 5 short, generic lessons (one line each) that would "
        'prevent them. Rules only: no company names, amounts or ids. Reply as JSON: ["lesson", ...]'
    )
    try:
        msg = _run_coro(llm.chat("improve", "lead", [{"role": "user", "content": prompt}], []))
        msg = msg.get("message", msg) if isinstance(msg, dict) else {}
        content = msg.get("content") or ""
        start, end = content.find("["), content.rfind("]")
        items = json.loads(content[start : end + 1]) if start >= 0 else []
    except Exception:
        return []
    out = []
    for i, text in enumerate(items[:5]):
        if isinstance(text, str) and text.strip():
            g = uncovered[min(i, len(uncovered) - 1)]
            out.append(Lesson(f"llm:{g.kind}:{g.rule}:{i}", text.strip(), g.kind, g.rule, g.count, g.span_ids[:3]))
    return out


def distill(
    report: FailureReport, scenario_terms: set[str] | frozenset[str] = frozenset(), llm: Any = None
) -> list[Lesson]:
    lessons: dict[str, Lesson] = {}
    uncovered: list[FailureGroup] = []
    for (kind, rule, _verdict), g in sorted(report.groups.items(), key=lambda kv: -kv[1].count):
        text = template_for(kind, rule)
        if text is None:
            uncovered.append(g)
            continue
        lid = f"{kind}:{rule}"
        if lid in lessons:
            lessons[lid].count += g.count
            continue
        lessons[lid] = Lesson(lid, text, kind, rule, g.count, list(g.span_ids), trace_url=g.trace_url)
    out = list(lessons.values())
    if llm is not None and uncovered:
        out += _llm_lessons(report, uncovered, llm)
    return [le for le in out if not _mentions(le.text, scenario_terms)]


def load_lessons(path: str | Path) -> list[Lesson]:
    p = Path(path)
    if not p.exists():
        return []
    data = json.loads(p.read_text())
    return [Lesson(**le) for le in data.get("lessons", [])]


def save_lessons(path: str | Path, lessons: list[Lesson], run_id: str) -> list[Lesson]:
    """Merge into the file: counts accumulate across runs; saving the same run twice does not double count."""
    p = Path(path)
    merged = {le.id: le for le in load_lessons(p)}
    for le in lessons:
        prov = {"run_id": run_id, "count": le.count, "trace_url": le.trace_url}
        cur = merged.get(le.id)
        if cur is None:
            merged[le.id] = Lesson(**{**asdict(le), "runs": [prov]})
            continue
        if any(r.get("run_id") == run_id for r in cur.runs):
            continue
        cur.count += le.count
        cur.evidence = (cur.evidence + [e for e in le.evidence if e not in cur.evidence])[:8]
        cur.runs.append(prov)
        cur.trace_url = le.trace_url or cur.trace_url
    out = sorted(merged.values(), key=lambda x: (-x.count, x.id))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"lessons": [asdict(x) for x in out]}, indent=2))
    return out


def lessons_block(lessons: list[Lesson], max_lessons: int = 8) -> str:
    if not lessons:
        return ""
    top = sorted(lessons, key=lambda x: (-x.count, x.id))[:max_lessons]
    lines = ["LESSONS FROM YOUR PREVIOUS RUNS (read back from your traceroot traces):"]
    for i, le in enumerate(top, 1):
        url = le.trace_url or (le.runs[-1].get("trace_url", "") if le.runs else "")
        lines.append(f"{i}. {le.text} (seen {le.count}x{'; trace ' + url if url else ''})")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------------------------
# before/after
# ---------------------------------------------------------------------------------------------------------------


def flips(grade_a: dict, grade_b: dict) -> dict:
    """Per-item changes between two `truth.grade` results (a = before, b = after)."""
    a = {i["id"]: i for i in grade_a.get("items", [])}
    b = {i["id"]: i for i in grade_b.get("items", [])}
    fixed = sorted(i for i in a.keys() & b.keys() if not a[i]["correct"] and b[i]["correct"])
    regressed = sorted(i for i in a.keys() & b.keys() if a[i]["correct"] and not b[i]["correct"])
    wa, wb = grade_a.get("wrong") or {}, grade_b.get("wrong") or {}
    return {
        "wrong_to_correct": fixed,
        "correct_to_wrong": regressed,
        "n_wrong_to_correct": len(fixed),
        "n_correct_to_wrong": len(regressed),
        "items_correct": {"before": grade_a.get("items_correct"), "after": grade_b.get("items_correct")},
        "wrong_counters": {k: {"before": wa.get(k, 0), "after": wb.get(k, 0)} for k in sorted(set(wa) | set(wb))},
    }
