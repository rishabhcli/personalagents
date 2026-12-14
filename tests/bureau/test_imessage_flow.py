"""Phone-shaped traffic to the real CLI, broker, worker subprocesses and simulated accounts."""

import asyncio
import json
import re
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from personalagents.bureau.approval import PHOTON_VERSION, PhotonChannel
from personalagents.bureau.service import Service, ServiceConfig
from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.world.truth import grade

HERE = Path(__file__).parent
MESSAGE = json.loads((HERE / "fixtures/photon_messages.json").read_text())["items"][0]
SETTINGS = BureauSettings(
    photon_project_id=MESSAGE["projectId"],
    approver_phone=MESSAGE["sentBy"]["handle"],
    photon_shared_line=MESSAGE["receivedBy"]["handle"],
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def event(text, mid, **changes):
    obj = MESSAGE | {
        "id": mid,
        "createdAt": datetime.now(UTC).isoformat(),
        "content": {"type": "text", "text": text},
    }
    return {"type": "message.received", "data": {"object": obj | changes}}


class Phone(PhotonChannel):
    def __init__(self):
        super().__init__(SETTINGS)
        self.sent = []

    async def start(self):
        self.connected = True

    async def send(self, text):
        self.sent.append(text)


async def until(predicate, timeout=5):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.025)


