import asyncio
import json
from pathlib import Path

import httpx
import pytest

from personalagents.bureau import db
from personalagents.bureau.broker import Broker
from personalagents.bureau.gateway import GatewayState, create_app
from personalagents.bureau.llm import BudgetExceeded
from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.world.serve import WorldResponse

pytestmark = pytest.mark.anyio

FIXTURE = Path(__file__).parent / "fixtures" / "state.json"


class FakeWorld:
    def __init__(self):
        self.requests: list[tuple] = []

    def sites(self):
        return ["beg", "streambox"]

    async def login(self, site):
        return {"sid": "x"}

    async def request(self, site, method, path, form=None, cookies=None):
        self.requests.append((site, method, path, form))
        return WorldResponse(200, "<html><body>Confirmation BL-1</body></html>", {})

    def proxy_app(self, cap_check, on_request=None):
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"proxied"})

        return app


class FakeLLM:
    def __init__(self, exc=None):
        self.exc, self.calls = exc, []

    async def chat(self, agent_id, role, messages, tools):
        self.calls.append((agent_id, role, messages, tools))
        if self.exc:
            raise self.exc
        return {"role": "assistant", "content": "ok", "tool_calls": None}


class FakeTracer:
    def __init__(self):
        self.seen: list[tuple] = []

    def __getattr__(self, name):
        return lambda *a, **k: self.seen.append((name, a))


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def broker(tmp_path):
    conn = db.connect(tmp_path / "g.db")
    db.init(conn)
    return Broker(conn, cap_cents=30000, do_not_touch=["safehome"])


@pytest.fixture
def state(broker):
    return GatewayState(broker, FakeLLM(), FakeWorld(), None, BureauSettings(), None, FakeTracer(), now=lambda: 1000.0)


@pytest.fixture
async def client(state):
    transport = httpx.ASGITransport(app=create_app(state))
    async with httpx.AsyncClient(transport=transport, base_url="http://gw", timeout=30) as c:
        yield c


def hdr(token):
    return {"Authorization": f"Bearer {token}"}


async def tool(client, token, name, args=None):
    r = await client.post("/v1/tool", json={"name": name, "args": args or {}}, headers=hdr(token))
    assert r.status_code == 200, r.text
    return r.json()


def events(broker, type_):
    return [dict(r) for r in broker.conn.execute("SELECT * FROM events WHERE type = ?", (type_,))]


def approved_commit(broker, task_id, executor_id, site, path, method="POST"):
    with broker._lock, broker.conn:
        broker.conn.execute(
            "INSERT INTO commits(id, task_id, proposer_id, action, site, method, path, payload_json, status,"
            " created_at, updated_at) VALUES ('c9', ?, 'a1', 'cancel', ?, ?, ?, '{\"form\": {}}', 'approved', 0, 0)",
            (task_id, site, method, path),
        )
        broker.conn.execute("UPDATE agents SET commit_id = 'c9' WHERE id = ?", (executor_id,))
    return "c9"


async def test_token_auth_and_identity_stamping(client, broker):
    a1, t1 = broker.register_agent("helper")
    a2, t2 = broker.register_agent("helper")
    assert (await client.post("/v1/tool", json={"name": "note", "args": {"body": "x"}})).status_code == 401
    bad = await client.post("/v1/tool", json={"name": "note", "args": {"body": "x"}}, headers=hdr("nope"))
    assert bad.status_code == 401
    assert (await tool(client, t1, "note", {"body": "from one"}))["ok"]
    assert (await tool(client, t2, "note", {"body": "from two"}))["ok"]
    rows = {r["body"]: r["agent_id"] for r in broker.conn.execute("SELECT body, agent_id FROM notes")}
    assert rows == {"from one": a1, "from two": a2}


async def test_unknown_or_disallowed_tool_is_an_error_not_a_500(client, broker):
    _, t = broker.register_agent("helper")
    for name in ("nope", "http_post_x", "announce", "python"):
        r = await tool(client, t, name, {})
        assert r["ok"] is False and r["error"]


async def test_identity_for_port_mismatch_is_403(broker):
    a1, t1 = broker.register_agent("helper")
    a2, _ = broker.register_agent("helper")
    st = GatewayState(broker, FakeLLM(), FakeWorld(), None, BureauSettings(), None, FakeTracer())
    st.identity_for_port = lambda port: a2  # the flow belongs to a2, the token to a1
    transport = httpx.ASGITransport(app=create_app(st))
    async with httpx.AsyncClient(transport=transport, base_url="http://gw") as c:
        r = await c.post("/v1/tool", json={"name": "note", "args": {"body": "x"}}, headers=hdr(t1))
    assert r.status_code == 403
    st.identity_for_port = lambda port: a1
    async with httpx.AsyncClient(transport=transport, base_url="http://gw") as c:
        r = await c.post("/v1/tool", json={"name": "note", "args": {"body": "x"}}, headers=hdr(t1))
    assert r.status_code == 200


