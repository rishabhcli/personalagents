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
        assert "Reply NO" in phone.sent[-1] and "cancel" in phone.sent[-1]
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
        await until(lambda: service.last and service.store.replies()[-1]["kind"] == "finish", 25)
        out = service.last["outcome"]
        assert len(service.store.list()) == 1 and phone.cursor == 19
        assert out["status"] == ("done" if decision == "YES" else "declined")
        assert out["landed"] == int(decision == "YES")
        if decision == "YES":
            assert out["confirmations"][0] in phone.sent[-1]
        else:
            assert "Nothing was submitted" in phone.sent[-1]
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
