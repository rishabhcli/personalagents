#!/usr/bin/env python3
"""S1b spike: VM -> host gateway transport through smol's EgressInterceptor.

    uv run scripts/spike_s1b_pipe.py --phase basic,branch,scale --kids 50 --reqs 20

Host side (this process): HTTP server on 127.0.0.1:8792 (stands in for the gateway) and the
interceptor on 127.0.0.1:8791 (scripts/spike_s1b_interceptor.py). VMs get
allow_cidrs=["192.0.2.1/32"] (TEST-NET sentinel, no DNS needed) and dial http://192.0.2.1:8790;
the VMM hands every admitted flow to the interceptor, which checks the per-VM token and splices
the flow to 8792. Every VM is named s1b-* and deleted before exit. Results JSON -> --out.
"""

from __future__ import annotations

import argparse
import atexit
import json
import secrets
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spike_s1b_interceptor import Interceptor  # noqa: E402

from smol import ConnectOptions, EgressInterceptor, ExecOptions, Machine, MachineConfig, ResourceSpec  # noqa: E402

LOCAL = ConnectOptions(target="local")
IMAGE = "python:3.12-slim"
ICPT_ADDR = ("127.0.0.1", 8791)
GW_ADDR = ("127.0.0.1", 8792)
SENTINEL = ("192.0.2.1", 8790)  # what VMs dial; never routed anywhere real
GATEWAY_URL = f"http://{SENTINEL[0]}:{SENTINEL[1]}"
POLICY = {"allow_cidrs": [f"{SENTINEL[0]}/32"]}
PREFIX = "s1b-"

# ------------------------------------------------------------------ in-VM code (stdlib only)
AGENT = r"""
import json, os, sys, time, urllib.request
gw = os.environ.get("GATEWAY_URL", "http://192.0.2.1:8790")
me = os.environ.get("AGENT_NAME", "?")
n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
lat, errs, mism = [], [], 0
for i in range(n):
    t = time.perf_counter()
    try:
        if i % 2:
            req = urllib.request.Request(f"{gw}/act", data=json.dumps({"i": i, "me": me}).encode(),
                                         headers={"X-Agent-Self": me, "Content-Type": "application/json"}, method="POST")
        else:
            req = urllib.request.Request(f"{gw}/poll?i={i}", headers={"X-Agent-Self": me})
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read())
        lat.append(round((time.perf_counter() - t) * 1000, 2))
        mism += body.get("agent") != me
    except Exception as e:
        errs.append(f"{type(e).__name__}: {e}"[:120])
print(json.dumps({"me": me, "lat": lat, "nerr": len(errs), "errs": errs[:3], "identity_mismatch": mism}))
"""

FETCH = r"""
import sys, time, urllib.request, urllib.error
url, method = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "GET"
t = time.perf_counter()
try:
    data = b'{"hello": "from-vm"}' if method == "POST" else None
    req = urllib.request.Request(url, data=data, method=method, headers={"X-Agent-Self": "probe", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=float(sys.argv[3]) if len(sys.argv) > 3 else 8) as r:
        print("OK", r.status, r.read(300).decode(errors="replace"), "%.1fms" % ((time.perf_counter() - t) * 1000))
except urllib.error.HTTPError as e:
    print("HTTP", e.code)
except Exception as e:
    print("ERR", type(e).__name__, str(e)[:120], "after %.2fs" % (time.perf_counter() - t))
"""


def log(*a: object) -> None:
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def pct(xs: list[float], p: float) -> float:
    if not xs:
        return float("nan")
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))], 2)


def summary(xs: list[float]) -> dict:
    return {"n": len(xs), "p50": pct(xs, 50), "p95": pct(xs, 95), "p99": pct(xs, 99),
            "max": round(max(xs), 2) if xs else None, "mean": round(statistics.mean(xs), 2) if xs else None}


