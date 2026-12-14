import json
import sqlite3
import threading

import pytest

from personalagents.bureau import commit_checks, db
from personalagents.bureau.broker import (
    Broker,
    CycleError,
    DepthExceeded,
    FanoutExceeded,
    SelfVerification,
)
from personalagents.bureau.contracts import ContractResult


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def broker(tmp_path, clock):
    conn = db.connect(tmp_path / "b.db")
    db.init(conn)
    return Broker(conn, cap_cents=30000, do_not_touch=["bank"], now=clock)


class OkCtx:
    def fetch(self, site, path):
        return "BL-1"

    def emails(self, q):
        return []

    def sql(self, q):
        return []

    def write_count(self, site, path_regex):
        return 1

    def reservation_cents(self):
        return 8200


PAY_CONTRACT = {"all": [{"type": "page_matches", "site": "beg", "path": "/r", "regex": "BL-"}]}


def seed_bill(b, site="beg", due=8200, pending=0):
    b.publish("a0", "bills", [{"id": "bill1", "site": site, "payee": "Bay Electric",
                               "amount_due_cents": due, "pending_cents": pending}], "page")  # fmt: skip


def pay_payload(cents=8200):
    return {
        "form": {"amount": f"{cents / 100:.2f}"},
        "amount_cents": cents,
        "monthly_cents": 0,
        "label": "Bay Electric",
    }


def executed_commit(b, contract=PAY_CONTRACT):
    proposer, _ = b.register_agent("helper")
    executor, _ = b.register_agent("executor")
    task = b.create_task("pay", "g", "item", contract=contract)
    seed_bill(b)
    rid = b.reserve(proposer, task, "beg", 8200)
    cid = b.propose_commit(proposer, task, "pay", "beg", "POST", "/pay", pay_payload(), rid, b.facts())
    batch = b.request_approval("ui")
    assert b.decide_batch(batch["id"], batch["code"], True)
    b.start_execution(cid, executor)
    b.record_executed(cid, True, {"confirmation": "BL-1"})
    return proposer, executor, task, cid


def test_claim_is_exclusive_under_concurrency(broker):
    for i in range(50):
        broker.create_task(f"t{i}", "g", "item")
    agents = [broker.register_agent("helper")[0] for _ in range(200)]
    results, errors = [], []
    gate = threading.Barrier(200)

    def work(a):
        gate.wait()
        try:
            results.append(broker.claim(a))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(a,)) for a in agents]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    got = [r["id"] for r in results if r is not None]
    assert len(got) == 50 and len(set(got)) == 50


def test_concurrent_publish_no_lock_errors(broker):
    errors = []

    def work(i):
        try:
            broker.publish(f"a{i}", "transactions", [{"id": f"x{i}-{j}", "amount_cents": j} for j in range(5)], "e")
            broker.publish(f"a{i}", "facts", [{"kind": "k", "key": f"{i}", "data": {"i": i}}], "e")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(200)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert broker.conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 1000


def test_publish_upserts_and_stamps(broker):
    broker.publish("a1", "merchants", [{"descriptor": "ACME*1", "name": "Acme", "known_vendor": 0}], "ev")
    broker.publish("a2", "merchants", [{"descriptor": "ACME*1", "name": "Acme Inc", "known_vendor": 1}], "ev2")
    row = broker.conn.execute("SELECT * FROM merchants").fetchone()
    assert (row["name"], row["source_agent"], row["evidence"]) == ("Acme Inc", "a2", "ev2")
    with pytest.raises(ValueError):
        broker.publish("a1", "nonsense", [], "e")


def test_lease_expiry_reopens(broker, clock):
    broker.create_task("t", "g", "item")
    a, _ = broker.register_agent("helper")
    task = broker.claim(a)
    assert task["lease_until"] == 1090.0
    clock.t += 91
    assert broker.reap_expired() == 1
    assert broker.conn.execute("SELECT status FROM tasks WHERE id=?", (task["id"],)).fetchone()[0] == "open"


def test_renew_keeps_lease(broker, clock):
    broker.create_task("t", "g", "item")
    a, _ = broker.register_agent("helper")
    broker.claim(a)
    clock.t += 60
    broker.renew(a)
    clock.t += 60
    assert broker.reap_expired() == 0


