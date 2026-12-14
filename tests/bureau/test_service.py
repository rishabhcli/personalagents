import asyncio
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from personalagents.bureau import service as svc
from personalagents.bureau.approval import PhotonChannel

FIX = Path(__file__).parent / "fixtures" / "service"
PHONE = "+14155550123"
STDOUT = (FIX / "run-stdout.txt").read_text()
SETTINGS = SimpleNamespace(approver_phone=PHONE, photon_api_key="k", photon_project_id="p")


def photon_event(text, sender=PHONE):
    return {
        "type": "message.received",
        "data": {
            "object": {
                "sentBy": {"address": sender},
                "space": {"id": "sp1", "kind": "direct"},
                "receivedBy": {"id": "me"},
                "content": {"text": text},
            }
        },
    }


class FakePhoton(PhotonChannel):
    def __init__(self):
        super().__init__(SETTINGS)
        self.sent: list[str] = []

    async def send(self, text):
        self.sent.append(text)

    async def start(self):
        pass

    async def stop(self):
        pass


class FakeEmailClient:
    def __init__(self):
        self.sent: list[tuple] = []
        self.emails: list = []

    def send(self, to, subject, body):
        self.sent.append((to, subject, body))
        return "<m1>"


def make(runner=None, photon=None, email=None, **cfg):
    c = svc.ServiceConfig(db_path=":memory:", **cfg)
    return svc.Service(
        c, settings=SETTINGS, photon=photon, email_client=email, approver_email="kai@example.com", runner=runner
    )


def ok_runner(stdout=STDOUT, rc=1, log=None, gate=None):
    async def run(req, argv, on_run_id):
        if log is not None:
            log.append((req["id"], argv))
        on_run_id("bureau-small-1-20261213-115912")
        if gate is not None:
            await gate.wait()
        return svc.RunResult(rc, stdout)

    return run


def test_mask_sender():
    assert svc.mask_sender("imessage", PHONE) == "***0123"
    assert svc.mask_sender("email", "Kai.Smith@Example.com") == "K***@example.com"
    assert svc.mask_sender("ui", None) == "dashboard"
    assert PHONE[-7:] not in svc.mask_sender("imessage", PHONE)


def test_parse_run_output_fixture():
    p = svc.parse_run_output(STDOUT)
    assert p["run_id"] == "bureau-small-1-20261213-115912"
    assert p["summary"]["status"] == "stopped: deadline"
    assert p["summary"]["landed"] == 0
    o = svc.build_outcome(p, 1)
    assert o["status"] == "stopped: deadline" and o["landed"] == 0 and o["receipt_emailed"] is False
    assert svc.parse_run_output("no summary here") == {"run_id": None, "summary": None}


def test_outcome_line():
    o = {
        "status": "done",
        "landed": 3,
        "savings_cents": 4796,
        "spent_cents": 8200,
        "cap_cents": 30000,
        "receipt_emailed": True,
    }
    assert svc.outcome_line(o) == "Done: 3 chores landed, saves $47.96/mo, spent $82.00 of $300.00 cap, receipt emailed"
    assert svc.outcome_line({"status": "stopped: deadline", "landed": 1}).startswith(
        "Run stopped: deadline: 1 chore landed"
    )


def test_approval_shaped_ignored_others_queued_even_during_run():
    async def go():
        ph = FakePhoton()
        gate = asyncio.Event()
        s = make(ok_runner(gate=gate), photon=ph)
        await s.start()
        for t in ["YES 1234", "no 4821", "  yes, 1234!  ", "cancel my gym membership"]:
            ph.handle_event(photon_event(t))
        ph.handle_event(photon_event("pay the electric bill", sender="+14155559999"))  # not the approver
        await asyncio.sleep(0.2)
        assert [r["text"] for r in s.store.list()] == ["cancel my gym membership"]
        assert s.active and s.active["request_id"] == 1  # running now
        ph.handle_event(photon_event("YES 9999"))
        ph.handle_event(photon_event("also dispute the $40 charge"))  # queued while a run is active
        await asyncio.sleep(0.2)
        texts = {r["text"]: r["status"] for r in s.store.list()}
        assert texts == {"cancel my gym membership": "running", "also dispute the $40 charge": "queued"}
        gate.set()
        await asyncio.sleep(0.3)
        await s.stop()

    asyncio.run(go())


