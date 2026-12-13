import pytest

from personalagents.bureau import db
from personalagents.bureau.broker import Broker, CapExceeded


@pytest.fixture
def broker(tmp_path):
    conn = db.connect(tmp_path / "b.db")
    db.init(conn)
    return Broker(conn, cap_cents=15000, do_not_touch=[])


def test_cap_rejects_82_then_90_against_150(broker):
    broker.reserve("a1", "t1", "Bay Electric", 8200)
    with pytest.raises(CapExceeded) as e:
        broker.reserve("a1", "t2", "Other", 9000)
    assert e.value.remaining_cents == 6800
    types = [r["type"] for r in broker.conn.execute("SELECT type FROM events")]
    assert "reserve.ok" in types and "reserve.rejected" in types


def test_spent_counts_and_released_frees(broker):
    r1 = broker.reserve("a1", "t1", "x", 10000)
    broker.conn.execute("UPDATE reservations SET status='spent' WHERE id=?", (r1,))
    with pytest.raises(CapExceeded) as e:
        broker.reserve("a1", "t2", "y", 5001)
    assert e.value.remaining_cents == 5000
    r2 = broker.reserve("a1", "t2", "y", 5000)
    broker.conn.execute("UPDATE reservations SET status='released' WHERE id=?", (r2,))
    assert broker.reserve("a1", "t3", "z", 5000)


def test_cents_must_be_positive_int(broker):
    for bad in (0, -5, 12.5):
        with pytest.raises(ValueError):
            broker.reserve("a1", "t1", "x", bad)


def test_checks_failed_commit_releases_reservation(broker):
    rid = broker.reserve("a1", "t1", "beg", 8200)
    cid = broker.propose_commit(
        "a1", "t1", "pay", "beg", "POST", "/offer/accept", {"amount_cents": 8200}, rid, broker.facts()
    )
    assert broker.conn.execute("SELECT status FROM commits WHERE id=?", (cid,)).fetchone()[0] == "checks_failed"
    assert broker.conn.execute("SELECT status FROM reservations WHERE id=?", (rid,)).fetchone()[0] == "released"
    assert broker.reserve("a1", "t2", "beg", 15000)