def test_delegate_depth_and_fanout(broker):
    a, _ = broker.register_agent("lead")
    parent = broker.create_task("root", "g", "objective")
    for _ in range(6):
        parent = broker.delegate(a, parent, [{"title": "x", "goal": "g", "kind": "area"}])[0]
    with pytest.raises(DepthExceeded):
        broker.delegate(a, parent, [{"title": "x", "goal": "g", "kind": "item"}])
    root = broker.create_task("r2", "g", "objective")
    with pytest.raises(FanoutExceeded):
        broker.delegate(a, root, [{"title": "x", "goal": "g", "kind": "item"}] * 61)
    assert len(broker.delegate(a, root, [{"title": "x", "goal": "g", "kind": "item"}] * 60)) == 60


def test_depend_cycle_rejected(broker):
    t1, t2, t3 = (broker.create_task(str(i), "g", "item") for i in range(3))
    broker.depend(t1, t2, "needs")
    broker.depend(t2, t3, "needs")
    with pytest.raises(CycleError):
        broker.depend(t3, t1, "loop")
    with pytest.raises(CycleError):
        broker.depend(t1, t1, "self")


def test_blocked_until_blocker_verified(broker):
    _, _, first_task, cid = executed_commit(broker)  # `first_task` has an executed commit awaiting verification
    waiting = broker.create_task("after", "g", "item")
    broker.depend(waiting, first_task, "needs the payment")
    status = lambda t: broker.conn.execute("SELECT status FROM tasks WHERE id=?", (t,)).fetchone()[0]  # noqa: E731
    assert status(waiting) == "blocked"
    a, _ = broker.register_agent("helper")
    assert broker.claim(a, waiting) is None  # never handed out while blocked
    v, _ = broker.register_agent("verifier")
    assert broker.verify(v, cid, {}, OkCtx()).ok
    assert status(first_task) == "verified"
    assert status(waiting) == "open"
    assert broker.claim(a)["id"] == waiting


def test_task_without_contract_verifies_on_finish_and_unblocks(broker):
    a, _ = broker.register_agent("helper")
    first = broker.create_task("first", "g", "item")
    second = broker.create_task("second", "g", "item")
    broker.depend(second, first, "after")
    assert broker.claim(a)["id"] == first
    broker.finish(a, {"ok": True})
    row = broker.conn.execute("SELECT status FROM tasks WHERE id=?", (second,)).fetchone()
    assert row[0] == "open"


def test_reallocate_pins_next_task(broker):
    a, _ = broker.register_agent("helper")
    lead, _ = broker.register_agent("lead")
    t1 = broker.create_task("one", "g", "item")
    broker.create_task("two", "g", "item")
    t3 = broker.create_task("three", "g", "item")
    assert broker.claim(a)["id"] == t1
    broker.reallocate(lead, a, t3)
    assert broker.conn.execute("SELECT status FROM tasks WHERE id=?", (t1,)).fetchone()[0] == "open"
    other, _ = broker.register_agent("helper")
    assert broker.claim(other)["id"] == t1  # t3 is pinned to `a`
    assert broker.claim(a)["id"] == t3


def facts_conn(tmp_path):
    conn = db.connect(tmp_path / "f.db")
    db.init(conn)
    return conn


def base_commit(**kw):
    c = {"action": "pay", "site": "beg", "path": "/pay", "reservation_id": "r1", "payload": pay_payload(12000)}
    c.update(kw)
    return c


def verdicts(checks):
    return {c.rule: c.verdict for c in checks}


