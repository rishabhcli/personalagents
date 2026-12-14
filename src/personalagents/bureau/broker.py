"""The org kernel's single writer. Every mutation holds `self._lock` and one transaction."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager

from . import commit_checks, contracts, outcomes
from .commit_checks import FactView, canonical_site
from .contracts import ContractContext, ContractResult

PUBLISH_KINDS = {"transactions": "id", "subscriptions": "id", "bills": "id", "merchants": "descriptor"}
_PREFIX_TABLE = {"a": "agents", "t": "tasks", "c": "commits", "r": "reservations", "b": "approvals"}


def is_leaf(agent):
    """A GLM-5 route cannot delegate, even on an older flat-policy run."""
    if agent is None:
        return False
    model = agent["model"] if "model" in agent.keys() else ""
    return agent["tier"] == "specialist" or bool(re.search(r"glm[. -]?5\b", model or "", re.I))


async def on_loop(fn, /, *args, **kwargs):
    """Run broker work on the event loop thread, the only thread that may use the shared SQLite connection.

    The gateway, swarm, scheduler and trace bridge share one connection, and many of their reads take no
    lock. When broker calls ran in worker threads, their statements interleaved with those reads and a
    query came back with another statement's row, so a live assignment read as superseded. Broker calls
    are short SQLite transactions: running them inline also keeps each one atomic between awaits.
    """
    return fn(*args, **kwargs)


class DepthExceeded(Exception):
    pass


class FanoutExceeded(Exception):
    pass


class CycleError(Exception):
    pass


class SelfVerification(Exception):
    pass


class CapExceeded(Exception):
    def __init__(self, remaining_cents: int):
        super().__init__(f"cap exceeded: {remaining_cents} cents remaining")
        self.remaining_cents = remaining_cents


def _multi(row) -> bool:
    steps = json.loads(row["payload_json"] or "{}").get("steps")
    return isinstance(steps, list) and len(steps) > 1


def _j(obj) -> str:
    return json.dumps(obj, default=str, sort_keys=True)


class Broker:
    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        cap_cents: int,
        do_not_touch: list[str],
        max_depth: int = 6,
        max_fanout: int = 60,
        lease_s: float = 90,
        now: Callable[[], float] = time.time,
    ):
        self.conn = conn
        self.stopped = False
        self.world = None
        self.root_id = None
        self.swarm = None
        self.deadline = None
        self.cap_cents = cap_cents
        self.do_not_touch = list(do_not_touch)
        self.max_depth, self.max_fanout, self.lease_s, self.now = max_depth, max_fanout, lease_s, now
        self._lock = threading.RLock()
        self._pinned: dict[str, tuple[str, float]] = {}  # agent -> (task, expires)
        self._counters: dict[str, int] = {}
        with self._lock, conn:
            conn.execute(
                "INSERT OR REPLACE INTO budget(id, cap_cents, do_not_touch_json) VALUES (1, ?, ?)",
                (cap_cents, _j(self.do_not_touch)),
            )
            for prefix, table in _PREFIX_TABLE.items():
                row = conn.execute(f"SELECT MAX(CAST(SUBSTR(id, 2) AS INTEGER)) FROM {table}").fetchone()
                self._counters[prefix] = row[0] or 0
        self._cols: dict[str, set[str]] = {}

    # ----- helpers (call with the lock held) -----
    @contextmanager
    def _transaction(self):
        # A higher-level tool may already hold an outer write transaction.
        if self.conn.in_transaction:
            yield
        else:
            with self.conn:
                yield

    def _next(self, prefix: str) -> str:
        self._counters[prefix] += 1
        return f"{prefix}{self._counters[prefix]}"

    def _emit(self, type_: str, agent_id=None, task_id=None, **payload) -> None:
        self.conn.execute(
            "INSERT INTO events(ts, type, agent_id, task_id, payload_json) VALUES (?,?,?,?,?)",
            (self.now(), type_, agent_id, task_id, _j(payload)),
        )

    def emit(self, type, agent_id=None, task_id=None, **payload) -> None:
        with self._lock, self.conn:
            self._emit(type, agent_id, task_id, **payload)

    def facts(self) -> FactView:
        return FactView(self.conn)

    def _set_task(self, task_id: str, status: str, **cols) -> None:
        sets = ", ".join(f"{k} = ?" for k in cols)
        self.conn.execute(
            f"UPDATE tasks SET status = ?, updated_at = ?{', ' + sets if sets else ''} WHERE id = ?",
            (status, self.now(), *cols.values(), task_id),
        )
        self._emit("task.status", task_id=task_id, status=status)

    def _touch_agent(self, agent_id: str, **cols) -> None:
        cols["updated_at"] = self.now()
        sets = ", ".join(f"{k} = ?" for k in cols)
        self.conn.execute(f"UPDATE agents SET {sets} WHERE id = ?", (*cols.values(), agent_id))

    # ----- agents -----
    def register_agent(self, role: str, parent_id: str | None = None, model: str = "") -> tuple[str, str]:
        token = secrets.token_urlsafe(24)
        with self._lock, self.conn:
            if parent_id and is_leaf(
                self.conn.execute("SELECT tier,model FROM agents WHERE id=?", (parent_id,)).fetchone()
            ):
                raise ValueError("GLM-5 cannot supervise another agent")
            agent_id = self._next("a")
            now = self.now()
            self.conn.execute(
                "INSERT INTO agents(id, role, parent_id, token_hash, model, status, created_at, updated_at)"
                " VALUES (?,?,?,?,?,'starting',?,?)",
                (agent_id, role, parent_id, hashlib.sha256(token.encode()).hexdigest(), model, now, now),
            )
            self._emit("agent.spawned", agent_id, role=role, parent_id=parent_id, model=model)
        return agent_id, token

    def agent_for_token(self, token: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM agents WHERE token_hash = ?", (hashlib.sha256(token.encode()).hexdigest(),)
        ).fetchone()

    # ----- tasks -----
    def _insert_task(self, title, goal, kind, parent_id, contract, created_by) -> str:
        depth = 0
        if parent_id is not None:
            parent = self.conn.execute("SELECT depth FROM tasks WHERE id = ?", (parent_id,)).fetchone()
            if parent is None:
                raise ValueError(f"unknown parent task {parent_id}")
            depth = parent["depth"] + 1
        if depth > self.max_depth:
            raise DepthExceeded(f"depth {depth} > {self.max_depth}")
        task_id, now = self._next("t"), self.now()
        self.conn.execute(
            "INSERT INTO tasks(id, parent_id, depth, title, goal, kind, status, contract_json, created_by,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,'open',?,?,?,?)",
            (task_id, parent_id, depth, title, goal, kind, _j(contract) if contract else None, created_by, now, now),
        )
        self._emit("task.created", created_by, task_id, parent_id=parent_id, depth=depth, title=title, kind=kind)
        return task_id

    def create_task(self, title, goal, kind, parent_id=None, contract=None, created_by=None) -> str:
        with self._lock, self.conn:
            return self._insert_task(title, goal, kind, parent_id, contract, created_by)

    def delegate(self, agent_id: str, parent_id: str, subtasks: list[dict]) -> list[str]:
        if len(subtasks) > self.max_fanout:
            raise FanoutExceeded(f"{len(subtasks)} subtasks > {self.max_fanout}")
        with self._lock, self.conn:  # all or nothing
            if is_leaf(self.conn.execute("SELECT tier,model FROM agents WHERE id=?", (agent_id,)).fetchone()):
                raise ValueError("GLM-5 cannot delegate")
            if self.swarm:
                return self.swarm.delegate(agent_id, parent_id, subtasks)
            if parent_id is None:
                root = self.conn.execute("SELECT id FROM tasks WHERE kind='objective'").fetchone()
                if root:
                    parent_id = root[0]
            return [
                self._insert_task(
                    s["title"], s.get("goal", ""), s.get("kind", "item"), parent_id, s.get("contract"), agent_id
                )
                for s in subtasks
            ]

    _CLAIMABLE = (
        "status = 'open' AND kind != 'objective' AND NOT EXISTS (SELECT 1 FROM deps d JOIN tasks b"
        " ON b.id = d.blocked_by WHERE d.task_id = tasks.id AND b.status != 'verified')"
    )

    def claim(self, agent_id: str, task_id: str | None = None) -> sqlite3.Row | None:
        with self._lock, self.conn:
            if self.swarm:
                return self.swarm.claim(agent_id, task_id)
            pins = self._live_pins()
            pinned = pins.get(agent_id)
            if task_id is None and pinned:
                task_id = pinned
            if task_id is not None:
                row = self.conn.execute(
                    f"SELECT * FROM tasks WHERE id = ? AND {self._CLAIMABLE}", (task_id,)
                ).fetchone()
                if row is not None and self._pinned_elsewhere(pins, row["id"], agent_id):
                    row = None
            else:
                skip = set(pins.values())
                row = None
                for cand in self.conn.execute(f"SELECT * FROM tasks WHERE {self._CLAIMABLE} ORDER BY rowid"):
                    if cand["id"] not in skip:
                        row = cand
                        break
            if row is None:
                return None
            self._pinned = {a: (t, e) for a, (t, e) in self._pinned.items() if t != row["id"]}
            now = self.now()
            self.conn.execute(
                "UPDATE tasks SET status='claimed', owner_id=?, lease_until=?, updated_at=? WHERE id=?",
                (agent_id, now + self.lease_s, now, row["id"]),
            )
            self._touch_agent(agent_id, task_id=row["id"], status="working")
            self._emit("task.claimed", agent_id, row["id"], title=row["title"])
            return self.conn.execute("SELECT * FROM tasks WHERE id = ?", (row["id"],)).fetchone()

    def _live_pins(self) -> dict[str, str]:
        now = self.now()
        self._pinned = {a: (t, e) for a, (t, e) in self._pinned.items() if e > now}
        return {a: t for a, (t, _) in self._pinned.items()}

    @staticmethod
    def _pinned_elsewhere(pins: dict[str, str], task_id: str, agent_id: str) -> bool:
        return any(t == task_id and a != agent_id for a, t in pins.items())

    def renew(self, agent_id: str) -> None:
        with self._lock, self.conn:
            if self.swarm:
                self.swarm.check_live(agent_id)
                self.conn.execute(
                    "UPDATE assignments SET lease_until=? WHERE agent_id=? AND state='active'",
                    (min(self.deadline, self.now() + self.lease_s), agent_id),
                )
            self.conn.execute(
                "UPDATE tasks SET lease_until = ? WHERE owner_id = ? AND status = 'claimed'",
                (min(self.deadline or float("inf"), self.now() + self.lease_s), agent_id),
            )

    def reap_expired(self) -> int:
        with self._lock, self.conn:
            if self.swarm:
                return self.swarm.reap()
            self._live_pins()
            rows = self.conn.execute(
                "SELECT id FROM tasks WHERE status = 'claimed' AND lease_until < ?", (self.now(),)
            ).fetchall()
            for r in rows:
                self._set_task(r["id"], "open", owner_id=None, lease_until=None)
            return len(rows)

    def reallocate(self, lead_id: str, agent_id: str, task_id: str) -> None:
        with self._lock, self.conn:
            agent = self.conn.execute("SELECT task_id FROM agents WHERE id = ?", (agent_id,)).fetchone()
            if agent is None:
                raise ValueError(f"unknown agent {agent_id}")
            if agent["task_id"] and agent["task_id"] != task_id:
                cur = self.conn.execute(
                    "SELECT status FROM tasks WHERE id = ? AND owner_id = ?", (agent["task_id"], agent_id)
                ).fetchone()
                if cur is not None and cur["status"] == "claimed":
                    self._set_task(agent["task_id"], "open", owner_id=None, lease_until=None)
            self._pinned[agent_id] = (task_id, self.now() + self.lease_s)
            self._touch_agent(agent_id, task_id=None, status="idle")
            self._emit("agent.status", agent_id, task_id, status="reallocated", by=lead_id)

    def kill_agent(self, agent_id: str) -> None:
        """Mark the agent killed, reopen its claimed tasks and drop its pin."""
        with self._lock, self.conn:
            if self.swarm:
                self.swarm.retire(agent_id)
            self._pinned.pop(agent_id, None)
            for t in self.conn.execute(
                "SELECT id FROM tasks WHERE owner_id = ? AND status = 'claimed'", (agent_id,)
            ).fetchall():
                self._set_task(t["id"], "open", owner_id=None, lease_until=None)
            self._touch_agent(agent_id, status="killed")
            self._emit("agent.status", agent_id, status="killed")

    def depend(self, task_id: str, blocked_by: str, reason: str, *, agent_id=None):
        with self._lock, self.conn:
            if self.swarm:
                owner = self.swarm.guard(agent_id, task_id)
                if (
                    owner["role"] != "helper"
                    or not self.swarm.task(blocked_by)
                    or self.swarm.row("SELECT 1 FROM commits WHERE task_id=? AND status!='checks_failed'", task_id)
                ):
                    raise ValueError("only open investigations can wait")
            if task_id == blocked_by or self._reaches(blocked_by, task_id):
                raise CycleError(f"{task_id} -> {blocked_by} would form a cycle")
            self.conn.execute(
                "INSERT OR REPLACE INTO deps(task_id, blocked_by, reason) VALUES (?,?,?)", (task_id, blocked_by, reason)
            )
            self._emit("dep.added", task_id=task_id, blocked_by=blocked_by, reason=reason)
            blocker = self.conn.execute("SELECT status FROM tasks WHERE id = ?", (blocked_by,)).fetchone()
            task = self.conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if blocker and task and blocker["status"] != "verified" and task["status"] in ("open", "claimed"):
                if self.swarm:
                    self.swarm.end(owner, "blocked")
                self._set_task(task_id, "blocked", owner_id=None, lease_until=None)
                return bool(self.swarm)

    def _reaches(self, start: str, target: str) -> bool:
        seen, stack = set(), [start]
        while stack:
            cur = stack.pop()
            if cur == target:
                return True
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(r[0] for r in self.conn.execute("SELECT id FROM tasks WHERE parent_id=?", (cur,)))
            stack.extend(r[0] for r in self.conn.execute("SELECT blocked_by FROM deps WHERE task_id = ?", (cur,)))
        return False

    def _release_dependents(self) -> None:
        rows = self.conn.execute(
            "SELECT id FROM tasks WHERE status = 'blocked' AND NOT EXISTS (SELECT 1 FROM deps d JOIN tasks b"
            " ON b.id = d.blocked_by WHERE d.task_id = tasks.id AND b.status != 'verified')"
        ).fetchall()
        for r in rows:
            self._set_task(r["id"], "open")

    def finish(self, agent_id: str, result: dict) -> None:
        """Mark the agent done and its claimed task `done`. A task with no contract and no commit awaiting
        verification has nothing to prove, so it goes straight to `verified` (else its dependents deadlock)."""
        with self._lock, self.conn:
            if self.swarm:
                return self.swarm.finish(agent_id, result)
            self._pinned.pop(agent_id, None)
            tasks = self.conn.execute(
                "SELECT * FROM tasks WHERE owner_id = ? AND status = 'claimed'", (agent_id,)
            ).fetchall()
            failed = (
                result.get("note") in ("budget", "max_turns", "no tool call")
                or str(result.get("note", "")).startswith("llm error")
                or bool(result.get("failed"))
                or result.get("status") in ("failed", "error")
            )
            for t in tasks:
                if failed:
                    status = "failed"
                else:
                    open_commit = self.conn.execute(
                        "SELECT 1 FROM commits WHERE task_id = ? AND status != 'verified'", (t["id"],)
                    ).fetchone()
                    children = self.conn.execute(
                        "SELECT 1 FROM tasks WHERE parent_id=? AND status!='verified'", (t["id"],)
                    ).fetchone()
                    status = "verified" if not t["contract_json"] and not open_commit and not children else "done"
                self._set_task(t["id"], status, result_json=_j(result))
            self._touch_agent(agent_id, status="failed" if failed else "done")
            self._emit("agent.status", agent_id, status="failed" if failed else "done")
            self._release_dependents()

    # ----- shared knowledge -----
    def _table_cols(self, table: str) -> set[str]:
        if table not in self._cols:
            self._cols[table] = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
        return self._cols[table]

    def publish(self, agent_id: str, kind: str, rows: list[dict], evidence: str) -> int:
        if kind != "facts" and kind not in PUBLISH_KINDS:
            raise ValueError(f"unknown kind {kind!r}; use transactions, subscriptions, bills, merchants or facts")
        with self._lock, self._transaction():
            if self.swarm:
                self.swarm.guard(agent_id)
            n = 0
            for row in rows:
                if kind == "facts":
                    fk, key = row.get("kind"), row.get("key")
                    if not fk or key is None:
                        raise ValueError("a fact needs kind and key")
                    data = row.get("data", {k: v for k, v in row.items() if k not in ("kind", "key")})
                    if fk == "payee":
                        key = canonical_site(str(key))
                    self.conn.execute(
                        "INSERT INTO facts(kind, key, data_json, source_agent, created_at) VALUES (?,?,?,?,?)"
                        " ON CONFLICT(kind, key) DO UPDATE SET data_json=excluded.data_json,"
                        " source_agent=excluded.source_agent, created_at=excluded.created_at",
                        (fk, str(key), _j(data), agent_id, self.now()),
                    )
                else:
                    pk = PUBLISH_KINDS[kind]
                    if row.get(pk) in (None, ""):
                        raise ValueError(f"each {kind} row needs {pk!r}")
                    cols = {k: v for k, v in row.items() if k in self._table_cols(kind)}
                    if isinstance(cols.get("site"), str):
                        cols["site"] = canonical_site(cols["site"])
                    if isinstance(cols.get("payee"), str) and re.fullmatch(r"[A-Za-z0-9.:/_-]+", cols["payee"]):
                        cols["payee"] = canonical_site(cols["payee"])
                    cols["source_agent"], cols["evidence"] = agent_id, evidence
                    names = ", ".join(cols)
                    marks = ", ".join("?" for _ in cols)
                    upd = ", ".join(f"{c}=excluded.{c}" for c in cols if c != pk)
                    self.conn.execute(
                        f"INSERT INTO {kind}({names}) VALUES ({marks}) ON CONFLICT({pk}) DO UPDATE SET {upd}",
                        tuple(cols.values()),
                    )
                n += 1
            self._emit("fact.published", agent_id, kind=kind, count=n)
            return n

    def note(self, agent_id: str, body: str, kind: str = "note", task_id: str | None = None) -> None:
        with self._lock, self.conn:
            if self.swarm:
                self.swarm.guard(agent_id, task_id)
            self.conn.execute(
                "INSERT INTO notes(agent_id, task_id, kind, body, created_at) VALUES (?,?,?,?,?)",
                (agent_id, task_id, kind, body, self.now()),
            )
            self._emit(kind, agent_id, task_id, body=body[:500])

    def board(self, limit: int = 30) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, agent_id, task_id, kind, body, created_at FROM notes"
            " ORDER BY (kind = 'announce') DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ----- money -----
    def _money(self) -> tuple[int, int]:
        r = self.conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN status='reserved' THEN cents END),0) AS reserved,"
            " COALESCE(SUM(CASE WHEN status='spent' THEN cents END),0) AS spent FROM reservations"
        ).fetchone()
        return r["reserved"], r["spent"]

    def reserve(self, agent_id: str, task_id: str, payee: str, cents: int) -> str:
        if not isinstance(cents, int) or isinstance(cents, bool) or cents <= 0:
            raise ValueError("cents must be a positive integer")
        payee = canonical_site(payee) if re.fullmatch(r"[A-Za-z0-9.:/_-]+", str(payee)) else payee
        with self._lock:
            if self.swarm:
                self.swarm.authorize_action(agent_id, task_id)
            reserved, spent = self._money()
            remaining = self.cap_cents - reserved - spent
            if cents > remaining:
                self.emit("reserve.rejected", agent_id, task_id, payee=payee, cents=cents, remaining_cents=remaining)
                raise CapExceeded(remaining)
            with self._transaction():
                rid = self._next("r")
                self.conn.execute(
                    "INSERT INTO reservations(id, task_id, agent_id, payee, cents, status, created_at)"
                    " VALUES (?,?,?,?,?,'reserved',?)",
                    (rid, task_id, agent_id, payee, cents, self.now()),
                )
                self._emit("reserve.ok", agent_id, task_id, reservation_id=rid, payee=payee, cents=cents)
                self._emit(
                    "budget.update", cap_cents=self.cap_cents, reserved_cents=reserved + cents, spent_cents=spent
                )
            return rid

    # ----- commits -----
    def propose_commit(
        self, agent_id, task_id, action, site, method, path, payload: dict, reservation_id, facts: FactView
    ) -> str:
        site = canonical_site(site)
        if isinstance(payload, dict) and isinstance(payload.get("steps"), list) and payload["steps"]:
            for st in payload["steps"]:
                if not isinstance(st, dict) or not str(st.get("path") or "").startswith("/"):
                    raise ValueError("every step needs a path starting with '/'")
            path = str(payload["steps"][-1]["path"])  # `path` is always the final step
            method = "POST"
        with self._lock, self._transaction():
            if self.swarm:
                self.swarm.authorize_action(agent_id, task_id)
                if self.conn.execute(
                    "SELECT 1 FROM tasks WHERE parent_id=? AND status!='verified'", (task_id,)
                ).fetchone():
                    raise ValueError("required checks are incomplete")
            commit = {
                "action": action,
                "site": site,
                "method": method,
                "path": path,
                "payload": payload,
                "reservation_id": reservation_id,
            }
            checks = commit_checks.check(commit, facts, self.do_not_touch)
            predicate = intent = None
            if self.world and not commit_checks.blocked(checks):
                try:
                    predicate = outcomes.compile_action(self.world, commit)
                    intent = _j([action, site, predicate["entity"]])
                    if self.conn.execute(
                        "SELECT 1 FROM commits WHERE intent=? OR (task_id=? AND status!='checks_failed')",
                        (intent, task_id),
                    ).fetchone():
                        raise ValueError("intent or task already proposed")
                    if self.swarm:
                        scope = json.loads(self.swarm.task(task_id)["contract_json"] or "{}")
                        if any(scope.get(k) and scope[k] != predicate[k] for k in ("entity", "site")):
                            raise ValueError("action outside task scope")
                    if self.root_id:
                        if self.conn.execute("SELECT 1 FROM approvals WHERE status!='expired'").fetchone():
                            raise ValueError("batch already closed")
                        self._ensure_scope(commit, predicate)
                    payload = {
                        **payload,
                        "label": site + " " + predicate["entity"],
                        "monthly_cents": predicate.get("monthly_cents", 0),
                    }
                    if action != "pay":
                        payload.pop("amount_cents", None)
                    if action == "pay" and facts.reservation(reservation_id)["payee"] != site:
                        raise ValueError("reservation payee mismatch")
                except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                    predicate = intent = None
                    checks.append(commit_checks.Check("outcome_contract", "block", str(exc)))
            foreign = False  # the reservation is not this commit's to release
            if reservation_id:
                res = self.conn.execute("SELECT task_id FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
                other = self.conn.execute(
                    "SELECT id FROM commits WHERE reservation_id = ? AND status NOT IN"
                    " ('checks_failed','rejected','failed','verified')",
                    (reservation_id,),
                ).fetchone()
                if other is not None:
                    reason = f"reservation {reservation_id} already backs commit {other['id']}"
                elif res is not None and res["task_id"] != task_id:
                    reason = f"reservation {reservation_id} belongs to task {res['task_id']}, not {task_id}"
                else:
                    reason = None
                foreign = reason is not None
                checks.append(
                    commit_checks.Check(
                        "reservation_exclusive", "block" if reason else "pass", reason or "reservation unused"
                    )
                )
            status = "checks_failed" if commit_checks.blocked(checks) else "awaiting_approval"
            cid, now = self._next("c"), self.now()
            self.conn.execute(
                "INSERT INTO commits(id, task_id, proposer_id, action, site, method, path, payload_json,"
                " reservation_id, checks_json, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid, task_id, agent_id, action, site, method, path, _j(payload), reservation_id,
                 _j([c.to_dict() for c in checks]), status, now, now),
            )  # fmt: skip
            if predicate and status == "awaiting_approval":
                self.conn.execute("UPDATE commits SET intent=?,predicate=? WHERE id=?", (intent, _j(predicate), cid))
                self.conn.execute("UPDATE tasks SET contract_json=? WHERE id=?", (_j(predicate), task_id))
            self._emit("commit.proposed", agent_id, task_id, commit_id=cid, action=action, site=site, path=path)
            if status == "checks_failed":
                if reservation_id and not foreign:
                    self.conn.execute(
                        "UPDATE reservations SET status = 'released' WHERE id = ? AND status = 'reserved'",
                        (reservation_id,),
                    )
                bad = commit_checks.blocked(checks)
                self._emit(
                    "commit.checks_failed",
                    agent_id,
                    task_id,
                    commit_id=cid,
                    rules=[c.rule for c in bad],
                    reasons=[c.reason for c in bad],
                )
            return cid

    def _ensure_scope(self, commit, predicate):
        if self.stopped:
            raise ValueError("run stopped")
        goal = self.conn.execute("SELECT goal FROM tasks WHERE id=?", (self.root_id,)).fetchone()[0].lower()
        from .objectives import require_scope

        require_scope(self.world, goal, commit["action"], predicate)

    def approval_valid(self, row):
        batch = self.conn.execute("SELECT * FROM approvals WHERE id=?", (row["batch_id"],)).fetchone()
        if not batch or batch["status"] != "approved" or row["id"] not in json.loads(batch["commit_ids_json"]):
            return False
        return self._batch_hash(self.commits_for(batch)) == batch["batch_hash"] and self._fresh(row)

    def _fresh(self, row):
        if not row["predicate"]:
            return not self.world
        try:
            commit = {**dict(row), "payload": json.loads(row["payload_json"])}
            pred = outcomes.compile_action(self.world, commit)
            if row["action"] == "pay":
                r = self.facts().reservation(row["reservation_id"])
                if (
                    not r
                    or r["status"] != "reserved"
                    or r["cents"] != pred["amount_cents"]
                    or r["task_id"] != row["task_id"]
                ):
                    return False
            return _j(pred) == row["predicate"]
        except (ValueError, KeyError, TypeError, ArithmeticError):
            return False

    def commits_for(self, batch_row) -> list[sqlite3.Row]:
        ids = json.loads(batch_row["commit_ids_json"])
        out = []
        for cid in ids:
            row = self.conn.execute("SELECT * FROM commits WHERE id = ?", (cid,)).fetchone()
            if row is not None:
                out.append(row)
        return out

    @staticmethod
    def _batch_hash(rows: list[sqlite3.Row]) -> str:
        fields = (
            "id",
            "task_id",
            "proposer_id",
            "action",
            "site",
            "method",
            "path",
            "payload_json",
            "reservation_id",
            "predicate",
        )
        parts = sorted(_j([r[k] for k in fields]) for r in rows)
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()

    def request_approval(self, channel: str) -> sqlite3.Row | None:
        with self._lock, self.conn:
            if self.stopped or (self.root_id and not self.ready_to_batch()):
                return None
            if self.conn.execute("SELECT 1 FROM approvals WHERE status = 'pending'").fetchone():
                return None
            rows = self.conn.execute(
                "SELECT * FROM commits WHERE status = 'awaiting_approval' ORDER BY rowid"
            ).fetchall()
            if self.world:
                for row in rows:
                    if not self._fresh(row):
                        self._reject_stale(row)
                rows = [r for r in rows if self._fresh(r)]
            if not rows:
                return None
            if self.swarm:
                from .objectives import names

                goal = self.swarm.task(self.root_id)["goal"].lower()
                if re.search(r"together|one batch|both payments", goal):
                    targets, _ = names(self.world, goal, "pay")
                    actual = {r["site"] for r in rows if r["action"] == "pay"}
                    if targets - actual or ("both" in goal and len(actual) < 2):
                        for r in rows:
                            self._reject_stale(r)
                        self._emit("approval.incomplete", missing=sorted(targets - actual))
                        return None
            batch_id, now = self._next("b"), self.now()
            bhash = self._batch_hash(rows)
            salt = secrets.token_hex(8)
            code = f"{int(hashlib.sha256((bhash + salt).encode()).hexdigest(), 16) % 10000:04d}"
            lines = []
            for r in rows:
                p = json.loads(r["payload_json"] or "{}")
                lines.append(f"{r['action']} {p.get('label') or r['site']} ({p.get('amount_cents', 0)} cents)")
            self.conn.execute(
                "INSERT INTO approvals(id, commit_ids_json, summary, code, batch_hash, status, channel, created_at)"
                " VALUES (?,?,?,?,?,'pending',?,?)",
                (batch_id, _j([r["id"] for r in rows]), "; ".join(lines), code, bhash, channel, now),
            )
            self.conn.executemany(
                "UPDATE commits SET batch_id = ?, updated_at = ? WHERE id = ?", [(batch_id, now, r["id"]) for r in rows]
            )
            self._emit("approval.requested", batch_id=batch_id, commits=[r["id"] for r in rows], channel=channel)
            return self.conn.execute("SELECT * FROM approvals WHERE id = ?", (batch_id,)).fetchone()

    def _reject_stale(self, row):
        self.conn.execute("UPDATE commits SET status='rejected' WHERE id=?", (row["id"],))
        self.conn.execute(
            "UPDATE reservations SET status='released' WHERE id=? AND status='reserved'", (row["reservation_id"],)
        )
        self._set_task(row["task_id"], "failed")
        self._emit("approval.stale", task_id=row["task_id"], commit_id=row["id"])

    def ready_to_batch(self, late=False):
        """One batch per run, once planning settles. Late in the run (`late`), ask with what is ready rather than
        let one stuck item or a busy lead hold every finished action past the deadline."""
        if self.stopped or self.conn.execute("SELECT 1 FROM approvals WHERE status!='expired'").fetchone():
            return False
        if late:
            return True
        if self.swarm and self.swarm.agent(self.swarm.lead)["status"] in ("working", "starting"):
            return False
        # Planning may be complete while its action outcomes are still waiting on approval.
        return not self.conn.execute(
            "SELECT 1 FROM tasks WHERE kind!='objective' AND status IN ('claimed','open')"
        ).fetchone()

    def decide_batch(self, batch_id: str, code: str, approve: bool) -> bool:
        with self._lock, self.conn:
            row = self.conn.execute("SELECT * FROM approvals WHERE id = ?", (batch_id,)).fetchone()
            if row is None or row["status"] != "pending" or not hmac.compare_digest(str(code), row["code"]):
                return False
            now = self.now()
            ids = json.loads(row["commit_ids_json"])
            current = self.commits_for(row)
            if approve and (
                self.stopped
                or self._batch_hash(current) != row["batch_hash"]
                or any(
                    r["batch_id"] != batch_id or r["status"] != "awaiting_approval" or not self._fresh(r)
                    for r in current
                )
            ):
                for r in current:
                    if r["status"] == "awaiting_approval":
                        self._reject_stale(r)
                self.conn.execute("UPDATE approvals SET status='expired',decided_at=? WHERE id=?", (now, batch_id))
                return False
            status, cstatus = ("approved", "approved") if approve else ("rejected", "rejected")
            self.conn.execute("UPDATE approvals SET status = ?, decided_at = ? WHERE id = ?", (status, now, batch_id))
            for cid in ids:
                self.conn.execute(
                    "UPDATE commits SET status = ?, updated_at = ? WHERE id = ? AND status = 'awaiting_approval'",
                    (cstatus, now, cid),
                )
                if not approve:
                    self.conn.execute(
                        "UPDATE reservations SET status = 'released' WHERE status = 'reserved' AND id ="
                        " (SELECT reservation_id FROM commits WHERE id = ?)",
                        (cid,),
                    )
            self._emit("approval.decided", batch_id=batch_id, approved=bool(approve), commits=ids)
            return True

    def expire_batch(self, batch_id: str) -> None:
        with self._lock, self.conn:
            row = self.conn.execute("SELECT * FROM approvals WHERE id = ?", (batch_id,)).fetchone()
            if row is None or row["status"] != "pending":
                return
            now = self.now()
            self.conn.execute("UPDATE approvals SET status = 'expired', decided_at = ? WHERE id = ?", (now, batch_id))
            self.conn.execute(
                "UPDATE commits SET status = 'awaiting_approval', batch_id = NULL, updated_at = ?"
                " WHERE batch_id = ? AND status = 'awaiting_approval'",
                (now, batch_id),
            )
            self._emit("approval.decided", batch_id=batch_id, approved=False, expired=True)

    def start_execution(self, commit_id: str, executor_id: str) -> bool:
        with self._lock, self.conn:
            row = self.conn.execute("SELECT * FROM commits WHERE id = ?", (commit_id,)).fetchone()
            if row is None or row["status"] != "approved":
                raise ValueError(f"commit {commit_id} is not approved (status {row['status'] if row else None})")
            if self.swarm:
                a = self.swarm.check_live(executor_id)
                if a["role"] != "executor" or a["commit_id"] != commit_id:
                    raise ValueError("not assigned to execute this commit")
            if row["predicate"] and not self.approval_valid(row):
                self._reject_stale(row)
                return False
            self.conn.execute(
                "UPDATE commits SET status='executing', executor_id=?, updated_at=? WHERE id=?",
                (executor_id, self.now(), commit_id),
            )
            self._touch_agent(executor_id, commit_id=commit_id, status="working")
            self._emit("commit.executing", executor_id, row["task_id"], commit_id=commit_id)
            return True

    def record_executed(self, commit_id: str, ok: bool, result: dict, *, executor_id: str | None = None) -> None:
        with self._lock, self.conn:
            row = self.conn.execute("SELECT * FROM commits WHERE id = ?", (commit_id,)).fetchone()
            if row is None or row["status"] != "executing":
                raise ValueError(f"commit {commit_id} is not executing (start_execution is mandatory)")
            if self.swarm and executor_id:
                self.swarm.check_live(executor_id)
            if executor_id is not None and executor_id != row["executor_id"]:
                raise ValueError(f"{executor_id} is not the executor of {commit_id}")
            if row["predicate"]:
                receipt = self.conn.execute(
                    "SELECT confirmation FROM receipts WHERE commit_id=?", (commit_id,)
                ).fetchone()
                if ok and not receipt:
                    raise ValueError("gateway did not observe a final confirmation")
                result = {**result, "confirmation": receipt[0] if receipt else None}
            self.conn.execute(
                "UPDATE commits SET status = ?, result_json = ?, updated_at = ? WHERE id = ?",
                ("executed" if ok else "failed", _j(result), self.now(), commit_id),
            )
            self.conn.execute(
                "UPDATE reservations SET status = ? WHERE id = ? AND status = 'reserved'",
                ("spent" if ok else ("reserved" if self.uncertain(commit_id) else "released"), row["reservation_id"]),
            )
            self._emit("commit.executed", row["executor_id"], row["task_id"], commit_id=commit_id, ok=bool(ok))
            reserved, spent = self._money()
            self._emit("budget.update", cap_cents=self.cap_cents, reserved_cents=reserved, spent_cents=spent)

    def uncertain(self, cid):
        return bool(
            self.conn.execute("SELECT 1 FROM submissions WHERE commit_id=?", (cid,)).fetchone()
            or self.conn.execute("SELECT 1 FROM world_writes WHERE accepted=1 AND commit_id=?", (cid,)).fetchone()
        )

    # ----- verification -----
    def verify(self, verifier_id: str, commit_id: str, evidence: dict, ctx: ContractContext) -> ContractResult:
        with self._lock:
            row = self.conn.execute("SELECT * FROM commits WHERE id = ?", (commit_id,)).fetchone()
            if row is None:
                raise ValueError(f"unknown commit {commit_id}")
            if row["status"] == "executed" and not row["executor_id"]:
                raise ValueError(f"commit {commit_id} has no recorded executor; refusing to verify")
            if verifier_id in (row["proposer_id"], row["executor_id"]):
                raise SelfVerification(f"{verifier_id} proposed or executed {commit_id} and cannot verify it")
            task = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (row["task_id"],)).fetchone()
        if row["status"] != "executed":
            info = f"commit is {row['status']}, not executed"
            result = ContractResult(False, [{"type": None, "ok": False, "info": info}])
        else:  # probe the world outside the lock: ctx may do slow I/O
            contract = json.loads(task["contract_json"]) if task and task["contract_json"] else None
            if row["predicate"]:
                contract = json.loads(row["predicate"])
            preds = contracts.predicates_of(contract)
            amount = json.loads(row["payload_json"] or "{}").get("amount_cents")
            for p in preds:
                if p.get("type") == "amount_eq_reservation":
                    p.setdefault("amount_cents", amount)
            result = contracts.evaluate(preds, ctx)
        with self._lock, self.conn:
            if self.swarm:
                a = self.swarm.check_live(verifier_id)
                if a["role"] != "verifier" or a["commit_id"] != commit_id:
                    raise ValueError("not assigned to verify this commit")
            if not result.ok:
                self._emit("verify.failed", verifier_id, row["task_id"], commit_id=commit_id, details=result.details)
                return result
            fresh = self.conn.execute("SELECT status FROM commits WHERE id = ?", (commit_id,)).fetchone()
            if fresh["status"] != "executed":  # lost a race with another verifier
                return ContractResult(False, [{"type": None, "ok": False, "info": f"commit is {fresh['status']}"}])
            confirmation = evidence.get("confirmation") or json.loads(row["result_json"] or "{}").get("confirmation")
            if row["predicate"]:
                receipt = self.conn.execute(
                    "SELECT confirmation FROM receipts WHERE commit_id=?", (commit_id,)
                ).fetchone()
                if not receipt or not outcomes.check_outcome(self.world, json.loads(row["predicate"]), receipt[0]):
                    return ContractResult(False, [{"ok": False, "info": "receipt mismatch"}])
                confirmation = receipt[0]
                evidence = {"confirmation": confirmation}
            now = self.now()
            self.conn.execute(
                "INSERT INTO landed(task_id, commit_id, verifier_id, confirmation, evidence_json, created_at)"
                " VALUES (?,?,?,?,?,?)",
                (
                    row["task_id"],
                    commit_id,
                    verifier_id,
                    confirmation,
                    _j({"evidence": evidence, "checks": result.details}),
                    now,
                ),
            )
            self.conn.execute("UPDATE commits SET status='verified', updated_at=? WHERE id=?", (now, commit_id))
            self._set_task(row["task_id"], "verified")
            self._emit("verify.ok", verifier_id, row["task_id"], commit_id=commit_id)
            self._emit("landed", verifier_id, row["task_id"], commit_id=commit_id, confirmation=confirmation)
            self._release_dependents()
            if self.swarm:
                self.swarm.advance()
        return result

    # ----- reporting -----
    def digest(self) -> dict:
        with self._lock:
            c = self.conn
            counts = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status")}
            blocked = [r["id"] for r in c.execute("SELECT id FROM tasks WHERE status = 'blocked'")]
            idle = [r["id"] for r in c.execute("SELECT id FROM agents WHERE status = 'idle'")]
            reserved, spent = self._money()
            savings = 0
            for r in c.execute("SELECT payload_json FROM commits WHERE status = 'verified' AND action = 'cancel'"):
                savings += int(json.loads(r["payload_json"] or "{}").get("monthly_cents") or 0)
            return {
                "tasks_by_status": counts,
                "blocked": blocked,
                "idle_agents": idle,
                "budget": {
                    "cap_cents": self.cap_cents,
                    "reserved_cents": reserved,
                    "spent_cents": spent,
                    "remaining_cents": self.cap_cents - reserved - spent,
                },
                "savings_cents": savings,
                "time": self.now(),
            }
