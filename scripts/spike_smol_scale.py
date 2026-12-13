#!/usr/bin/env python3
"""S1 spike: can we run one local smol microVM per agent, hundreds of them, on this Mac?

    uv run scripts/spike_smol_scale.py --phase mem,reach      # smallest RAM; host reachability + allowlists
    uv run scripts/spike_smol_scale.py --phase branch,bg      # branch policy inheritance; background poller
    uv run scripts/spike_smol_scale.py --phase scale --steps 10,50,100,200

Every VM is named spk-* and deleted before the phase returns (and atexit). Local
target only: never set SMOL_CLOUD_TOKEN. Results go to runs/spikes/s1-*.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from smol import ConnectOptions, ExecOptions, Machine, MachineConfig, ResourceSpec

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs" / "spikes"
LOCAL = ConnectOptions(target="local")
IMAGE = "python:3.12-slim"
HOST = "host.smolvm.internal"
PORT_LO, PORT_ANY = 8799, 8798  # server bound to 127.0.0.1 / 0.0.0.0
LOG_LO = OUT / "s1-host-8799.jsonl"
LOG_ANY = OUT / "s1-host-8798.jsonl"
CACHE = Path.home() / "Library" / "Caches" / "smolvm" / "vms"
MIN_FREE_PCT = 15

# Stdlib-only in-VM fetch: prints OK/HTTP/ERR so blocked vs reachable is unambiguous.
FETCH = r"""
import socket, sys, urllib.request, urllib.error
url = sys.argv[1]
try:
    req = urllib.request.Request(url, headers={"X-Agent-Token": sys.argv[2] if len(sys.argv) > 2 else "probe"})
    with urllib.request.urlopen(req, timeout=6) as r:
        print("OK", r.status, r.read(80).decode(errors="replace").strip())
except urllib.error.HTTPError as e:
    print("HTTP", e.code)
except Exception as e:
    print("ERR", type(e).__name__, str(e)[:140])
"""

RESOLVE = r"""
import socket
for h in ("host.smolvm.internal", "example.com"):
    try:
        print(h, socket.gethostbyname(h))
    except Exception as e:
        print(h, "ERR", type(e).__name__, e)
"""

# The simulated agent: stdlib only, polls the host gateway once a second forever.
AGENT = r"""
import os, time, urllib.request
gw, tok = os.environ["GATEWAY_URL"], os.environ["AGENT_TOKEN"]
n = 0
with open("/tmp/agent.log", "a", buffering=1) as log:
    log.write(f"start pid={os.getpid()}\n")
    while True:
        n += 1
        try:
            req = urllib.request.Request(f"{gw}/poll?n={n}", headers={"X-Agent-Token": tok})
            with urllib.request.urlopen(req, timeout=5) as r:
                r.read()
            log.write(f"{n} ok\n")
        except Exception as e:
            log.write(f"{n} err {type(e).__name__} {e}\n")
        time.sleep(1)
