import asyncio
import time

import pytest

from personalagents.bureau import db
from personalagents.bureau.broker import Broker
from personalagents.bureau.scheduler import Scheduler
from personalagents.bureau.settings import BureauSettings


class FakeSandbox:
    def __init__(self):
        self.spawned: list[str] = []
        self.live = 0

    async def spawn(self, agent_id, token, gateway_url):
        self.spawned.append(agent_id)
        self.live += 1
        return f"fake-{agent_id}"

    async def kill(self, agent_id):
        pass

    def alive(self):
        return self.live

    async def shutdown(self):
        pass


class FakeApprovals:
    def __init__(self):
        self.calls = 0

    async def request_and_wait(self, timeout_s):
        self.calls += 1
        await asyncio.sleep(30)
        return False


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def broker(tmp_path):
    conn = db.connect(tmp_path / "b.db")
    db.init(conn)
    return Broker(conn, cap_cents=30000, do_not_touch=[])


def make(broker, **kw):
    sb = FakeSandbox()
    s = BureauSettings(**kw)
    ap = FakeApprovals()
    return Scheduler(broker, sb, s, ap, "http://gw"), sb, ap


def roles(broker):
    return [r[0] for r in broker.conn.execute("SELECT role FROM agents ORDER BY id")]


@pytest.mark.anyio
async def test_spawns_to_match_open_tasks_within_caps(broker):
    sch, sb, _ = make(broker, max_agents_alive=4, max_vms=10)
    sch.deadline = time.time() + 100
    sch.lead_id = await sch._spawn("lead")
    area = broker.create_task("area", "g", "area")
    for i in range(10):
        broker.create_task(f"i{i}", "g", "item", parent_id=area)
    await sch.tick()
    assert roles(broker).count("helper") == 3  # 4 alive cap minus the lead
    assert sb.alive() == 4
    await sch.tick()
    assert len(sb.spawned) == 4  # no more room


@pytest.mark.anyio
async def test_settled_triggers_single_batch(broker):
    sch, sb, ap = make(broker)
    sch.deadline = time.time() + 100
    sch.lead_id = await sch._spawn("lead")
    item = broker.create_task("i", "g", "item")
    with broker._lock, broker.conn:
        broker.conn.execute("UPDATE tasks SET status='claimed' WHERE id=?", (item,))
        broker.conn.execute(
            "INSERT INTO commits(id, task_id, action, status, created_at)"
            " VALUES ('c1', ?, 'cancel', 'awaiting_approval', 0)",
            (item,),
        )
    await sch.tick()
    assert ap.calls == 0  # still investigating
    with broker._lock, broker.conn:
        broker.conn.execute("UPDATE tasks SET status='done' WHERE id=?", (item,))
    await sch.tick()
    await sch.tick()
    await asyncio.sleep(0)
    assert ap.calls == 1
    await sch._cancel_approval()


@pytest.mark.anyio
async def test_budget_stop_summary(broker):
    sch, sb, _ = make(broker)
    flag = {"b": False}
    sch.budget_exceeded = lambda: flag["b"]
    t = asyncio.create_task(sch.run("obj", {}, 100))
    await asyncio.sleep(0.3)
    flag["b"] = True
    summary = await asyncio.wait_for(t, 5)
    assert summary["status"] == "stopped: budget"
    assert summary["agents_by_role"]["lead"] == 1


@pytest.mark.anyio
async def test_executor_and_verifier_per_commit_once(broker):
    sch, sb, _ = make(broker)
    sch.deadline = time.time() + 100
    sch.lead_id = await sch._spawn("lead")
    t = broker.create_task("i", "g", "item")
    with broker._lock, broker.conn:
        broker.conn.execute(
            "INSERT INTO commits(id, task_id, action, status, created_at) VALUES ('c1', ?, 'cancel', 'approved', 0)",
            (t,),
        )
    await sch.tick()
    await sch.tick()
    assert roles(broker).count("executor") == 1
    row = broker.conn.execute("SELECT commit_id FROM agents WHERE role='executor'").fetchone()
    assert row[0] == "c1"
    broker.conn.execute("UPDATE commits SET status='executed' WHERE id='c1'")
    await sch.tick()
    await sch.tick()
    assert roles(broker).count("verifier") == 1


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _set(broker, sql, *params):
    with broker._lock, broker.conn:
        broker.conn.execute(sql, params)


