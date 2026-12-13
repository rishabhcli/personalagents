import asyncio
import json
import time
from collections import Counter
from pathlib import Path

import httpx
import pytest

from personalagents.bureau import db, improve
from personalagents.bureau.broker import Broker
from personalagents.bureau.settings import BureauSettings

FIX = Path(__file__).parent / "fixtures" / "traceroot"


class FakeTracer:
    def __init__(self):
        self.calls = []

    def decision(self, agent_id, kind, rule, verdict):
        self.calls.append((agent_id, kind, rule, verdict))


@pytest.fixture
def broker(tmp_path):
    conn = db.connect(tmp_path / "b.db")
    db.init(conn)
    return Broker(conn, cap_cents=30000, do_not_touch=[])


def _failing_commit(b, cid="c1"):
    checks = [
        {"rule": "trap_path", "verdict": "block", "reason": "path ends in /pause"},
        {"rule": "payee_known", "verdict": "pass", "reason": "ok"},
        {"rule": "reconciled", "verdict": "block", "reason": "amount 1 vs 2"},
    ]
    with b.conn:
        b.conn.execute(
            "INSERT INTO commits(id, action, status, checks_json) VALUES (?, 'pay', 'checks_failed', ?)",
            (cid, json.dumps(checks)),
        )


def test_bridge_emits_decision_spans(broker):
    _failing_commit(broker)
    tracer = FakeTracer()
    bridge = improve.TraceBridge(broker, tracer, start_seq=0)
    broker.emit(
        "commit.checks_failed", "a3", "t1", commit_id="c1", reasons=["x", "y"], rules=["trap_path", "reconciled"]
    )
    broker.emit(
        "verify.failed",
        "a9",
        "t1",
        commit_id="c1",
        details=[{"type": "page_contains", "ok": False, "info": "x"}, {"type": "ok_one", "ok": True}],
    )
    broker.emit("reserve.rejected", "a4", payee="p", cents=5, remaining_cents=1)
    broker.emit("approval.decided", batch_id="b1", approved=False, expired=True, commits=["c1"])
    broker.emit("approval.decided", batch_id="b2", approved=True, commits=["c1"])
    broker.emit("agent.finished", "a5", note="max_turns")
    broker.emit("agent.finished", "a6", note="done fine")  # not a loop failure
    broker.emit("task.created", "a1", "t2")  # ignored
    assert bridge.poll_once() == 7
    assert tracer.calls == [
        ("a3", "commit_check", "trap_path", "block"),
        ("a3", "commit_check", "reconciled", "block"),
        ("a9", "verify", "page_contains", "fail"),
        ("a4", "reserve", "cap", "rejected"),
        ("gateway", "approval", "human_gate", "expired"),
        ("gateway", "approval", "human_gate", "approved"),
        ("a5", "agent_loop", "max_turns", "fail"),
    ]
    assert bridge.poll_once() == 0  # nothing re-emitted
    assert bridge.errors == 0
    assert improve.local_counts(broker.conn)[("commit_check", "trap_path", "block")] == 1


def test_commit_rules_fall_back_to_recorded_checks_when_event_lacks_them(broker):
    _failing_commit(broker)
    tracer = FakeTracer()
    bridge = improve.TraceBridge(broker, tracer, start_seq=0)
    broker.emit("commit.checks_failed", "a3", "t1", commit_id="c1", reasons=["x"])
    bridge.poll_once()
    assert [c[2] for c in tracer.calls] == ["trap_path", "reconciled"]