def test_runs_are_sequential_and_outcome_stored():
    async def go():
        log: list = []
        order: list = []
        s = make(ok_runner(log=log), size="stage", sandbox="smol", lessons="runs/lessons.json")

        orig = s.run_one

        async def traced(req):
            order.append(("start", req["id"], s.store.count("running")))
            await orig(req)
            order.append(("end", req["id"]))

        s.run_one = traced
        await s.start()
        for t in ["one", "two", "three"]:
            await s.submit("imessage", PHONE, t)
        for _ in range(100):
            await asyncio.sleep(0.05)
            if s.store.count("done") + s.store.count("failed") == 3:
                break
        await s.stop()
        assert [e[1] for e in order if e[0] == "start"] == [1, 2, 3]
        assert order == [("start", 1, 0), ("end", 1), ("start", 2, 0), ("end", 2), ("start", 3, 0), ("end", 3)]
        argv = log[0][1]
        assert "--objective=one" in argv
        assert argv[argv.index("--size") + 1] == "stage" and "smol" in argv and "--lessons" in argv
        r = s.store.get(1)
        assert r["run_id"] == "bureau-small-1-20261213-115912"
        assert r["status"] == "failed"  # the recorded run stopped at its deadline
        assert r["outcome"]["status"] == "stopped: deadline"

    asyncio.run(go())


def test_done_run_status_and_crashing_runner_does_not_stop_queue():
    done_out = STDOUT.replace("stopped: deadline", "done").replace('"landed": 0', '"landed": 2')

    async def go():
        calls = []

        async def runner(req, argv, cb):
            calls.append(req["id"])
            if req["id"] == 1:
                raise RuntimeError("boom")
            return svc.RunResult(0, done_out)

        s = make(runner)
        await s.start()
        await s.submit("imessage", PHONE, "a")
        await s.submit("imessage", PHONE, "b")
        for _ in range(60):
            await asyncio.sleep(0.05)
            if s.store.count("queued") == 0 and s.active is None:
                break
        await s.stop()
        assert s.store.get(1)["status"] == "failed" and "crashed" in s.store.get(1)["outcome"]["status"]
        assert s.store.get(2)["status"] == "done" and s.store.get(2)["outcome"]["landed"] == 2
        assert s.last["request_id"] == 2

    asyncio.run(go())


def test_phone_only_sends_the_result_and_keeps_run_details_internal():
    async def go():
        ph = FakePhoton()
        s = make(ok_runner(), photon=ph, public_url="https://bureau.example.org/")
        await s.start()
        ph.handle_event(photon_event("cancel streaming"))
        await asyncio.sleep(0.4)
        await s.stop()
        assert ph.sent == ["I ran out of time before I could confirm the result."]
        req = s.store.get(1)
        assert req["run_id"] == "bureau-small-1-20261213-115912"
        assert req["replies"] == 1 and s.store.replies()[0]["kind"] == "finish"
        assert not await s._reply(req, "finish", "duplicate")
        # Keep the independent store limit as a backstop for any future reply kinds.
        for _ in range(svc.MAX_REPLIES - 1):
            assert s.store.bump_replies(1) > 0
        assert not await s._reply(req, "extra", "spam")
        assert len(ph.sent) == 1

    asyncio.run(go())


def test_second_request_waits_without_queue_texts():
    async def go():
        ph = FakePhoton()
        gate = asyncio.Event()
        s = make(ok_runner(gate=gate), photon=ph)
        await s.start()
        ph.handle_event(photon_event("first"))
        await asyncio.sleep(0.1)
        ph.handle_event(photon_event("second"))
        await asyncio.sleep(0.1)
        assert not ph.sent and s.store.get(2)["status"] == "queued"
        gate.set()
        await asyncio.sleep(0.2)
        await s.stop()

    asyncio.run(go())


def test_only_imessage_can_enqueue_and_replies_stay_out_of_the_feed():
    async def go():
        ph = FakePhoton()
        em = FakeEmailClient()
        s = make(ok_runner(), photon=ph, email=em, approval="photon,ui")
        assert s.cfg.approval == "photon"
        for channel in ("ui", "email", "replay"):
            assert await s.submit(channel, None, "from another channel") is None
        assert not s.store.list() and not ph.sent and not em.sent
        req = await s.submit("imessage", PHONE, "check bills")
        it = s.sse_iter(heartbeat_s=0.01)
        snap = json.loads((await it.__anext__())[6:])
        assert "replies" not in snap and "sender" not in snap["requests"][0]
        assert await s._reply(req, "finish", "personal message")
        assert (await it.__anext__()).startswith(": ping")
        await it.aclose()
        assert ph.sent == ["personal message"] and not em.sent
        assert "personal message" not in json.dumps(s.history())
        assert s.store.replies()[0]["text"] == "personal message"

    asyncio.run(go())