@pytest.mark.anyio
async def test_root_waits_for_second_wave_and_idle_lead(tmp_path):
    clock = Clock()
    conn = db.connect(tmp_path / "c.db")
    db.init(conn)
    broker = Broker(conn, cap_cents=30000, do_not_touch=[], now=clock)
    sb = FakeSandbox()
    sch = Scheduler(broker, sb, BureauSettings(), None, "http://gw", now=clock)  # default hold: 15 s
    assert sch.close_hold_s == 15
    sch.deadline = clock.t + 1000
    sch.root_id = broker.create_task("root", "g", "objective")
    sch.lead_id = await sch._spawn("lead")
    first = broker.create_task("wave1", "g", "item")
    _set(broker, "UPDATE tasks SET status='verified' WHERE id=?", first)
    _commit(broker, "cv", first, "verified")
    _set(broker, "UPDATE agents SET status='working' WHERE id=?", sch.lead_id)
    await sch.tick()
    clock.t += 30
    await sch.tick()
    clock.t += 30
    await sch.tick()
    assert _root(broker, sch) != "verified"  # lead still mid-assignment
    _set(broker, "UPDATE agents SET status='done' WHERE id=?", sch.lead_id)
    await sch.tick()  # quiet starts
    clock.t += 5
    second = broker.create_task("wave2", "g", "item")  # second wave 5 s after wave one went final
    sch.sandbox.live = 99
    await sch.tick()
    clock.t += 20
    await sch.tick()
    assert _root(broker, sch) != "verified"
    _set(broker, "UPDATE tasks SET status='verified' WHERE id=?", second)
    await sch.tick()
    clock.t += 14
    await sch.tick()
    assert _root(broker, sch) != "verified"
    clock.t += 2
    await sch.tick()
    assert _root(broker, sch) == "verified"


def _root(broker, sch):
    return broker.conn.execute("SELECT status FROM tasks WHERE id=?", (sch.root_id,)).fetchone()[0]


@pytest.mark.anyio
async def test_dead_agent_reopens_its_task_at_once(broker):
    sch, sb, _ = make(broker)
    sb.exit_code = lambda aid: 1 if aid == "a2" else None
    sch.deadline = time.time() + 100
    sch.lead_id = await sch._spawn("lead")
    t = broker.create_task("i", "g", "item")
    a2, _tok = broker.register_agent("helper", sch.lead_id, "m")
    broker.claim(a2)
    assert broker.conn.execute("SELECT status FROM tasks WHERE id=?", (t,)).fetchone()[0] == "claimed"
    await sch.tick()
    assert broker.conn.execute("SELECT status FROM tasks WHERE id=?", (t,)).fetchone()[0] != "claimed"
    assert broker.conn.execute("SELECT status FROM agents WHERE id=?", (a2,)).fetchone()[0] == "killed"
    await sch.kill_agent(sch.lead_id)
    assert broker.conn.execute("SELECT status FROM agents WHERE id=?", (sch.lead_id,)).fetchone()[0] == "killed"


def test_spend_scopes_run_and_day(broker, tmp_path):
    from personalagents.bureau.runner import DayLedger, local_midnight, make_ledger

    now = {"t": time.time()}
    day = DayLedger(tmp_path, "dbA", now=lambda: now["t"])
    ledger, spent = make_ledger(broker, day, now=lambda: now["t"])
    row = {"agent_id": "a1", "role": "lead", "provider": "openai-responses", "model": "m", "cost_usd": 1.5}
    ledger(row)
    ledger({**row, "provider": "bedrock", "cost_usd": 9})
    # an earlier run in this db (before this run started) and one yesterday count for neither run nor day
    _set(
        broker,
        "INSERT INTO llm_usage(agent_id, role, provider, model, cost_usd, created_at)"
        " VALUES ('a0','lead','openai','m',4,?)",
        local_midnight(now["t"]) - 100,
    )
    _set(broker, "INSERT INTO runs(id, objective, started_at, status) VALUES ('r1','o',?, 'running')", now["t"] - 5)
    assert spent("openai_run") == 1.5
    assert spent("openai_day") == 1.5
    # a run from another db today adds to the day only; same-db entries are not double counted
    DayLedger(tmp_path, "dbB", now=lambda: now["t"]).record_run("r1", 20.0)
    day.record_run("r1", 1.5)
    assert spent("openai_run") == 1.5
    assert spent("openai_day") == 21.5
    now["t"] += 86400 * 2  # next day: the file and the old rows no longer count
    assert spent("openai_day") == 0.0