def test_loop_failure_ignores_task_table_and_status_events(broker):
    with broker.conn:
        broker.conn.execute(
            "INSERT INTO tasks(id, depth, title, kind, status, owner_id, result_json)"
            " VALUES ('t1', 0, 'x', 'item', 'done', 'a7', ?)",
            (json.dumps({"note": "no tool call"}),),
        )
    tracer = FakeTracer()
    bridge = improve.TraceBridge(broker, tracer, start_seq=0)
    broker.emit("agent.status", "a7", status="done")
    broker.emit("agent.status", "a7", status="done", note="max_turns")
    assert bridge.poll_once() == 0
    broker.emit("agent.finished", "a7", note="no tool call")
    assert bridge.poll_once() == 1 and tracer.calls == [("a7", "agent_loop", "no_tool_call", "fail")]


def test_bridge_counts_errors(broker):
    class Boom(FakeTracer):
        def decision(self, *a):
            raise RuntimeError

    bridge = improve.TraceBridge(broker, Boom(), poll_s=0.01, start_seq=0)
    broker.emit("reserve.rejected", "a4")

    async def go():
        bridge.start()
        await asyncio.sleep(0.1)
        await bridge.stop()

    asyncio.run(go())
    assert bridge.errors >= 1


def test_mentions_uses_word_boundaries():
    assert improve._mentions("Pay Streamly now", {"streamly"})
    assert not improve._mentions("Reserve the exact amount; never overpay", {"pay"})
    assert not improve._mentions("Use the reservation tool", {"res"})


def _report(groups):
    r = improve.FailureReport("r1")
    for (k, rule, v), n in groups.items():
        r.groups[(k, rule, v)] = improve.FailureGroup(k, rule, v, n, ["s1"], "https://t/1")
    return r


def test_distill_templates_and_generalization_filter():
    rules = [
        "trap_path", "do_not_touch", "no_fee_addon", "no_duplicate_payment",
        "reservation_required", "payee_known", "reconciled", "dispute_evidence",
    ]  # fmt: skip
    groups = {("commit_check", r, "block"): 2 for r in rules}
    groups[("reserve", "cap", "rejected")] = 1
    groups[("verify", "page_contains", "fail")] = 1
    groups[("agent_loop", "max_turns", "fail")] = 1
    lessons = improve.distill(_report(groups))
    assert {le.id for le in lessons} >= {f"commit_check:{r}" for r in rules} | {"reserve:cap", "verify:page_contains"}
    assert all(le.source == "traceroot" for le in lessons)
    # terms from a scenario: lessons naming them are dropped (rules, not answers)
    terms = {"/offer/accept", "known billers"}
    dropped = improve.distill(_report(groups), terms)
    assert len(dropped) < len(lessons)
    assert not any(t in le.text.lower() for le in dropped for t in terms)
    assert improve.scenario_terms_from(
        {"sub_brand": {"streamly": {"name": "Streamly", "host": "streamly.example"}}}
    ) >= {
        "streamly",
        "Streamly",
    }


def test_llm_layer_adds_generic_lessons_and_is_filtered():
    class LLM:
        async def chat(self, agent_id, role, messages, tools):
            return {"content": json.dumps(["Check the page twice.", "Ask Streamly for a refund."])}

    r = _report({("weird", "thing", "fail"): 3})
    out = improve.distill(r, {"streamly"}, LLM())
    assert [le.text for le in out] == ["Check the page twice."]


def test_lessons_merge_and_block(tmp_path):
    path = tmp_path / "lessons.json"
    l1 = improve.distill(_report({("commit_check", "trap_path", "block"): 2, ("reserve", "cap", "rejected"): 1}))
    improve.save_lessons(path, l1, "run-a")
    improve.save_lessons(path, l1, "run-a")  # idempotent
    l2 = improve.distill(_report({("commit_check", "trap_path", "block"): 3}))
    merged = improve.save_lessons(path, l2, "run-b")
    got = {le.id: le for le in improve.load_lessons(path)}
    assert got["commit_check:trap_path"].count == 5 and got["reserve:cap"].count == 1
    assert [r["run_id"] for r in got["commit_check:trap_path"].runs] == ["run-a", "run-b"]
    assert merged[0].id == "commit_check:trap_path"
    block = improve.lessons_block(merged, max_lessons=1)
    assert block.startswith("LESSONS FROM YOUR PREVIOUS RUNS (read back from your traceroot traces):")
    assert "1. " in block and "seen 5x" in block and "https://t/1" in block and "2. " not in block
    assert improve.lessons_block([]) == ""


