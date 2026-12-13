"""SmolSandbox boots real microVMs (marked slow): run with ``uv run pytest tests/bureau/test_smol_sandbox.py -m slow``.

A stub gateway implements just enough of the pinned API to drive vm_agent. Every test deletes its VMs, even on failure.
"""

import asyncio
import json
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.smol_sandbox import Interceptor, SandboxFull, SmolSandbox

PREFIX = "bt8-"
TRY_EXAMPLE = (
    "import urllib.request\n"
    "try:\n"
    "    urllib.request.urlopen('http://example.com', timeout=5); print('REACHED')\n"
    "except Exception as e:\n"
    "    print('BLOCKED', type(e).__name__)\n"
)


class StubGateway:
    """First /v1/agent/next -> an assignment; /v1/llm -> python tool call, then finish; later /next -> wait."""

    def __init__(self, sandbox_ref):
        self.sandbox_ref = sandbox_ref  # callable returning the SmolSandbox (identity_for_port)
        self.seen: dict[str, str | None] = {}  # bearer token -> identity the interceptor stamped
        self.finished: dict[str, dict] = {}
        self.tool_results: dict[str, str] = {}
        self._llm_calls: dict[str, int] = {}
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                tok = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
                outer.seen[tok] = outer.sandbox_ref().identity_for_port(self.client_address[1])
                payload = outer.handle(self.path, tok, body)
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def handle(self, path, tok, body):
        if path == "/v1/agent/next":
            if tok in self._llm_calls:
                return {"wait": 1}
            self._llm_calls[tok] = 0
            return {
                "assignment": {
                    "agent_id": tok,
                    "role": "helper",
                    "system": "s",
                    "brief": "b",
                    "tools": [],
                    "max_turns": 5,
                }
            }
        if path == "/v1/llm":
            msgs = body["messages"]
            if msgs and msgs[-1]["role"] == "tool":
                self.tool_results[tok] = msgs[-1]["content"]
                call = {"id": "2", "type": "function", "function": {"name": "finish", "arguments": "{}"}}
            else:
                args = json.dumps({"code": TRY_EXAMPLE})
                call = {"id": "1", "type": "function", "function": {"name": "python", "arguments": args}}
            return {"message": {"role": "assistant", "content": None, "tool_calls": [call]}, "injected": []}
        if path == "/v1/finish":
            self.finished[tok] = body["result"]
        return {"ok": True}

    def close(self):
        self.srv.shutdown()


def _vms() -> list[str]:
    out = subprocess.run(["smolvm", "machine", "ls"], capture_output=True, text=True).stdout
    return [w for w in out.split() if w.startswith(PREFIX)]


def _cleanup():
    for name in _vms():
        subprocess.run(["smolvm", "machine", "delete", "--name", name, "--force", "--cascade"], capture_output=True)


def _make(tmp_path, **kw):
    box = {}
    gw = StubGateway(lambda: box["sb"])
    sb = SmolSandbox(
        BureauSettings.from_env(**kw), tmp_path, prefix=PREFIX, interceptor_port=8791, reap_interval_s=None
    )
    box["sb"] = sb
    return sb, gw


async def _until(cond, timeout=90.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        await asyncio.sleep(0.5)
    return False


@pytest.fixture(autouse=True)
def _clean():
    _cleanup()
    yield
    _cleanup()


def test_identity_for_port_unknown_is_none():
    assert Interceptor().identity_for_port(1) is None


@pytest.mark.slow
def test_vm_agent_reaches_gateway_only(tmp_path):
    async def go():
        sb, gw = _make(tmp_path)
        try:
            vm = await sb.spawn("a1", "tok-a1", f"http://127.0.0.1:{gw.port}")
            assert vm == f"{PREFIX}a1"
            assert await _until(lambda: "tok-a1" in gw.finished), "agent never finished via the gateway"
            assert gw.seen["tok-a1"] == "a1"  # reached the gateway, identified by the interceptor
            assert "BLOCKED" in gw.tool_results["tok-a1"] and "REACHED" not in gw.tool_results["tok-a1"]
            await sb.kill("a1")
        finally:
            await sb.shutdown()
            gw.close()
        return (tmp_path / "egress" / "a1.log").read_text()

    log = asyncio.run(go())
    assert "example.com" in log, log  # the denial appears in the copied log


@pytest.mark.slow
def test_spawn_10_agents_10_vms(tmp_path):
    async def go():
        sb, gw = _make(tmp_path, max_vms=10)
        try:
            ids = [f"a{i}" for i in range(1, 11)]
            names = await asyncio.gather(*(sb.spawn(a, f"tok-{a}", f"http://127.0.0.1:{gw.port}") for a in ids))
            with pytest.raises(SandboxFull):
                await sb.spawn("a11", "tok-a11", f"http://127.0.0.1:{gw.port}")
            assert sb.alive() == 10
            assert await _until(lambda: all(f"tok-{a}" in gw.finished for a in ids)), gw.seen
            listed = [n for n in _vms() if n != f"{PREFIX}base"]
            assert sorted(listed) == sorted(names) == sorted(f"{PREFIX}{a}" for a in ids)  # ls == agents.vm
            assert {gw.seen[f"tok-{a}"] for a in ids} == set(ids)  # gateway auth agrees, one identity each
            assert all(gw.seen[f"tok-{a}"] == a for a in ids)
        finally:
            await sb.shutdown()
            gw.close()

    asyncio.run(go())
    assert _vms() == []


@pytest.mark.slow
def test_kill_deletes_vm(tmp_path):
    async def go():
        sb, gw = _make(tmp_path)
        try:
            name = await sb.spawn("a1", "tok-a1", f"http://127.0.0.1:{gw.port}")
            assert name in _vms() and sb.alive() == 1
            await sb.kill("a1")
            assert name not in _vms() and sb.alive() == 0
            assert (tmp_path / "egress" / "a1.log").exists()
            await sb.kill("a1")  # idempotent
        finally:
            await sb.shutdown()
            gw.close()

    asyncio.run(go())
    assert _vms() == []
