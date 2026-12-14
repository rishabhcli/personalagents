"""Run-scoped scheduling policy. Transitions run under the broker's write lock and transaction."""

from __future__ import annotations

import json
import re
from contextvars import ContextVar

from . import outcomes
from .broker import CycleError, DepthExceeded, FanoutExceeded, _j

# Set per request by the gateway. Broker work runs inline in that context. The agent cannot choose the identity.
assignment = ContextVar("assignment", default=None)


def outcome_label(result) -> str:
    """The outcome's leading word. Models often write "Observed: $86.40 owed" where the label "observed" is meant;
    the proof itself still rests on the evidence refs matching the world."""
    m = re.match(r"\s*([a-z_]+)", str(result.get("outcome") or "").lower())
    return m[1] if m else ""


class Swarm:
    def __init__(self, broker, settings, root, deadline):
        self.b = broker
        self.db = broker.conn
        self.s = settings
        self.root = root
        self.deadline = deadline
        self.tree = settings.swarm_policy != "flat"
        self.adaptive = settings.swarm_policy == "adaptive"
        self.glm = bool((settings.bedrock_api_key or settings.glm_high_verified) and settings.max_specialists)
        self.lead = None
        self.reviewed = set()
        self.wakeup = None
        broker.root_id = root
        broker.swarm = self
        broker.deadline = deadline
        broker.max_depth = settings.max_depth
        broker.max_fanout = settings.max_fanout
        broker.lease_s = settings.lease_s

    def recover(self):
        """Revoke every old VM. Preserve work, team allowances and evidence across a host restart."""
        with self.b._lock, self.db:
            for a in self.db.execute("SELECT id FROM agents WHERE status IN ('starting','working','idle')").fetchall():
                self.retire(a[0])
            self.db.execute("UPDATE agents SET token_hash=NULL,vm=NULL")
            self.db.execute("UPDATE memberships SET until=? WHERE until IS NULL", (self.b.now(),))
            self.db.execute("UPDATE help SET consumed=? WHERE kind='offer' AND consumed IS NULL", (self.b.now(),))
            self.b._emit("swarm.recovered")
            self.advance()

    def review(self, reason):
        with self.b._lock, self.db:
            if not self.tree or reason in self.reviewed or self.agent(self.lead)["status"] != "done":
                return False
            self.reviewed.add(reason)
            self.wakeup = reason
            self.b._touch_agent(self.lead, status="starting", epoch=self.agent(self.lead)["epoch"] + 1)
            self.b._emit("lead.review", self.lead, self.root, reason=reason)
            return True

    def brief(self, a):
        t = self.task(a["task_id"])
        data = dict(
            team=a["team_id"],
            manager=a["manager_id"],
            phase=t["phase"],
            checkpoint=t["checkpoint"],
            attempts=t["attempts"],
            seconds_left=max(0, int(self.deadline - self.b.now())),
            goal=self.task(self.root)["goal"],
            cap_cents=self.b.cap_cents,
            exclusions=self.b.do_not_touch,
            specialists=self.glm,
            adaptive=self.adaptive,
            team_calls_left=self.row("SELECT allowance-used FROM teams WHERE id=?", t["team_id"])[0],
        )
        if a["tier"] == "captain" and self.b.world:
            from .objectives import names, requested

            w = self.b.world
            goal=data["goal"].lower()
            sites=set()
            for verb in ("pay","cancel"):
                named,excluded=names(w,goal,verb)
                kind="portal_brand" if verb=="pay" else "sub_brand"
                if not named and (requested(goal,verb) or "life-admin sweep" in goal):
                    named={b["id"] for b in w.objects(kind)}
                sites.update(named-excluded)
            sites.intersection_update(w.inventory_sites)
            data["review_requests"] = [
                dict(r)
                for r in self.db.execute(
                    "SELECT id,title,checkpoint FROM tasks WHERE team_id=? AND phase='needs_review'", (t["team_id"],)
                )
            ]
            data["inventory"] = [
                dict(source=source, site=r["brand"], entity=r["id"])
                for source in ("subscription", "bill")
                for r in w.objects(source)
                if r["brand"] in sites
            ]
            data["inventory"].extend(
                dict(source="charge", site=outcomes.record(w, "account", r["account"])["site"], entity=r["id"])
                for r in w.objects("transaction")
                if "cardholder_recognized" in r and (requested(goal,"dispute") or r["id"] in goal)
            )
        data["children"] = [
            dict(r)
            for r in self.db.execute(
                """SELECT id,title,status,result_json FROM tasks WHERE parent_id=? OR id IN
            (SELECT blocked_by FROM deps WHERE task_id=?)""",
                (t["id"], t["id"]),
            )
        ]
        data["evidence"] = [
            dict(r)
            for r in self.db.execute(
                """SELECT ref,source,site,entity,data_json FROM observations WHERE task_id=? OR task_id IN
            (SELECT id FROM tasks WHERE parent_id=? UNION SELECT blocked_by FROM deps WHERE task_id=?)""",
                (t["id"], t["id"], t["id"]),
            )
        ]
        return data

    def row(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def agent(self, aid):
        return self.row("SELECT * FROM agents WHERE id=?", aid)

    def task(self, tid):
        return self.row("SELECT * FROM tasks WHERE id=?", tid)

    def live(self, a):
        if not a or self.b.stopped or self.b.now() >= self.deadline or a["status"] in ("failed", "killed", "done"):
            return False
        if a["role"] == "helper":
            t = self.task(a["task_id"])
            return bool(
                t
                and t["owner_id"] == a["id"]
                and t["status"] == "claimed"
                and t["epoch"] == a["epoch"]
                and t["lease_until"] > self.b.now()
            )
        return True

    def check_live(self, aid):
        a = self.agent(aid)
        stamp = assignment.get()
        if not self.live(a) or (stamp and stamp != (aid, a["task_id"], a["epoch"])):
            raise ValueError("assignment expired or superseded")
        return a

    def guard(self, aid, tid=None):
        a = self.check_live(aid)
        if tid and tid != a["task_id"]:
            raise ValueError("cannot act for another task")
        return a

    def authorize_action(self, aid, tid):
        a = self.guard(aid, tid)
        if a["tier"] not in ("helper", "worker") or self.task(tid)["kind"] != "item":
            raise ValueError("only an item investigator may reserve or propose")
        if self.row(
            "SELECT 1 FROM deps JOIN tasks t ON t.id=deps.blocked_by WHERE deps.task_id=? AND t.status!='verified'", tid
        ):
            raise ValueError("required evidence is pending")

    def delegate(self, aid, parent, parts, *, paired=False):
        a = self.guard(aid)
        parent = parent or a["task_id"]
        t = self.task(parent)
        peer = parent != a["task_id"]
        if peer and not (
            t
            and a["tier"] == "captain"
            and t["team_id"] == a["team_id"]
            and t["kind"] == "item"
            and t["phase"] == "needs_review"
            and t["status"] == "blocked"
        ):
            raise ValueError("cannot delegate for another assignment")
        if not t or a["role"] not in ("lead", "helper") or a["tier"] == "specialist" or t["kind"] == "check":
            raise ValueError("delegation not permitted")
        if self.row("SELECT 1 FROM commits WHERE task_id=? AND status!='checks_failed'", parent):
            raise ValueError("cannot split a committed task")
        tier = (
            {"lead": "captain", "captain": "worker", "worker": "specialist"}.get(a["tier"], "helper")
            if self.tree
            else "helper"
        )
        if tier == "specialist":
            times = [
                r[0]
                for r in self.db.execute("SELECT latency_ms FROM llm_usage WHERE tier='specialist' ORDER BY latency_ms")
            ]
            p95 = times[int(0.95 * (len(times) - 1))] if times else 5000
            calls = self.row("SELECT allowance-used FROM teams WHERE id=?", a["team_id"])[0]
            if not self.glm or calls < 2 * len(parts) + 2 or self.deadline - self.b.now() < 12 + 2 * p95 / 1000:
                self.b._emit("tier.unavailable", aid, parent, tier=tier, reason="route or time budget")
                raise ValueError("specialist unavailable, perform these checks locally with inspect_source")
        ids = []
        for p in parts:
            kind = p.get("kind", "item")
            if self.tree and kind != {"captain": "area", "worker": "item", "specialist": "check"}[tier]:
                raise ValueError(f"invalid child kind for {tier}")
            if kind not in ("area", "item", "check") or not str(p.get("title", "")).strip():
                raise ValueError("invalid task")
            contract = p.get("contract") or {}
            if not isinstance(contract, dict):
                raise ValueError("contract must be an object")
            if tier == "specialist" and not (contract.get("site") and contract.get("source")):
                raise ValueError("check needs site and source")
            key = p.get("work_key")
            if contract.get("source") and contract.get("site") and contract.get("entity"):
                key = [contract[k] for k in ("source", "site", "entity")]
            # Only the broker can split the same evidence scope into two distinct questions.
            if paired:
                key = [parent, key, p["goal"]]
            # Always include evidence scope. An item and a read-only check cannot share an intent.
            work = outcomes.digest([tier, key or [parent, p["title"].casefold(), p.get("goal")], kind, contract])
            existing = self.row("SELECT * FROM tasks WHERE work_key=?", work)
            if existing:
                tid = existing["id"]
                if existing["parent_id"] != parent:
                    if self.b._reaches(tid, parent):
                        raise CycleError("shared task would introduce a cycle")
                    self.db.execute("INSERT OR IGNORE INTO deps VALUES (?,?,?)", (parent, tid, "shared evidence"))
                    self.b._emit("task.reused", aid, parent, source=tid)
                ids.append(tid)
                continue
            if self.row("SELECT COUNT(*) FROM tasks WHERE parent_id=?", parent)[0] >= self.s.max_fanout:
                raise FanoutExceeded("total child limit")
            tid = self.b._insert_task(p["title"], p.get("goal", ""), kind, parent, p.get("contract"), aid)
            team = tid if tier == "captain" else a["team_id"]
            if tier == "captain":
                allowance = max(1, min(300, int(p.get("call_budget", 120))))
                self.db.execute("INSERT INTO teams(id,allowance) VALUES (?,?)", (tid, allowance))
            self.db.execute("UPDATE tasks SET team_id=?,required_tier=?,work_key=? WHERE id=?", (team, tier, work, tid))
            ids.append(tid)
        if peer:
            self.b._set_task(parent, "done", phase="join")
            self.b._emit("team.split", aid, parent, parts=ids)
        return ids

    def start_check(self, a, task):
        """Queue both independent checks atomically before Luna synthesizes an item."""
        if not (self.tree and self.glm and a["tier"] == "worker" and task["kind"] == "item"
                and task["phase"] == "investigate" and task["attempts"] == 0):
            return False
        # A reused VM can have a high epoch even for a new item. Count this item's assignments.
        if self.row("SELECT count(*) FROM assignments WHERE task_id=?", task["id"])[0] != 1:
            return False
        contract = json.loads(task["contract_json"] or "{}")
        if not all(isinstance(contract.get(k), str) and contract[k] for k in ("source", "site", "entity")):
            return False
        source = contract["source"]
        if source not in {"bill", "charge", "subscription", "bank", "inbox"}:
            return False
        scope = {k: contract[k] for k in ("source", "site", "entity")}
        questions = (
            ("Identity", "Match the entity, provider and dates against the assigned source."),
            ("Status", "Check the amount and current state, flagging any discrepancy or missing value."),
        )
        parts = [
            dict(title=f"{name} of {source} at {scope['site']}", kind="check", contract=scope,
                 goal=question + " Return the source evidence reference.")
            for name, question in questions
        ]
        try:
            with self.b._lock, self.db:
                self.delegate(a["id"], task["id"], parts, paired=True)
                self.help(a["id"], "yield_for_children", {
                    "checkpoint": "Compare both findings. Inspect the item yourself before deciding or proposing."
                })
        except (ValueError, CycleError, FanoutExceeded, DepthExceeded):
            with self.b._lock, self.db:
                self.b._emit("tier.unavailable", a["id"], task["id"], tier="specialist", reason="checks unavailable")
            return False
        return True

    def membership(self, aid, team, manager, reason):
        now = self.b.now()
        before = self.agent(aid)
        self.db.execute("UPDATE memberships SET until=? WHERE agent_id=? AND until IS NULL", (now, aid))
        self.db.execute("INSERT INTO memberships VALUES (?,?,?,?,NULL,?)", (aid, team, manager, now, reason))
        self.b._touch_agent(aid, manager_id=manager, team_id=team)
        if before["team_id"] and before["team_id"] != team:
            self.b._emit("team.moved", aid, old_team=before["team_id"], team=team, manager=manager, reason=reason)

    def manager(self, t):
        if t["required_tier"] == "worker":
            return self.row("SELECT captain_id FROM teams WHERE id=?", t["team_id"])[0]
        if t["required_tier"] == "specialist":
            return t["created_by"]
        return self.lead

    def ready(self):
        return self.db.execute(
            """SELECT * FROM tasks WHERE """
            + self.b._CLAIMABLE
            + """
          ORDER BY required DESC, COALESCE((SELECT min(id) FROM help WHERE task_id=tasks.id AND kind='request'
          AND consumed IS NULL AND expires>?),999999999),
          (SELECT count(*) FROM deps WHERE blocked_by=tasks.id) DESC, rowid""",
            (self.b.now(),),
        ).fetchall()

    def eligible(self, a, t):
        if not a or a["role"] != "helper" or a["tier"] != t["required_tier"] or a["status"] not in ("starting", "idle"):
            return False
        if a["team_id"] == t["team_id"]:
            return True
        if not self.adaptive or a["tier"] != "worker":
            return False
        return bool(
            self.row(
                "SELECT 1 FROM help WHERE agent_id=? AND kind='offer' AND expires>? AND consumed IS NULL",
                a["id"],
                self.b.now(),
            )
            and self.row(
                "SELECT 1 FROM help WHERE task_id=? AND kind='request' AND expires>? AND consumed IS NULL",
                t["id"],
                self.b.now(),
            )
        )

    def claim(self, aid, tid=None):
        a = self.agent(aid)
        if self.b.stopped or not a or self.b.now() >= self.deadline:
            return None
        ready = [r for r in self.ready() if self.eligible(a, r) and (not tid or tid == r["id"])]
        if not ready:
            return None
        t = min(ready, key=lambda x: x["team_id"] != a["team_id"])
        tid, team, now = t["id"], t["team_id"], self.b.now()
        epoch = max(t["epoch"], a["epoch"]) + 1
        until = min(self.deadline, now + self.s.lease_s)
        manager = self.manager(t)
        reason = "assigned"
        if a["team_id"] != team:
            request = self.row(
                "SELECT reason FROM help WHERE task_id=? AND kind='request' AND consumed IS NULL AND "
                "expires>? ORDER BY id",
                tid,
                now,
            )
            reason = request[0]
        self.membership(aid, team, manager, reason)
        if a["tier"] == "captain":
            self.db.execute("UPDATE teams SET captain_id=? WHERE id=?", (aid, team))
            for r in self.db.execute(
                "SELECT id FROM agents WHERE team_id=? AND tier='worker' AND status IN ('working','idle')", (team,)
            ).fetchall():
                self.membership(r[0], team, aid, "captain replacement")
        self.db.execute(
            "UPDATE help SET consumed=? WHERE consumed IS NULL AND ((task_id=? AND kind='request') OR "
            "(agent_id=? AND kind='offer'))",
            (now, tid, aid),
        )
        self.db.execute(
            "UPDATE tasks SET owner_id=?,status='claimed',epoch=?,lease_until=?,updated_at=? WHERE id=?",
            (aid, epoch, until, now, tid),
        )
        self.db.execute(
            "INSERT INTO assignments VALUES (?,?,?,?,'active',?,NULL,?)", (tid, aid, epoch, until, now, t["checkpoint"])
        )
        self.b._touch_agent(aid, task_id=tid, epoch=epoch, status="working")
        self.b._emit(
            "task.claimed", aid, tid, tier=a["tier"], epoch=epoch, team=team, wait_s=round(now - t["updated_at"], 2)
        )
        return self.task(tid)

    def end(self, a, state, checkpoint=None):
        tid = a["task_id"]
        self.db.execute(
            "UPDATE assignments SET state=?,ended=?,checkpoint_ref=? WHERE agent_id=? AND state='active'",
            (state, self.b.now(), checkpoint, a["id"]),
        )
        self.b._touch_agent(a["id"], status="idle", task_id=None)
        self.db.execute(
            "UPDATE reservations SET status='released' WHERE task_id=? AND agent_id=? AND status='reserved' "
            "AND NOT EXISTS(SELECT 1 FROM commits WHERE reservation_id=reservations.id AND status!='checks_failed')",
            (tid, a["id"]),
        )

    def retire(self, aid):
        a = self.agent(aid)
        if not a:
            return
        t = self.task(a["task_id"])
        if a["role"] == "helper" and t and t["owner_id"] == aid and t["status"] == "claimed":
            self.end(a, "interrupted")
            commit = self.row("SELECT 1 FROM commits WHERE task_id=? AND status!='checks_failed'", t["id"])
            status = "done" if commit else ("failed" if t["attempts"] >= 2 else "open")
            self.b._set_task(t["id"], status, owner_id=None, lease_until=None, attempts=t["attempts"] + 1)
        self.db.execute("UPDATE memberships SET until=? WHERE agent_id=? AND until IS NULL", (self.b.now(), aid))
        self.b._touch_agent(aid, status="killed", token_hash=None, task_id=None)

    def reap(self):
        expired = self.db.execute(
            "SELECT owner_id FROM tasks WHERE status='claimed' AND lease_until<=?", (self.b.now(),)
        ).fetchall()
        for a in expired:
            self.retire(a[0])
        return len(expired)

    def observe(self, aid, source, site, entity=""):
        with self.b._lock, self.db:
            a = self.guard(aid)
            task = self.task(a["task_id"])
            if task["kind"] == "check":
                contract = json.loads(task["contract_json"] or "{}")
                if (source, site, entity) != (contract.get("source"), contract.get("site"), contract.get("entity", "")):
                    raise ValueError("outside check scope")
            data = outcomes.observe(self.b.world, source, site, entity)
            ref = outcomes.digest([source, site, entity, data, a["task_id"]])[:24]
            self.db.execute(
                "INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?,?,?)",
                (ref, source, site, entity, _j(data), aid, a["task_id"], self.b.now()),
            )
            self.b._emit("evidence.observed", aid, a["task_id"], source=source, ref=ref)
            return {"ref": ref, "data": data, "next_tool": "propose_payment" if source == "preview" else None}

    def proven(self, t, result):
        contract = json.loads(t["contract_json"] or "{}")
        if not isinstance(contract, dict):
            return False
        refs = result.get("evidence_refs", [])
        label = outcome_label(result)
        for ref in refs:
            r = self.row("SELECT * FROM observations WHERE ref=? AND task_id=?", ref, t["id"])
            if not r:
                continue
            data = outcomes.observe(self.b.world, r["source"], r["site"], r["entity"])
            if any(contract.get(k) and contract[k] != (r[k] or data.get(k)) for k in ("source", "site", "entity")):
                continue
            if _j(data) != r["data_json"]:
                continue
            if t["kind"] == "check":
                return bool(contract.get("site") and contract.get("source") and label == "observed")
            if r["source"] == "charge" and label == "leave" and data["recognized"] is True:
                return True
            if (
                label in ("keep", "leave")
                and r["source"] == "subscription"
                and data["status"] == "active"
                and (data["active"] or data["sessions"])
            ):
                return True
            if contract.get("type") == "observation" and label == "observed":
                return True
        return False

    def help(self, aid, action, args):
        with self.b._lock, self.db:
            a = self.guard(aid)
            t = self.task(a["task_id"])
            tid = t["id"]
            if action in ("offer_help", "request_help"):
                if not self.adaptive:
                    raise ValueError("fixed teams")
                kind = "offer" if action == "offer_help" else "request"
                if kind == "request":
                    dest = self.task(args["task_id"])
                    if not dest or dest["team_id"] != a["team_id"] or dest["status"] != "open":
                        raise ValueError("help must target open work in your team")
                    tid = dest["id"]
                self.db.execute(
                    "INSERT INTO help(kind,agent_id,task_id,reason,expires) VALUES(?,?,?,?,?)",
                    (kind, aid, tid, str(args.get("reason", "available"))[:300], self.b.now() + self.s.lease_s),
                )
            else:
                if self.row("SELECT 1 FROM commits WHERE task_id=? AND status!='checks_failed'", tid):
                    raise ValueError("committed work cannot move")
                children = self.row(
                    "SELECT 1 FROM tasks WHERE parent_id=? OR id IN (SELECT blocked_by FROM deps WHERE task_id=?)",
                    tid,
                    tid,
                )
                cp = _j(args)[:2000]
                if action == "yield_for_children" and not children:
                    raise ValueError("no children")
                if action == "escalate":
                    self.b._emit("team.escalated", aid, tid, manager=a["manager_id"], reason=cp)
                    if a["tier"] == "captain":
                        self.b._emit("lead.escalation", aid, tid, reason=cp)
                    elif a["tier"] == "specialist":
                        self.fallback(a, t, cp)
                        return {"accepted": True, "released": True}
                    elif a["tier"] == "worker":
                        self.db.execute(
                            "UPDATE tasks SET status='open',phase='review',checkpoint=? WHERE id=? AND status='done'",
                            (cp, t["team_id"]),
                        )
                self.end(a, action, cp)
                phase = "join" if action == "yield_for_children" else "investigate"
                status = "done" if phase == "join" else ("failed" if t["attempts"] >= 2 else "open")
                if action == "escalate" and a["tier"] == "worker" and status != "failed":
                    status, phase = "blocked", "needs_review"
                self.b._set_task(
                    tid,
                    status,
                    owner_id=None,
                    lease_until=None,
                    checkpoint=cp,
                    phase=phase,
                    attempts=t["attempts"] + int(action != "yield_for_children"),
                )
                self.advance()
            self.b._emit("team." + action, aid, tid)
            return {"accepted": True, "released": action not in ("offer_help", "request_help")}

    def fallback(self, a, t, reason):
        # Preserve a failed specialist's check as a read-only Luna assignment.
        self.glm = False
        self.end(a, "fallback")
        self.b._touch_agent(a["id"], status="failed")
        self.b._set_task(
            t["id"],
            "open",
            owner_id=None,
            lease_until=None,
            required_tier="worker",
            checkpoint=reason,
            attempts=t["attempts"] + 1,
        )
        self.db.execute("UPDATE tasks SET required_tier='worker' WHERE required_tier='specialist' AND status='open'")
        self.b._emit("tier.unavailable", a["id"], t["id"], tier="specialist", reason="local retry")

    def finish(self, aid, result):
        a = self.check_live(aid)
        failed = bool(result.get("failed") or result.get("status") in ("failed", "error") or result.get("note"))
        if a["role"] != "helper":
            self.b._touch_agent(aid, status="failed" if failed else "done")
            self.b._emit("agent.status", aid, status="failed" if failed else "done")
            return
        t = self.task(a["task_id"])
        tid = t["id"]
        children = self.row(
            "SELECT count(*) FROM tasks WHERE parent_id=? OR id IN (SELECT blocked_by FROM deps WHERE task_id=?)",
            tid,
            tid,
        )[0]
        action = self.row("SELECT status FROM commits WHERE task_id=? AND status!='checks_failed'", tid)
        status = "failed"
        phase = "finished"
        if action:
            status = "verified" if action[0] == "verified" else "done"
            phase = "outcome"
        elif not failed:
            if children and t["kind"] == "area":
                status, phase = "done", "aggregate"
            elif children and t["phase"] != "synthesize":
                status, phase = "done", "join"
            else:
                try:
                    if self.proven(t, result):
                        status = "verified"
                except (ValueError, TypeError, KeyError, ArithmeticError):
                    pass
        if status == "failed" and a["tier"] == "specialist":
            self.fallback(a, t, "Recheck the contracted source independently.")
            return
        if status == "failed":
            self.b._emit("task.unproven", aid, tid, tier=a["tier"])
        self.end(a, status)
        if (
            status == "failed"
            and not failed
            and t["attempts"] < 1
            and a["tier"] == "worker"
            and self.row("SELECT 1 FROM observations WHERE task_id=? AND source IN ('preview','bill')", tid)
        ):
            self.b._set_task(
                tid,
                "open",
                owner_id=None,
                lease_until=None,
                attempts=1,
                checkpoint="Recheck still_owed_after_pending_cents with prepare_payment. Escalate conflicts.",
            )
            return
        if status == "failed" and not failed and t["attempts"] < 2 and a["tier"] == "worker":
            # One slip (a ref copied wrong, "escalate" written as an outcome) must not sink the whole team.
            self.b._set_task(
                tid,
                "open",
                owner_id=None,
                lease_until=None,
                attempts=t["attempts"] + 1,
                checkpoint=_j({
                    "previous_finish_rejected": result,
                    "why": "The finish did not prove the task. Copy evidence_refs exactly as inspect_source returned "
                    "them for this task, and set outcome to one word: observed, keep or leave. To report a "
                    "blocker use the escalate tool, not an outcome.",
                })[:2000],
            )
            return
        self.b._set_task(tid, status, phase=phase, result_json=_j(result), lease_until=None)
        if self.adaptive and a["tier"] == "worker" and status == "verified":
            self.db.execute(
                "INSERT INTO help(kind,agent_id,task_id,reason,expires) VALUES('offer',?,?,?,?)",
                (aid, tid, "available", self.b.now() + self.s.lease_s),
            )
        if a["tier"] == "captain":
            for item in self.db.execute(
                "SELECT id FROM tasks WHERE team_id=? AND phase='needs_review'", (tid,)
            ).fetchall():
                self.b._set_task(
                    item[0],
                    "failed" if failed else "open",
                    phase="investigate",
                    checkpoint=_j({"captain_review": result})[:2000],
                )
        if a["tier"] == "captain" or failed:
            self.b._touch_agent(aid, status="done" if not failed else "failed")
        self.advance()

    def advance(self):
        # Children and explicit prerequisites must both be satisfied. A failed blocker cannot leave a deadlock.
        while True:
            changed = False
            for t in self.db.execute(
                "SELECT * FROM tasks WHERE kind!='objective' AND status IN ('done','blocked') ORDER BY depth DESC"
            ).fetchall():
                tid = t["id"]
                states = {
                    r[0]
                    for r in self.db.execute(
                        "SELECT status FROM tasks WHERE required=1 AND (parent_id=? OR id IN (SELECT "
                        "blocked_by FROM deps WHERE task_id=?))",
                        (tid, tid),
                    )
                }
                bad = states & {"failed", "cancelled"}
                if bad or self.row("SELECT 1 FROM commits WHERE task_id=? AND status IN ('failed','rejected')", tid):
                    self.b._set_task(tid, "failed")
                elif t["phase"] == "needs_review":
                    if self.task(t["team_id"])["status"] != "failed":
                        continue
                    self.b._set_task(tid, "failed")
                elif t["status"] == "blocked":
                    if self.row(
                        "SELECT 1 FROM deps d JOIN tasks b ON b.id=d.blocked_by WHERE d.task_id=? AND "
                        "b.status!='verified'",
                        tid,
                    ):
                        continue
                    self.b._set_task(tid, "open")
                elif states != {"verified"} or t["phase"] not in ("join", "aggregate"):
                    continue
                elif t["phase"] == "join":
                    self.b._set_task(tid, "open", phase="synthesize", owner_id=None)
                else:
                    self.b._set_task(tid, "verified")
                changed = True
            if not changed:
                break

    def metrics(self):
        n = self.row("SELECT count(*) FROM tasks WHERE kind='item' AND status='verified'")[0]
        cost = self.row("SELECT coalesce(sum(cost_usd),0) FROM llm_usage")[0]
        first = self.row("""SELECT min(t.updated_at)-r.started_at FROM tasks t,runs r
            WHERE t.kind='item' AND t.status='verified'""")[0]
        return dict(
            policy=self.s.swarm_policy,
            verified_items=n,
            first_verified_s=round(first, 2) if first is not None else None,
            cost_per_verified_item=round(cost / n, 5) if n else None,
            reuse=self.row("SELECT count(*) FROM events WHERE type='task.reused'")[0],
            retries=self.row("SELECT coalesce(sum(attempts),0) FROM tasks")[0],
            teams=[
                dict(r)
                for r in self.db.execute("""SELECT tm.*,t.title,t.status FROM teams tm
                JOIN tasks t ON t.id=tm.id ORDER BY tm.rowid""")
            ],
            moves=[
                dict(agent=r[0], **json.loads(r[1]))
                for r in self.db.execute(
                    "SELECT agent_id,payload_json FROM events WHERE type='team.moved' ORDER BY seq"
                )
            ],
        )

    def unverified(self):
        pending = self.row(
            "SELECT id,status FROM tasks WHERE kind!='objective' AND required=1 AND status!='verified' ORDER "
            "BY depth DESC"
        )
        if pending:
            return f"required task {pending[0]} is {pending[1]}"
        if self.row("SELECT 1 FROM reservations WHERE status='reserved'"):
            return "unreconciled reservations"
        from .objectives import missing

        if self.row("SELECT 1 FROM agents WHERE role='lead' AND status IN ('failed','killed') AND id=?", self.lead):
            return "lead failed"
        return missing(self) if self.b.world else None

    def propose_payment(self, aid, ref):
        b = self.b
        with b._lock, self.db:
            a = self.guard(aid)
            tid = a["task_id"]
            r = self.row("SELECT * FROM observations WHERE task_id=? AND ref=? AND source='preview'", tid, ref)
            if not r:
                raise ValueError("prepare the bill on this task first")
            p = outcomes.payment(b.world, r["site"], r["entity"])
            if _j(outcomes.preview(p)) != r["data_json"]:
                raise ValueError("balance changed, prepare a new preview")
            existing = self.row("SELECT id,status FROM commits WHERE task_id=? AND status!='checks_failed'", tid)
            if existing:
                return {"commit_id": existing[0], "status": existing[1]}
            net = p["amount_cents"]
            bill = p["entity"]
            site = p["site"]
            self.db.execute("UPDATE tasks SET updated_at=? WHERE id=?", (b.now(), tid))
            b.publish(
                aid,
                "bills",
                [
                    {
                        "id": bill,
                        "site": site,
                        "payee": site,
                        "amount_due_cents": p["due_cents"],
                        "pending_cents": sum(p["pending"].values()),
                    }
                ],
                ref,
            )
            rid = b.reserve(aid, tid, site, net)
            payload = {
                "label": site,
                "amount_cents": net,
                "form": {"amount": f"{net // 100}.{net % 100:02d}", "method": "bank"},
            }
            cid = b.propose_commit(aid, tid, "pay", site, "POST", "/pay/" + bill, payload, rid, b.facts())
            row = self.row("SELECT status,checks_json FROM commits WHERE id=?", cid)
            return {"commit_id": cid, "status": row[0], "checks": json.loads(row[1])}