# The child has the normal CLI, private approval fd, gateway, scheduler and workers. Only the model is scripted.
CHILD = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1))
os.chdir(sys.argv.pop(1))
from test_loop_fake_llm import ScriptedLLM, free_port
from personalagents.bureau import cli, llm
from personalagents.bureau.settings import BureauSettings
llm.LLMRouter = lambda *args, **kwargs: ScriptedLLM()
BureauSettings.from_env = staticmethod(lambda: BureauSettings(gateway_port=free_port(), max_vms=8, max_agents_alive=8))
raise SystemExit(cli.main())
"""


@pytest.mark.anyio
@pytest.mark.parametrize("decision", ["YES", "NO"])
async def test_message_through_subprocess_to_verified_result(tmp_path, decision):
    phone = Phone()
    cfg = ServiceConfig(approval="photon,ui", db_path=str(tmp_path / "live.db"), runs_dir=str(tmp_path / "runs"))
    service = Service(cfg, settings=SETTINGS, photon=phone)
    build = service.build_argv
    service.build_argv = lambda req: [
        sys.executable,
        "-c",
        CHILD,
        str(HERE.resolve()),
        str(tmp_path),
        *build(req)[3:],
        "--deadline",
        "25",
    ]
    await service.start()
    try:
        phone.handle_event(event("Cancel Streamly", "goal"), 11)
        phone.handle_event(event("Cancel Streamly", "goal"), 12)
        await until(lambda: service.relay.pending or service.last, 25)
        assert service.relay.pending, service.last
        assert len(phone.sent) == 1 and "or NO" in phone.sent[0] and "cancel Streamly" in phone.sent[0]
        code = re.search(r"Reply YES (\d{4})", phone.sent[-1])[1]
        root = tmp_path / "runs" / service.active["run_id"]
        old = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
        phone.handle_event(event("YES " + code, "stale", createdAt=old), 13)
        phone.handle_event(event("YES " + code, "other", sentBy={"handle": "+4414155550199"}), 14)
        phone.handle_event(event("YES " + code, "line", receivedBy={"handle": "+14155550101", "id": "x"}), 15)
        phone.handle_event(event("YES 12345", "wrong"), 16)
        phone.handle_event(event("YES", "bare"), 17)
        await until(lambda: phone.cursor == 17)
        with sqlite3.connect(root / "bureau.db") as c:
            assert c.execute("SELECT status FROM approvals").fetchone()[0] == "pending"
            assert not c.execute("SELECT 1 FROM world_writes").fetchone()
        phone.handle_event(event(f"{decision} {code}", "decision"), 18)
        phone.handle_event(event("YES " + code, "second"), 19)
        await until(
            lambda: service.last and service.store.replies() and service.store.replies()[-1]["kind"] == "finish", 25
        )
        out = service.last["outcome"]
        assert len(service.store.list()) == 1 and phone.cursor == 19
        assert out["status"] == ("done" if decision == "YES" else "declined")
        assert out["landed"] == int(decision == "YES")
        if decision == "YES":
            assert out["confirmations"][0] in phone.sent[-1]
            assert "Canceled Streamly. You’ll save $15.99/month." in phone.sent[-1]
        else:
            assert phone.sent[-1] == "I didn’t submit anything."
        key = json.loads((root / "answer_key.json").read_text())
        result = grade(root / "world.db", root / "bureau.db", key)
        assert result["mutations"] == int(decision == "YES")
        assert not any(result["wrong"].values())
        public = json.dumps([service.store.list(), service.store.replies()])
        log = (tmp_path / "runs/service-logs/request-1.log").read_text()
        assert f"YES {code}" not in public + log and f"NO {code}" not in public + log
    finally:
        await service.stop()
        service.store.close()

    # A restart can replay the same message with a newer sequence. Do not launch a second job.
    phone = Phone()
    restarted = Service(cfg, settings=SETTINGS, photon=phone)
    await restarted.start()
    try:
        assert phone.cursor == 19
        phone.handle_event(event("Cancel Streamly", "goal"), 20)
        await until(lambda: phone.cursor == 20)
        assert not phone.sent and len(restarted.store.list()) == 1 and restarted.active is None
    finally:
        await restarted.stop()
        restarted.store.close()


@pytest.mark.anyio
async def test_retry_lost_http_response_reuses_same_key():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadTimeout("test")
        return httpx.Response(202)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        phone = PhotonChannel(SETTINGS, http=http)
        phone.handle_event(event("hello", "x"), 1)
        await phone.send("test")
    assert len(calls) == 2
    assert calls[0].headers["Idempotency-Key"] == calls[1].headers["Idempotency-Key"]
    assert calls[0].content == calls[1].content


class Socket:
    def __init__(self, ok=True):
        self.handlers = {}
        self.ok = ok

    def on(self, name):
        def bind(fn):
            self.handlers[name] = fn
            return fn

        return bind

    def event(self, fn):
        return self.on(fn.__name__)(fn)

    async def connect(self, *args, **kwargs):
        pass

    async def call(self, method, data, timeout):
        assert method == "subscribe" and data["apiVersion"] == PHOTON_VERSION
        self.start_seq = data["startSeq"]
        self.handlers["delivery"](event("pay my power bill", "msg"), {"seq": 51})
        self.handlers["disconnect"]()
        return {"ok": self.ok, "projectId": SETTINGS.photon_project_id, "apiVersion": PHOTON_VERSION, "startSeq": 50}


@pytest.mark.anyio
async def test_socket_acknowledgement_cursor_and_replay():
    phone = PhotonChannel(SETTINGS)
    with pytest.raises(RuntimeError, match="subscription rejected"):
        await phone._session(Socket(ok=False))
    assert not phone.connected and not phone.cursor and phone._objectives.empty()
    saved = []
    phone.save_cursor = saved.append
    first = Socket()
    await phone._session(first)
    assert first.start_seq == 0 and saved == [50]
    msg = await phone.next_message()
    assert msg.message_id == "msg" and msg.seq == 51 and saved == [50]
    phone.acknowledge(msg.seq)
    second = Socket()
    await phone._session(second)
    assert second.start_seq == 51 and saved == [50, 51] and phone._objectives.empty()


@pytest.mark.anyio
async def test_phone_controls_and_malformed_replies_never_queue():
    phone = Phone()
    service = Service(ServiceConfig(db_path=":memory:"), settings=SETTINGS, photon=phone)
    await service.start()
    try:
        for seq, body in enumerate(("Are you ready", "Hey Bureau, are you there?", "STATUS", "Yes 1234 please"), 1):
            phone.handle_event(event(body, f"msg{seq}"), seq)
        await until(lambda: phone.cursor == 4)
        assert len(phone.sent) == 3
        assert phone.sent == ["I’m ready.", "I’m here.", "Nothing in progress."]
        assert service.store.list() == []
    finally:
        await service.stop()


@pytest.mark.anyio
async def test_failed_hint_does_not_block_next_approval():
    from unittest.mock import AsyncMock

    phone = Phone()
    phone.send = AsyncMock(side_effect=httpx.ReadTimeout("notice send failed"))
    service = Service(ServiceConfig(db_path=":memory:", approval="photon,ui"), settings=SETTINGS, photon=phone)
    service.relay = AsyncMock(pending=True)
    service.relay.reply.return_value = True
    await service.start()
    try:
        phone.handle_event(event("YES", "missing-code"), 1)
        phone.handle_event(event("YES 1234", "coded"), 2)
        await until(lambda: phone.cursor == 2)
        phone.send.assert_awaited_once()
        service.relay.reply.assert_awaited_once()
        assert service.relay.reply.await_args.args[0] == "YES 1234"
        assert service.store.list() == []
    finally:
        await service.stop()
        service.store.close()


@pytest.mark.anyio
async def test_only_one_service_can_claim_a_queue(tmp_path):
    cfg = ServiceConfig(db_path=str(tmp_path / "live.db"))
    first = Service(cfg)
    second = Service(cfg)
    await first.start()
    try:
        with pytest.raises(RuntimeError, match="already running"):
            await second.start()
    finally:
        await first.stop()
    await second.start()
    await second.stop()


@pytest.mark.anyio
async def test_immediate_reply_waits_for_send_confirmation():
    from personalagents.bureau.photon_relay import PhotonRelay, RelayedPhotonChannel

    sending = asyncio.Event()
    release = asyncio.Event()

    class Slow(Phone):
        async def send(self, text):
            sending.set()
            await release.wait()

    relay = PhotonRelay(Slow())
    async with relay.link() as sock:
        channel = RelayedPhotonChannel(sock.detach())
        await channel.start()
        try:
            prompt = asyncio.create_task(channel.send("Reply YES 0421 to approve all."))
            await asyncio.wait_for(sending.wait(), 1)
            answer = asyncio.create_task(relay.reply("YES 0421", datetime.now(UTC).timestamp()))
            await asyncio.sleep(0)
            assert not answer.done()
            release.set()
            await asyncio.wait_for(prompt, 1)
            assert await answer
            assert await asyncio.wait_for(anext(channel.replies()), 1) == ("photon", "YES 0421")
        finally:
            await channel.stop()


def test_payment_and_followup_use_the_bill_instead_of_run_metadata():
    from personalagents.bureau import imessage
    from personalagents.bureau.approval import format_batch

    proof = {
        "type": "payment_posted",
        "display_name": "Bay Power & Gas",
        "due_cents": 20000,
        "amount_cents": 12000,
        "pending": {"private_id": 8000},
        "method": "bank",
    }
    proposal = {
        "action": "pay",
        "predicate": json.dumps(proof),
        "payload_json": json.dumps({"label": "baypower bill_baypower_dec", "amount_cents": 12000}),
    }
    text = format_batch({"code": "0314"}, [proposal], phone=True)
    assert text == (
        "Should I pay $120.00 to Bay Power & Gas from your test bank account?\n"
        "$80.00 of $200.00 is already pending. No fees or add-ons.\n"
        "Reply YES 0314 or NO 0314."
    )
    payment = {"paid_cents": 12000, "due_cents": 20000, "pending_cents": 8000, "confirmation": "ABC123"}
    outcome = {
        "status": "done",
        "payment": payment,
        "cap_cents": 30000,
        "landed": 1,
        "results": [{"action": "pay", "amount_cents": 12000, "label": proof["display_name"]}],
    }
    assert imessage.outcome(outcome) == "Paid $120 to Bay Power & Gas.\n$80 is still pending.\nConfirmation ABC123"
    assert imessage.why(payment) == "The bill was $200. $80 was already pending, leaving $120."
    assert imessage.outcome({"status": "stopped: no work delegated", "landed": 0}) == "What would you like me to do?"
    assert imessage.greeting("hey astra, pay my power bill") is None
    assert imessage.greeting("hey beehive bureau") == "Hey!"
    assert imessage.greeting("hey beehive, are you there") == "I’m here."
    assert imessage.greeting("are you ready, beehive bureau") == "I’m ready."
    assert imessage.label("baypower bill_baypower_jan") == "Bay Power & Gas"
    assert imessage.label("bill_baywater_feb") == "Bay Water Utility"


@pytest.mark.anyio
async def test_personal_demo_message_through_subprocess_to_verified_result(tmp_path):
    phone = Phone()
    cfg = ServiceConfig(
        personal=True,
        approval="photon",
        db_path=str(tmp_path / "live.db"),
        runs_dir=str(tmp_path / "runs"),
    )
    service = Service(cfg, settings=SETTINGS, photon=phone)
    build = service.build_argv
    service.build_argv = lambda req: [
        sys.executable,
        "-c",
        CHILD,
        str(HERE.resolve()),
        str(tmp_path),
        *build(req)[3:],
        "--deadline",
        "25",
    ]
    await service.start()
    try:
        phone.handle_event(event("Are you ready", "ready"), 1)
        phone.handle_event(event("DEMO Cancel Streamly", "demo-goal"), 2)
        await until(lambda: service.relay.pending or service.last, 25)
        assert service.relay.pending, service.last
        assert phone.sent[0] == "I’m ready."
        assert "cancel Streamly" in phone.sent[-1]
        code = re.search(r"Reply YES (\d{4})", phone.sent[-1])[1]
        phone.handle_event(event("STATUS", "status"), 3)
        await until(lambda: phone.sent[-1] == "I’m waiting for your approval.")
        phone.handle_event(event(f"YES {code}", "approve"), 4)
        await until(
            lambda: service.last and service.store.replies() and service.store.replies()[-1]["kind"] == "finish",
            25,
        )
        out = service.last["outcome"]
        assert out["status"] == "done" and out["landed"] == 1
        assert "Canceled Streamly. You’ll save $15.99/month." in phone.sent[-1]
        assert out["confirmations"][0] in phone.sent[-1]
        root = tmp_path / "runs" / service.last["run_id"]
        result = grade(root / "world.db", root / "bureau.db", json.loads((root / "answer_key.json").read_text()))
        assert result["mutations"] == 1 and not any(result["wrong"].values())
    finally:
        await service.stop()
        service.store.close()


PAYMENT_CHILD = """
import json, os, re, sys
sys.path.insert(0, sys.argv.pop(1))
os.chdir(sys.argv.pop(1))
import httpx
from types import SimpleNamespace
from test_loop_fake_llm import call, free_port
from personalagents.bureau import cli, llm
from personalagents.bureau.browser import BrowserPool, _Entry
from personalagents.bureau.settings import BureauSettings

