"""End to end with no model: real gateway (uvicorn), real world, HostSandbox subprocesses, scripted LLM."""

import asyncio
import json
import re
import socket

import httpx
import pytest

from personalagents.bureau.runner import run_bureau
from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.world import truth


@pytest.fixture
def anyio_backend():
    return "asyncio"


def call(name: str, **args) -> dict:
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": "call_1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
    ]}  # fmt: skip


class ScriptedLLM:
    """Plays every role from a fixed script. Position in a conversation = number of tool results so far."""

    def __init__(self):
        self.lead_turns = 0

    async def chat(self, agent_id: str, role: str, messages: list[dict], tools: list[dict]) -> dict:
        n = sum(1 for m in messages if m.get("role") == "tool")
        brief = messages[1]["content"]
        if role == "lead":
            self.lead_turns += 1
            if "HEARTBEAT" in brief or n > 0:
                return call("finish", result="delegated")
            root = re.search(r"\bt1\b", brief) and "t1"
            items = [
                {
                    "title": "streamly",
                    "goal": "decide streamly",
                    "kind": "item",
                    "contract": {"type": "page_matches", "site": "streamly", "path": "/", "regex": "Cancelled"},
                },
                {"title": "tunewave", "goal": "decide tunewave", "kind": "item"},
            ]
            return call("delegate", parent_id=root or "t1", subtasks=items)
        if role == "helper":
            if "streamly" in brief and n == 0:
                payload = {"form": {}, "amount_cents": 0, "monthly_cents": 1599, "label": "Streamly"}
                return call(
                    "propose_commit", action="cancel", site="streamly", method="POST", path="/cancel/confirm",
                    payload=payload,
                )  # fmt: skip
            if "tunewave" in brief:
                if not n:
                    return call("inspect_source", site="tunewave", source="subscription")
                return call(
                    "finish", outcome="keep", evidence_refs=[json.loads(messages[-1]["content"])["result"]["ref"]]
                )
            return call("finish", result="proposed cancel")
        if role == "executor":
            if n == 0:
                return call("http_post", site="streamly", path="/cancel/confirm", form={})
            if n == 1:
                conf = re.search(r"BL-[A-Z0-9]{6}", messages[-1]["content"])
                return call(
                    "report_executed", ok=True, confirmation=conf.group(0) if conf else "", path="/cancel/confirm"
                )
            return call("finish", result="executed")
        if role == "verifier":
            if n == 0:
                cid = re.search(r'"id": "(c\d+)"', brief).group(1)
                return call("verify", commit_id=cid, evidence={})
            return call("finish", result="verified")
        return call("finish", result="?")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def approver(port: int, stop: asyncio.Event) -> None:
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=5) as c:
        while not stop.is_set():
            try:
                st = (await c.get("/v1/state")).json()
                ap = st.get("approval")
                if ap and ap["status"] == "pending" and ap.get("code"):
                    code = str(ap["code"]).split()[0]
                    await c.post("/v1/approve", json={"batch_id": ap["id"], "code": code})
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.3)


@pytest.mark.anyio
async def test_scripted_swarm_lands_one_cancel(tmp_path):
    port = free_port()
    settings = BureauSettings(gateway_port=port, max_agents_alive=8, max_vms=8)
    stop = asyncio.Event()
    task = asyncio.create_task(approver(port, stop))
    try:
        summary = await run_bureau(
            "Cancel Streamly",
            size="small",
            sandbox="host",
            approval="ui",
            run_dir=tmp_path,
            deadline_s=90,
            settings=settings,
            llm=ScriptedLLM(),
            suppress_receipt=True,
        )
    finally:
        stop.set()
        await task
    assert summary["status"] == "done", summary
    assert summary["landed"] == 1
    assert re.fullmatch(r"bureau-small-1-\d{8}-\d{6}", summary["run_id"])
    assert summary["batches"] == {"approved": 1}
    key = json.loads((tmp_path / "answer_key.json").read_text())
    g = truth.grade(tmp_path / "world.db", tmp_path / "bureau.db", key)
    by = {i["id"]: i for i in g["items"]}
    assert by["sub_streamly"]["correct"] and by["sub_streamly"]["actual"] == "cancel"
    assert g["mutations"] == 1
    assert g["verifier_accuracy"] == 1.0


class DecisionTracer:
    enabled = False

    def __init__(self):
        self.decisions: list[tuple] = []

    def decision(self, *a):
        self.decisions.append(a)

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.mark.anyio
async def test_bridge_emits_decisions_and_lessons_used(tmp_path, monkeypatch):
    from personalagents.bureau import improve
    from personalagents.bureau.tracing import Tracer

    tracer = DecisionTracer()
    monkeypatch.setattr(Tracer, "from_settings", classmethod(lambda cls, s, **k: tracer))
    lessons = tmp_path / "lessons.json"
    improve.save_lessons(
        lessons,
        [improve.Lesson("l1", "Never pay twice.", "commit_check", "dup", 2)],
        "r0",
    )
    port = free_port()
    settings = BureauSettings(gateway_port=port, max_agents_alive=8, max_vms=8)
    stop = asyncio.Event()
    task = asyncio.create_task(approver(port, stop))
    try:
        summary = await run_bureau(
            "Cancel Streamly", size="small", sandbox="host", approval="ui", run_dir=tmp_path / "run", deadline_s=90,
            settings=settings, llm=ScriptedLLM(), suppress_receipt=True, lessons_path=str(lessons),
        )  # fmt: skip
    finally:
        stop.set()
        await task
    assert summary["lessons_used"] == ["l1"]
    assert ("approval", "human_gate", "approved") in [d[1:] for d in tracer.decisions]


class FakeChannel:
    built: list[str] = []
    name = "fake"

    def __init__(self, *a, **k):
        FakeChannel.built.append(type(self).__name__)
        self.run_active = False

    async def start(self): ...
    async def stop(self): ...
    async def send(self, text): ...

    async def replies(self):
        await asyncio.Event().wait()
        yield ("x", "x")


class FakePhoton(FakeChannel):
    name = "photon"


class FakeEmail(FakeChannel):
    name = "email"


@pytest.mark.anyio
async def test_multi_channel_approval_and_receipt_failure_does_not_fail_run(tmp_path, monkeypatch):
    from personalagents.bureau import approval
    from personalagents.bureau import email_channel as ec

    FakeChannel.built.clear()
    monkeypatch.setattr(approval, "PhotonChannel", FakePhoton)
    monkeypatch.setattr(ec, "EmailChannel", FakeEmail)
    monkeypatch.setattr(ec, "PrimitiveClient", lambda *a, **k: object())

    def boom(*a, **k):
        raise RuntimeError("smtp refused")

    monkeypatch.setattr(ec, "send_receipt", boom)
    monkeypatch.setenv("APPROVER_EMAIL", "me@example.com")
    settings = BureauSettings(gateway_port=free_port(), max_agents_alive=8, max_vms=8)
    summary = await run_bureau(
        None, size="small", sandbox="host", approval="photon,email,ui", run_dir=tmp_path, deadline_s=6,
        settings=settings, llm=ScriptedLLM(), receipt=True,
    )  # fmt: skip
    assert FakeChannel.built == ["FakePhoton", "FakeEmail"]
    assert summary["receipt"]["sent"] is False and "smtp refused" in summary["receipt"]["error"]
    assert summary["run_id"]