"""


def log(*a: object) -> None:
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- host side
def start_servers() -> list[subprocess.Popen]:
    procs = []
    for bind, port, path in (("127.0.0.1", PORT_LO, LOG_LO), ("0.0.0.0", PORT_ANY, LOG_ANY)):
        procs.append(
            subprocess.Popen(
                [sys.executable, str(ROOT / "scripts" / "spike_host_server.py"), "--bind", bind,
                 "--port", str(port), "--log", str(path)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        )
    time.sleep(0.8)
    return procs


def stop_servers(procs: list[subprocess.Popen]) -> None:
    for p in procs:
        p.terminate()
    for p in procs:
        p.wait(timeout=5)


def read_log(path: Path, since: float = 0.0) -> list[dict]:
    if not path.exists():
        return []
    return [r for r in (json.loads(x) for x in path.read_text().splitlines() if x.strip()) if r["ts"] >= since]


def mem() -> dict:
    mp = subprocess.run(["memory_pressure"], capture_output=True, text=True).stdout
    free_pct = int(re.search(r"free percentage: (\d+)%", mp).group(1))
    vs = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
    page = int(re.search(r"page size of (\d+)", vs).group(1))
    pages = {k.strip(): int(v.strip(" .")) for k, v in re.findall(r"^([^:\n]+):\s+(\d+)\.?$", vs, re.M)}
    gib = lambda k: pages.get(k, 0) * page / 2**30  # noqa: E731
    used = gib("Pages active") + gib("Pages wired down") + gib("Pages occupied by compressor")
    return {"free_pct": free_pct, "used_gib": round(used, 2), "compressed_gib": round(gib("Pages occupied by compressor"), 2),
            "swapouts": pages.get("Swapouts", 0)}


def vm_rss_mib() -> tuple[float, int, int]:
    """(sum RSS MiB, process count, phys_footprint-ish n/a) for running spk-* VMs, via SDK pids + ps."""
    pids = [m.pid for m in Machine.list(LOCAL) if m.name.startswith("spk-") and m.pid]
    if not pids:
        return 0.0, 0, 0
    out = subprocess.run(["ps", "-o", "rss=", "-p", ",".join(map(str, pids))], capture_output=True, text=True).stdout
    rss = [int(x) for x in out.split()]
    return round(sum(rss) / 1024, 1), len(rss), len(pids)


def cli_running_spk() -> int:
    out = subprocess.run(["smolvm", "machine", "ls", "--json"], capture_output=True, text=True).stdout
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return -1
    items = data if isinstance(data, list) else data.get("machines", [])
    return sum(1 for m in items if str(m.get("name", "")).startswith("spk-") and "run" in str(m.get("state", "")).lower())


def denials(name: str) -> dict:
    cli = subprocess.run(["smolvm", "machine", "egress-events", "--name", name, "--json"], capture_output=True, text=True)
    f = CACHE / hashlib.sha256(name.encode()).hexdigest()[:16] / "egress-denials.log"
    copy = OUT / f"s1-egress-denials-{name}.log"
    if f.exists():
        shutil.copy(f, copy)
    return {"cli": cli.stdout.strip()[:1500] or cli.stderr.strip()[:300], "file": str(f), "file_exists": f.exists(),
            "file_head": f.read_text()[:1200] if f.exists() else None}


def denial_lines(name: str) -> int:
    """Host-side record of refused connects for one VM (each agent poll that the policy refused)."""
    f = CACHE / hashlib.sha256(name.encode()).hexdigest()[:16] / "egress-denials.log"
    try:
        return sum(1 for x in f.read_text().splitlines() if "connect to 100.96.0.1:8799" in x)
    except FileNotFoundError:
        return 0


# ---------------------------------------------------------------- VM side
def cfg(name: str, mem_mb: int = 256, **res) -> MachineConfig:
    branchable = res.pop("branchable", None)
    return MachineConfig(name=name, image=IMAGE, branchable=branchable,
                         resources=ResourceSpec(cpus=1, memory_mb=mem_mb, **res))


def fetch(m: Machine, url: str, token: str = "probe") -> str:
    r = m.exec(["python3", "-c", FETCH, url, token], ExecOptions(timeout=30))
    return (r.stdout.strip() or r.stderr.strip())[:200]


GW = "100.96.0.1"  # default guest gateway (guest subnet 100.96.0.0/30); maps to host loopback


def probe_all(m: Machine, host_ip: str | None = None, extra: bool = False) -> dict:
    out = {
        "name_8799(127.0.0.1-bound)": fetch(m, f"http://{HOST}:{PORT_LO}/{m.name}/lo"),
        "name_8798(0.0.0.0-bound)": fetch(m, f"http://{HOST}:{PORT_ANY}/{m.name}/any"),
        "gw_ip_8799": fetch(m, f"http://{GW}:{PORT_LO}/{m.name}/gw"),
        "example.com": fetch(m, "http://example.com/"),
        "1.1.1.1": fetch(m, "http://1.1.1.1/"),
    }
    if extra:
        out["host.docker.internal_8799"] = fetch(m, f"http://host.docker.internal:{PORT_LO}/{m.name}/hdi")
        out["127.0.0.1_8799"] = fetch(m, f"http://127.0.0.1:{PORT_LO}/{m.name}/loop")
    return out


def reachable(s: str) -> bool:
    return s.startswith(("OK", "HTTP"))


def safe_delete(machines: list[Machine]) -> None:
    """Delete with modest concurrency and one retry: 32-way parallel deletes raced in the
    engine ("delete spk-a036 -> VM not found: spk-a013")."""
    def _d(m: Machine) -> None:
        for attempt in range(3):
            try:
                m.delete()
                return
            except Exception as e:  # noqa: BLE001
                if attempt == 2:
                    log("delete failed", getattr(m, "name", "?"), e)
                time.sleep(0.5)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(_d, machines))


def sweep() -> list[str]:
    """Delete any spk-* machine still on record (ours only)."""
    left = [m.name for m in Machine.list(LOCAL) if m.name.startswith("spk-")]
    kids, bases = [n for n in left if "base" not in n], [n for n in left if "base" in n]
    for group in (kids, bases):  # children before bases
        for n in group:
            try:
                Machine.delete_by_name(n, LOCAL)
            except Exception as e:  # noqa: BLE001
                log("sweep delete failed", n, e)
    return left


# ---------------------------------------------------------------- phases
def phase_mem(R: dict) -> None:
    res = {}
    for mb in (128, 192, 256):
        t0 = time.time()
        try:
            m = Machine.create(cfg(f"spk-mem-{mb}", mb), LOCAL)
            r = m.exec(["python3", "-c", "import urllib.request,json,ssl;print(1)"], ExecOptions(timeout=60))
            free = m.exec(["sh", "-c", "grep -E 'MemTotal|MemAvailable' /proc/meminfo"], ExecOptions(timeout=30)).stdout
            res[mb] = {"ok": r.exit_code == 0 and r.stdout.strip() == "1", "boot_s": round(time.time() - t0, 2),
                       "meminfo": " ".join(free.split())}
            m.delete()
        except Exception as e:  # noqa: BLE001
            res[mb] = {"ok": False, "err": f"{type(e).__name__}: {e}"[:300], "boot_s": round(time.time() - t0, 2)}
        log("mem", mb, res[mb])
    R["mem"] = res


def phase_reach(R: dict, mem_mb: int) -> None:
    res: dict = {}
    variants = {
        "a_network_true": {"network": True},
        "b_allow_hosts": {"allow_hosts": [HOST]},
        "c_allow_cidrs_gw": {"allow_cidrs": [f"{GW}/32"]},
        "d_hosts_plus_cidr": {"allow_hosts": [HOST], "allow_cidrs": [f"{GW}/32"]},
        "e_allow_cidrs_127": {"allow_cidrs": ["127.0.0.1/32"]},
    }

    def run(item: tuple[str, dict]) -> tuple[str, dict]:
        key, res_kw = item
        name = "spk-reach-" + key.split("_", 1)[0]
        m = None
        try:
            m = Machine.create(cfg(name, mem_mb, **res_kw), LOCAL)
            r = {"policy": res_kw, "resolve": m.exec(["python3", "-c", RESOLVE], ExecOptions(timeout=30)).stdout.strip(),
                 **probe_all(m, extra=True)}
            time.sleep(1.5)
            r["denials"] = denials(name)
        except Exception as e:  # noqa: BLE001
            r = {"policy": res_kw, "err": f"{type(e).__name__}: {e}"[:300]}
        finally:
            if m:
                safe_delete([m])
        return key, r

    with ThreadPoolExecutor(5) as ex:
        for key, r in ex.map(run, variants.items()):
            res[key] = r
            log(key, {k: v for k, v in r.items() if k != "denials"})
    res["host_log_8799"] = [(r["path"], r["peer_ip"], r["peer_port"]) for r in read_log(LOG_LO)]
    res["host_log_8798"] = [(r["path"], r["peer_ip"], r["peer_port"]) for r in read_log(LOG_ANY)]
    R["reach"] = res


def make_base(name: str, mem_mb: int, **res) -> Machine:
    base = Machine.create(cfg(name, mem_mb, branchable=True, **res), LOCAL)
    base.write_file("/opt/agent.py", AGENT, 0o755)
    base.write_file("/opt/marker.txt", f"written-into-base {name}\n")
    return base


def phase_branch(R: dict, mem_mb: int) -> None:
    res: dict = {}
    vms: list[Machine] = []
    try:
        base_open = make_base("spk-base-open", mem_mb, network=True)
        vms.append(base_open)
        b1 = base_open.branch("spk-br-open-1")
        vms.append(b1)
        res["open_branch_marker"] = b1.exec(["cat", "/opt/marker.txt"]).stdout.strip()
        res["open_branch_inherits"] = probe_all(b1)
        log("open branch", res["open_branch_inherits"])
        try:
            b1.set_network_policy({"allow_hosts": ["example.com"]})
            res["set_policy_running"] = "accepted while running"
        except Exception as e:  # noqa: BLE001
            res["set_policy_running"] = f"{type(e).__name__}: {e}"[:300]
        log("set_policy running:", res["set_policy_running"])
        b1.exec(["sh", "-c", "echo branch-only-write > /root/branch.txt && sync"])
        t0 = time.time()
        b1.stop()
        b1.set_network_policy({"allow_hosts": ["example.com"]})
        b1.start()
        res["stop_set_start_s"] = round(time.time() - t0, 2)
        res["narrowed"] = probe_all(b1)
        res["narrowed_branch_write_survives"] = b1.exec(["sh", "-c", "cat /root/branch.txt /opt/marker.txt"]).stdout.strip()
        time.sleep(1)
        res["narrowed_denials"] = denials("spk-br-open-1")["cli"][:800]
        log("narrowed", res["narrowed"], res["narrowed_branch_write_survives"])

        base_lock = make_base("spk-base-lock", mem_mb, allow_hosts=[HOST])
        vms.append(base_lock)
        b2 = base_lock.branch("spk-br-lock-1")
        vms.append(b2)
        res["locked_branch_marker"] = b2.exec(["cat", "/opt/marker.txt"]).stdout.strip()
        res["locked_branch_inherits"] = probe_all(b2)
        log("locked branch", res["locked_branch_inherits"])
        # cidr-only narrowing on a branch of the locked base
        b2.stop()
        b2.set_network_policy("deny-all")
        b2.start()
        res["deny_all_branch"] = probe_all(b2)
        log("deny-all branch", res["deny_all_branch"])
    finally:
        safe_delete([v for v in vms if "base" not in v.name])
        safe_delete([v for v in vms if "base" in v.name])
    R["branch"] = res


def phase_bg(R: dict, mem_mb: int) -> None:
    res: dict = {}
    vms: list[Machine] = []
    try:
        base = make_base("spk-base-bg", mem_mb, allow_hosts=[HOST])
        vms.append(base)
        b = base.branch("spk-bg-1")
        vms.append(b)
        tok = "tok-" + secrets.token_hex(8)
        d0 = denial_lines("spk-bg-1")
        t_start = time.time()
        r = b.exec(["python3", "/opt/agent.py"], ExecOptions(background=True, env={
            "GATEWAY_URL": f"http://{HOST}:{PORT_LO}", "AGENT_TOKEN": tok}))
        pid = r.pid
        res["bg_exec"] = {"exit": r.exit_code, "stdout": r.stdout.strip(), "pid": pid}
        time.sleep(31)
        hits = [x for x in read_log(LOG_LO, t_start) if x["token"] == tok]
        res["host_hits_30s"] = len(hits)
        res["host_denial_lines_30s"] = denial_lines("spk-bg-1") - d0
        res["host_hits_span_s"] = round(hits[-1]["ts"] - hits[0]["ts"], 1) if hits else 0
        res["vm_agent_log_lines"] = b.exec(["sh", "-c", "grep -c ok /tmp/agent.log; head -1 /tmp/agent.log; tail -1 /tmp/agent.log"]).stdout.split()
        res["proc_alive"] = b.exec(["sh", "-c", f"test -d /proc/{pid} && tr '\\0' ' ' < /proc/{pid}/cmdline"]).stdout.strip()
        res["env_in_agent_proc"] = b.exec(["sh", "-c", f"tr '\\0' '\\n' < /proc/{pid}/environ | grep -c AGENT_TOKEN"]).stdout.strip()
        res["env_in_fresh_exec"] = b.exec(["sh", "-c", "printenv AGENT_TOKEN || echo ABSENT"]).stdout.strip()
        res["env_in_pid1"] = b.exec(["sh", "-c", "tr '\\0' '\\n' < /proc/1/environ | grep -c AGENT_TOKEN || true"]).stdout.strip()
        res["env_any_other_proc"] = b.exec(["sh", "-c", f"for p in /proc/[0-9]*; do [ \"$p\" = /proc/{pid} ] && continue; "
                                            "grep -l AGENT_TOKEN $p/environ 2>/dev/null; done | grep -v self || echo NONE"]).stdout.strip()
        res["peer_ports"] = sorted({h["peer_port"] for h in hits})[:5]
        res["peer_ips"] = sorted({h["peer_ip"] for h in hits})
        log("bg", res)
    finally:
        safe_delete([v for v in vms if "base" not in v.name])
        safe_delete([v for v in vms if "base" in v.name])
    R["bg"] = res


def phase_scale(R: dict, mem_mb: int, steps: list[int]) -> None:
    res: dict = {"steps": [], "mem_baseline": mem()}
    base = None
    kids: list[Machine] = []
    tokens: dict[str, str] = {}
    try:
        t0 = time.time()
        base = make_base("spk-base", mem_mb, allow_hosts=[HOST])
        res["base_create_s"] = round(time.time() - t0, 2)
        res["mem_after_base"] = mem()
        log("base ready", res["base_create_s"], res["mem_after_base"])
        per_vm_gib = None
        for target in steps:
            n_new = target - len(kids)
            m0 = mem()
            if per_vm_gib is not None:
                projected = m0["free_pct"] - 100 * per_vm_gib * n_new / 48
                if projected < MIN_FREE_PCT:
                    log(f"STOP before {target}: projected free {projected:.0f}% < {MIN_FREE_PCT}%")
                    res["stopped_before"] = {"target": target, "projected_free_pct": round(projected, 1)}
                    break
            if m0["free_pct"] < MIN_FREE_PCT + 5:
                res["stopped_before"] = {"target": target, "free_pct": m0["free_pct"]}
                break
            names = [f"spk-a{i:03d}" for i in range(len(kids), target)]
            st: dict = {"target": target, "new": n_new}
            t0 = time.time()
            try:
                new = base.branch_batch(names=names)
            except Exception as e:  # noqa: BLE001
                st["branch_err"] = f"{type(e).__name__}: {e}"[:3000]
                st["branch_wall_s"] = round(time.time() - t0, 2)
                res["steps"].append(st)
                log("branch_batch FAILED", st)
                break
            st["branch_wall_s"] = round(time.time() - t0, 2)
            kids += new

            def start_agent(m: Machine) -> str | None:
                tok = "tok-" + secrets.token_hex(8)
                tokens[tok] = m.name
                try:
                    m.exec(["python3", "/opt/agent.py"], ExecOptions(background=True, env={
                        "GATEWAY_URL": f"http://{HOST}:{PORT_LO}", "AGENT_TOKEN": tok}))
                    return None
                except Exception as e:  # noqa: BLE001
                    return f"{m.name}: {type(e).__name__}: {e}"[:200]

            t1 = time.time()
            with ThreadPoolExecutor(32) as ex:
                errs = [e for e in ex.map(start_agent, new) if e]
            st["agent_start_wall_s"] = round(time.time() - t1, 2)
            st["agent_start_failures"] = errs[:5]

            def lat(m: Machine) -> float | str:
                t = time.perf_counter()
                try:
                    r = m.exec(["python3", "-c", "print(1)"], ExecOptions(timeout=60))
                    return round((time.perf_counter() - t) * 1000, 1) if r.stdout.strip() == "1" else f"bad {r.stdout!r}"
                except Exception as e:  # noqa: BLE001
                    return f"{type(e).__name__}: {e}"[:150]

            seq = [lat(m) for m in kids[:5]]
            with ThreadPoolExecutor(16) as ex:
                par = list(ex.map(lat, kids))
            okl = sorted(x for x in par if isinstance(x, float))
            st["exec_ms_seq5"] = seq
            st["exec_ms_all_c16"] = {"n_ok": len(okl), "p50": statistics.median(okl) if okl else None,
                                     "p95": okl[int(0.95 * (len(okl) - 1))] if okl else None,
                                     "max": okl[-1] if okl else None,
                                     "fail": [x for x in par if not isinstance(x, float)][:5]}
            time.sleep(6)
            win = time.time()
            with ThreadPoolExecutor(32) as ex:
                d_before = dict(zip([m.name for m in kids], ex.map(denial_lines, [m.name for m in kids])))
            time.sleep(5)
            with ThreadPoolExecutor(32) as ex:
                d_after = dict(zip([m.name for m in kids], ex.map(denial_lines, [m.name for m in kids])))
            st["host_denials_seen_vms_5s"] = sum(1 for n in d_after if d_after[n] > d_before[n])
            st["host_denials_5s"] = sum(d_after.values()) - sum(d_before.values())
            recent = [x for x in read_log(LOG_LO, win) if x["token"] in tokens]
            seen = {tokens[x["token"]] for x in recent}
            st["host_seen_vms_5s"] = len(seen)
            st["host_req_5s"] = len(recent)
            st["host_peer_ips"] = sorted({x["peer_ip"] for x in recent})
            st["host_distinct_peer_ports_5s"] = len({x["peer_port"] for x in recent})
            st["missing"] = sorted(set(m.name for m in kids) - seen)[:10]
            rss, nproc, npid = vm_rss_mib()
            st["vm_rss_sum_mib"], st["vm_procs"] = rss, nproc
            st["sdk_running_spk"] = sum(1 for m in Machine.list(LOCAL) if m.name.startswith("spk-") and m.state == "running")
            st["cli_running_spk"] = cli_running_spk()
            st["orchestrator_fds"] = len(os.listdir("/dev/fd"))
            st["mem"] = mem()
            dgib = st["mem"]["used_gib"] - m0["used_gib"]
            per_vm_gib = max(dgib / max(n_new, 1), rss / 1024 / max(nproc, 1) / 4, 0.03)
            st["per_vm_used_delta_mib"] = round(dgib * 1024 / max(n_new, 1), 1)
            res["steps"].append(st)
            log("STEP", json.dumps(st))
            (OUT / "s1-results-scale.partial.json").write_text(json.dumps(res, indent=1))
        if kids:
            res["egress_check_sample"] = {m.name: {"example.com": fetch(m, "http://example.com/"),
                                                   "1.1.1.1": fetch(m, "http://1.1.1.1/")} for m in kids[-2:]}
            res["agent_log_sample"] = kids[0].exec(["sh", "-c", "grep -c ok /tmp/agent.log; grep -c err /tmp/agent.log"]).stdout.split()
    finally:
        t0 = time.time()
        safe_delete(kids)  # children first: a base with live branches refuses delete
        safe_delete([base] if base else [])
        res["delete_all_s"] = round(time.time() - t0, 2)
        res["mem_after_delete"] = mem()
    R["scale"] = res


def main() -> None:
    if os.environ.get("SMOL_CLOUD_TOKEN"):
        sys.exit("SMOL_CLOUD_TOKEN is set: refusing (local spike only)")
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="mem,reach")
    ap.add_argument("--mem-mb", type=int, default=256)
    ap.add_argument("--steps", default="10,50,100,200")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    R: dict = {"started": time.strftime("%Y-%m-%d %H:%M:%S")}
    servers = start_servers()
    try:
        for ph in a.phase.split(","):
            t0 = time.time()
            if ph == "mem":
                phase_mem(R)
            elif ph == "reach":
                phase_reach(R, a.mem_mb)
            elif ph == "branch":
                phase_branch(R, a.mem_mb)
            elif ph == "bg":
                phase_bg(R, a.mem_mb)
            elif ph == "scale":
                phase_scale(R, a.mem_mb, [int(x) for x in a.steps.split(",")])
            R[f"{ph}_wall_s"] = round(time.time() - t0, 1)
            (OUT / f"s1-results-{a.phase.replace(',', '-')}.json").write_text(json.dumps(R, indent=1, default=str))
    finally:
        stop_servers(servers)
        R["leftover_swept"] = sweep()
        (OUT / f"s1-results-{a.phase.replace(',', '-')}.json").write_text(json.dumps(R, indent=1, default=str))
        log("done; swept leftovers:", R["leftover_swept"])


if __name__ == "__main__":
    main()
