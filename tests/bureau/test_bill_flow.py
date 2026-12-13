"""Offline protocol tests. No credentials, external messages, VMs or external browser sessions."""

from types import SimpleNamespace

import httpx
import pytest
import yaml

from personalagents.bureau import db, improve, tools
from personalagents.bureau.approval import ApprovalService, UIChannel, format_batch
from personalagents.bureau.bill_flow import BillFlow
from personalagents.bureau.broker import Broker
from personalagents.bureau.browser import BrowserPool
from personalagents.bureau.gateway import GatewayState, ProxyGate, _next_assignment, build_state, create_app
from personalagents.bureau.llm import to_responses_tools
from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.tracing import Tracer
from personalagents.bureau.world.generate import generate, vary_power_bill
from personalagents.bureau.world.serve import WorldClient


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def state(tmp_path):
    scenario, key = generate(7, "small")
    vary_power_bill(scenario, key, 16735, 2942)
    path = tmp_path / "world.yaml"
    path.write_text(yaml.safe_dump(scenario))
    w = WorldClient(path, tmp_path / "world.db")
    c = db.connect(tmp_path / "bureau.db")
    db.init(c)
    b = Broker(c, cap_cents=30000, do_not_touch=[])
    s = BureauSettings(executor_mode="browser")
    flow = BillFlow(w, "bill_baypower_dec")
    c.execute(
        "INSERT INTO runs(id, objective,status,config_json,started_at) VALUES ('r1',?,'running','{}',1)",
        (flow.objective,),
    )
    flow.prepare(b, b.create_task("pay bill", flow.objective, "objective"))
    pool = BrowserPool(s, "https://portal.test")
    st = GatewayState(b, None, w, ApprovalService(b, [UIChannel()]), s, pool, Tracer(False), bill_flow=flow)
    yield st
    await pool.close_all()
    await w.aclose()
    c.close()


def register(st, role, cid=None):
    b = st.broker
    aid, token = b.register_agent(role)
    if cid:
        b.conn.execute("UPDATE agents SET commit_id=? WHERE id=?", (cid, aid))
    return b.agent_for_token(token)


def current(state, aid):
    return state.broker.conn.execute("SELECT * FROM agents WHERE id=?", (aid,)).fetchone()


async def reports(st):
    b = st.broker
    lead = register(st, "lead")
    assert "wait" in await _next_assignment(st, lead)
    for ids, amount in [(["bill_baypower_dec"], 16735), (["tx_baypower_pending"], 2942)]:
        agent = register(st, "helper")
        a = (await _next_assignment(st, agent))["assignment"]
        assert {t["function"]["name"] for t in a["tools"]} == {"report_source", "finish"}
        agent = current(st, agent["id"])
        assert not (await tools.dispatch(st, agent, "propose_commit", {}))["ok"]
        assert (await tools.dispatch(st, agent, "report_source", {"source_ids": ids, "amount_cents": amount}))["ok"]
        b.finish(agent["id"], {})
        assert (await _next_assignment(st, agent))["exit"]
    brief = (await _next_assignment(st, lead))["assignment"]
    assert to_responses_tools(brief["tools"])[0]["strict"] is True
    return lead, dict(
        decision="propose",
        bill_id="bill_baypower_dec",
        transaction_ids=["tx_baypower_pending"],
        message_ids=["m_baypower_pending"],
        amount_cents=13793,
    )