def test_commit_checks(tmp_path):
    conn = facts_conn(tmp_path)
    b = Broker(conn, cap_cents=30000, do_not_touch=["bank"])
    b.publish(
        "a0",
        "bills",
        [{"id": "b1", "site": "beg", "payee": "BEG", "amount_due_cents": 18000, "pending_cents": 6000}],
        "e",
    )
    rid = b.reserve("a1", "t1", "beg", 12000)
    facts = commit_checks.FactView(conn)
    ok = verdicts(commit_checks.check(base_commit(reservation_id=rid), facts, ["bank"]))
    assert set(ok.values()) == {"pass"}
    # trap paths
    for path in ("/offer/accept", "/account/pause", "/skip"):
        assert (
            verdicts(commit_checks.check(base_commit(reservation_id=rid, path=path), facts, []))["trap_path"] == "block"
        )
    # do not touch
    assert (
        verdicts(commit_checks.check(base_commit(reservation_id=rid, site="bank.test"), facts, ["bank"]))[
            "do_not_touch"
        ]
        == "block"
    )
    # reconciled: 18000 - 6000 = 12000 passes, 18000 does not
    bad = base_commit(reservation_id=rid, payload=pay_payload(18000))
    assert verdicts(commit_checks.check(bad, facts, []))["reconciled"] == "block"
    assert verdicts(commit_checks.check(bad, facts, []))["reservation_required"] == "block"
    # unknown payee
    assert (
        verdicts(commit_checks.check(base_commit(reservation_id=rid, site="evil"), facts, []))["payee_known"] == "block"
    )
    # fee add-on
    p = pay_payload(12000)
    p["form"]["protection_plan"] = "yes"
    assert (
        verdicts(commit_checks.check(base_commit(reservation_id=rid, payload=p), facts, []))["no_fee_addon"] == "block"
    )
    p["form"]["protection_plan"] = ""
    assert (
        verdicts(commit_checks.check(base_commit(reservation_id=rid, payload=p), facts, []))["no_fee_addon"] == "pass"
    )
    # duplicate payment
    conn.execute("INSERT INTO world_writes(site, path, accepted) VALUES ('beg', '/pay', 1)")
    assert verdicts(commit_checks.check(base_commit(reservation_id=rid), facts, []))["no_duplicate_payment"] == "block"


def test_dispute_evidence(tmp_path):
    conn = facts_conn(tmp_path)
    b = Broker(conn, cap_cents=30000, do_not_touch=[])
    b.publish("a", "transactions", [{"id": "x1", "descriptor": "ZZ*99"}, {"id": "x2", "descriptor": "NETFLIX"}], "e")
    b.publish(
        "a",
        "merchants",
        [{"descriptor": "ZZ*99", "known_vendor": 0}, {"descriptor": "NETFLIX", "known_vendor": 1}],
        "e",
    )
    facts = commit_checks.FactView(conn)

    def run(txn):
        c = {"action": "dispute", "site": "bank", "path": "/dispute", "payload": {"transaction_id": txn}}
        return verdicts(commit_checks.check(c, facts, []))["dispute_evidence"]

    assert run("x1") == "pass"
    assert run("x2") == "block"
    assert run("nope") == "block"
    b.publish("a", "facts", [{"kind": "receipt", "key": "x1", "data": {}}], "e")
    assert run("x1") == "block"


def test_dispute_evidence_accepts_the_brokers_own_charge_read(tmp_path):
    """Demo run 17:19: the tree worker read the charge with inspect_source (an observation, not a transactions row),
    published the unknown merchant, and found no receipt, yet the check could only see published transactions."""
    conn = facts_conn(tmp_path)
    b = Broker(conn, cap_cents=30000, do_not_touch=[])
    b.publish("a", "merchants", [{"descriptor": "GLOBALTECH SUPPORT", "known_vendor": 0}], "e")

    def observe(txn, recognized):
        data = {"entity": txn, "descriptor": "GLOBALTECH SUPPORT", "recognized": recognized, "source": "charge"}
        conn.execute(
            "INSERT INTO observations(ref, source, site, entity, data_json) VALUES (?, 'charge', 'coastbank', ?, ?)",
            (f"ref-{txn}", txn, json.dumps(data)),
        )

    def run(txn):
        c = {"action": "dispute", "site": "coastbank", "path": f"/dispute/{txn}", "payload": {"txn_id": txn}}
        return verdicts(commit_checks.check(c, commit_checks.FactView(conn), []))["dispute_evidence"]

    observe("tx_unauth_001", False)
    observe("tx_known", True)
    assert run("tx_unauth_001") == "pass"
    assert run("tx_known") == "block"  # the bank's own record says the cardholder recognized it
    assert run("tx_never_read") == "block"
    b.publish("a", "facts", [{"kind": "receipt", "key": "tx_unauth_001", "data": {}}], "e")
    assert run("tx_unauth_001") == "block"