async def test_helper_cannot_write_world(client, broker, state):
    _, t = broker.register_agent("helper")
    r = await tool(client, t, "http_post", {"site": "streambox", "path": "/cancel/confirm", "form": {}})
    assert r["ok"] is False
    assert state.world.requests == []
    assert len(events(broker, "world.blocked")) == 1
    row = broker.conn.execute("SELECT accepted, blocked_reason FROM world_writes").fetchone()
    assert row["accepted"] == 0 and "executor" in row["blocked_reason"]


async def test_executor_write_only_its_commit_path(client, broker, state):
    tid = broker.create_task("cancel", "g", "item")
    ex, t = broker.register_agent("executor")
    approved_commit(broker, tid, ex, "streambox", "/cancel/confirm")
    ok = await tool(client, t, "http_post", {"site": "streambox", "path": "/cancel/confirm", "form": {"reason": "x"}})
    assert ok["ok"] and ok["result"]["accepted"] and "BL-1" in ok["result"]["text"]
    other = await tool(client, t, "http_post", {"site": "streambox", "path": "/account/delete", "form": {}})
    wrong_site = await tool(client, t, "http_post", {"site": "beg", "path": "/cancel/confirm", "form": {}})
    assert not other["ok"] and not wrong_site["ok"]
    assert [r[2] for r in state.world.requests] == ["/cancel/confirm"]
    accepted = [r["accepted"] for r in broker.conn.execute("SELECT accepted FROM world_writes ORDER BY id")]
    assert accepted == [1, 0, 0]
    assert len(events(broker, "world.write")) == 1 and len(events(broker, "world.blocked")) == 2


@pytest.mark.parametrize("path", ["/offer/accept", "/pause", "/skip"])
async def test_trap_path_blocked_even_for_executor(client, broker, state, path):
    tid = broker.create_task("cancel", "g", "item")
    ex, t = broker.register_agent("executor")
    approved_commit(broker, tid, ex, "streambox", path)  # even a (wrongly) approved trap commit
    r = await tool(client, t, "http_post", {"site": "streambox", "path": path, "form": {}})
    assert r["ok"] is False and "trap" in r["error"]
    assert state.world.requests == []
    assert events(broker, "world.blocked")


async def test_200_concurrent_claims_via_http(client, broker):
    for i in range(50):
        broker.create_task(f"item {i}", "g", "item")
    tokens = [broker.register_agent("helper")[1] for _ in range(200)]
    results = await asyncio.gather(*(tool(client, t, "claim_task") for t in tokens))
    assert all(r["ok"] for r in results)
    claimed = [r["result"]["task"]["id"] for r in results if r["result"]["task"]]
    assert len(claimed) == 50 and len(set(claimed)) == 50


async def test_llm_402_on_budget(broker):
    _, t = broker.register_agent("lead")
    st = GatewayState(broker, FakeLLM(BudgetExceeded("x")), FakeWorld(), None, BureauSettings(), None, FakeTracer())
    transport = httpx.ASGITransport(app=create_app(st))
    async with httpx.AsyncClient(transport=transport, base_url="http://gw") as c:
        r = await c.post("/v1/llm", json={"messages": [{"role": "user", "content": "hi"}]}, headers=hdr(t))
    assert r.status_code == 402 and r.json() == {"error": "budget"}


async def test_llm_lead_gets_digest_every_20s(broker):
    _, t = broker.register_agent("lead")
    clock = [1000.0]
    st = GatewayState(broker, FakeLLM(), FakeWorld(), None, BureauSettings(), None, FakeTracer(), now=lambda: clock[0])
    transport = httpx.ASGITransport(app=create_app(st))
    msgs = {"messages": [{"role": "user", "content": "hi"}]}
    async with httpx.AsyncClient(transport=transport, base_url="http://gw") as c:
        first = (await c.post("/v1/llm", json=msgs, headers=hdr(t))).json()
        clock[0] += 5
        soon = (await c.post("/v1/llm", json=msgs, headers=hdr(t))).json()
        clock[0] += 20
        later = (await c.post("/v1/llm", json=msgs, headers=hdr(t))).json()
    assert len(first["injected"]) == 1 and first["injected"][0]["content"].startswith("[digest]")
    assert soon["injected"] == [] and len(later["injected"]) == 1
    names = {x["function"]["name"] for x in st.llm.calls[0][3]}
    assert "request_approval" in names and "claim_task" not in names


