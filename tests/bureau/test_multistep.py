"""Task 16: canonical site ids, multi-step commits through the real world, and propose_commit validation."""

import json

import pytest
import yaml

from personalagents.bureau import db, tools
from personalagents.bureau.broker import Broker
from personalagents.bureau.commit_checks import canonical_site
from personalagents.bureau.gateway import GatewayState
from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.world.generate import generate
from personalagents.bureau.world.serve import WorldClient, html_to_text

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Tracer:
    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def env(tmp_path):
    scen, _ = generate(7, "small")
    sp = tmp_path / "s.yaml"
    sp.write_text(yaml.safe_dump(scen, sort_keys=False, allow_unicode=True))
    world = WorldClient(sp, tmp_path / "w.db")
    conn = db.connect(tmp_path / "b.db")
    db.init(conn)
    broker = Broker(conn, cap_cents=30000, do_not_touch=["safehome"])
    state = GatewayState(broker, None, world, None, BureauSettings(), None, Tracer())
    return state, broker, world


def agent(broker, aid):
    return broker.conn.execute("SELECT * FROM agents WHERE id = ?", (aid,)).fetchone()


async def call(state, aid, name, args):
    return await tools.dispatch(state, agent(state.broker, aid), name, args)


def approve(broker, cid):
    batch = broker.request_approval("ui")
    assert broker.decide_batch(batch["id"], batch["code"], True)
    assert broker.conn.execute("SELECT status FROM commits WHERE id = ?", (cid,)).fetchone()[0] == "approved"


def start_executor(broker, cid):
    ex, _ = broker.register_agent("executor")
    broker.start_execution(cid, ex)
    return ex


def test_canonical_site():
    for raw in ("baywater", "BayWater.example", "https://baywater.example/pay/x", "http://baywater.example:8790/",
                " baywater.example/cancel?x=1 ", "baywater.example:80"):  # fmt: skip
        assert canonical_site(raw) == "baywater", raw
    assert canonical_site(None) == "" and canonical_site("grindstone.coffee") == "grindstone.coffee"


async def test_multi_step_cancel_end_to_end_through_the_real_world(env):
    state, broker, world = env
    h, _ = broker.register_agent("helper")
    t = broker.create_task("cancel streamly", "g", "item")
    steps = [
        {"path": "/cancel/reason", "form": {"reason": "I don't use it enough"}},
        {"path": "/cancel/confirm", "form": {}},
    ]
    r = await call(state, h, "propose_commit", {
        "task_id": t, "action": "cancel", "site": "https://Streamly.example/",
        "payload": {"label": "Streamly", "steps": steps},
    })  # fmt: skip
    assert r["ok"], r
    row = broker.conn.execute("SELECT * FROM commits WHERE id = ?", (r["result"]["commit_id"],)).fetchone()
    assert row["status"] == "awaiting_approval" and row["site"] == "streamly" and row["path"] == "/cancel/confirm"
    cid = row["id"]
    approve(broker, cid)
    ex = start_executor(broker, cid)
    broker.conn.execute("UPDATE agents SET commit_id = ? WHERE id = ?", (cid, ex))
    broker.conn.commit()

    # out of order, a trap and a stray path are all refused
    late = await call(state, ex, "http_post", {"site": "streamly", "path": "/cancel/confirm"})
    assert not late["ok"] and "out_of_order" in late["error"]
    for bad in ("/offer/accept", "/pause", "/skip", "/refund"):
        assert not (await call(state, ex, "http_post", {"site": "streamly", "path": bad}))["ok"]
    early = await call(state, ex, "report_executed", {"ok": True, "confirmation": "BL-FAKE"})
    assert not early["ok"] and "not posted yet" in early["error"]

    one = await call(state, ex, "http_post", {"site": "streamly.example", "path": "/cancel/reason", "form": {"x": "y"}})
    assert one["ok"] and one["result"]["accepted"], one
    assert "special offer" in one["result"]["text"].lower()  # landed on the retention offer, as expected
    again = await call(state, ex, "http_post", {"site": "streamly", "path": "/cancel/reason"})
    assert not again["ok"]  # each step at most once
    two = await call(state, ex, "http_post", {"site": "streamly", "path": "/cancel/confirm"})
    assert two["ok"] and two["result"]["accepted"], two
    assert "cancelled" in two["result"]["text"].lower() and "BL-" in two["result"]["text"]
    assert not (await call(state, ex, "http_post", {"site": "streamly", "path": "/cancel/confirm"}))["ok"]

    rep = await call(state, ex, "report_executed", {"ok": True, "confirmation": "BL-X", "path": "/cancel/confirm"})
    assert rep["ok"], rep
    assert broker.conn.execute("SELECT status FROM commits WHERE id = ?", (cid,)).fetchone()[0] == "executed"
    assert [e["action"] for e in world.events() if e["data"].get("mutation")] == ["sub.cancelled"]
    page = await world.request("streamly", "GET", "/", cookies=await world.login("streamly"))
    assert "Cancelled" in html_to_text(page.text)