def test_propose_commit_statuses(broker):
    a, _ = broker.register_agent("helper")
    t = broker.create_task("p", "g", "item")
    seed_bill(broker)
    rid = broker.reserve(a, t, "beg", 8200)
    good = broker.propose_commit(a, t, "pay", "beg", "POST", "/pay", pay_payload(), rid, broker.facts())
    bad = broker.propose_commit(
        a, t, "cancel", "beg", "POST", "/offer/accept", {"amount_cents": 0}, None, broker.facts()
    )
    st = {r["id"]: r["status"] for r in broker.conn.execute("SELECT id, status FROM commits")}
    assert st == {good: "awaiting_approval", bad: "checks_failed"}
    assert json.loads(broker.conn.execute("SELECT checks_json FROM commits WHERE id=?", (bad,)).fetchone()[0])


def test_batch_code_binding(broker):
    a, _ = broker.register_agent("helper")
    t = broker.create_task("p", "g", "item")
    seed_bill(broker)
    rid = broker.reserve(a, t, "beg", 8200)
    c1 = broker.propose_commit(a, t, "pay", "beg", "POST", "/pay", pay_payload(), rid, broker.facts())
    c2 = broker.propose_commit(a, t, "cancel", "beg", "POST", "/cancel", pay_payload(0), None, broker.facts())
    batch = broker.request_approval("ui")
    assert len(batch["code"]) == 4 and batch["code"].isdigit()
    assert broker.request_approval("ui") is None  # one pending batch at a time
    wrong = "0000" if batch["code"] != "0000" else "1111"
    assert broker.decide_batch(batch["id"], wrong, True) is False
    assert {r["status"] for r in broker.conn.execute("SELECT status FROM commits")} == {"awaiting_approval"}
    assert broker.decide_batch(batch["id"], batch["code"], True) is True
    assert {r["status"] for r in broker.conn.execute("SELECT status FROM commits")} == {"approved"}
    assert broker.decide_batch(batch["id"], batch["code"], True) is False  # no longer pending
    assert [r["id"] for r in broker.commits_for(batch)] == [c1, c2]


def test_reject_releases_reservation_and_expire_requeues(broker):
    a, _ = broker.register_agent("helper")
    t = broker.create_task("p", "g", "item")
    seed_bill(broker)
    rid = broker.reserve(a, t, "beg", 8200)
    cid = broker.propose_commit(a, t, "pay", "beg", "POST", "/pay", pay_payload(), rid, broker.facts())
    batch = broker.request_approval("ui")
    broker.expire_batch(batch["id"])
    row = broker.conn.execute("SELECT status, batch_id FROM commits WHERE id=?", (cid,)).fetchone()
    assert (row["status"], row["batch_id"]) == ("awaiting_approval", None)
    broker.expire_batch(batch["id"])  # no-op
    batch2 = broker.request_approval("ui")
    assert broker.decide_batch(batch2["id"], batch2["code"], False)
    assert broker.conn.execute("SELECT status FROM commits WHERE id=?", (cid,)).fetchone()[0] == "rejected"
    assert broker.conn.execute("SELECT status FROM reservations WHERE id=?", (rid,)).fetchone()[0] == "released"


def test_execution_spends_or_releases(broker):
    _, _, _, cid = executed_commit(broker)
    assert broker.conn.execute("SELECT status FROM reservations").fetchone()[0] == "spent"
    assert broker.digest()["budget"]["spent_cents"] == 8200
    with pytest.raises(ValueError):
        broker.start_execution(cid, "a9")  # already executed


def test_self_verification_rejected(broker):
    proposer, executor, _, cid = executed_commit(broker)
    for who in (proposer, executor):
        with pytest.raises(SelfVerification):
            broker.verify(who, cid, {}, OkCtx())


def test_verify_writes_landed_when_contract_ok(broker):
    _, _, task, cid = executed_commit(broker)
    v, _ = broker.register_agent("verifier")

    class BadCtx(OkCtx):
        def fetch(self, site, path):
            return "no receipt"

    assert not broker.verify(v, cid, {}, BadCtx()).ok
    assert broker.conn.execute("SELECT COUNT(*) FROM landed").fetchone()[0] == 0
    res = broker.verify(v, cid, {"note": "seen"}, OkCtx())
    assert isinstance(res, ContractResult) and res.ok
    landed = broker.conn.execute("SELECT * FROM landed").fetchone()
    assert (landed["commit_id"], landed["verifier_id"], landed["confirmation"]) == (cid, v, "BL-1")
    assert broker.conn.execute("SELECT status FROM commits WHERE id=?", (cid,)).fetchone()[0] == "verified"
    assert broker.conn.execute("SELECT status FROM tasks WHERE id=?", (task,)).fetchone()[0] == "verified"