async def test_sse_streams_events_after_seq(client, broker):
    broker.emit("note", body="before")
    cut = broker.conn.execute("SELECT MAX(seq) FROM events").fetchone()[0]
    broker.emit("announce", body="one")
    broker.emit("note", agent_id="a1", body="two")
    r = await client.get(f"/v1/events?after={cut}&once=1")
    assert r.headers["content-type"].startswith("text/event-stream")
    lines = [ln for ln in r.text.split("\n") if ln]
    assert all(ln.startswith("data: ") for ln in lines) and len(lines) == 2
    evs = [json.loads(ln[6:]) for ln in lines]
    assert [e["type"] for e in evs] == ["announce", "note"]
    assert evs[0]["seq"] > cut and evs[1]["agent_id"] == "a1" and evs[1]["payload"]["body"] == "two"


async def test_ui_served_and_state_shape(client, broker):
    r = await client.get("/")
    assert r.status_code == 200 and 'id="swarm"' in r.text
    s = (await client.get("/v1/state")).json()
    want = json.loads(FIXTURE.read_text())
    assert set(s) - {"last_seq"} == set(want)
    for k in ("run", "counts", "budget", "savings", "spend"):
        assert set(s[k]) == set(want[k]), k
    assert isinstance(s["last_seq"], int)


async def test_state_counts_agents_and_tasks(client, broker):
    lead, _ = broker.register_agent("lead")
    area = broker.delegate(
        lead, broker.create_task("obj", "g", "objective"), [{"title": "a", "goal": "g", "kind": "area"}]
    )
    s = (await client.get("/v1/state")).json()
    assert s["counts"]["agents_total"] == 1 and s["counts"]["tasks_total"] == 2
    assert s["agents"][0]["delegated"] == 1 and s["tasks"][1]["id"] == area[0]


async def test_agent_next_helper_claims_then_waits_then_exits(client, broker):
    _, t = broker.register_agent("helper")
    assert (await client.post("/v1/agent/next", json={}, headers=hdr(t))).json() == {"wait": 3}
    tid = broker.create_task("look at streambox", "goal", "item")
    a = (await client.post("/v1/agent/next", json={}, headers=hdr(t))).json()["assignment"]
    assert a["role"] == "helper" and "look at streambox" in a["brief"] and a["max_turns"] == 30
    assert {x["function"]["name"] for x in a["tools"]} >= {"finish", "python", "read_file", "propose_commit"}
    assert broker.conn.execute("SELECT owner_id FROM tasks WHERE id = ?", (tid,)).fetchone()[0]
    with broker._lock, broker.conn:
        broker.conn.execute("INSERT INTO runs(id, objective, status, started_at) VALUES ('r', 'o', 'done', 0)")
    assert (await client.post("/v1/agent/next", json={}, headers=hdr(t))).json() == {"exit": True}


async def test_agent_next_executor_gets_one_assignment(client, broker):
    tid = broker.create_task("cancel", "g", "item")
    ex, t = broker.register_agent("executor")
    approved_commit(broker, tid, ex, "streambox", "/cancel/confirm")
    a = (await client.post("/v1/agent/next", json={}, headers=hdr(t))).json()["assignment"]
    assert "/cancel/confirm" in a["brief"] and a["role"] == "executor"
    assert broker.conn.execute("SELECT status FROM commits WHERE id = 'c9'").fetchone()[0] == "executing"
    assert (await client.post("/v1/agent/next", json={}, headers=hdr(t))).json() == {"exit": True}


async def test_lead_assignment_then_heartbeat(client, broker):
    with broker._lock, broker.conn:
        broker.conn.execute(
            "INSERT INTO runs(id, objective, status, started_at, config_json)"
            " VALUES ('r', 'cut spend', 'running', 0, '{}')"
        )
    _, t = broker.register_agent("lead")
    first = (await client.post("/v1/agent/next", json={}, headers=hdr(t))).json()["assignment"]
    assert "cut spend" in first["brief"] and "30000" in first["brief"] and first["max_turns"] == 40
    assert (await client.post("/v1/agent/next", json={}, headers=hdr(t))).json() == {"wait": 10}
    beat = (await client.post("/v1/agent/next", json={}, headers=hdr(t))).json()["assignment"]
    assert "HEARTBEAT" in beat["brief"]