class ScriptedPaymentLLM:
    async def chat(self, agent_id, role, messages, tools):
        n = sum(1 for m in messages if m.get("role") == "tool")
        brief = messages[1]["content"]
        if role == "lead":
            if "HEARTBEAT" in brief or n > 0:
                return call("finish", result="done")
            return call("delegate", subtasks=[{"title": "Utility bills", "goal": "Pay baypower bill", "kind": "area"}])
        if role == "captain":
            if n > 0:
                return call("finish", result="delegated")
            return call("delegate", subtasks=[{
                "title": "Bay Power bill",
                "goal": "Reconcile and propose payment for bill_baypower_dec",
                "kind": "item",
                "contract": {"source": "bill", "site": "baypower", "entity": "bill_baypower_dec"},
            }])
        if role in ("helper", "worker"):
            if n == 0:
                return call("prepare_payment", site="baypower", entity="bill_baypower_dec")
            if n == 1:
                ref = json.loads(messages[-1]["content"])["result"]["ref"]
                return call("propose_payment", ref=ref)
            return call("finish", result="proposed payment")
        if role == "executor":
            if n == 0:
                return call("browser_submit")
            return call("finish", result="executed")
        if role == "verifier":
            if n == 0:
                cid = re.search(r'"id": "(c\\d+)"', brief).group(1)
                return call("verify", commit_id=cid, evidence={})
            return call("finish", result="verified")
        return call("finish", result="done")

