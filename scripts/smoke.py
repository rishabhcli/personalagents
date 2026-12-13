"""Check that every platform key works. Prints only status, never a key.

uv run scripts/smoke.py            # cheap, read-only API checks
uv run scripts/smoke.py --vm       # also boot a local smol microVM with an egress allowlist
uv run scripts/smoke.py --trace    # also send one test span to traceroot
uv run scripts/smoke.py --browser  # also start and stop one Notte browser session (costs a cent)
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import time
from collections.abc import Callable

import httpx

from personalagents.config import settings as S

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str) -> Callable[[Callable[[], str]], Callable[[], None]]:
    def wrap(fn: Callable[[], str]) -> Callable[[], None]:
        def run() -> None:
            t0 = time.monotonic()
            try:
                detail = fn()
                RESULTS.append((name, True, f"{detail} ({time.monotonic() - t0:.1f}s)"))
            except Exception as e:  # noqa: BLE001 - report every failure, keep going
                RESULTS.append((name, False, f"{type(e).__name__}: {str(e)[:160]}"))

        return run

    return wrap


def _get(url: str, headers: dict[str, str]) -> httpx.Response:
    r = httpx.get(url, headers=headers, timeout=15)
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code} from {httpx.URL(url).host}")
    return r


def need(value: str | None, var: str) -> str:
    if not value:
        raise RuntimeError(f"{var} not set in .env")
    return value


@check("notte")
def notte() -> str:
    from notte_sdk import NotteClient

    client = NotteClient(api_key=need(S.notte_api_key, "NOTTE_API_KEY"))
    client.health_check()
    sessions = client.sessions.list(only_active=False)  # default lists active sessions only
    return f"API healthy, {len(sessions)} session(s) on the account (active + closed)"


@check("notte browser")
def notte_browser() -> str:
    from notte_sdk import NotteClient

    client = NotteClient(api_key=need(S.notte_api_key, "NOTTE_API_KEY"))
    # proxies=False: residential proxies are paid and unnecessary for test sites.
    with client.Session(proxies=False, solve_captchas=False, idle_timeout_minutes=3, max_duration_minutes=5) as s:
        s.execute(type="goto", url="https://example.com")
        md = s.scrape(only_main_content=True)
    return f"session ran, scraped {len(str(md))} chars"


@check("traceroot")
def traceroot_api() -> str:
    key = need(S.traceroot_api_key, "TRACEROOT_API_KEY")
    r = _get(f"{S.traceroot_host_url}/api/v1/public/traces?limit=1", {"Authorization": f"Bearer {key}"})
    return f"HTTP {r.status_code}, traces endpoint readable"


@check("traceroot span")
def traceroot_span() -> str:
    import traceroot
    from traceroot import observe

    traceroot.initialize(api_key=need(S.traceroot_api_key, "TRACEROOT_API_KEY"))

    @observe(name="smoke_test", type="tool")
    def ping() -> str:
        return "pong"

    ping()
    traceroot.flush()
    return "span 'smoke_test' flushed (look in the traceroot UI)"


@check("smol cloud")
def smol_cloud() -> str:
    key = need(S.smol_api_key, "SMOL_API_KEY")
    r = _get(f"{S.smol_base_url}/v1/machines", {"Authorization": f"Bearer {key}"})
    return f"HTTP {r.status_code}, machines endpoint readable"


@check("smol local")
def smol_local() -> str:
    import smol

    ok, reason, hint = smol.local_availability()
    if not ok:
        raise RuntimeError(f"local engine unavailable: {reason} {hint or ''}")
    return "local libkrun engine available"


@check("smol microVM")
def smol_vm() -> str:
    from smol import ConnectOptions, ExecOptions, Machine, MachineConfig, ResourceSpec

    cfg = MachineConfig(
        image="alpine",
        resources=ResourceSpec(cpus=1, memory_mb=512, network=True, allow_hosts=["example.com"]),
    )
    with Machine.create(cfg, ConnectOptions(target="local")) as m:
        allowed = m.exec(["sh", "-c", "wget -q -O- https://example.com | head -c 15"], ExecOptions(timeout=60))
        blocked = m.exec(
            ["sh", "-c", "wget -q -T 5 -O- https://www.google.com >/dev/null 2>&1; echo $?"], ExecOptions(timeout=60)
        )
    if blocked.stdout.strip() == "0":
        raise RuntimeError("allowlist did NOT block www.google.com")
    return f"VM booted; example.com allowed ({allowed.stdout.strip()!r}), google.com blocked"


@check("photon")
def photon() -> str:
    key = need(S.photon_api_key, "PHOTON_API_KEY")
    pid = need(S.photon_project_id, "PHOTON_PROJECT_ID")
    r = _get(
        f"{S.photon_base_url}/v1/projects/{pid}/spaces/count",
        {"Authorization": f"Bearer {key}", "Photon-Version": S.photon_api_version},
    )
    return f"HTTP {r.status_code}, project readable: {r.text[:80]}"


@check("primitive")
def primitive() -> str:
    key = need(S.primitive_api_key, "PRIMITIVE_API_KEY")
    r = _get(f"{S.primitive_base_url}/v1/emails?limit=1", {"Authorization": f"Bearer {key}"})
    return f"HTTP {r.status_code}, inbox readable"


@check("openai")
def openai_check() -> str:
    key = need(S.openai_api_key, "OPENAI_API_KEY")
    r = _get(f"https://api.openai.com/v1/models/{S.model}", {"Authorization": f"Bearer {key}"})
    return f"HTTP {r.status_code}, key can use {S.model}"


@check("docker")
def docker() -> str:
    if not shutil.which("docker"):
        raise RuntimeError("docker not on PATH")
    out = subprocess.run(["docker", "info", "--format", "{{.MemTotal}}"], capture_output=True, text=True, timeout=10)
    if out.returncode != 0:
        raise RuntimeError("Docker daemon not running (orb start)")
    gb = int(out.stdout.strip()) / 1024**3
    img = subprocess.run(["docker", "image", "inspect", "bayline-world:1.0"], capture_output=True, timeout=10)
    return (
        f"up, {gb:.0f} GB; bench image bayline-world:1.0 {'present' if img.returncode == 0 else 'MISSING (make image)'}"
    )


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--vm", action="store_true", help="boot a local smol microVM")
    p.add_argument("--trace", action="store_true", help="send a test span to traceroot")
    p.add_argument("--browser", action="store_true", help="run one Notte browser session")
    args = p.parse_args()

    checks = [notte, traceroot_api, smol_cloud, smol_local, photon, primitive, openai_check, docker]
    if args.vm:
        checks.append(smol_vm)
    if args.trace:
        checks.append(traceroot_span)
    if args.browser:
        checks.append(notte_browser)
    for c in checks:
        c()

    width = max(len(n) for n, _, _ in RESULTS)
    for name, ok, detail in RESULTS:
        print(f"{'✅' if ok else '❌'} {name:<{width}}  {detail}")
    return 0 if all(ok for _, ok, _ in RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
