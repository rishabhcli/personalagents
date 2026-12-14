"""Notte browser pool for executor agents, plus the cloudflared quick-tunnel helpers.

Each browser gets an unguessable capability string; the gateway's `/x/{cap}/s/{site}/...` proxy checks it
via `agent_for_cap`. Keep viewer URLs and browser capabilities on the host.
"""

from __future__ import annotations

import asyncio
import re
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Any

SESSION_OPTS: dict[str, Any] = {
    "proxies": False,
    "solve_captchas": False,
    "idle_timeout_minutes": 10,
    "max_duration_minutes": 15,
}
GOTO_RETRY_S = 30.0  # a fresh trycloudflare hostname may take a few seconds to resolve on Notte's side


class BrowserCapExceeded(RuntimeError):
    pass


class NoBrowser(KeyError):
    pass


@dataclass
class _Entry:
    session: Any
    session_id: str
    viewer_url: str
    cap: str
    site: str
    path: str = "/"
    expires: float = 0.0


def _default_client(settings: Any) -> Any:
    from notte_sdk import NotteClient

    return NotteClient(api_key=settings.notte_api_key, max_retries=0)  # surface cap errors, never retry POSTs


class BrowserPool:
    def __init__(
        self, settings: Any, public_base_url: str, *, client: Any = None,
        goto_retry_s: float = GOTO_RETRY_S, payment_portal: Any = None,
    ):
        self._payment_portal = payment_portal
        self.settings = settings
        self.public_base_url = public_base_url.rstrip("/")
        self._client = client
        self._goto_retry_s = goto_retry_s
        self._entries: dict[str, _Entry] = {}
        self._reserved: set[str] = set()  # agent ids whose session is starting (counts against the cap)
        self._lingering: dict[str, asyncio.Task] = {}  # finished steps kept on screen, oldest first
        self.linger_s = float(getattr(settings, "browser_linger_s", 0) or 0)
        self._lock = threading.Lock()

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = _default_client(self.settings)
        return self._client

    # ------------------------------------------------------------------ capability mapping

    def cap_for(self, agent_id: str) -> str | None:
        e = self._entries.get(agent_id)
        return e.cap if e else None

    def agent_for_cap(self, cap: str) -> str | None:
        for agent_id, e in list(self._entries.items()):
            if secrets.compare_digest(e.cap, cap) and time.monotonic() < e.expires:
                return agent_id
        return None

    def permits(self, agent_id: str, site: str, path: str, method: str) -> bool:
        e = self._entries.get(agent_id)
        if not e or e.site != site or time.monotonic() >= e.expires:
            return False
        # Only the assigned document can be read. The gateway checks each write separately.
        return method == "POST" or (method == "GET" and path == e.path)

    def url_for(self, cap: str, site: str, path: str) -> str:
        path = path if path.startswith("/") else "/" + path
        return f"{self.public_base_url}/x/{cap}/s/{site}{path}"

    def viewers(self) -> list[dict[str, str]]:
        return [
            {"agent_id": a, "viewer_url": e.viewer_url, "label": f"{a} @ {e.site}"}
            for a, e in list(self._entries.items())
        ]

    # ------------------------------------------------------------------ lifecycle

    async def open(self, agent_id: str, site: str, path: str = "/", *, navigate: bool = True) -> dict[str, str]:
        if self._lingering and len(self._entries) + len(self._reserved) >= self.settings.max_browsers:
            oldest = next(iter(self._lingering))  # a finished step on display gives way to new work
            self._lingering.pop(oldest).cancel()
            await self.close(oldest)
        with self._lock:
            if agent_id in self._entries or agent_id in self._reserved:
                raise RuntimeError(f"agent {agent_id} already has a browser open")
            if len(self._entries) + len(self._reserved) >= self.settings.max_browsers:
                raise BrowserCapExceeded(f"browser cap reached ({self.settings.max_browsers} concurrent sessions)")
            self._reserved.add(agent_id)
        try:
            entry = await asyncio.to_thread(self._start, site)
            entry.path = path
            entry.expires = time.monotonic() + 15 * 60
            self._entries[agent_id] = entry
        finally:
            self._reserved.discard(agent_id)
        try:
            if navigate:
                await asyncio.to_thread(self._goto, entry.session, self.url_for(entry.cap, site, path))
        except Exception:
            await self.close(agent_id)
            raise
        return {"session_id": entry.session_id, "viewer_url": entry.viewer_url}

    def _start(self, site: str) -> _Entry:
        session = self._get_client().Session(**SESSION_OPTS)
        session.start()
        try:
            return _Entry(
                session=session,
                session_id=session.session_id,
                viewer_url=session.status().viewer_url,
                cap=secrets.token_urlsafe(24),
                site=site,
            )
        except Exception:
            self._stop_quietly(session)
            raise

    def _goto(self, session: Any, url: str) -> None:
        """Navigate, retrying while the fresh tunnel hostname propagates (never resolve it locally)."""
        from notte_sdk.actions import Goto

        deadline = time.monotonic() + self._goto_retry_s
        last = "goto failed"
        while True:
            try:
                r = session.execute(Goto(url=url), raise_on_failure=False)
                if getattr(r, "success", True):
                    return
                last = str(getattr(r, "message", "") or last)[:200]
            except Exception as e:  # noqa: BLE001
                last = f"{type(e).__name__}: {str(e)[:200]}"
            if time.monotonic() >= deadline:
                raise RuntimeError(f"could not load page: {last}")
            time.sleep(1.0)

    @staticmethod
    def _stop_quietly(session: Any) -> None:
        try:
            session.stop()
        except Exception:  # noqa: BLE001 - closing must never raise past the caller
            pass

    def _entry(self, agent_id: str) -> _Entry:
        e = self._entries.get(agent_id)
        if e is None:
            raise NoBrowser(f"agent {agent_id} has no open browser")
        return e

    # ------------------------------------------------------------------ actions

    async def payment_page(self, agent_id: str, site: str, path: str, form: dict | None) -> dict:
        """Drive the assigned document in Notte. CDP and viewer tokens never leave the host."""
        from playwright.async_api import async_playwright

        from .payment_browser import drive_page

        await self.open(agent_id, site, path, navigate=False)
        ok = False
        try:
            entry = self._entry(agent_id)
            async with async_playwright() as pw:
                endpoint = await asyncio.to_thread(entry.session.cdp_url)
                browser = await pw.chromium.connect_over_cdp(endpoint, timeout=20000)
                context = browser.contexts[0]
                page = context.pages[0] if context.pages else await context.new_page()
                url = self.url_for(entry.cap, site, path)
                if self._payment_portal is not None:
                    from .payment_browser import route_portal

                    await route_portal(page, self._payment_portal, url, writable=form is not None)
                result = await drive_page(page, url, form, self._goto_retry_s)
            ok = True
            return result
        finally:
            await self.finish_step(agent_id, ok=ok)

    async def finish_step(self, agent_id: str, *, ok: bool) -> None:
        """Close the session. After a successful step, first leave it on screen for `linger_s` seconds so the live
        viewer shows the result, with its capability revoked at once so the page can no longer reach the world."""
        e = self._entries.get(agent_id)
        if not ok or e is None or self.linger_s <= 0:
            await self.close(agent_id)
            return
        e.expires = 0.0

        async def later() -> None:
            await asyncio.sleep(self.linger_s)
            self._lingering.pop(agent_id, None)
            await self.close(agent_id)

        self._lingering[agent_id] = asyncio.get_running_loop().create_task(later())

    async def act(self, agent_id: str, instruction: str) -> dict[str, Any]:
        s = self._entry(agent_id).session
        r = await asyncio.to_thread(s.act, instruction, raise_on_failure=False)
        return {"success": bool(getattr(r, "success", False)), "message": str(getattr(r, "message", "") or "")[:2000]}

    async def observe(self, agent_id: str) -> str:
        s = self._entry(agent_id).session
        obs = await asyncio.to_thread(s.observe)
        space = getattr(obs, "space", None)
        actions = space.description if space is not None and hasattr(space, "description") else ""
        return f"url: {getattr(getattr(obs, 'metadata', None), 'url', '')}\n{actions}"[:6000]

    async def scrape(self, agent_id: str) -> str:
        s = self._entry(agent_id).session
        out = await asyncio.to_thread(s.scrape)
        return (out if isinstance(out, str) else getattr(out, "markdown", None) or str(out))[:6000]

    async def close(self, agent_id: str) -> None:
        e = self._entries.pop(agent_id, None)
        if e is not None:
            await asyncio.to_thread(self._stop_quietly, e.session)

    async def close_all(self) -> None:
        for task in self._lingering.values():
            task.cancel()
        self._lingering.clear()
        await asyncio.gather(*(self.close(a) for a in list(self._entries)))


