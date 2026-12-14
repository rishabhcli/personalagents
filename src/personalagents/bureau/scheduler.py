"""The heartbeat of a run. Every 0.5 s it reaps leases, spawns agents to match open work, triggers the one
batched human approval, and ends the run.

Agents are never told what to do here: the scheduler only makes sure enough of them exist. Helpers claim
open tasks themselves; executors and verifiers get their single commit through `agents.commit_id`, which
the gateway's `/v1/agent/next` reads.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Callable
from typing import Any

from personalagents.bureau.sandbox import Sandbox
from personalagents.bureau.settings import BureauSettings

log = logging.getLogger("bureau.scheduler")

TICK_S = 0.5
APPROVAL_LEAD_S = 90.0  # ask at the latest this long before the deadline: reading, replying and the browsers
APPROVAL_RETRY_S = 10.0  # after a failed send, wait this long before asking again
CLOSE_HOLD_S = 15.0  # default: all work final and the lead idle for this long before the root is verified
MAX_ATTEMPTS = 3  # agents spawned per commit and role before the commit is failed
TERMINAL = ("done", "failed", "killed")


class Scheduler:
    def __init__(
        self,
        broker: Any,
        sandbox: Sandbox,
        settings: BureauSettings,
        approvals: Any,
        gateway_url: str,
        now: Callable[[], float] = time.time,
        budget_exceeded: Callable[[], bool] | None = None,
        close_hold_s: float = CLOSE_HOLD_S,
        run_id: str | None = None,
        bill_flow: Any = None,
    ):
        self.broker = broker
        self.sandbox = sandbox
        self.settings = settings
        self.approvals = approvals
        self.gateway_url = gateway_url
        self.now = now
        self.budget_exceeded = budget_exceeded
        self.close_hold_s = close_hold_s
        self.run_id: str | None = run_id
        self.bill_flow = bill_flow
        self.root_id: str | None = None
        self.lead_id: str | None = None
        self.started_at = 0.0
        self.deadline = 0.0
        self._stop_reason: str | None = None
        self._quiet_since: float | None = None
        self._approval: asyncio.Task | None = None
        self._approval_retry_at = 0.0
        self._assigned: dict[tuple[str, str], str] = {}  # (role, commit id) -> the agent that has it now
        self._attempts: dict[tuple[str, str], int] = {}  # (role, commit id) -> agents spawned for it
        self._unverified_reason: str | None = None

    # ------------------------------------------------------------------ control

    def stop(self, reason: str) -> None:
        """End the run at the next tick ("budget" when an LLM ceiling is hit, "user" for a global stop)."""
        if self._stop_reason is None:
            self._stop_reason = reason
            self.broker.stopped = True

    # ------------------------------------------------------------------ db helpers

    def _rows(self, sql: str, params: tuple = ()) -> list[Any]:
        return self.broker.conn.execute(sql, params).fetchall()

    def _count(self, sql: str, params: tuple = ()) -> int:
        return int(self.broker.conn.execute(sql, params).fetchone()[0] or 0)

    # ------------------------------------------------------------------ run

    async def run(self, objective: str, rules: dict, deadline_s: float, *, resume=False) -> dict:
        self.started_at = self.now()
        self.deadline = self.started_at + deadline_s
        s = self.settings
        self.helper_limit = rules.get("max_helpers", s.max_agents_alive)
        rules = {
            **rules,
            "swarm_policy": s.swarm_policy,
            "routes": {
                k: [s.model_for(k), *s.profile(k)]
                for k in (
                    ["lead", "helper", "executor", "verifier"]
                    if s.swarm_policy == "flat"
                    else ["lead", "captain", "worker", "specialist", "executor", "verifier"]
                )
            },
        }
        if resume:
            run = self._rows("SELECT * FROM runs WHERE status='running'")[0]
            prior = json.loads(run["config_json"])
            self.started_at = run["started_at"]
            self.deadline = prior["deadline"]
            self.run_id = run["id"]
            self.root_id = self._rows("SELECT id FROM tasks WHERE kind='objective'")[0][0]
        else:
            rules["deadline"] = self.deadline
            self.run_id = self._start_run(objective, rules)
            self.root_id = self.broker.create_task(
                objective[:120], objective, "objective", contract=rules.get("contract")
            )
        if self.bill_flow:
            self.bill_flow.prepare(self.broker, self.root_id)
            self.close_hold_s = min(self.close_hold_s, 1)
        elif self.broker.world or s.swarm_policy != "flat":
            from .swarm import Swarm

            sw = Swarm(self.broker, s, self.root_id, self.deadline)
            if resume:
                sw.recover()
                self._expire_pending()
                for cid, aid in self._rows("SELECT id,executor_id FROM commits WHERE status='executing'"):
                    self._assigned["executor", cid] = aid
                self._recover_commit_agents()
            self.close_hold_s = min(self.close_hold_s, 1)
            if sw.tree and not sw.glm:
                self.broker.emit("tier.unavailable", tier="specialist", reason="no Bedrock route or capacity")
        if self.now() >= self.deadline:
            return self._finish_run("stopped: deadline")
        self.lead_id = await self._spawn("lead")
        if resume:
            with self.broker._lock, self.broker.conn:
                for team, captain in self._rows("SELECT id,captain_id FROM teams WHERE captain_id IS NOT NULL"):
                    self.broker.swarm.membership(captain, team, self.lead_id, "resumed")
        status: str | None = None
        try:
            while True:
                try:
                    await self.tick()
                except Exception:  # one bad tick must not end the run
                    log.exception("scheduler tick failed")
                status = self._end_status()
                if status is not None:
                    break
                await asyncio.sleep(TICK_S)
        finally:
            await self._cancel_approval()
        return self._finish_run(status or "stopped: error")

    async def tick(self) -> None:
        if self.broker.stopped and not self._stop_reason:
            self.stop("review required")
        if self.budget_exceeded is not None and self.budget_exceeded():
            self.stop("budget")
        if self._stop_reason or self.now() >= self.deadline:
            return
        self.broker.reap_expired()
        self._reap_dead()
        if self.broker.swarm:
            leader = self.broker.swarm.agent(self.lead_id)
            if leader["status"] in ("killed", "failed"):
                self.stop("lead " + leader["status"])
                return
            if leader["status"] == "done" and not self._count("SELECT count(*) FROM tasks WHERE kind!='objective'"):
                self.stop("no work delegated")
                return
        self._recover_commit_agents()
        if self.broker.swarm:
            signal = self.broker.swarm.row("SELECT max(seq) FROM events WHERE type='lead.escalation'")[0]
            if signal:
                self.broker.swarm.review(f"escalation {signal}")
            with self.broker._lock, self.broker.conn:
                self.broker.swarm.advance()
            for aid, _vm in self._rows("SELECT id,vm FROM agents WHERE status='killed' AND vm IS NOT NULL"):
                await self.sandbox.kill(aid)
                self._set_agent(aid, vm=None)
        await self._spawn_for_commits("approved", "executor")
        await self._spawn_for_commits("executed", "verifier")
        await self._spawn_helpers()
        self._maybe_request_approval()
        self._maybe_close_root()

    def _end_status(self) -> str | None:
        if self.root_id is not None:
            row = self._rows("SELECT status FROM tasks WHERE id = ?", (self.root_id,))
            if row and row[0][0] == "verified":
                return "done"
            if row and row[0][0] == "done":
                return "done: unverified"
        if self._stop_reason is not None:
            return f"stopped: {self._stop_reason}"
        if self.now() >= self.deadline:
            return "stopped: deadline"
        return None

    # ------------------------------------------------------------------ spawning

    def _room(self) -> int:
        alive = self.sandbox.alive()
        return max(0, min(self.settings.max_agents_alive - alive, self.settings.max_vms - alive))

    def claimable_open(self) -> int:
        """Open non-objective tasks whose blockers have all verified (what `Broker.claim` can hand out)."""
        return self._count(
            "SELECT COUNT(*) FROM tasks t WHERE t.status = 'open' AND t.kind != 'objective' AND NOT EXISTS ("
            " SELECT 1 FROM deps d JOIN tasks b ON b.id = d.blocked_by WHERE d.task_id = t.id"
            " AND b.status != 'verified')"
        )

    def waiting_helpers(self) -> int:
        """Helpers alive but holding no task. Agents whose process died without reporting are subtracted."""
        waiting = self._count("SELECT COUNT(*) FROM agents WHERE role = 'helper' AND status IN ('starting', 'idle')")
        live_rows = self._count(f"SELECT COUNT(*) FROM agents WHERE status NOT IN {TERMINAL}")
        ghosts = max(0, live_rows - self.sandbox.alive())
        return max(0, waiting - ghosts)

    async def _spawn_helpers(self) -> None:
        b = self.broker
        sw = b.swarm
        if sw:
            s = self.settings
            caps = {
                "captain": s.max_captains,
                "worker": s.max_workers,
                "specialist": s.max_specialists,
                "helper": self.helper_limit,
            }
            with b._lock, b.conn:
                idle = self._rows("SELECT * FROM agents WHERE role='helper' AND status='idle' ORDER BY updated_at")
                for a in idle:
                    if sw.claim(a["id"]) is None and self.now() - a["updated_at"] > 1.5:
                        b._touch_agent(a["id"], status="done")
                ready = sw.ready()
                alive = self._rows(
                    "SELECT tier,count(*) FROM agents WHERE role='helper' AND status IN "
                    "('starting','working','idle') GROUP BY tier"
                )
                room = min(self._room(), self.helper_limit - sum(n for _, n in alive))
                # Keep two slots free when possible. Small pools can evict idle workers.
                if min(s.max_agents_alive, s.max_vms) > 4:
                    room = min(room, max(0, self._room() - 2))
                for tier, n in alive:
                    caps[tier] -= n
                batch = []
                for t in ready:
                    tier = t["required_tier"]
                    if room <= 0:
                        break
                    if caps.get(tier, 0) > 0:
                        batch.append((sw.manager(t), tier, t))
                        room -= 1
                        caps[tier] -= 1
            if batch:
                await asyncio.gather(*(self._spawn("helper", parent_id=m, tier=tier, task=t) for m, tier, t in batch))
            return
        n = min(self.claimable_open() - self.waiting_helpers(), self._room())
        if n > 0:
            await asyncio.gather(*(self._spawn("helper", parent_id=self.lead_id) for _ in range(n)))

    def _browser_room(self) -> int:
        if self.settings.executor_mode not in ("browser", "browser-payments"):
            return 1 << 30
        busy = self._count(
            f"SELECT COUNT(*) FROM agents WHERE role IN ('executor', 'verifier') AND status NOT IN {TERMINAL}"
        )
        return max(0, self.settings.max_browsers - busy)

    async def _spawn_for_commits(self, status: str, role: str) -> None:
        """One executor per approved commit, one verifier per executed commit. A replacement is spawned only
        after `_recover_commit_agents` released the commit because its agent died or never started."""
        rows = self._rows("SELECT id, proposer_id FROM commits WHERE status = ? ORDER BY created_at, id", (status,))
        todo = [r for r in rows if (role, r[0]) not in self._assigned][: min(self._room(), self._browser_room())]
        for commit_id, _ in todo:
            self._assigned[(role, commit_id)] = ""  # reserve the slot before awaiting
            self._attempts[(role, commit_id)] = self._attempts.get((role, commit_id), 0) + 1
        # The scheduler owns execution and independent verification. A GLM proposer is always a leaf.
        from .broker import is_leaf

        def manager(proposer):
            row = self.broker.conn.execute("SELECT tier,model FROM agents WHERE id=?", (proposer,)).fetchone()
            return self.lead_id if is_leaf(row) else proposer

        ids = await asyncio.gather(*(self._spawn(role, parent_id=manager(p), commit_id=cid) for cid, p in todo))
        for (cid, _), aid in zip(todo, ids, strict=True):
            self._assigned[(role, cid)] = aid

    def _recover_commit_agents(self) -> None:
        """An executor or verifier that died (or whose spawn failed) is replaced, at most MAX_ATTEMPTS times."""
        for (role, cid), aid in list(self._assigned.items()):
            if not aid:
                continue
            row = self._rows("SELECT status FROM agents WHERE id = ?", (aid,))
            if not row or row[0][0] not in ("failed", "killed", "done"):
                continue
            c = self._rows("SELECT status, executor_id, reservation_id FROM commits WHERE id = ?", (cid,))[0]
            if role == "executor" and c["status"] == "executing":
                if self.broker.uncertain(cid):
                    if self._count("SELECT COUNT(*) FROM receipts WHERE commit_id=?", (cid,)):
                        self.broker.record_executed(cid, True, {"reconciled": True})
                        continue
                    # the write may have landed: a second executor could double-submit, so do not retry
                    self._fail_commit(cid, "executor died after an accepted write; not retried (no double spend)")
                    continue
                self._set_commit(cid, "approved", executor_id=None)
            elif c["status"] != ("approved" if role == "executor" else "executed"):
                continue  # the commit moved on (or ended) without this agent
            if self._attempts.get((role, cid), 0) >= MAX_ATTEMPTS:
                self._fail_commit(cid, f"{role} failed {MAX_ATTEMPTS} times")
            else:
                del self._assigned[(role, cid)]  # next tick spawns a replacement

    def _set_commit(self, cid: str, status: str, **cols: Any) -> None:
        sets = "".join(f", {k} = ?" for k in cols)
        with self.broker._lock, self.broker.conn:
            self.broker.conn.execute(
                f"UPDATE commits SET status = ?, updated_at = ?{sets} WHERE id = ?",
                (status, self.now(), *cols.values(), cid),
            )

    def _fail_commit(self, cid: str, why: str) -> None:
        """Give up on a commit: mark it failed and release its reservation."""
        self._set_commit(cid, "failed")
        with self.broker._lock, self.broker.conn:
            if self.broker.uncertain(cid):
                self.broker._emit("commit.uncertain", commit_id=cid, reason=why)
                return
            self.broker.conn.execute(
                "UPDATE reservations SET status = 'released' WHERE status = 'reserved'"
                " AND id = (SELECT reservation_id FROM commits WHERE id = ?)",
                (cid,),
            )
        self.broker.emit("note", commit_id=cid, body=f"commit {cid} failed: {why}")

    async def _spawn(
        self, role: str, parent_id: str | None = None, commit_id: str | None = None, tier=None, task=None
    ) -> str:
        b = self.broker
        tier = tier or role
        agent_id, token = b.register_agent(role, parent_id, self.settings.model_for(tier))
        if b.swarm:
            with b._lock, b.conn:
                b._touch_agent(agent_id, tier=tier, team_id=task["team_id"] if task else None)
                if role == "lead":
                    b.swarm.lead = agent_id
                    b._touch_agent(agent_id, task_id=self.root_id, epoch=1)
                elif task and not b.swarm.claim(agent_id, task["id"]):
                    b.swarm.retire(agent_id)
                    return agent_id
        if commit_id is not None:
            self._set_agent(agent_id, commit_id=commit_id)  # before the process asks for its assignment
        try:
            vm = await self.sandbox.spawn(agent_id, token, self.gateway_url)
        except Exception as e:
            log.warning("spawn %s %s failed: %s", role, agent_id, type(e).__name__)
            self.broker.kill_agent(agent_id)  # reopens its tasks now, not at lease expiry
            return agent_id
        self._set_agent(agent_id, vm=vm)
        b.emit("agent.spawned", agent_id=agent_id, role=role, vm=vm, commit_id=commit_id, parent_id=parent_id)
        return agent_id

    async def kill_agent(self, agent_id: str) -> None:
        """Stop an agent's sandbox and reopen whatever it held immediately."""
        await self.sandbox.kill(agent_id)
        self.broker.kill_agent(agent_id)

    def _reap_dead(self) -> None:
        """Agents whose process died without finishing (host sandbox only): reopen their tasks at once."""
        exit_code = getattr(self.sandbox, "exit_code", None)
        if exit_code is None:
            return
        for (aid,) in self._rows("SELECT id FROM agents WHERE status IN ('starting', 'idle', 'working')"):
            if exit_code(aid) is not None:
                self.broker.kill_agent(aid)

    def _set_agent(self, agent_id: str, **cols: Any) -> None:
        cols["updated_at"] = self.now()
        sets = ", ".join(f"{k} = ?" for k in cols)
        with self.broker._lock, self.broker.conn:
            self.broker.conn.execute(f"UPDATE agents SET {sets} WHERE id = ?", (*cols.values(), agent_id))

    # ------------------------------------------------------------------ completion

    def _all_work_finished(self) -> bool:
        return bool(
            self._count("SELECT COUNT(*) FROM tasks WHERE kind != 'objective'")
            and not self._count(
                "SELECT COUNT(*) FROM tasks WHERE kind != 'objective' AND status IN ('open','claimed','blocked')"
            )
            and not self._count(
                "SELECT COUNT(*) FROM commits"
                " WHERE status IN ('proposed','awaiting_approval','approved','executing','executed')"
            )
            and not self._count("SELECT COUNT(*) FROM approvals WHERE status = 'pending'")
        )

    def _lead_busy(self) -> bool:
        """The lead is mid-assignment: starting/working, or it made an LLM call after its last finish."""
        if self.lead_id is None:
            return False
        st = self._rows("SELECT status FROM agents WHERE id = ?", (self.lead_id,))
        if st and st[0][0] in ("starting", "working", "idle"):
            return True
        last = lambda t: self._count(  # noqa: E731
            "SELECT COALESCE(MAX(seq), 0) FROM events WHERE type = ? AND agent_id = ?", (t, self.lead_id)
        )
        last_finish = self._count(
            "SELECT COALESCE(MAX(seq), 0) FROM events WHERE type = 'agent.status' AND agent_id = ?", (self.lead_id,)
        )
        return last("llm.call") > last_finish

    def _maybe_close_root(self) -> None:
        """Nothing else marks the objective verified: do it once every task and commit has reached a final state
        and stayed there for CLOSE_HOLD_S (the lead may still be about to delegate a second wave)."""
        if self.root_id is None:
            return
        if not self._all_work_finished() or self._lead_busy():
            self._quiet_since = None
            return
        if self.broker.swarm and self.broker.swarm.review("final"):
            return
        if self._quiet_since is None:
            self._quiet_since = self.now()
            return
        if self.now() - self._quiet_since < self.close_hold_s:
            return
        reason = self._unverified()
        self._unverified_reason = reason
        with self.broker._lock, self.broker.conn:
            self.broker._set_task(self.root_id, "done" if reason else "verified")

    def _unverified(self) -> str | None:
        """Why the finished run cannot claim `verified` (None when it can). Rejected and checks_failed commits are
        legitimate outcomes (the user said no, a guardrail blocked it); a failed commit or zero landings are not."""
        n = self._commit_counts()
        if n["failed"]:
            return f"{n['failed']} commit(s) failed"
        if self.broker.swarm:
            return self.broker.swarm.unverified()
        if not n["verified"]:
            return "no commit was verified"
        return None

    def _commit_counts(self) -> dict[str, int]:
        c = {k: int(v) for k, v in self._rows("SELECT status, COUNT(*) FROM commits GROUP BY status")}
        return {k: c.get(k, 0) for k in ("verified", "failed", "rejected", "checks_failed")}

    # ------------------------------------------------------------------ approval

    def settled(self) -> bool:
        """Investigation has settled: no open or claimed area or item task is left."""
        return not self._count(
            "SELECT COUNT(*) FROM tasks WHERE kind IN ('item', 'area') AND status IN ('open', 'claimed')"
        )

    def _maybe_request_approval(self) -> None:
        if self.approvals is None or (self._approval is not None and not self._approval.done()):
            return
        if self.now() < self._approval_retry_at:
            return
        if not self._count("SELECT COUNT(*) FROM commits WHERE status = 'awaiting_approval'"):
            return
        if self._count("SELECT COUNT(*) FROM approvals WHERE status = 'pending'"):
            return  # one batch at a time (the lead may have asked already)
        late = self.now() >= self.deadline - APPROVAL_LEAD_S
        if self.broker.swarm and not self.broker.ready_to_batch(late=late):
            return
        if not self.settled() and not late:
            return
        if self.broker.swarm and not late and self.broker.swarm.review("before approval"):
            return
        timeout_s = max(self.deadline - self.now(), 5.0)
        self._approval = asyncio.create_task(self.approvals.request_and_wait(timeout_s))
        self._approval.add_done_callback(self._approval_done)

    def _approval_done(self, task: asyncio.Task) -> None:
        if task.cancelled() or task.exception() is None:
            return
        log.warning("approval failed: %s", task.exception())
        self._approval_retry_at = self.now() + APPROVAL_RETRY_S
        self._expire_pending()

    def _expire_pending(self) -> None:
        for (batch_id,) in self._rows("SELECT id FROM approvals WHERE status = 'pending'"):
            self.broker.expire_batch(batch_id)

    async def _cancel_approval(self) -> None:
        if self._approval is not None and not self._approval.done():
            self._approval.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._approval
        self._expire_pending()

    # ------------------------------------------------------------------ run rows and summary

    def _start_run(self, objective: str, rules: dict) -> str:
        b = self.broker
        n = self._count("SELECT COUNT(*) FROM runs") + 1
        run_id = self.run_id or f"run{n}"
        with b._lock, b.conn:
            b.conn.execute(
                "INSERT INTO runs(id, objective, mode, started_at, status, config_json) VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, objective, self.settings.run_mode, self.started_at, "running", json.dumps(rules, default=str)),
            )
        b.emit("run.started", run_id=run_id, objective=objective, mode=self.settings.run_mode)
        return run_id

    def _finish_run(self, status: str) -> dict:
        b = self.broker
        ended = self.now()
        with b._lock, b.conn:
            b.stopped = True
            if b.swarm or self.bill_flow:
                b.conn.execute(
                    "UPDATE reservations SET status='released' WHERE status='reserved' AND NOT EXISTS(SELECT "
                    "1 FROM commits c JOIN submissions s ON s.commit_id=c.id WHERE c.reservation_id=reservations.id)"
                )
                b.conn.execute("UPDATE assignments SET state='stopped',ended=? WHERE state='active'", (ended,))
                b.conn.execute("UPDATE agents SET token_hash=NULL")
            b.conn.execute(
                "UPDATE runs SET status = ?, ended_at = ? WHERE id = ?",
                ("done" if status.startswith("done") else "stopped", ended, self.run_id),
            )
        summary = self.summary(status, ended)
        b.emit("run.finished", **summary)
        return summary

    def summary(self, status: str, ended: float | None = None) -> dict:
        def by(sql: str) -> dict[str, int]:
            return {k: int(v) for k, v in self._rows(sql)}

        spend = self._rows(
            "SELECT COALESCE(SUM(CASE WHEN provider LIKE 'openai%' THEN cost_usd END), 0),"
            " COALESCE(SUM(CASE WHEN provider NOT LIKE 'openai%' THEN cost_usd END), 0) FROM llm_usage"
        )[0]
        return {
            "run_id": self.run_id,
            "status": status,
            "elapsed_s": round((ended if ended is not None else self.now()) - self.started_at, 1),
            "swarm_policy": self.settings.swarm_policy,
            **({"swarm": self.broker.swarm.metrics()} if self.broker.swarm else {}),
            "agents_by_tier": by("SELECT coalesce(tier,role),COUNT(*) FROM agents GROUP BY coalesce(tier,role)"),
            "team_moves": self._count("SELECT COUNT(*) FROM events WHERE type='team.moved'"),
            "agents_total": self._count("SELECT COUNT(*) FROM agents"),
            "agents_by_role": by("SELECT role, COUNT(*) FROM agents GROUP BY role"),
            "tasks_by_status": by("SELECT status, COUNT(*) FROM tasks GROUP BY status"),
            "commits_by_status": by("SELECT status, COUNT(*) FROM commits GROUP BY status"),
            "batches": by("SELECT status, COUNT(*) FROM approvals GROUP BY status"),
            "landed": self._count("SELECT COUNT(*) FROM landed"),
            **self._commit_counts(),
            "unverified_reason": self._unverified_reason if status == "done: unverified" else None,
            "openai_usd": round(float(spend[0]), 4),
            "bedrock_usd": round(float(spend[1]), 4),
        }
