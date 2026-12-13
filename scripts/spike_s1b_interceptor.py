#!/usr/bin/env python3
"""S1b: host-side smol egress interceptor that splices admitted VM flows to one local HTTP server.

Wire contract (smolmachines 1.40.5, local target, verified empirically in scripts/spike_s1b_probe.py):

    VMM -> us   b"SMOLICPT"            8 bytes magic
                0x01                   1 byte protocol version
                token                  32 raw bytes (the 64-hex EgressInterceptor.token, decoded)
                family                 1 byte, 0x04 = IPv4 (0x06 assumed IPv6, unverified)
                dst_port               2 bytes big-endian
                dst_addr               4 bytes (IPv4) / 16 bytes (IPv6)
    us -> VMM   verdict                1 byte: 0x00 = allow; anything else resets the guest's flow
    then        raw guest TCP bytes in both directions until either side closes

The guest's connect() completes before the verdict (data is held until we answer), so a
deny shows up in the guest as ECONNRESET, not ECONNREFUSED. Only flows the VM's allowlist
admits ever reach us; everything else is refused inside the VM.

Identity: every VM is started with its own token, so the token in the preamble says which VM
opened the flow. The guest never sees the token. We record upstream-socket local port -> agent so
an in-process HTTP server can attribute each request (see `agent_for_port`).

Standalone:  uv run scripts/spike_s1b_interceptor.py --listen 127.0.0.1:8791 --upstream 127.0.0.1:8792
             (tokens are registered programmatically; standalone mode accepts any token, for manual tests)
"""

from __future__ import annotations

import argparse
import asyncio
import socket
import threading
import time
from dataclasses import dataclass, field

MAGIC = b"SMOLICPT"
VERSION = 1
ALLOW, DENY = b"\x00", b"\x01"
HEAD_LEN = 8 + 1 + 32 + 1  # magic, version, token, family


@dataclass
class Stats:
    allowed: int = 0
    denied: dict[str, int] = field(default_factory=dict)
    by_agent: dict[str, int] = field(default_factory=dict)
    preamble_ms: list[float] = field(default_factory=list)

    def deny(self, why: str) -> None:
        self.denied[why] = self.denied.get(why, 0) + 1


class Interceptor:
    """asyncio interceptor on its own thread/loop.

    routes: (dst_ip, dst_port) the VM dials -> (host, port) we splice to.
    tokens: raw 32-byte token -> agent name. accept_any=True admits unknown tokens as "anon".
    """

    def __init__(self, listen: tuple[str, int], routes: dict[tuple[str, int], tuple[str, int]],
                 accept_any: bool = False) -> None:
        self.listen = listen
        self.routes = routes
        self.accept_any = accept_any
        self.tokens: dict[bytes, str] = {}
        self.port_agent: dict[int, str] = {}  # upstream local port -> agent, while the flow lives
        self.stats = Stats()
        self.events: list[dict] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.base_events.Server | None = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ registry
    def register(self, token_hex: str, agent: str) -> None:
        self.tokens[bytes.fromhex(token_hex)] = agent

    def agent_for_port(self, port: int) -> str | None:
        return self.port_agent.get(port)

    # ------------------------------------------------------------ protocol
    async def _handle(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        t0 = time.perf_counter()
        up_w: asyncio.StreamWriter | None = None
        local_port = None
        try:
            head = await asyncio.wait_for(r.readexactly(HEAD_LEN), timeout=5)
            if head[:8] != MAGIC or head[8] != VERSION:
                self.stats.deny("bad-magic")
                w.write(DENY)
                return
            token, fam = head[9:41], head[41]
            if fam == 4:
                rest = await r.readexactly(2 + 4)
                ip = socket.inet_ntop(socket.AF_INET, rest[2:])
            elif fam == 6:
                rest = await r.readexactly(2 + 16)
                ip = socket.inet_ntop(socket.AF_INET6, rest[2:])
            else:
                self.stats.deny(f"family-{fam}")
                w.write(DENY)
                return
            port = int.from_bytes(rest[:2], "big")
            agent = self.tokens.get(token) or ("anon" if self.accept_any else None)
            if agent is None:
                self.stats.deny("unknown-token")
                self.events.append({"ts": time.time(), "verdict": "deny", "why": "unknown-token", "dst": f"{ip}:{port}"})
                w.write(DENY)
                return
            target = self.routes.get((ip, port))
            if target is None:
                self.stats.deny("no-route")
                self.events.append({"ts": time.time(), "verdict": "deny", "why": "no-route", "agent": agent, "dst": f"{ip}:{port}"})
                w.write(DENY)
                return
            up_r, up_w = await asyncio.open_connection(*target)
            local_port = up_w.get_extra_info("sockname")[1]
            self.port_agent[local_port] = agent
            w.write(ALLOW)
            await w.drain()
            self.stats.allowed += 1
            self.stats.by_agent[agent] = self.stats.by_agent.get(agent, 0) + 1
            self.stats.preamble_ms.append((time.perf_counter() - t0) * 1000)
            await asyncio.gather(self._pipe(r, up_w), self._pipe(up_r, w))
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, OSError) as e:
            self.stats.deny(type(e).__name__)
        finally:
            if local_port is not None:
                # keep the mapping briefly: the HTTP server may log after the splice closed
                asyncio.get_running_loop().call_later(30, self.port_agent.pop, local_port, None)
            for x in (w, up_w):
                if x is not None:
                    try:
                        x.close()
                    except Exception:  # noqa: BLE001
                        pass

    @staticmethod
    async def _pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
        try:
            while data := await src.read(65536):
                dst.write(data)
                await dst.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                if dst.can_write_eof():
                    dst.write_eof()
            except (OSError, RuntimeError):
                pass

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        ready = threading.Event()

        def run() -> None:
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            self._server = self._loop.run_until_complete(
                asyncio.start_server(self._handle, *self.listen, backlog=1024))
            ready.set()
            self._loop.run_forever()

        self._thread = threading.Thread(target=run, daemon=True, name="s1b-interceptor")
        self._thread.start()
        if not ready.wait(5):
            raise RuntimeError("interceptor did not start")

    def pause_listener(self) -> None:
        """Close the listening socket only (to test what VMs see while the gateway is down)."""
        fut = asyncio.run_coroutine_threadsafe(self._close_server(), self._loop)
        fut.result(5)

    def resume_listener(self) -> None:
        async def reopen() -> None:
            self._server = await asyncio.start_server(self._handle, *self.listen, backlog=1024)
        asyncio.run_coroutine_threadsafe(reopen(), self._loop).result(5)

    async def _close_server(self) -> None:
        self._server.close()
        await self._server.wait_closed()

    def stop(self) -> None:
        if self._loop is None:
            return
        try:
            self.pause_listener()
        except Exception:  # noqa: BLE001
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)


def _hostport(s: str) -> tuple[str, int]:
    h, p = s.rsplit(":", 1)
    return h, int(p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", default="127.0.0.1:8791")
    ap.add_argument("--upstream", default="127.0.0.1:8792")
    ap.add_argument("--route", default="192.0.2.1:8790", help="destination the VMs dial")
    a = ap.parse_args()
    icpt = Interceptor(_hostport(a.listen), {_hostport(a.route): _hostport(a.upstream)}, accept_any=True)
    icpt.start()
    print(f"interceptor on {a.listen}: {a.route} -> {a.upstream}", flush=True)
    try:
        while True:
            time.sleep(5)
            print(time.strftime("%H:%M:%S"), "allowed", icpt.stats.allowed, "denied", icpt.stats.denied, flush=True)
    except KeyboardInterrupt:
        icpt.stop()