def _commit(broker, cid, task, status, **cols):
    keys = "".join(f", {k}" for k in cols)
    _set(
        broker,
        f"INSERT INTO commits(id, task_id, action, status, created_at{keys})"
        f" VALUES (?, ?, 'cancel', ?, 0{', ?' * len(cols)})",
        cid,
        task,
        status,
        *cols.values(),
    )


def _cstatus(broker, cid):
    return broker.conn.execute("SELECT status FROM commits WHERE id=?", (cid,)).fetchone()[0]


@pytest.mark.anyio
async def test_dead_executor_gets_a_replacement_then_gives_up(broker):
    sch, sb, _ = make(broker)
    dead: set[str] = set()
    sb.exit_code = lambda aid: 1 if aid in dead else None
    sch.deadline = time.time() + 100
    sch.lead_id = await sch._spawn("lead")
    t = broker.create_task("i", "g", "item")
    _commit(broker, "c1", t, "approved")
    await sch.tick()
    first = broker.conn.execute("SELECT id FROM agents WHERE role='executor'").fetchone()[0]
    _set(broker, "UPDATE commits SET status='executing', executor_id=? WHERE id='c1'", first)
    dead.add(first)
    await sch.tick()  # reaps the dead executor, resets the commit
    await sch.tick()  # spawns the replacement
    execs = [r[0] for r in broker.conn.execute("SELECT id FROM agents WHERE role='executor' ORDER BY rowid")]
    assert len(execs) == 2 and _cstatus(broker, "c1") == "approved"
    for _ in range(6):  # keep killing replacements: at most 3 executors in total, then the commit fails
        dead.update(r[0] for r in broker.conn.execute("SELECT id FROM agents WHERE role='executor'"))
        await sch.tick()
    assert broker.conn.execute("SELECT COUNT(*) FROM agents WHERE role='executor'").fetchone()[0] == 3
    assert _cstatus(broker, "c1") == "failed"


@pytest.mark.anyio
async def test_executor_dead_after_accepted_write_is_not_retried(broker):
    sch, sb, _ = make(broker)
    dead: set[str] = set()
    sb.exit_code = lambda aid: 1 if aid in dead else None
    sch.deadline = time.time() + 100
    sch.lead_id = await sch._spawn("lead")
    t = broker.create_task("i", "g", "item")
    _commit(broker, "c1", t, "approved")
    await sch.tick()
    first = broker.conn.execute("SELECT id FROM agents WHERE role='executor'").fetchone()[0]
    _set(broker, "UPDATE commits SET status='executing', executor_id=? WHERE id='c1'", first)
    _set(
        broker,
        "INSERT INTO world_writes(agent_id, commit_id, site, method, path, status, accepted, created_at)"
        " VALUES (?, 'c1', 's', 'POST', '/p', 200, 1, 0)",
        first,
    )
    dead.add(first)
    for _ in range(3):
        await sch.tick()
    assert _cstatus(broker, "c1") == "failed"
    assert broker.conn.execute("SELECT COUNT(*) FROM agents WHERE role='executor'").fetchone()[0] == 1


@pytest.mark.anyio
async def test_failed_spawn_is_retried(broker):
    sch, sb, _ = make(broker)
    real = sb.spawn
    calls = {"n": 0}

    async def flaky(agent_id, token, url):
        role = broker.conn.execute("SELECT role FROM agents WHERE id=?", (agent_id,)).fetchone()[0]
        if role == "executor":
            calls["n"] += 1
            if calls["n"] == 1:  # the first executor spawn fails
                raise OSError("boom")
        return await real(agent_id, token, url)

    sb.spawn = flaky
    sch.deadline = time.time() + 100
    sch.lead_id = await sch._spawn("lead")
    t = broker.create_task("i", "g", "item")
    _commit(broker, "c1", t, "approved")
    await sch.tick()
    await sch.tick()
    await sch.tick()
    assert broker.conn.execute("SELECT COUNT(*) FROM agents WHERE role='executor'").fetchone()[0] == 2
    assert (
        broker.conn.execute("SELECT status FROM agents WHERE role='executor' ORDER BY rowid").fetchall()[0][0]
        == "killed"
    )


