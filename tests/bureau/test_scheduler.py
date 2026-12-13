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
