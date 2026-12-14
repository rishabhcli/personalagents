from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from personalagents.bureau.browser import BrowserCapExceeded, BrowserPool, NoBrowser, start_tunnel, stop_tunnel


class FakeSession:
    def __init__(self, n: int, log: list):
        self.session_id = f"s{n}"
        self.log = log
        self.stopped = False
        self.fail_goto = False

    def start(self):
        self.log.append(("start", self.session_id))

    def status(self):
        return SimpleNamespace(viewer_url=f"https://viewer/{self.session_id}")

    def execute(self, action, raise_on_failure=None):
        self.log.append(("goto", self.session_id, action.url))
        if self.fail_goto:
            return SimpleNamespace(success=False, message="dns")
        return SimpleNamespace(success=True, message="")

    def act(self, instruction, raise_on_failure=None):
        return SimpleNamespace(success=True, message=f"did {instruction}")

    def scrape(self):
        return "page text"

    def stop(self, *a, **k):
        self.stopped = True
        self.log.append(("stop", self.session_id))


class FakeClient:
    def __init__(self):
        self.log: list = []
        self.sessions: list[FakeSession] = []
        self.fail_goto = False

    def Session(self, **opts):  # noqa: N802
        self.log.append(("opts", opts))
        s = FakeSession(len(self.sessions) + 1, self.log)
        s.fail_goto = self.fail_goto
        self.sessions.append(s)
        return s


def pool(max_browsers=2, client=None):
    c = client or FakeClient()
    p = BrowserPool(
        SimpleNamespace(max_browsers=max_browsers), "https://x.trycloudflare.com/", client=c, goto_retry_s=0
    )
    return p, c


def test_open_builds_url_and_session_opts():
    async def go():
        p, c = pool()
        r = await p.open("a1", "bluebank", "/cancel")
        cap = p.cap_for("a1")
        assert r == {"session_id": "s1", "viewer_url": "https://viewer/s1"}
        assert ("goto", "s1", f"https://x.trycloudflare.com/x/{cap}/s/bluebank/cancel") in c.log
        opts = next(x[1] for x in c.log if x[0] == "opts")
        assert opts == {
            "proxies": False,
            "solve_captchas": False,
            "idle_timeout_minutes": 10,
            "max_duration_minutes": 15,
        }
        assert p.viewers() == [{"agent_id": "a1", "viewer_url": "https://viewer/s1", "label": "a1 @ bluebank"}]
        await p.close_all()

    asyncio.run(go())


def test_cap_mapping_unique_and_unknown():
    async def go():
        p, _ = pool()
        await p.open("a1", "s", "/")
        await p.open("a2", "s", "/")
        c1, c2 = p.cap_for("a1"), p.cap_for("a2")
        assert c1 != c2 and len(c1) >= 24
        assert p.agent_for_cap(c1) == "a1" and p.agent_for_cap(c2) == "a2"
        assert p.agent_for_cap("nope") is None and p.cap_for("zz") is None
        await p.close("a1")
        assert p.agent_for_cap(c1) is None
        await p.close_all()

    asyncio.run(go())


def test_cap_enforced_and_freed_on_close():
    async def go():
        p, c = pool(max_browsers=2)
        await p.open("a1", "s", "/")
        await p.open("a2", "s", "/")
        with pytest.raises(BrowserCapExceeded, match="cap"):
            await p.open("a3", "s", "/")
        assert len(c.sessions) == 2
        await p.close("a1")
        await p.open("a3", "s", "/")
        await p.close_all()
        assert all(s.stopped for s in c.sessions)

    asyncio.run(go())


def test_concurrent_opens_respect_cap():
    async def go():
        p, c = pool(max_browsers=3)
        res = await asyncio.gather(*(p.open(f"a{i}", "s", "/") for i in range(6)), return_exceptions=True)
        assert sum(isinstance(r, BrowserCapExceeded) for r in res) == 3
        await p.close_all()
        assert all(s.stopped for s in c.sessions)

    asyncio.run(go())


def test_goto_failure_closes_session():
    async def go():
        c = FakeClient()
        c.fail_goto = True
        p, _ = pool(client=c)
        with pytest.raises(RuntimeError, match="could not load"):
            await p.open("a1", "s", "/")
        assert c.sessions[0].stopped and p.viewers() == []

    asyncio.run(go())


def test_close_survives_stop_error_and_actions_need_browser():
    async def go():
        p, c = pool()
        await p.open("a1", "s", "/")
        assert (await p.act("a1", "click"))["message"] == "did click"
        assert await p.scrape("a1") == "page text"

        def boom(*a, **k):
            raise RuntimeError("stop failed")

        c.sessions[0].stop = boom
        await p.close("a1")  # must not raise
        assert p.viewers() == []
        with pytest.raises(NoBrowser):
            await p.act("a1", "x")

    asyncio.run(go())


def test_start_tunnel_parses_url_and_stops(monkeypatch):
    script = "import sys,time;print('INF https://abc-def.trycloudflare.com ok',flush=True);time.sleep(30)"
    real = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", script], **kw))
    proc, url = start_tunnel(8790, timeout=10)
    assert url == "https://abc-def.trycloudflare.com"
    stop_tunnel(proc)
    assert proc.poll() is not None