def test_day_ceiling_triggers_budget_stop(broker, tmp_path):
    from personalagents.bureau.runner import DayLedger, budget_hit, make_ledger

    now = time.time()
    s = BureauSettings(openai_day_ceiling_usd=85.0)
    ledger, spent = make_ledger(broker, DayLedger(tmp_path, "dbA", now=lambda: now), now=lambda: now)
    _set(broker, "INSERT INTO runs(id, objective, started_at, status) VALUES ('r1','o',?, 'running')", now - 5)
    assert not budget_hit(spent, s)
    DayLedger(tmp_path, "dbB", now=lambda: now).record_run("old", 86.0)  # other runs today used the whole day budget
    assert spent("openai_run") == 0 and budget_hit(spent, s)


@pytest.mark.anyio
async def test_day_ceiling_ends_run_as_stopped_budget(broker):
    sch, sb, _ = make(broker)
    sch.budget_exceeded = lambda: True
    summary = await asyncio.wait_for(sch.run("obj", {}, 100), 5)
    assert summary["status"] == "stopped: budget"


@pytest.mark.anyio
async def test_all_rejected_run_is_not_verified(broker):
    sch, sb, _ = make(
        broker,
    )
    sch.close_hold_s = 0
    t = asyncio.create_task(sch.run("obj", {}, 100))
    await asyncio.sleep(0.2)
    item = broker.create_task("i", "g", "item")
    _set(broker, "UPDATE tasks SET status='done' WHERE id=?", item)
    _commit(broker, "c1", item, "rejected")
    _commit(broker, "c2", item, "checks_failed")
    _set(broker, "UPDATE agents SET status='done' WHERE role='lead'")
    summary = await asyncio.wait_for(t, 10)
    assert summary["status"] == "done: unverified"
    assert "no commit was verified" in summary["unverified_reason"]
    assert summary["rejected"] == 1 and summary["checks_failed"] == 1 and summary["verified"] == 0
    assert broker.conn.execute("SELECT status FROM tasks WHERE kind='objective'").fetchone()[0] == "done"


@pytest.mark.anyio
async def test_rejected_and_checks_failed_do_not_block_verified(broker):
    sch, sb, _ = make(broker)
    sch.close_hold_s = 0
    t = asyncio.create_task(sch.run("obj", {}, 100))
    await asyncio.sleep(0.2)
    item = broker.create_task("i", "g", "item")
    _set(broker, "UPDATE tasks SET status='verified' WHERE id=?", item)
    _commit(broker, "c1", item, "verified")
    _commit(broker, "c2", item, "rejected")
    _set(broker, "UPDATE agents SET status='done' WHERE role='lead'")
    assert (await asyncio.wait_for(t, 10))["status"] == "done"


def _swarm_scheduler(tmp_path, clock, deadline):
    from personalagents.bureau.swarm import Swarm

    conn = db.connect(tmp_path / "sw.db")
    db.init(conn)
    broker = Broker(conn, cap_cents=30000, do_not_touch=[], now=clock)
    settings = BureauSettings(swarm_policy="tree")
    root = broker.create_task("root", "cancel unused subscriptions", "objective")
    sw = Swarm(broker, settings, root, deadline)
    ap = FakeApprovals()
    sch = Scheduler(broker, FakeSandbox(), settings, ap, "http://gw", now=clock)
    sch.deadline, sch.root_id = deadline, root
    sw.lead, _ = broker.register_agent("lead")
    sch.lead_id = sw.lead
    _set(broker, "UPDATE agents SET tier='lead', task_id=?, status='done', epoch=1 WHERE id=?", root, sw.lead)
    ready = broker.create_task("streamly", "g", "item", parent_id=root)
    stuck = broker.create_task("dispute", "g", "item", parent_id=root)
    _set(broker, "UPDATE tasks SET status='done' WHERE id=?", ready)
    _set(broker, "UPDATE tasks SET status='claimed' WHERE id=?", stuck)
    _commit(broker, "c1", ready, "awaiting_approval")
    return sch, ap


@pytest.mark.anyio
async def test_swarm_asks_for_approval_before_the_deadline_even_if_a_task_is_stuck(tmp_path):
    """Demo run 17:19: five cancellations waited from 43 s while a dispute item kept the tree open until 296 s."""
    clock = Clock()
    sch, ap = _swarm_scheduler(tmp_path, clock, deadline=clock.t + 300)
    sch._maybe_request_approval()
    await asyncio.sleep(0)
    assert ap.calls == 0  # early on, the batch still waits for the tree to settle
    clock.t += 300 - 90  # 90 s left: inside the approval window
    sch._maybe_request_approval()
    await asyncio.sleep(0)
    assert ap.calls == 1
    await sch._cancel_approval()