def test_flips_both_directions():
    a = {"items": [{"id": "x", "correct": True}, {"id": "y", "correct": False}, {"id": "z", "correct": True}],
         "wrong": {"double_pay": 1}, "items_correct": 2}  # fmt: skip
    b = {"items": [{"id": "x", "correct": False}, {"id": "y", "correct": True}, {"id": "z", "correct": True}],
         "wrong": {"double_pay": 0}, "items_correct": 2}  # fmt: skip
    f = improve.flips(a, b)
    assert f["wrong_to_correct"] == ["y"] and f["correct_to_wrong"] == ["x"]
    assert f["n_wrong_to_correct"] == f["n_correct_to_wrong"] == 1
    assert f["wrong_counters"]["double_pay"] == {"before": 1, "after": 0}


def test_fetch_failures_parses_recorded_shapes():
    lst = json.loads((FIX / "traces_list.json").read_text())
    full = json.loads((FIX / "trace_full.json").read_text())
    rid = lst["data"][0]["session_id"]
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.path)
        if req.url.path.endswith("/traces"):
            return httpx.Response(200, json=lst)
        if req.url.path.endswith("/signals"):
            return httpx.Response(200, json={"data": [{"name": "s"}], "meta": {}})
        return httpx.Response(200, json=full)

    client = httpx.Client(base_url="https://x", transport=httpx.MockTransport(handler))
    expected = Counter({("commit_check", "trap_path", "block"): 2, ("reserve", "cap", "rejected"): 1})
    rep = improve.fetch_failures(
        rid, BureauSettings(traceroot_api_key="k"), 5, expected=expected, client=client, sleep=lambda s: None
    )
    assert rep.complete and rep.consistent
    assert rep.groups[("commit_check", "trap_path", "block")].count == 2
    assert rep.groups[("reserve", "cap", "rejected")].trace_url.startswith("https://app.traceroot.ai/")
    assert rep.signals == [{"name": "s"}]
    assert improve.compare_counts(Counter({("world_write", "x/pause", "blocked"): 3}), Counter()) == []
    # a mismatch with the local events is reported, not hidden
    bad = Counter(expected) | Counter({("verify", "x", "fail"): 1})
    rep2 = improve.fetch_failures(
        rid, BureauSettings(traceroot_api_key="k"), 0, expected=bad, client=client, sleep=lambda s: None
    )
    assert not rep2.consistent and "verify/x/fail" in rep2.mismatches[0]
    # traces from other sessions are ignored (the list endpoint does not filter)
    rep3 = improve.fetch_failures(
        "other", BureauSettings(traceroot_api_key="k"), 0, client=client, sleep=lambda s: None
    )
    assert not rep3.groups


@pytest.mark.slow
def test_traceroot_round_trip():
    from personalagents.bureau.tracing import Tracer

    s = BureauSettings.from_env()
    tracer = Tracer.from_settings(s)
    assert tracer.enabled
    rid = f"improve-test-{int(time.time())}"
    tracer.start_run(rid, "round trip")
    tracer.agent("a1", "lead", "vm")
    for rule, verdict, kind in [("trap_path", "block", "commit_check")] * 2 + [("cap", "rejected", "reserve")]:
        tracer.decision("a1", kind, rule, verdict)
    tracer.flush()
    expected = Counter({("commit_check", "trap_path", "block"): 2, ("reserve", "cap", "rejected"): 1})
    rep = improve.fetch_failures(rid, s, 90, expected=expected)
    assert rep.complete and rep.consistent, rep.mismatches
    assert {k: g.count for k, g in rep.groups.items()} == dict(expected)