async def propose(st):
    lead, args = await reports(st)
    result = await tools.dispatch(st, lead, "decide_payment", args)
    assert result["ok"], result
    assert result["result"]["status"] == "awaiting_approval"
    assert not (await tools.dispatch(st, lead, "decide_payment", args))["ok"]
    st.broker.finish(lead["id"], {})
    row = st.broker.request_approval("ui")
    assert row and "137.93" in format_batch(row, st.broker.commits_for(row))
    assert "in transit" in build_state(st)["approval"]["lines"][0]
    return row, result["result"]["commit_id"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "change",
    [
        {"amount_cents": 16735},
        {"amount_cents": True},
        {"bill_id": "bill_baywater_dec"},
        {"message_ids": []},
        {"transaction_ids": ["tx_baypower_pending"] * 2},
        {"decision": "hold"},
    ],
)
async def test_wrong_or_held_proposals_never_reserve(state, change):
    lead, args = await reports(state)
    await tools.dispatch(state, lead, "decide_payment", args | change)
    assert state.broker._money() == (0, 0)
    assert not state.broker.request_approval("ui")


@pytest.mark.anyio
async def test_stale_evidence_blocks_approval(state, monkeypatch):
    row, _ = await propose(state)
    original = state.world.objects
    monkeypatch.setattr(state.world, "objects", lambda k: [] if k == "message" else original(k))
    assert not state.broker.decide_batch(row["id"], row["code"], True)
    assert state.broker._money() == (0, 0)


@pytest.mark.anyio
async def test_operator_decline_releases_reservation(state):
    row, _ = await propose(state)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)), base_url="http://local") as c:
        data = {"decision": "NO", "code": row["code"], "batch_id": row["id"]}
        assert (await c.post("/v1/approve", json=data)).status_code == 200
    _, reply = await state.ui_channel().replies().__anext__()
    assert reply == f"NO {row['code']}"
    assert state.broker.decide_batch(row["id"], row["code"], False)
    assert state.broker._money() == (0, 0)


@pytest.mark.anyio
@pytest.mark.parametrize("drop_response", [False, True])
async def test_browser_only_payment_and_independent_read(state, monkeypatch, drop_response):
    from personalagents.bureau.browser import _Entry

    row, cid = await propose(state)
    b = state.broker
    assert b.decide_batch(row["id"], row["code"], True)
    executor = register(state, "executor", cid)
    assignment = (await _next_assignment(state, executor))["assignment"]
    assert {s["function"]["name"] for s in assignment["tools"]} == {"finish", "browser_submit"}
    assert not (await tools.dispatch(state, executor, "http_post", {}))["ok"]
    pool = state.browser
    monkeypatch.setattr(
        pool, "_start", lambda site: _Entry(SimpleNamespace(stop=lambda: None), "id", "viewer", "secret", site)
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=ProxyGate(state)), base_url="http://local") as c:
        for path in ["/", "/v1/state", "/v1/events", "/v1/approve", "/v1/agent/next"]:
            assert (await c.get(path)).status_code == 404

        async def page(aid, site, path, form):
            await pool.open(aid, site, path, navigate=False)
            url = pool.url_for(pool.cap_for(aid), site, path)
            assert (await c.get(url.replace("baypower/", "baywater/"))).status_code == 404
            assert (await c.get(url + "/other")).status_code == 404
            r = await c.get(url, headers={"Cookie": "bad=1"})
            assert r.status_code == 200 and "set-cookie" not in r.headers and "Signed in" in r.text
            if form:
                for body in (
                    "method=bank",
                    "method=bank&amount=137.93&addon=protect",
                    "amount=137.93&amount=137.93&method=bank",
                    "method=bank&amount=bad",
                ):
                    r = await c.post(url, content=body, headers={"content-type": "application/x-www-form-urlencoded"})
                    assert r.status_code == 403
                assert not b.conn.execute("SELECT 1 FROM submissions").fetchone()
                r = await c.post(url, data=form)
                assert r.status_code == 200
                assert (await c.post(url, data=form)).status_code == 403
                confirmation = b.conn.execute("SELECT confirmation FROM receipts").fetchone()[0]
                assert confirmation in r.text
                result = {"confirmation": confirmation, "amount_cents": 13793}
            else:
                assert "partial" in r.text and "$137.93" in r.text
                assert (await c.post(url, data={"amount": "137.93"})).status_code == 403
                result = {"posted_cents": 13793, "status": "partial"}
            await pool.close(aid)
            assert (await c.get(url)).status_code == 404
            if form and drop_response:
                raise TimeoutError("response lost")
            return result

        monkeypatch.setattr(pool, "payment_page", page)
        result = await tools.dispatch(state, executor, "browser_submit", {})
        assert result["ok"], result
        assert not (await tools.dispatch(state, executor, "browser_submit", {}))["ok"]
        verifier = register(state, "verifier", cid)
        await _next_assignment(state, verifier)
        result = await tools.dispatch(state, verifier, "verify", {"commit_id": cid})
        assert result["result"]["verified"], result
    assert b._money() == (0, 13793)
    assert b.conn.execute("SELECT count(*) FROM landed").fetchone()[0] == 1
    assert len([p for p in state.world.objects("payment") if p.get("created_in_trial")]) == 1
    assert improve.local_counts(b.conn)[("verify", "outcome", "pass")] == 1