# ------------------------------------------------------------------ host gateway stand-in
class Gateway:
    def __init__(self, icpt: Interceptor) -> None:
        self.icpt = icpt
        self.lock = threading.Lock()
        self.reqs: list[dict] = []
        gw = self

        class H(BaseHTTPRequestHandler):
            def _serve(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                agent = gw.icpt.agent_for_port(self.client_address[1])  # token-derived, trusted
                rec = {"ts": time.time(), "method": self.command, "path": self.path, "agent": agent,
                       "self": self.headers.get("X-Agent-Self"), "body_len": len(body)}
                with gw.lock:
                    gw.reqs.append(rec)
                out = json.dumps({"ok": True, "agent": agent, "path": self.path, "echo_len": len(body)}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = _serve

            def log_message(self, *a: object) -> None:
                pass

        ThreadingHTTPServer.request_queue_size = 512
        ThreadingHTTPServer.daemon_threads = True
        self.httpd = ThreadingHTTPServer(GW_ADDR, H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="s1b-gw").start()

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# ------------------------------------------------------------------ VM helpers
def res(mem_mb: int) -> ResourceSpec:
    return ResourceSpec(cpus=1, memory_mb=mem_mb, **POLICY)


def vm_fetch(m: Machine, url: str, method: str = "GET", timeout: float = 8) -> str:
    r = m.exec(["python3", "-c", FETCH, url, method, str(timeout)], ExecOptions(timeout=timeout + 20))
    return (r.stdout.strip() or r.stderr.strip())[:300]


def delete_all(names: list[str], parallel: bool = True) -> None:
    # Parallel deletes race in the engine and may fail with "VM not found: <some OTHER vm>",
    # so never trust the error text: sweep() re-lists and retries until nothing of ours is left.
    def _d(n: str) -> None:
        for attempt in range(3):
            try:
                Machine.delete_by_name(n, LOCAL)
                return
            except Exception as e:  # noqa: BLE001
                if attempt == 2:
                    log("delete failed (will re-sweep)", n, str(e)[:120])
                time.sleep(0.4 * (attempt + 1))
    if parallel:
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(_d, names))
    else:
        for n in names:
            _d(n)


def sweep(parallel: bool = True) -> list[str]:
    first: list[str] | None = None
    for _ in range(5):
        left = [m.name for m in Machine.list(LOCAL) if m.name.startswith(PREFIX)]
        first = left if first is None else first
        if not left:
            break
        delete_all([n for n in left if "base" not in n], parallel)  # children before bases
        delete_all([n for n in left if "base" in n], parallel)
    return first or []


# ------------------------------------------------------------------ phases
def phase_basic(R: dict, icpt: Interceptor, gw: Gateway) -> None:
    out: dict = {}
    tok = secrets.token_hex(32)
    icpt.register(tok, "s1b-one")
    t0 = time.time()
    m = Machine.create(MachineConfig(name="s1b-one", image=IMAGE, resources=res(256),
                                     egress_interceptor=EgressInterceptor(f"{ICPT_ADDR[0]}:{ICPT_ADDR[1]}", tok)), LOCAL)
    out["create_s"] = round(time.time() - t0, 2)
    try:
        n0 = len(gw.reqs)
        out["vm_get"] = vm_fetch(m, f"{GATEWAY_URL}/hello?from=vm")
        out["vm_post"] = vm_fetch(m, f"{GATEWAY_URL}/act", "POST")
        out["host_saw"] = gw.reqs[n0:]
        log("GET ->", out["vm_get"])
        log("POST ->", out["vm_post"])
        log("host log:", out["host_saw"])
        # (b) everything else is blocked
        neg = {
            "example.com (DNS)": vm_fetch(m, "http://example.com/", timeout=5),
            "1.1.1.1:80": vm_fetch(m, "http://1.1.1.1/", timeout=5),
            "192.0.2.2:8790 (not allowlisted)": vm_fetch(m, "http://192.0.2.2:8790/", timeout=5),
            "192.0.2.1:22 (allowlisted, no route -> interceptor denies)": vm_fetch(m, "http://192.0.2.1:22/", timeout=5),
            "host.smolvm.internal:8792": vm_fetch(m, "http://host.smolvm.internal:8792/", timeout=5),
            "100.96.0.1:8792": vm_fetch(m, "http://100.96.0.1:8792/", timeout=5),
        }
        out["negative"] = neg
        for k, v in neg.items():
            log("neg", k, "->", v)
        # token stays on the host: not in the guest's cmdline, env, PID 1 env, or common dirs
        r = m.exec(["sh", "-c", f"cat /proc/cmdline; tr '\\0' '\\n' </proc/1/environ; env; "
                                f"grep -rIl {tok} /etc /run /tmp /opt /root 2>/dev/null | head -3; echo END"],
                   ExecOptions(timeout=30))
        out["token_visible_in_guest"] = tok in r.stdout
        log("token visible in guest:", out["token_visible_in_guest"])
        # unknown token -> interceptor denies
        del icpt.tokens[bytes.fromhex(tok)]
        out["unregistered_token"] = vm_fetch(m, f"{GATEWAY_URL}/x", timeout=5)
        icpt.register(tok, "s1b-one")
        log("unregistered token ->", out["unregistered_token"])
        # gateway (interceptor) down, then back
        icpt.pause_listener()
        out["interceptor_down"] = vm_fetch(m, f"{GATEWAY_URL}/down", timeout=5)
        icpt.resume_listener()
        out["interceptor_back"] = vm_fetch(m, f"{GATEWAY_URL}/back", timeout=5)
        log("interceptor down ->", out["interceptor_down"], "| back ->", out["interceptor_back"])
        # sequential latency, one VM
        m.write_file("/opt/agent.py", AGENT, 0o755)
        r = m.exec(["python3", "/opt/agent.py", "200"],
                   ExecOptions(timeout=120, env={"AGENT_NAME": "s1b-one", "GATEWAY_URL": GATEWAY_URL}))
        res1 = json.loads(r.stdout.strip().splitlines()[-1])
        out["seq200_vm_ms"] = summary(res1["lat"])
        out["seq200_errors"] = res1["nerr"]
        out["seq200_identity_mismatch"] = res1["identity_mismatch"]
        log("VM seq 200:", out["seq200_vm_ms"], "errors", res1["nerr"])
    finally:
        m.delete()
        log("deleted s1b-one")
    # baseline: host -> gateway directly (no VM, no interceptor)
    lat = []
    for i in range(200):
        t = time.perf_counter()
        with urllib.request.urlopen(f"http://{GW_ADDR[0]}:{GW_ADDR[1]}/base?i={i}", timeout=5) as r:
            r.read()
        lat.append((time.perf_counter() - t) * 1000)
    out["seq200_host_direct_ms"] = summary(lat)
    log("host direct seq 200:", out["seq200_host_direct_ms"])
    R["basic"] = out


def phase_branch(R: dict, icpt: Interceptor, gw: Gateway, kids_n: int, mem_mb: int) -> list[Machine]:
    out: dict = {}
    try:
        MachineConfig(name="s1b-x", image=IMAGE, branchable=True,
                      egress_interceptor=EgressInterceptor("127.0.0.1:8791", secrets.token_hex(32)))
        Machine.create(MachineConfig(name="s1b-refuse-base", image=IMAGE, branchable=True, resources=res(mem_mb),
                                     egress_interceptor=EgressInterceptor("127.0.0.1:8791", secrets.token_hex(32))), LOCAL)
        out["branchable_plus_interceptor"] = "accepted (unexpected)"
    except Exception as e:  # noqa: BLE001
        out["branchable_plus_interceptor"] = f"{type(e).__name__}: {e}"[:200]
    log("branchable+interceptor at create:", out["branchable_plus_interceptor"])

    t0 = time.time()
    base = Machine.create(MachineConfig(name="s1b-base", image=IMAGE, branchable=True, resources=res(mem_mb)), LOCAL)
    base.write_file("/opt/agent.py", AGENT, 0o755)
    out["base_create_s"] = round(time.time() - t0, 2)
    names = [f"s1b-k{i:03d}" for i in range(kids_n)]
    kids: list[Machine] = []
    t0 = time.time()
    for i in range(0, kids_n, 25):
        kids += base.branch_batch(names=names[i:i + 25])
    out["branch_batch_s"] = round(time.time() - t0, 2)
    log(f"base {out['base_create_s']}s, branch_batch {kids_n} kids {out['branch_batch_s']}s")
    # before rebinding: kid has the policy but no interceptor
    out["kid_before_rebind"] = vm_fetch(kids[0], f"{GATEWAY_URL}/pre", timeout=3)
    log("kid before rebind ->", out["kid_before_rebind"])

    toks = {k.name: secrets.token_hex(32) for k in kids}
    for k in kids:
        icpt.register(toks[k.name], k.name)
    times: list[float] = []
    errs: list[str] = []

    def rebind(k: Machine) -> None:
        t = time.time()
        try:
            k.stop()
            k.start(EgressInterceptor(f"{ICPT_ADDR[0]}:{ICPT_ADDR[1]}", toks[k.name]))
            times.append(time.time() - t)
        except Exception as e:  # noqa: BLE001
            errs.append(f"{k.name}: {type(e).__name__}: {e}"[:200])

    t0 = time.time()
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(rebind, kids))
    out["rebind_wall_s"] = round(time.time() - t0, 2)
    out["rebind_per_kid_s"] = summary(times)
    out["rebind_errors"] = errs[:5]
    log(f"rebind (stop+start w/ own token) {len(times)}/{kids_n} ok in {out['rebind_wall_s']}s, per-kid {out['rebind_per_kid_s']}", errs[:2])
    out["kid_after_rebind"] = vm_fetch(kids[0], f"{GATEWAY_URL}/post-rebind")
    r = kids[0].exec(["sh", "-c", "ls -l /opt/agent.py"], ExecOptions(timeout=20))
    out["kid_disk_state_kept"] = r.stdout.strip()
    log("kid after rebind ->", out["kid_after_rebind"], "|", out["kid_disk_state_kept"])
    R["branch"] = out
    return [k for k in kids if k.name not in {e.split(":")[0] for e in errs}]