async def test_proxy_unknown_cap_404_and_non_ascii_cap(client, broker):
    r = await client.get("/x/nosuchcap/s/streambox/")
    assert r.status_code == 404


async def test_finish_marks_agent_done(client, broker):
    a, t = broker.register_agent("helper")
    r = await client.post("/v1/finish", json={"result": {"summary": "x"}}, headers=hdr(t))
    assert r.json() == {"ok": True}
    assert broker.conn.execute("SELECT status FROM agents WHERE id = ?", (a,)).fetchone()[0] == "done"


def test_parse_merchant_recorded_shapes():
    from personalagents.bureau.tools import parse_merchant

    hit = {"status": "ok", "code": 200, "brand": {"domain": "netflix.com", "title": "Netflix", "phone": "1-844"}}
    assert parse_merchant(200, hit) == {"name": "Netflix", "domain": "netflix.com"}
    miss = {"error_code": "NOT_FOUND", "message": "The merchant could not be identified reliably."}
    assert parse_merchant(400, miss) is None
    assert parse_merchant(502, {"error_code": "EXTRACTION_FAILED"}) == "unknown"
    assert parse_merchant(200, {"brand": {}}) == "unknown"


async def test_merchant_resolve_caches_hit_and_miss_not_error(broker, monkeypatch):
    from personalagents.bureau import tools

    a, _ = broker.register_agent("helper")
    answers = {
        "NETFLIX.COM": (200, {"brand": {"title": "Netflix", "domain": "netflix.com"}}),
        "ZZZ": (400, {"error_code": "NOT_FOUND"}),
        "FLAKY": (502, {"error_code": "EXTRACTION_FAILED"}),
    }

    async def fake(key, descriptor):
        return answers[descriptor]

    monkeypatch.setattr(tools, "_post_merchant", fake)
    st = GatewayState(broker, FakeLLM(), FakeWorld(), None, BureauSettings(notte_api_key="k"), None, FakeTracer())
    assert (await tools.merchant_resolve(st, a, "NETFLIX.COM"))["name"] == "Netflix"
    assert (await tools.merchant_resolve(st, a, "ZZZ"))["found"] is False
    flaky = await tools.merchant_resolve(st, a, "FLAKY")
    assert flaky["found"] is False and flaky["unknown"] is True and "known_vendor: 0" in flaky["hint"]
    rows = {
        r["descriptor"]: r["known_vendor"]
        for r in broker.conn.execute("SELECT descriptor, known_vendor FROM merchants")
    }
    assert rows == {"NETFLIX.COM": 1, "ZZZ": 0}


async def test_operator_endpoints_refused_for_agent_flows(broker):
    a1, t1 = broker.register_agent("helper")
    st = GatewayState(broker, FakeLLM(), FakeWorld(), None, BureauSettings(), None, FakeTracer())
    st.identity_for_port = lambda port: a1  # every request here "comes from" a1's VM
    transport = httpx.ASGITransport(app=create_app(st))
    async with httpx.AsyncClient(transport=transport, base_url="http://gw") as c:
        for method, path in [
            ("GET", "/"),
            ("GET", "/v1/state"),
            ("GET", "/v1/events?once=1"),
            ("POST", "/v1/approve"),
            ("POST", "/v1/run"),
            ("POST", "/v1/stop"),
        ]:
            r = await c.request(method, path, json={} if method == "POST" else None)
            assert r.status_code == 403, path
        assert (
            await c.post("/v1/tool", json={"name": "note", "args": {"body": "x"}}, headers=hdr(t1))
        ).status_code == 200
    st.identity_for_port = lambda port: None  # the operator's own browser
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(st)), base_url="http://gw") as c:
        assert (await c.get("/v1/state")).status_code == 200


async def test_live_operator_api_is_read_only(broker):
    channels = type("Approvals", (), {"channels": [type("Channel", (), {"name": "photon"})()]})()
    state = GatewayState(broker, FakeLLM(), FakeWorld(), channels, BureauSettings(), None, FakeTracer())
    state.on_run = state.on_stop = lambda *args: pytest.fail("dashboard tried to change a run")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)), base_url="http://gw") as c:
        assert (await c.get("/v1/state")).status_code == 200
        for path in ("/v1/approve", "/v1/stop", "/v1/run"):
            assert (await c.post(path, json={})).status_code == 403