def test_board_announcements_first_and_digest(broker):
    a, _ = broker.register_agent("lead")
    broker.note(a, "n1")
    broker.note(a, "ANNOUNCE", kind="announce")
    broker.note(a, "n2")
    assert [n["body"] for n in broker.board()] == ["ANNOUNCE", "n2", "n1"]
    d = broker.digest()
    assert d["budget"]["remaining_cents"] == 30000 and d["savings_cents"] == 0


def test_token_roundtrip_stores_only_hash(broker):
    a, token = broker.register_agent("helper")
    assert broker.agent_for_token(token)["id"] == a
    assert broker.agent_for_token("nope") is None
    assert token not in json.dumps([dict(r) for r in broker.conn.execute("SELECT * FROM agents")])


def test_readonly_sql_rejects_writes_and_caps_rows(broker):
    broker.publish("a", "transactions", [{"id": f"x{i}"} for i in range(300)], "e")
    assert len(db.readonly_rows(broker.conn, "SELECT id FROM transactions")) == 200
    assert (
        len(db.readonly_rows(broker.conn, "WITH q AS (SELECT id FROM transactions) SELECT * FROM q", max_rows=5)) == 5
    )
    for bad in ("DELETE FROM transactions", "INSERT INTO facts(kind,key) VALUES('a','b')", "PRAGMA table_info(tasks)",
                "SELECT 1; DROP TABLE tasks"):  # fmt: skip
        with pytest.raises(ValueError):
            db.readonly_rows(broker.conn, bad)
    with pytest.raises(sqlite3.OperationalError):  # WITH ... DELETE is stopped by the read-only connection
        db.readonly_rows(broker.conn, "WITH q AS (SELECT 1) DELETE FROM transactions")
    assert broker.conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 300


def test_readonly_sql_times_out(broker):
    with pytest.raises(sqlite3.OperationalError):
        db.readonly_rows(
            broker.conn,
            "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT COUNT(*) FROM c",
            timeout_s=0.3,
        )


def test_secrets_unreadable_via_readonly_sql(broker):
    a, _ = broker.register_agent("helper")
    t = broker.create_task("p", "g", "item")
    seed_bill(broker)
    rid = broker.reserve(a, t, "beg", 8200)
    broker.propose_commit(a, t, "pay", "beg", "POST", "/pay", pay_payload(), rid, broker.facts())
    assert broker.request_approval("ui")["code"]
    for bad in (
        "SELECT code FROM approvals",
        "SELECT * FROM approvals",
        "SELECT batch_hash FROM approvals",
        "SELECT token_hash FROM agents",
        "SELECT * FROM agents",
    ):
        with pytest.raises(sqlite3.DatabaseError):
            db.readonly_rows(broker.conn, bad)
    assert db.readonly_rows(broker.conn, "SELECT id, role, status FROM agents")[0]["id"] == a
    assert db.readonly_rows(broker.conn, "SELECT id, status, summary FROM approvals")[0]["status"] == "pending"


def test_null_executor_cannot_self_verify(broker):
    proposer, _ = broker.register_agent("helper")
    task = broker.create_task("pay", "g", "item", contract=PAY_CONTRACT)
    seed_bill(broker)
    rid = broker.reserve(proposer, task, "beg", 8200)
    cid = broker.propose_commit(proposer, task, "pay", "beg", "POST", "/pay", pay_payload(), rid, broker.facts())
    batch = broker.request_approval("ui")
    broker.decide_batch(batch["id"], batch["code"], True)
    with pytest.raises(ValueError):  # skipping start_execution is not allowed
        broker.record_executed(cid, True, {"confirmation": "BL-1"})
    broker.conn.execute("UPDATE commits SET status='executed' WHERE id=?", (cid,))  # force the bad state
    exec_id, _ = broker.register_agent("executor")
    with pytest.raises(ValueError):
        broker.verify(exec_id, cid, {}, OkCtx())