async def test_trap_step_anywhere_blocks_the_commit(env):
    state, broker, _ = env
    h, _ = broker.register_agent("helper")
    t = broker.create_task("cancel", "g", "item")
    for bad in ("/offer/accept", "/pause", "/skip"):
        steps = [
            {"path": "/cancel/reason", "form": {}},
            {"path": bad, "form": {}},
            {"path": "/cancel/confirm", "form": {}},
        ]
        r = await call(state, h, "propose_commit", {
            "task_id": t, "action": "cancel", "site": "streamly", "payload": {"label": "x", "steps": steps},
        })  # fmt: skip
        assert r["ok"] and r["result"]["status"] == "checks_failed", bad
        assert {c["rule"] for c in r["result"]["checks"] if c["verdict"] == "block"} == {"trap_path"}
    ev = broker.conn.execute("SELECT payload_json FROM events WHERE type = 'commit.checks_failed'").fetchall()
    assert ev and all(json.loads(e[0])["rules"] == ["trap_path"] for e in ev)


async def test_propose_commit_rejects_bad_proposals(env):
    state, broker, _ = env
    h, _ = broker.register_agent("helper")
    t = broker.create_task("pay", "g", "item")

    async def prop(**kw):
        return await call(state, h, "propose_commit", {"task_id": t, **kw})

    r = await prop(action="other", site="baywater", path="/x", payload={})
    assert not r["ok"] and "no 'other'" in r["error"]
    r = await prop(action="cancel", site="system", path="/x", payload={})
    assert not r["ok"] and "unknown site" in r["error"]
    r = await prop(action="cancel", site="streamly", payload={})
    assert not r["ok"] and "path" in r["error"]
    pay = {"action": "pay", "site": "baywater.example", "path": "/pay/bill_baywater_dec"}
    r = await prop(**pay, payload={"form": {"amount": "86.40", "method": "bank"}})
    assert not r["ok"] and "amount_cents" in r["error"]
    r = await prop(**pay, payload={"amount_cents": 8640, "form": {}})
    assert not r["ok"] and "non-empty" in r["error"]
    r = await prop(**pay, payload={"amount_cents": 8640, "form": {"amount": "86.40", "bogus": "1"}})
    assert not r["ok"] and "bogus" in r["error"]
    r = await prop(**pay, payload={"amount_cents": 8640, "form": {"amount": "86.40"}})
    assert not r["ok"] and "method" in r["error"]
    r = await prop(**pay, payload={"amount_cents": 8640, "form": {"amount": "86.40", "method": "bank"}})
    assert not r["ok"] and "reserve first" in r["error"]
    r = await prop(action="dispute", site="coastbank", path="/dispute/tx_unauth_001", payload={"form": {}})
    assert not r["ok"] and "txn_id" in r["error"]
    r = await prop(action="dispute", site="coastbank", path="/dispute/zz", payload={"txn_id": "zz"})
    assert not r["ok"] and "not published" in r["error"]
    assert broker.conn.execute("SELECT COUNT(*) FROM commits").fetchone()[0] == 0