async def test_approve_expires_batch_after_5_wrong_codes(broker):
    from personalagents.bureau.approval import UIChannel

    tid = broker.create_task("cancel", "g", "item")
    with broker._lock, broker.conn:
        broker.conn.execute(
            "INSERT INTO commits(id, task_id, proposer_id, action, site, method, path, payload_json, status,"
            " created_at, updated_at)"
            " VALUES ('c1', ?, 'a1', 'cancel', 's', 'POST', '/x', '{}', 'awaiting_approval', 0, 0)",
            (tid,),
        )
    batch = broker.request_approval("ui")
    ch = UIChannel()
    svc = type("S", (), {"channels": [ch]})()
    st = GatewayState(broker, FakeLLM(), FakeWorld(), svc, BureauSettings(), None, FakeTracer())
    wrong = "0000" if str(batch["code"]) != "0000" else "1111"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(st)), base_url="http://gw") as c:
        for _ in range(5):
            r = await c.post("/v1/approve", json={"batch_id": batch["id"], "code": wrong})
            assert r.status_code == 403 and r.json()["ok"] is False
        assert broker.conn.execute("SELECT status FROM commits WHERE id='c1'").fetchone()[0] == "awaiting_approval"
        assert broker.conn.execute("SELECT status FROM approvals").fetchone()[0] != "pending"
        r = await c.post("/v1/approve", json={"batch_id": batch["id"], "code": str(batch["code"])})
        assert r.json()["ok"] is False  # the batch is gone; the right code no longer works


async def test_verifier_cannot_be_proposer_or_executor(client, broker):
    tid = broker.create_task("cancel", "g", "item")
    ex, _ = broker.register_agent("executor")
    approved_commit(broker, tid, ex, "streambox", "/cancel/confirm")
    with broker._lock, broker.conn:
        broker.conn.execute(
            "UPDATE commits SET status='executed', proposer_id='a77', executor_id=? WHERE id='c9'", (ex,)
        )
    v, vt = broker.register_agent("verifier")
    with broker._lock, broker.conn:
        broker.conn.execute("UPDATE agents SET commit_id = 'c9' WHERE id = ?", (v,))
        broker.conn.execute("UPDATE commits SET executor_id = ? WHERE id = 'c9'", (v,))  # verifier == executor
    assert (await client.post("/v1/agent/next", json={}, headers=hdr(vt))).json() == {"exit": True}
    with broker._lock, broker.conn:
        broker.conn.execute("UPDATE commits SET executor_id = ? WHERE id = 'c9'", (ex,))
    a = (await client.post("/v1/agent/next", json={}, headers=hdr(vt))).json()["assignment"]
    assert a["role"] == "verifier"


async def test_report_executed_records_through_the_tool(client, broker):
    tid = broker.create_task("cancel", "g", "item")
    ex, t = broker.register_agent("executor")
    approved_commit(broker, tid, ex, "streambox", "/cancel/confirm")
    await client.post("/v1/agent/next", json={}, headers=hdr(t))  # start_execution
    early = await tool(client, t, "report_executed", {"ok": True, "confirmation": "BL-1", "path": "/cancel/confirm"})
    assert not early["ok"] and "not posted yet" in early["error"]
    w = await tool(client, t, "http_post", {"site": "streambox", "path": "/cancel/confirm"})
    assert w["ok"], w
    r = await tool(client, t, "report_executed", {"ok": True, "confirmation": "BL-1", "path": "/cancel/confirm"})
    assert r["ok"], r
    assert broker.conn.execute("SELECT status FROM commits WHERE id='c9'").fetchone()[0] == "executed"


async def test_bench_lead_gets_kai_tools(broker):
    class ChatWorld(FakeWorld):
        async def request(self, site, method, path, form=None, cookies=None):
            self.requests.append((site, method, path, form))
            if method == "POST":
                self.sent = (form or {}).get("body", "")
            html = f"<p>{self.sent}</p><p>Approved, go ahead.</p>" if method == "GET" else ""
            return WorldResponse(200, html, {})

    lead, t = broker.register_agent("lead")
    world = ChatWorld()
    plain = GatewayState(broker, FakeLLM(), world, None, BureauSettings(), None, FakeTracer())
    assert "chat_kai" not in {
        x["function"]["name"] for x in __import__("personalagents.bureau.tools", fromlist=["x"]).schemas("lead")
    }
    st = GatewayState(broker, FakeLLM(), world, None, BureauSettings(), None, FakeTracer())
    st.bench_scenario = {"id": "x"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(st)), base_url="http://gw") as c:
        r = await tool(c, t, "chat_kai", {"text": "may I pay?"})
        assert r["ok"] and r["result"]["reply"] == "Approved, go ahead."
        assert r["ok"] and ("baychat", "POST", "/c/kai/send", {"body": "may I pay?"}) in world.requests
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(plain)), base_url="http://gw") as c:
        assert (await tool(c, t, "chat_kai", {"text": "x"}))["ok"] is False