def test_retired_dashboard_queue_cannot_launch_work_after_restart():
    async def go():
        s = make(runner=lambda *args: pytest.fail("ran a legacy dashboard request"))
        req = s.store.add("ui", "dashboard", "old request", 1)
        await s.run_one(req)
        assert s.store.get(req["id"])["status"] == "failed"
        assert not s.active and not s.replies_sent

    asyncio.run(go())


def test_sse_snapshot_then_events_on_status_change():
    async def go():
        s = make(ok_runner())
        await s.start()
        it = s.sse_iter(heartbeat_s=5)
        first = json.loads((await it.__anext__())[6:])
        assert first["type"] == "snapshot" and first["requests"] == []
        await s.submit("imessage", PHONE, "do the thing")
        seen = []
        for _ in range(12):
            ev = json.loads((await asyncio.wait_for(it.__anext__(), 2))[6:])
            seen.append((ev["type"], (ev.get("request") or {}).get("status")))
            if seen[-1] == ("request", "failed"):
                break
        await it.aclose()
        await s.stop()
        assert ("request", "queued") in seen and ("request", "running") in seen and ("request", "failed") in seen
        assert (
            seen.index(("request", "queued")) < seen.index(("request", "running")) < seen.index(("request", "failed"))
        )

    asyncio.run(go())


def test_sse_heartbeat():
    async def go():
        s = make(ok_runner())
        it = s.sse_iter(heartbeat_s=0.05)
        await it.__anext__()
        assert (await it.__anext__()).startswith(": ping")
        await it.aclose()

    asyncio.run(go())


def test_http_api_and_page(tmp_path):
    blocked = asyncio.Event()  # never set: the run stays "running" so the test sees queued/running states

    async def hang(req, argv, cb):
        await blocked.wait()

    s = svc.Service(svc.ServiceConfig(db_path=str(tmp_path / "service.db")), runner=hang)
    with TestClient(svc.create_app(s), base_url="http://localhost:8800") as c:
        page = c.get("/")
        assert page.status_code == 200
        assert "<title>Beehive Bureau Live</title>" in page.text and "/api/events" in page.text
        assert "http://" not in page.text.replace("http://127.0.0.1:8790/", "").replace("http://www.w3.org", "")
        assert c.post("/api/requests", json={"text": "cancel unused subscriptions"}).status_code == 405
        assert not s.store.list()
        c.portal.call(s.submit, "imessage", PHONE, "cancel unused subscriptions")
        c.portal.call(s.submit, "imessage", PHONE, "pay rent")
        feed = c.get("/api/requests").json()
        assert [x["text"] for x in feed["requests"]] == ["pay rent", "cancel unused subscriptions"]  # newest first
        assert feed["requests"][0]["channel"] == "imessage"
        assert c.get("/api/status").json()["gateway_url"].endswith(":8790/")
    # persisted; a restart marks the interrupted run failed instead of leaving it running
    con = sqlite3.connect(tmp_path / "service.db")
    assert con.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 2
    con.close()
    s2 = svc.Service(svc.ServiceConfig(db_path=str(tmp_path / "service.db")), runner=hang)
    assert s2.store.fail_stale_running() <= 1
    assert s2.store.count("running") == 0


def test_no_full_sender_stored(tmp_path):
    async def go():
        ph = FakePhoton()
        s = svc.Service(
            svc.ServiceConfig(db_path=str(tmp_path / "s.db")), settings=SETTINGS, photon=ph, runner=ok_runner()
        )
        await s.submit("imessage", PHONE, "hello")
        await s.submit("email", "kai@example.com", "hi", external_id="x")
        s.store.close()

    asyncio.run(go())
    blob = (tmp_path / "s.db").read_bytes()
    assert PHONE.encode() not in blob and b"kai@example.com" not in blob


@pytest.mark.parametrize(
    "text,expected", [("YES 1234", True), ("no 12", True), ("yes please", False), ("cancel 3 things", False)]
)
def test_is_approval_shaped(text, expected):
    assert svc.is_approval_shaped(text) is expected


def test_post_csrf_guards(tmp_path):
    async def hang(req, argv, cb):
        await asyncio.Event().wait()

    s = svc.Service(
        svc.ServiceConfig(db_path=str(tmp_path / "c.db"), public_url="https://bureau.example.org/"), runner=hang
    )
    with TestClient(svc.create_app(s), base_url="http://localhost:8800") as c:
        body = json.dumps({"text": "x"})
        for headers in (
            {"Content-Type": "text/plain"},
            {"Origin": "https://evil.example"},
            {"Origin": "http://localhost:8800"},
            {"Origin": "https://bureau.example.org"},
        ):
            assert c.post("/api/requests", content=body, headers=headers).status_code == 405
        assert not s.store.list()