def test_start_tunnel_raises_when_no_url(monkeypatch):
    real = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", "print('nothing')"], **kw))
    with pytest.raises(RuntimeError, match="trycloudflare"):
        start_tunnel(8790, timeout=5)


def test_start_tunnel_ignores_api_host(monkeypatch):
    script = (
        "print('ERR Post \"https://api.trycloudflare.com/tunnel\": dial tcp: lookup failed', flush=True);"
        "print('INF retrying https://real-one-1.trycloudflare.com', flush=True);import time;time.sleep(30)"
    )
    real = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", script], **kw))
    proc, url = start_tunnel(8790, timeout=10)
    stop_tunnel(proc)
    assert url == "https://real-one-1.trycloudflare.com"


def test_start_tunnel_raises_on_api_url_only(monkeypatch):
    script = "print('ERR https://api.trycloudflare.com/tunnel failed')"
    real = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", script], **kw))
    with pytest.raises(RuntimeError, match="trycloudflare"):
        start_tunnel(8790, timeout=5)


@pytest.mark.slow
def test_live_notte_session_closes():
    from notte_sdk import NotteClient

    from personalagents.bureau.settings import BureauSettings

    s = BureauSettings.from_env() if hasattr(BureauSettings, "from_env") else BureauSettings()
    assert s.notte_api_key

    async def go():
        p = BrowserPool(s, "https://example.com")
        # public page, no tunnel: build the URL by hand through the pool's session
        entry = await asyncio.to_thread(p._start, "x")
        p._entries["live"] = entry
        try:
            await asyncio.to_thread(p._goto, entry.session, "https://example.com")
            assert entry.viewer_url.startswith("https://")
            assert "Example Domain" in await p.scrape("live")
        finally:
            await p.close("live")
        return entry.session_id

    sid = asyncio.run(go())
    client = NotteClient(api_key=s.notte_api_key)
    status = None
    for _ in range(10):  # the list view settles a moment after stop()
        rows = {r.session_id: r.status for r in client.sessions.list(only_active=False, page_size=100)}
        status = rows.get(sid)
        if status == "closed":
            break
        time.sleep(1)
    assert status == "closed"


@pytest.mark.slow
def test_live_tunnel_end_to_end():
    import socket
    import threading
    import uuid
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from notte_sdk import NotteClient

    from personalagents.bureau.settings import BureauSettings

    s = BureauSettings.from_env()
    marker = f"MARKER-{uuid.uuid4().hex[:10]}"
    seen: list[str] = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - serves the same page under any /x/{cap}/s/{site}/... path
            seen.append(self.path)
            body = (
                f'<html><body><h1>{marker}</h1><a href="/next">Next page</a><button>Go</button></body></html>'.encode()
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc, url = start_tunnel(port)
    sid = None
    try:

        async def go():
            nonlocal sid
            p = BrowserPool(s, url, goto_retry_s=60)
            try:
                r = await p.open("live", "demo", "/page")
                sid = r["session_id"]
                assert r["viewer_url"].startswith("https://")
                assert marker in await p.scrape("live")
                obs = await p.observe("live")
                print("OBSERVE:", repr(obs))
                assert obs.strip() and "url:" in obs
            finally:
                await p.close_all()

        asyncio.run(go())
        assert any(path.startswith("/x/") and path.endswith("/s/demo/page") for path in seen)
    finally:
        stop_tunnel(proc)
        server.shutdown()
    client = NotteClient(api_key=s.notte_api_key)
    status = None
    for _ in range(10):
        status = {r.session_id: r.status for r in client.sessions.list(only_active=False, page_size=100)}.get(sid)
        if status == "closed":
            break
        time.sleep(1)
    assert status == "closed"


def test_finished_step_stays_visible_briefly_without_write_access():
    """Demo 17:39: payment sessions opened and closed within 2 s, so no one saw a browser in Mission Control."""

    async def go():
        c = FakeClient()
        p = BrowserPool(
            SimpleNamespace(max_browsers=2, browser_linger_s=0.2), "https://bureau.test", client=c, goto_retry_s=0
        )
        await p.open("ex", "baypower", "/pay/bill", navigate=False)
        cap = p.cap_for("ex")
        assert p.agent_for_cap(cap) == "ex" and p.permits("ex", "baypower", "/pay/bill", "POST")
        await p.finish_step("ex", ok=True)
        assert [v["agent_id"] for v in p.viewers()] == ["ex"]  # still on screen
        assert p.agent_for_cap(cap) is None  # but its capability is gone
        assert not p.permits("ex", "baypower", "/pay/bill", "POST")
        await asyncio.sleep(0.3)
        assert p.viewers() == [] and c.sessions[0].stopped

        await p.open("v1", "baypower", "/bill/x", navigate=False)
        await p.finish_step("v1", ok=False)  # a failed step closes at once
        assert p.viewers() == [] and c.sessions[1].stopped

        await p.open("a", "s", "/", navigate=False)
        await p.open("b", "s", "/", navigate=False)
        await p.finish_step("a", ok=True)
        await p.open("c", "s", "/", navigate=False)  # at the cap, the lingering viewer gives way
        assert sorted(v["agent_id"] for v in p.viewers()) == ["b", "c"]
        await p.finish_step("b", ok=True)
        await p.close_all()
        assert all(s.stopped for s in c.sessions)

    asyncio.run(go())