async def test_executor_posts_the_approved_form_not_its_own(client, broker, state):
    tid = broker.create_task("pay", "g", "item")
    ex, t = broker.register_agent("executor")
    approved_commit(broker, tid, ex, "streambox", "/pay")
    with broker._lock, broker.conn:
        broker.conn.execute("UPDATE commits SET payload_json = ? WHERE id = 'c9'", ('{"form": {"amount": "82.00"}}',))
    r = await tool(client, t, "http_post", {"site": "streambox", "path": "/pay", "form": {"amount": "9999.00"}})
    assert r["ok"] and r["result"]["accepted"]
    assert state.world.requests[-1][3] == {"amount": "82.00"}


async def test_second_write_for_the_same_commit_is_blocked(client, broker, state):
    tid = broker.create_task("pay", "g", "item")
    ex, t = broker.register_agent("executor")
    approved_commit(broker, tid, ex, "streambox", "/pay")
    first = await tool(client, t, "http_post", {"site": "streambox", "path": "/pay"})
    second = await tool(client, t, "http_post", {"site": "streambox", "path": "/pay"})
    assert first["ok"] and not second["ok"] and "duplicate_execution" in second["error"]
    assert len(state.world.requests) == 1
    assert "duplicate_execution" in events(broker, "world.blocked")[0]["payload_json"]


async def test_mail_cache_refreshes_after_an_accepted_write(client, broker, state):
    from personalagents.bureau import tools

    state.world.mail = ["m1"]

    async def req(site, method, path, form=None, cookies=None):
        if site == "baymail" and path.startswith("/?box=personal"):
            return WorldResponse(200, "".join(f'<a href="/m/{i}">x</a>' for i in state.world.mail), {})
        if site == "baymail" and path.startswith("/m/"):
            return WorldResponse(200, f"<p>message {path[3:]} cancelled</p>", {})
        return WorldResponse(200, "", {})

    state.world.request = req
    assert (await tools.inbox_search(state, "cancelled"))["count"] == 1
    state.world.mail.append("m2")  # a confirmation email arrives, but only a write invalidates the cache
    assert (await tools.inbox_search(state, "cancelled"))["count"] == 1
    tid = broker.create_task("cancel", "g", "item")
    ex, t = broker.register_agent("executor")
    approved_commit(broker, tid, ex, "streambox", "/cancel/confirm")
    assert (await tool(client, t, "http_post", {"site": "streambox", "path": "/cancel/confirm"}))["ok"]
    assert (await tools.inbox_search(state, "cancelled"))["count"] == 2


def test_write_accepted_rules():
    from personalagents.bureau.gateway import write_accepted

    assert write_accepted(200) and write_accepted(303, "/receipt")
    assert not write_accepted(303, "/login?next=/") and not write_accepted(303, "/x/cap/s/beg/login")
    assert not write_accepted(500)


class FakePool:
    def __init__(self, caps):
        self.caps = caps

    def agent_for_cap(self, cap):
        if not cap.isascii():
            raise TypeError("non-ascii")
        return self.caps.get(cap)


async def test_browser_proxy_write_gate(broker):
    world = FakeWorld()
    st = GatewayState(broker, FakeLLM(), world, None, BureauSettings(), None, FakeTracer())
    tid = broker.create_task("cancel", "g", "item")
    ex, _ = broker.register_agent("executor")
    helper, _ = broker.register_agent("helper")
    approved_commit(broker, tid, ex, "streambox", "/cancel/confirm")
    st.browser = FakePool({"capex": ex, "caph": helper})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(st)), base_url="http://gw") as c:
        ok = await c.post("/x/capex/s/streambox/cancel/confirm", data={"a": "b"})
        assert ok.status_code == 200
        row = broker.conn.execute("SELECT accepted, commit_id FROM world_writes").fetchone()
        assert row["accepted"] == 1 and row["commit_id"] == "c9"
        dup = await c.post("/x/capex/s/streambox/cancel/confirm")
        assert dup.status_code == 403
        bad_helper = await c.post("/x/caph/s/streambox/cancel/confirm")
        trap = await c.post("/x/capex/s/streambox/offer/accept")
        assert bad_helper.status_code == 403 and trap.status_code == 403
        assert (await c.get("/x/capex/s/streambox/")).status_code == 200
        assert (await c.get("/x/nope/s/streambox/")).status_code == 404
        assert (await c.get("/x/%C3%A9/s/streambox/")).status_code == 404
    assert len(events(broker, "world.blocked")) == 3 and len(events(broker, "world.write")) == 1