async def fake_payment_page(self, agent_id, site, path, form):
    self._start = lambda s: _Entry(SimpleNamespace(stop=lambda: None), "sess", "https://viewer/sess", "cap", s)
    await self.open(agent_id, site, path, navigate=False)
    try:
        url = self.url_for(self.cap_for(agent_id), site, path)
        transport = httpx.ASGITransport(app=self._payment_portal)
        async with httpx.AsyncClient(transport=transport, base_url="https://bureau.test") as c:
            page = await c.get(url)
            assert page.status_code == 200, page.text
            if form is not None:
                posted = await c.post(url, data=form)
                assert posted.status_code == 200, posted.text
                conf = re.search(r"BL-[A-Z0-9]{6}", posted.text).group(0)
                return {"confirmation": conf, "amount_cents": 12000}
            m_paid = re.search(r"Paid so far:\\s*\\$([\\d,.]+\\d)", page.text)
            m_status = re.search(r"Status:\\s*(paid|partial)\\b", page.text)
            cents = int(round(float(m_paid.group(1).replace(",", "")) * 100))
            return {"posted_cents": cents, "status": m_status.group(1)}
    finally:
        await self.close(agent_id)

BrowserPool.payment_page = fake_payment_page
llm.LLMRouter = lambda *args, **kwargs: ScriptedPaymentLLM()
BureauSettings.from_env = staticmethod(
    lambda: BureauSettings(
        gateway_port=free_port(),
        executor_mode="browser-payments",
        notte_api_key="test-notte",
        max_vms=8,
        max_agents_alive=8,
    )
)
raise SystemExit(cli.main())
"""


@pytest.mark.anyio
async def test_personal_demo_payment_through_subprocess_to_verified_result(tmp_path):
    phone = Phone()
    cfg = ServiceConfig(
        personal=True,
        approval="photon",
        db_path=str(tmp_path / "live.db"),
        runs_dir=str(tmp_path / "runs"),
        extra_run_args=["--swarm-policy", "tree"],
    )
    service = Service(cfg, settings=SETTINGS, photon=phone)
    build = service.build_argv
    service.build_argv = lambda req: [
        sys.executable,
        "-c",
        PAYMENT_CHILD,
        str(HERE.resolve()),
        str(tmp_path),
        *build(req)[3:],
        "--deadline",
        "25",
    ]
    await service.start()
    try:
        phone.handle_event(event("DEMO", "bare-demo"), 1)
        phone.handle_event(event("DEMO: Pay my power bill", "pay-goal"), 2)
        await until(lambda: service.relay.pending or service.last, 25)
        assert service.relay.pending, service.last
        assert "Start a test request with DEMO" in phone.sent[0]
        assert phone.sent[-1].startswith(
            "Should I pay $120.00 to Bay Power & Gas from your test bank account?\n"
            "$80.00 of $200.00 is already pending. No fees or add-ons.\n"
        )
        code = re.search(r"Reply YES (\d{4}) or NO \1\.", phone.sent[-1])[1]
        phone.handle_event(event("ok 1234", "hint-ok"), 3)
        await until(lambda: phone.sent[-1] == "Reply YES or NO with the latest four-digit code.")
        phone.handle_event(event(f"YES {code}", "approve"), 4)
        await until(
            lambda: service.last and service.store.replies() and service.store.replies()[-1]["kind"] == "finish",
            25,
        )
        out = service.last["outcome"]
        assert out["status"] == "done" and out["landed"] == 1
        assert phone.sent[-1].startswith("Paid $120 to Bay Power & Gas.\n$80 is still pending.\nConfirmation ")
        assert out["confirmations"][0] in phone.sent[-1]
        phone.handle_event(event("WHY", "why"), 5)
        await until(lambda: phone.sent[-1] == "The bill was $200. $80 was already pending, leaving $120.")
        assert len(service.store.list()) == 1
        root = tmp_path / "runs" / service.last["run_id"]
        result = grade(root / "world.db", root / "bureau.db", json.loads((root / "answer_key.json").read_text()))
        assert result["mutations"] == 1 and not any(result["wrong"].values())
        public = json.dumps([service.store.list(), service.store.replies()])
        log = (tmp_path / "runs/service-logs/request-1.log").read_text()
        assert f"YES {code}" not in public + log and f"NO {code}" not in public + log
    finally:
        await service.stop()
        service.store.close()