def phase_scale(R: dict, icpt: Interceptor, gw: Gateway, kids: list[Machine], reqs: int) -> None:
    out: dict = {}
    n0 = len(gw.reqs)
    a0 = icpt.stats.allowed
    results: list[dict] = []
    exec_errs: list[str] = []
    start_gate = threading.Barrier(len(kids))

    def run(k: Machine) -> None:
        try:
            start_gate.wait(30)
            r = k.exec(["python3", "/opt/agent.py", str(reqs)],
                       ExecOptions(timeout=180, env={"AGENT_NAME": k.name, "GATEWAY_URL": GATEWAY_URL}))
            results.append(json.loads(r.stdout.strip().splitlines()[-1]))
        except Exception as e:  # noqa: BLE001
            exec_errs.append(f"{k.name}: {type(e).__name__}: {e}"[:200])

    t0 = time.time()
    with ThreadPoolExecutor(len(kids)) as ex:
        list(ex.map(run, kids))
    wall = time.time() - t0
    lat = [x for r in results for x in r["lat"]]
    host = gw.reqs[n0:]
    out["vms"] = len(kids)
    out["vms_reported"] = len(results)
    out["requests_ok_vm_side"] = len(lat)
    out["requests_expected"] = len(kids) * reqs
    out["request_errors"] = sum(r["nerr"] for r in results)
    out["sample_errors"] = [e for r in results for e in r["errs"]][:5]
    out["exec_errors"] = exec_errs[:5]
    out["vm_latency_ms"] = summary(lat)
    full = [r["lat"] for r in results if r["nerr"] == 0]  # index parity: even = GET, odd = POST
    out["vm_latency_get_ms"] = summary([x for L in full for x in L[0::2]])
    out["vm_latency_post_ms"] = summary([x for L in full for x in L[1::2]])
    out["vm_latency_first_req_ms"] = summary([L[0] for L in full if L])
    out["wall_s"] = round(wall, 2)
    out["throughput_rps"] = round(len(lat) / wall, 1)
    out["host_requests"] = len(host)
    out["host_distinct_agents"] = len({h["agent"] for h in host})
    out["host_identity_matches_self_report"] = sum(h["agent"] == h["self"] for h in host)
    out["host_unattributed"] = sum(h["agent"] is None for h in host)
    out["vm_side_identity_mismatch"] = sum(r["identity_mismatch"] for r in results)
    out["interceptor_allowed"] = icpt.stats.allowed - a0
    out["interceptor_preamble_to_verdict_ms"] = summary(icpt.stats.preamble_ms[-len(host):] if host else [])
    log("scale:", json.dumps(out))
    R["scale"] = out