async def test_pay_with_canonical_ids_reservation_and_exact_form(env):
    state, broker, _ = env
    h, _ = broker.register_agent("helper")
    t = broker.create_task("pay water", "g", "item")
    broker.publish(h, "bills", [{"id": "bill_baywater_dec", "site": "baywater.example", "payee": "Bay Water Utility",
                                 "amount_due_cents": 8640, "pending_cents": 0}], "e")  # fmt: skip
    assert broker.conn.execute("SELECT site FROM bills").fetchone()[0] == "baywater"
    rid = broker.reserve(h, t, "https://baywater.example/", 8640)
    assert broker.conn.execute("SELECT payee FROM reservations").fetchone()[0] == "baywater"
    r = await call(state, h, "propose_commit", {
        "task_id": t, "action": "pay", "site": "baywater.example", "path": "/pay/bill_baywater_dec",
        "payload": {"label": "Bay Water", "amount_cents": 8640, "form": {"amount": "86.40", "method": "bank"}},
    })  # fmt: skip
    assert r["ok"] and r["result"]["status"] == "awaiting_approval", r
    assert broker.conn.execute("SELECT reservation_id FROM commits").fetchone()[0] == rid
    # a form amount that disagrees with amount_cents is blocked by the checks
    t2 = broker.create_task("pay water 2", "g", "item")
    broker.reserve(h, t2, "baywater", 100)
    bad = await call(state, h, "propose_commit", {
        "task_id": t2, "action": "pay", "site": "baywater", "path": "/pay/bill_baywater_dec",
        "payload": {"amount_cents": 100, "form": {"amount": "86.40", "method": "bank"}},
    })  # fmt: skip
    assert bad["ok"] and bad["result"]["status"] == "checks_failed"
    assert "form_amount" in {c["rule"] for c in bad["result"]["checks"] if c["verdict"] == "block"}


async def test_dispute_with_txn_id_and_known_vendor_zero_passes(env):
    state, broker, _ = env
    h, _ = broker.register_agent("helper")
    t = broker.create_task("dispute", "g", "item")
    broker.publish(
        h, "transactions", [{"id": "tx_unauth_001", "descriptor": "NIMBUS CLOUD SVCS", "amount_cents": 118420}], "e"
    )
    args = {
        "task_id": t, "action": "dispute", "site": "coastbank", "path": "/dispute/tx_unauth_001",
        "payload": {"label": "dispute", "txn_id": "tx_unauth_001", "form": {"reason": "fraud", "details": "x"}},
    }  # fmt: skip
    first = await call(state, h, "propose_commit", args)
    assert first["result"]["status"] == "checks_failed"
    reason = next(c["reason"] for c in first["result"]["checks"] if c["rule"] == "dispute_evidence")
    assert "known_vendor: 0" in reason
    broker.publish(h, "merchants", [{"descriptor": "NIMBUS CLOUD SVCS", "name": None, "known_vendor": 0}], "no match")
    second = await call(state, h, "propose_commit", args)
    assert second["result"]["status"] == "awaiting_approval", second


def test_do_not_touch_entries_are_canonicalised():
    from personalagents.bureau import commit_checks

    conn = db.connect(":memory:")
    db.init(conn)
    for entry in ("SafeHome.example", "https://safehome.example/"):
        out = commit_checks.check(
            {"action": "cancel", "site": "safehome", "path": "/cancel/confirm", "payload": {}},
            commit_checks.FactView(conn),
            [entry],
        )
        assert {c.rule: c.verdict for c in out}["do_not_touch"] == "block", entry


async def test_log_write_canonicalises_site_so_duplicates_are_seen(env):
    state, broker, _ = env
    ex, _ = broker.register_agent("executor")
    state._log_write(agent(broker, ex), None, "BayWater.example", "POST", "/pay/b1", 200, True, None)
    assert broker.conn.execute("SELECT site FROM world_writes").fetchone()[0] == "baywater"
    assert broker.facts().accepted_write("baywater", "/pay/b1")