@pytest.mark.anyio
async def test_missing_contract_is_not_an_execution_failure(state):
    b = state.broker
    b.emit("verify.failed", details=[{"type": None, "ok": False, "info": "empty contract proves nothing"}])
    b.emit("verify.failed", details=[{"type": None, "ok": False, "info": "commit is approved, not executed"}])
    counts = improve.local_counts(b.conn)
    assert counts[("verify", "empty_contract", "fail")] == counts[("verify", "commit_not_executed", "fail")] == 1


async def _finish(st, token):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(st)), base_url="http://local") as c:
        r = await c.post("/v1/finish", json={"result": {}}, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200


@pytest.mark.anyio
async def test_a_reader_that_finishes_without_reporting_gets_one_retry(state):
    """13 Dec eval: the bank reader saw no pending transfers and finished without report_source. Its check
    was marked verified, the lead saw one report and the bill went unpaid. Completion needs the report."""
    b = state.broker
    aid, token = b.register_agent("helper")
    await _next_assignment(state, current(state, aid))
    tid = current(state, aid)["task_id"]
    await _finish(state, token)
    task = b.conn.execute("SELECT status, attempts FROM tasks WHERE id=?", (tid,)).fetchone()
    assert (task["status"], task["attempts"]) == ("open", 1)
    assert b.conn.execute("SELECT 1 FROM events WHERE type='payment.source_missing' AND task_id=?", (tid,)).fetchone()

    retry, token2 = b.register_agent("helper")
    await _next_assignment(state, current(state, retry))
    assert current(state, retry)["task_id"] == tid
    await _finish(state, token2)
    assert b.conn.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()[0] == "failed"


@pytest.mark.anyio
async def test_portal_reuses_a_long_lived_tunnel_when_configured(state, monkeypatch):
    """trycloudflare refused new quick tunnels with 429 on 13 Dec. One tunnel must be able to serve every run."""
    import dataclasses
    import socket

    from personalagents.bureau import browser as browser_mod

    def no_new_tunnel(port, timeout=30.0):
        raise AssertionError("a configured tunnel must be reused")

    monkeypatch.setattr(browser_mod, "start_tunnel", no_new_tunnel)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    s = dataclasses.replace(state.settings, public_base_url="https://reuse.trycloudflare.com/", portal_port=port)
    portal, proc, url = await browser_mod.open_portal(state, s)
    try:
        assert (portal.port, proc, url) == (port, None, "https://reuse.trycloudflare.com")
    finally:
        await portal.close()


@pytest.mark.anyio
async def test_portal_opens_a_quick_tunnel_by_default(state, monkeypatch):
    from personalagents.bureau import browser as browser_mod

    seen = []

    def fake_tunnel(port, timeout=30.0):
        seen.append(port)
        return "proc", "https://fresh.trycloudflare.com"

    monkeypatch.setattr(browser_mod, "start_tunnel", fake_tunnel)
    portal, proc, url = await browser_mod.open_portal(state, state.settings)
    try:
        assert (proc, url, seen) == ("proc", "https://fresh.trycloudflare.com", [portal.port])
    finally:
        await portal.close()


@pytest.mark.anyio
async def test_a_late_duplicate_finish_cannot_fail_the_fresh_readers_check(state):
    """Review #5a: the VM retries /v1/finish on 5xx. The old reader's duplicate failed the fresh reader's claim."""
    b = state.broker
    aid, token = b.register_agent("helper")
    await _next_assignment(state, current(state, aid))
    tid = current(state, aid)["task_id"]
    await _finish(state, token)
    fresh, _ = b.register_agent("helper")
    await _next_assignment(state, current(state, fresh))
    assert current(state, fresh)["task_id"] == tid
    await _finish(state, token)
    row = b.conn.execute("SELECT status, owner_id, attempts FROM tasks WHERE id=?", (tid,)).fetchone()
    assert (row["status"], row["owner_id"], row["attempts"]) == ("claimed", fresh, 1)


@pytest.mark.anyio
async def test_a_payment_the_cap_refuses_leaves_no_verified_pay_task(state):
    """Review (declined item, ruled a finding): after the cap refused the reservation, the lead's finish
    marked the Pay task verified, so the dashboard showed a verified payment that never happened."""
    lead, args = await reports(state)
    state.broker.cap_cents = 10000
    out = await tools.dispatch(state, lead, "decide_payment", args)
    assert not out["ok"] and "cap" in out["error"], out
    state.broker.finish(lead["id"], {})
    items = state.broker.conn.execute("SELECT title, status FROM tasks WHERE kind='item'").fetchall()
    assert items and all(r["status"] == "failed" for r in items), [tuple(r) for r in items]
    assert state.broker._money() == (0, 0)


@pytest.mark.anyio
async def test_browser_payment_without_public_tunnel(state, monkeypatch):
    """Drive the actual form and reread through the private route, using local Chromium for this test."""
    from dataclasses import replace
    from pathlib import Path

    from playwright.async_api import async_playwright

    from personalagents.bureau.browser import _Entry
    from personalagents.bureau.payment_browser import drive_page, route_portal

    state.settings = replace(state.settings, executor_mode="browser-payments")
    pool = state.browser
    row, cid = await propose(state)
    assert state.broker.decide_batch(row["id"], row["code"], True)
    executor = register(state, "executor", cid)
    assignment = (await _next_assignment(state, executor))["assignment"]
    assert {t["function"]["name"] for t in assignment["tools"]} == {"browser_submit", "finish"}
    assert not (await tools.dispatch(state, executor, "http_post", {}))["ok"]
    monkeypatch.setattr(
        pool, "_start", lambda site: _Entry(SimpleNamespace(stop=lambda: None), "id", "viewer", "secret", site)
    )
    async with async_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Playwright Chromium is not installed")
        browser = await pw.chromium.launch()
        try:
            async def run_page(aid, site, path, form):
                await pool.open(aid, site, path, navigate=False)
                url = pool.url_for(pool.cap_for(aid), site, path)
                page = await browser.new_page()
                try:
                    await route_portal(page, ProxyGate(state), url, writable=form is not None)
                    return await drive_page(page, url, form, 0)
                finally:
                    await page.close()
                    await pool.close(aid)

            monkeypatch.setattr(pool, "payment_page", run_page)
            result = await tools.dispatch(state, executor, "browser_submit", {})
            assert result["ok"], result
            assert not (await tools.dispatch(state, executor, "browser_submit", {}))["ok"]
            verifier = register(state, "verifier", cid)
            await _next_assignment(state, verifier)
            result = await tools.dispatch(state, verifier, "verify", {"commit_id": cid})
            assert result["result"]["verified"], result
            assert state.broker._money() == (0, 13793)
            assert len([p for p in state.world.objects("payment") if p.get("created_in_trial")]) == 1
        finally:
            await browser.close()
