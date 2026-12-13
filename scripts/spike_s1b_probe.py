#!/usr/bin/env python3
"""S1b probe: dump the raw bytes smol's egress interceptor sends, to learn the wire format.

    uv run scripts/spike_s1b_probe.py --verdict 00 [--policy hosts|open]

Runs a raw-logging TCP listener on 127.0.0.1:8791 in-process, boots ONE VM (s1b-probe)
bound to it, opens a TCP connection from inside the VM, prints both sides, deletes the VM.
"""

from __future__ import annotations

import argparse
import asyncio
import secrets
import threading
import time

from smol import ConnectOptions, EgressInterceptor, ExecOptions, Machine, MachineConfig, ResourceSpec

LOCAL = ConnectOptions(target="local")
PORT = 8791

GUEST = r"""
import socket, sys, time
host, port = sys.argv[1], int(sys.argv[2])
t = time.time()
try:
    s = socket.create_connection((host, port), timeout=8)
    print("connected in %.3fs peer=%s" % (time.time() - t, s.getpeername()))
    s.sendall(b"GET /probe HTTP/1.0\r\nHost: " + host.encode() + b"\r\n\r\n")
    print("recv:", s.recv(2000))
except Exception as e:
    print("ERR after %.3fs" % (time.time() - t), type(e).__name__, e)
"""


def log(*a: object) -> None:
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def serve(verdict: bytes, ready: threading.Event) -> None:
    async def handle(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        buf = b""
        try:
            while len(buf) < 4096:
                chunk = await asyncio.wait_for(r.read(4096), timeout=1.5)
                if not chunk:
                    break
                buf += chunk
        except asyncio.TimeoutError:
            pass
        log(f"[icpt] peer={w.get_extra_info('peername')} preamble {len(buf)}B hex={buf.hex()}")
        log(f"[icpt] ascii={buf!r}")
        w.write(verdict)
        await w.drain()
        try:
            data = await asyncio.wait_for(r.read(4096), timeout=4)
            log(f"[icpt] after verdict got {len(data)}B: {data[:200]!r}")
            if data:
                w.write(b"HTTP/1.0 200 OK\r\nContent-Length: 11\r\n\r\nfrom-icpt\r\n")
                await w.drain()
        except asyncio.TimeoutError:
            log("[icpt] no data after verdict")
        w.close()

    async def main() -> None:
        srv = await asyncio.start_server(handle, "127.0.0.1", PORT)
        ready.set()
        async with srv:
            await srv.serve_forever()

    asyncio.run(main())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verdict", default="00", help="hex bytes sent after the preamble")
    ap.add_argument("--policy", default="hosts", choices=["hosts", "open", "cidr"])
    ap.add_argument("--cidr", default="192.0.2.1/32")
    ap.add_argument("--target", default="example.com:80")
    args = ap.parse_args()
    ready = threading.Event()
    threading.Thread(target=serve, args=(bytes.fromhex(args.verdict), ready), daemon=True).start()
    ready.wait(5)
    tok = secrets.token_hex(32)
    log("token[:8] =", tok[:8], "(full token bytes start", bytes.fromhex(tok)[:4].hex(), ")")
    res = {"hosts": ResourceSpec(cpus=1, memory_mb=256, allow_hosts=["example.com"]),
           "open": ResourceSpec(cpus=1, memory_mb=256, network=True),
           "cidr": ResourceSpec(cpus=1, memory_mb=256, allow_cidrs=[args.cidr])}[args.policy]
    m = None
    try:
        t0 = time.time()
        m = Machine.create(MachineConfig(name="s1b-probe", image="python:3.12-slim", resources=res,
                                         egress_interceptor=EgressInterceptor(f"127.0.0.1:{PORT}", tok)), LOCAL)
        log(f"created in {time.time() - t0:.2f}s")
        host, port = args.target.rsplit(":", 1)
        for tgt in [(host, port), ("1.1.1.1", "80")]:
            r = m.exec(["python3", "-c", GUEST, *tgt], ExecOptions(timeout=30))
            log("[vm]", tgt, (r.stdout + r.stderr).strip()[:600])
    finally:
        if m is not None:
            m.delete()
            log("deleted s1b-probe")


if __name__ == "__main__":
    main()