# ---------------------------------------------------------------------- cloudflared quick tunnel

_TUNNEL_RE = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")


def start_tunnel(port: int, timeout: float = 30.0) -> tuple[subprocess.Popen, str]:
    """Start `cloudflared tunnel --url http://127.0.0.1:<port>` and return (process, public https URL)."""
    proc = subprocess.Popen(
        ["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    found: list[str] = []
    ready = threading.Event()

    def drain() -> None:  # keep reading so cloudflared never blocks on a full pipe
        assert proc.stdout is not None
        for line in proc.stdout:
            m = _TUNNEL_RE.search(line)
            if m and not found:
                found.append(m.group(0))
                ready.set()
        ready.set()  # EOF: process exited

    threading.Thread(target=drain, daemon=True).start()
    if not ready.wait(timeout) or not found:
        stop_tunnel(proc)
        raise RuntimeError("cloudflared did not print a trycloudflare URL (is it installed and online?)")
    return proc, found[0]


def stop_tunnel(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


class PortalListener:
    """Start a separate ephemeral loopback listener. Only ProxyGate is reachable from cloudflared."""

    def __init__(self, state: Any, port: int = 0):
        import socket

        import uvicorn

        from .gateway import ProxyGate

        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.port = self.sock.getsockname()[1]
        self.server = uvicorn.Server(
            uvicorn.Config(ProxyGate(state), lifespan="off", access_log=False, log_level="warning", proxy_headers=False)
        )
        self.task = asyncio.create_task(self.server.serve(sockets=[self.sock]))

    async def ready(self) -> int:
        while not self.server.started:
            if self.task.done():
                self.task.result()
                raise RuntimeError("browser listener exited before startup")
            await asyncio.sleep(0.01)
        return self.port

    async def close(self) -> None:
        self.server.should_exit = True
        try:
            await asyncio.wait_for(self.task, timeout=10)
        finally:
            self.sock.close()


async def open_portal(state: Any, settings: Any) -> tuple[PortalListener, subprocess.Popen | None, str]:
    """Start the browser-only listener and return (listener, tunnel process or None, public base URL).

    With BUREAU_PORTAL_PORT and BUREAU_PUBLIC_BASE_URL set, an operator-run tunnel already forwards that fixed
    loopback port, so every run reuses it: trycloudflare refuses new quick tunnels with 429 after many runs.
    Otherwise open a quick tunnel for this run, as before.
    """
    portal = PortalListener(state, port=settings.portal_port or 0)
    port = await portal.ready()
    if settings.public_base_url and settings.portal_port:
        return portal, None, settings.public_base_url.rstrip("/")
    try:
        proc, url = await asyncio.to_thread(start_tunnel, port)
    except BaseException:
        await portal.close()
        raise
    return portal, proc, url