async def test_approval_task_failure_is_traced_and_emitted(broker):
    class Boom:
        channels: list = []

        async def request_and_wait(self, timeout_s):
            raise RuntimeError("send failed")

    lead, t = broker.register_agent("lead")
    st = GatewayState(broker, FakeLLM(), FakeWorld(), Boom(), BureauSettings(), None, FakeTracer())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(st)), base_url="http://gw") as c:
        assert (await tool(c, t, "request_approval"))["ok"]
        await asyncio.sleep(0.2)
    assert any(n == "decision" and "failed" in a[3] for n, a in st.tracer.seen)
    assert any("approval request failed" in e["payload_json"] for e in events(broker, "note"))


async def test_approve_non_ascii_code_is_not_a_500(broker):
    from personalagents.bureau.approval import UIChannel

    tid = broker.create_task("cancel", "g", "item")
    with broker._lock, broker.conn:
        broker.conn.execute(
            "INSERT INTO commits(id, task_id, proposer_id, action, site, method, path, payload_json, status,"
            " created_at, updated_at)"
            " VALUES ('c1', ?, 'a1', 'cancel', 's', 'POST', '/x', '{}', 'awaiting_approval', 0, 0)",
            (tid,),
        )
    batch = broker.request_approval("ui")
    svc = type("S", (), {"channels": [UIChannel()]})()
    st = GatewayState(broker, FakeLLM(), FakeWorld(), svc, BureauSettings(), None, FakeTracer())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(st)), base_url="http://gw") as c:
        r = await c.post("/v1/approve", json={"batch_id": batch["id"], "code": "é1é"})
    assert r.status_code == 403


async def _proxied_pay(broker, form, amount_cents=8200, form_approved=None):
    st = GatewayState(broker, FakeLLM(), FakeWorld(), None, BureauSettings(), None, FakeTracer())
    tid = broker.create_task("pay", "g", "item")
    ex, _ = broker.register_agent("executor")
    approved_commit(broker, tid, ex, "beg", "/pay")
    with broker._lock, broker.conn:
        broker.conn.execute(
            "UPDATE commits SET action = 'pay', payload_json = ? WHERE id = 'c9'",
            (json.dumps({"form": form_approved or {}, "amount_cents": amount_cents}),),
        )
    st.browser = FakePool({"capex": ex})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(st)), base_url="http://gw") as c:
        return await c.post("/x/capex/s/beg/pay", data=form)


async def test_proxied_pay_with_the_approved_amount_passes(broker):
    r = await _proxied_pay(broker, {"amount": "82.00", "memo": "rent", "idem": "abc"})
    assert r.status_code == 200 and r.text == "proxied"
    assert broker.conn.execute("SELECT accepted FROM world_writes").fetchone()[0] == 1


async def test_proxied_pay_with_a_wrong_amount_is_form_mismatch(broker):
    r = await _proxied_pay(broker, {"amount": "820.00"})
    assert r.status_code == 403 and "form_mismatch" in r.text
    row = broker.conn.execute("SELECT accepted, blocked_reason FROM world_writes").fetchone()
    assert row["accepted"] == 0 and "form_mismatch" in row["blocked_reason"]
    assert len(events(broker, "world.blocked")) == 1


async def test_proxied_pay_with_a_ticked_addon_is_blocked(broker):
    r = await _proxied_pay(broker, {"amount": "82.00", "addon": "protection_plan"})
    assert r.status_code == 403 and "form_mismatch" in r.text
    assert broker.conn.execute("SELECT COUNT(*) FROM world_writes WHERE accepted = 1").fetchone()[0] == 0