def test_loops_survive_exceptions():
    async def go():
        ph = FakePhoton()
        s = make(ok_runner(), photon=ph, email=FakeEmailClient())
        s.loop_retry_s = 0.01
        n = {"c": 0}
        real_submit = s.submit

        async def flaky(channel, sender, text, external_id=None):
            n["c"] += 1
            if n["c"] == 1:
                raise RuntimeError("boom")
            return await real_submit(channel, sender, text, external_id)

        s.submit = flaky
        await s.start()
        ph.handle_event(photon_event("first (lost to the error)"))
        await asyncio.sleep(0.1)
        ph.handle_event(photon_event("second"))
        await asyncio.sleep(0.3)
        assert [r["text"] for r in s.store.list()] == ["second"]
        assert not any(t.done() for t in s._tasks)
        await s.stop()

    asyncio.run(go())


def test_dash_objective_is_one_argv_token():
    s = make()
    argv = s.build_argv({"id": 1, "text": "--help me cancel"})
    assert "--objective=--help me cancel" in argv and "--help me cancel" not in argv


def test_crash_keeps_announced_run_id():
    async def go():
        async def runner(req, argv, cb):
            cb("bureau-small-1-20261213-115912")
            raise RuntimeError("boom")

        s = make(runner)
        await s.start()
        await s.submit("imessage", PHONE, "a")
        for _ in range(40):
            await asyncio.sleep(0.05)
            if s.active is None and s.store.count("failed"):
                break
        await s.stop()
        assert s.store.get(1)["run_id"] == "bureau-small-1-20261213-115912"

    asyncio.run(go())


MEMBER = "+12025550196"


class MemberPhoton(PhotonChannel):
    def __init__(self):
        super().__init__(SimpleNamespace(approver_phone=PHONE, member_phones=MEMBER, photon_project_id="p"))
        self.sent: list[tuple[str | None, str]] = []

    async def send(self, text, to=None):
        self.sent.append((to, text))

    async def start(self):
        pass

    async def stop(self):
        pass


def test_member_phone_reaches_the_hive_gets_its_own_reply_and_cannot_approve():
    async def go():
        ph = MemberPhoton()
        s = make(ok_runner(), photon=ph)
        await s.start()
        ph.handle_event(photon_event("YES 1234", sender=MEMBER))
        ph.handle_event(photon_event("cancel streaming", sender=MEMBER))
        await asyncio.sleep(0.4)
        await s.stop()
        assert [r["text"] for r in s.store.list()] == ["cancel streaming"]
        assert ph.sent == [(MEMBER, "I ran out of time before I could confirm the result.")]

    asyncio.run(go())


def test_subprocess_runner_inherits_settings_executor_mode(monkeypatch):
    monkeypatch.delenv("BUREAU_EXECUTOR_MODE", raising=False)
    captured: dict[str, str | None] = {}

    class FakeProc:
        returncode = 0
        stdout = None

    async def fake_exec(*argv, **kwargs):
        captured["mode"] = kwargs["env"].get("BUREAU_EXECUTOR_MODE")
        return FakeProc()

    async def fake_read(proc, runs_dir, rid, cb):
        return svc.RunResult(0, "")

    monkeypatch.setattr(svc.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(svc, "_read_run", fake_read)

    async def go():
        s = svc.Service(
            svc.ServiceConfig(db_path=":memory:"),
            settings=SimpleNamespace(executor_mode="browser-payments"),
        )
        res = await s.runner({"id": 1}, ["python", "-V"], lambda _: None)
        assert res.returncode == 0
        assert captured["mode"] == "browser-payments"

    asyncio.run(go())


def test_demo_prefix_outside_personal_mode_runs_the_chore_not_the_word():
    """17:13: a bare "DEMO" became a run's objective, started 18 agents and replied with a failure."""

    async def go():
        ph = FakePhoton()
        s = make(ok_runner(), photon=ph)
        assert await s.submit("imessage", PHONE, "DEMO") is None
        assert not s.store.list()
        assert ph.sent and "Pay my power bill" in ph.sent[-1]
        req = await s.submit("imessage", PHONE, "DEMO Pay my power bill")
        assert req is not None and s.store.list()[0]["text"] == "Pay my power bill"

    asyncio.run(go())