# ------------------------------------------------------------------ main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="basic,branch,scale")
    ap.add_argument("--kids", type=int, default=50)
    ap.add_argument("--reqs", type=int, default=20)
    ap.add_argument("--mem", type=int, default=128)
    ap.add_argument("--out", default="/private/tmp/claude-501/s/099406490519/scratchpad/s1b-results.json")
    a = ap.parse_args()
    phases = a.phase.split(",")
    atexit.register(lambda: log("atexit sweep:", sweep(parallel=False)))

    icpt = Interceptor(ICPT_ADDR, {SENTINEL: GW_ADDR})
    icpt.start()
    gw = Gateway(icpt)
    log(f"interceptor {ICPT_ADDR} -> gateway {GW_ADDR}; VMs dial {GATEWAY_URL}")
    R: dict = {"started": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        if "basic" in phases:
            phase_basic(R, icpt, gw)
        kids: list[Machine] = []
        if "branch" in phases or "scale" in phases:
            kids = phase_branch(R, icpt, gw, a.kids, a.mem)
        if "scale" in phases and kids:
            phase_scale(R, icpt, gw, kids, a.reqs)
    finally:
        t0 = time.time()
        left = sweep()
        R["cleanup"] = {"deleted": len(left), "secs": round(time.time() - t0, 2)}
        R["interceptor_stats"] = {"allowed": icpt.stats.allowed, "denied": icpt.stats.denied}
        gw.stop()
        icpt.stop()
        ls = subprocess.run(["smolvm", "machine", "ls"], capture_output=True, text=True)
        R["cleanup"]["smolvm_ls"] = (ls.stdout + ls.stderr).strip()[:500]
        log("cleanup:", R["cleanup"])
        Path(a.out).write_text(json.dumps(R, indent=1, default=str))
        log("results ->", a.out)


if __name__ == "__main__":
    main()