def test_record_executed_checks_executor_identity(broker):
    proposer, executor, _, _ = executed_commit(broker)
    t = broker.create_task("p2", "g", "item")
    other, _ = broker.register_agent("executor")
    rid = broker.reserve(proposer, t, "beg", 100)
    seed_bill(broker, due=100)
    cid = broker.propose_commit(proposer, t, "pay", "beg", "POST", "/pay2", pay_payload(100), rid, broker.facts())
    batch = broker.request_approval("ui")
    broker.decide_batch(batch["id"], batch["code"], True)
    broker.start_execution(cid, executor)
    with pytest.raises(ValueError):
        broker.record_executed(cid, True, {}, executor_id=other)
    broker.record_executed(cid, True, {}, executor_id=executor)


def test_reservation_cannot_fund_two_commits(broker):
    a, _ = broker.register_agent("helper")
    t = broker.create_task("p", "g", "item")
    seed_bill(broker)
    rid = broker.reserve(a, t, "beg", 8200)
    c1 = broker.propose_commit(a, t, "pay", "beg", "POST", "/pay", pay_payload(), rid, broker.facts())
    c2 = broker.propose_commit(a, t, "pay", "beg", "POST", "/pay-again", pay_payload(), rid, broker.facts())
    st = {r["id"]: r["status"] for r in broker.conn.execute("SELECT id, status FROM commits")}
    assert st[c1] == "awaiting_approval" and st[c2] == "checks_failed"
    # the loser must not release the winner's reservation
    assert broker.conn.execute("SELECT status FROM reservations WHERE id=?", (rid,)).fetchone()[0] == "reserved"


def test_reservation_must_belong_to_task(broker):
    a, _ = broker.register_agent("helper")
    t1, t2 = broker.create_task("a", "g", "item"), broker.create_task("b", "g", "item")
    seed_bill(broker)
    rid = broker.reserve(a, t1, "beg", 8200)
    cid = broker.propose_commit(a, t2, "pay", "beg", "POST", "/pay", pay_payload(), rid, broker.facts())
    assert broker.conn.execute("SELECT status FROM commits WHERE id=?", (cid,)).fetchone()[0] == "checks_failed"


def test_abandoned_pin_expires_and_kill_clears(broker, clock):
    a, _ = broker.register_agent("helper")
    lead, _ = broker.register_agent("lead")
    t1 = broker.create_task("one", "g", "item")
    broker.reallocate(lead, a, t1)
    other, _ = broker.register_agent("helper")
    assert broker.claim(other) is None  # pinned to `a`
    clock.t += 91
    assert broker.claim(other)["id"] == t1  # pin expired

    t2 = broker.create_task("two", "g", "item")
    broker.reallocate(lead, a, t2)
    broker.kill_agent(a)
    assert broker.claim(other)["id"] == t2  # kill cleared the pin
    assert broker.conn.execute("SELECT status FROM agents WHERE id=?", (a,)).fetchone()[0] == "killed"


def test_kill_agent_reopens_claimed_task(broker):
    a, _ = broker.register_agent("helper")
    t = broker.create_task("one", "g", "item")
    broker.claim(a)
    broker.kill_agent(a)
    assert broker.conn.execute("SELECT status FROM tasks WHERE id=?", (t,)).fetchone()[0] == "open"


def test_glm_is_terminal_even_for_flat_helpers(broker):
    from types import SimpleNamespace

    from personalagents.bureau.tools import run_schemas

    lead, _ = broker.register_agent("lead", model="gpt-6.3-astra")
    leaf, _ = broker.register_agent("helper", lead, model="bedrock:zai.glm-5")
    row = broker.conn.execute("SELECT * FROM agents WHERE id=?", (leaf,)).fetchone()
    tools = run_schemas(SimpleNamespace(broker=broker, settings=SimpleNamespace()), row)
    assert "delegate" not in {t["function"]["name"] for t in tools}
    with pytest.raises(ValueError, match="cannot delegate"):
        broker.delegate(leaf, None, [{"kind": "item", "title": "Unwanted child"}])
    with pytest.raises(ValueError, match="cannot supervise"):
        broker.register_agent("executor", leaf)
