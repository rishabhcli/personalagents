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