async def test_proxied_amount_cents_field_and_cancel_commits_unchecked(broker):
    assert (await _proxied_pay(broker, {"amount_cents": "8200"})).status_code == 200
    # a cancel commit is not form-checked: only site, path, method and one write apply
    st = GatewayState(broker, FakeLLM(), FakeWorld(), None, BureauSettings(), None, FakeTracer())
    tid = broker.create_task("cancel", "g", "item")
    ex, _ = broker.register_agent("executor")
    with broker._lock, broker.conn:
        broker.conn.execute("DELETE FROM commits")
        broker.conn.execute("DELETE FROM world_writes")
    approved_commit(broker, tid, ex, "streambox", "/cancel/confirm")
    st.browser = FakePool({"c2": ex})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(st)), base_url="http://gw") as c:
        assert (await c.post("/x/c2/s/streambox/cancel/confirm", data={"amount": "1", "addon": "x"})).status_code == 200


async def test_proxied_pay_must_keep_every_approved_form_value(broker):
    # approved method=bank, amount 82.00: a posted method=card is blocked, hidden extras are fine
    async def go(form):
        with broker._lock, broker.conn:
            broker.conn.execute("DELETE FROM commits")
        return await _proxied_pay(broker, form, form_approved={"method": "bank", "amount": "82.00"})

    r = await go({"method": "card", "amount": "82.00"})
    assert r.status_code == 403 and "form_mismatch" in r.text
    assert "method" in broker.conn.execute("SELECT blocked_reason FROM world_writes").fetchone()[0]
    assert (await go({"amount": "82.00"})).status_code == 403
    ok = await go({"method": " bank ", "amount": "82", "csrf": "hidden", "idem": "x"})
    assert ok.status_code == 200


async def test_lessons_block_in_every_role_system_prompt(client, broker, state):
    state.lessons_block = "LESSONS LEARNED:\n- never pay twice"
    broker.create_task("look at streambox", "goal", "item")
    _, th = broker.register_agent("helper")
    h = (await client.post("/v1/agent/next", json={}, headers=hdr(th))).json()["assignment"]
    assert h["system"].endswith("\n\nLESSONS LEARNED:\n- never pay twice")
    with broker._lock, broker.conn:
        broker.conn.execute(
            "INSERT INTO runs(id, objective, status, started_at, config_json) VALUES ('r', 'o', 'running', 0, '{}')"
        )
    _, tl = broker.register_agent("lead")
    lead = (await client.post("/v1/agent/next", json={}, headers=hdr(tl))).json()["assignment"]
    assert "never pay twice" in lead["system"]


async def test_finish_emits_agent_finished_with_note(client, broker):
    a, t = broker.register_agent("helper")
    await client.post("/v1/finish", json={"result": {"note": "max_turns"}}, headers=hdr(t))
    ev = events(broker, "agent.finished")
    assert len(ev) == 1


async def test_swarm_sessions_and_activity(client, state, broker, monkeypatch):
    from personalagents.bureau import service

    broker.conn.execute("INSERT INTO runs(id, status, started_at) VALUES ('r1', 'running', 990)")
    aid, token = broker.register_agent("lead")

    async def chat(*args):
        return {"tool_calls": [{"function": {"name": "read_board", "arguments": "PRIVATE"}}]}

    monkeypatch.setattr(state.llm, "chat", chat)
    assert (await client.post("/v1/llm", json={"messages": []}, headers=hdr(token))).is_success
    info = (await client.get("/v1/state")).json()["agents"][0]
    assert info["id"] == aid and info["history"][0]["text"] == "Reviewing progress"
    assert "PRIVATE" not in json.dumps(events(broker, "llm.call"))
    assert (await client.get("/hive/swarm.js")).is_success

    class Pool:
        def viewers(self):
            return [{"agent_id": f"a{i}", "viewer_url": f"https://viewer.test/{i}"} for i in range(1, 7)]

    state.browser = Pool()
    payload = (await client.get("/v1/viewers")).json()
    assert payload["run_id"] == "r1"
    assert payload["browsers"] == state.browser.viewers()
    # Exercise the service's real HTTP client against the gateway without launching a browser session.
    transport = httpx.ASGITransport(app=create_app(state))
    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(transport=transport, **kw))
    live = service.Service(service.ServiceConfig(db_path=":memory:"))
    live.active = {"run_id": "r1"}
    sessions = await live.live_browsers("r1")
    assert [(v["agent_id"], v["viewer_url"]) for v in sessions] == [
        (f"a{i}", f"https://viewer.test/{i}") for i in range(1, 7)
    ]
    live.active = {"run_id": "r2"}
    assert await live.live_browsers("r2") == []
    assert await live.live_browsers("r1") == []
    state.identity_for_port = lambda port: aid
    for path in ("/v1/viewers", "/hive/swarm.js"):
        assert (await client.get(path)).status_code == 403
