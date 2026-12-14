"""`bureau serve`: the always-on Bureau Live service (request queue + dashboard on :8800)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import shutil
import subprocess
import sys

from personalagents.bureau import cli

log = logging.getLogger(__name__)


def keep_awake() -> subprocess.Popen | None:
    """Hold a macOS idle-sleep assertion for as long as this process lives.

    A sleeping Mac drops the Photon socket and pauses child runs mid-deadline, so texts go unanswered and
    approvals time out. `-i` blocks idle sleep; `-s` also keeps a lid-closed Mac awake while on AC power
    (macOS still sleeps a lid-closed Mac on battery). `-w <pid>` exits on its own when the listener exits.
    """
    if sys.platform != "darwin" or not (exe := shutil.which("caffeinate")):
        return None
    return subprocess.Popen(
        [exe, "-i", "-s", "-w", str(os.getpid())],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


@cli.register_group
def _serve_group(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("serve", help="always-on service: observe work requested through iMessage")
    p.add_argument("--port", type=int, default=8800)
    p.add_argument(
        "--personal", action="store_true", help="local Aside and enrolled accounts. Prefix simulations with DEMO"
    )
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--size", choices=["small", "stage", "full"], default="small")
    p.add_argument("--sandbox", choices=["host", "smol"], default="host")
    p.add_argument("--swarm-policy", choices=["flat", "tree", "adaptive"], help="worker policy for each request")
    p.add_argument("--approval", default="photon", choices=["photon"], help="approve by iMessage")
    p.add_argument("--bill", help="pair one verified Primitive statement with a Photon payment request")
    p.add_argument("--tunnel", action="store_true", help="require browser submission in child runs")
    p.add_argument("--lessons", default=None, help="lessons.json for runs; auto = runs/lessons.json")
    p.add_argument("--no-photon", action="store_true", help="do not listen for iMessage requests")
    p.add_argument("--no-email", action="store_true", help="do not poll the Primitive inbox")
    p.add_argument("--gateway-url", help="where each run's Mission Control lives")
    p.add_argument("--public-url", default=None, help="dashboard URL for replies (omit to keep local links off phones)")
    p.add_argument("--db", default="runs/service.db")
    p.add_argument("--allow-sleep", action="store_true", help="let macOS idle-sleep while listening")
    p.set_defaults(func=cmd_serve)


def cmd_serve(a: argparse.Namespace) -> int:
    import uvicorn

    from personalagents.bureau.approval import PhotonChannel, _phone, _phone_set
    from personalagents.bureau.service import Service, ServiceConfig, create_app
    from personalagents.bureau.settings import BureauSettings

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    s = BureauSettings.from_env()
    if a.personal:
        if a.host not in {"127.0.0.1", "::1"} or a.public_url or a.bill or a.tunnel or a.gateway_url:
            raise SystemExit("Personal mode requires a loopback host and no public URL, tunnel or forwarded-bill mode.")
        a.no_email = True
        a.sandbox = "smol"
        a.swarm_policy = a.swarm_policy or "tree"
    photon = None
    if not a.no_photon:
        if s.photon_api_key and s.photon_project_id and _phone(s.approver_phone) and _phone_set(s.photon_shared_line):
            photon = PhotonChannel(s)
        else:
            raise SystemExit(
                "iMessage requires PHOTON_API_KEY, PHOTON_PROJECT_ID, APPROVER_PHONE and PHOTON_SHARED_LINE. "
                "Use --no-photon to run without iMessage."
            )
    email_client = None
    approver_email = None
    if a.bill and not a.no_email:
        from personalagents.bureau import email_channel as ec

        approver_email = ec._approver(s)
        if approver_email and ec.PrimitiveClient(s)._key:
            email_client = ec.PrimitiveClient(s)
    lessons = a.lessons
    if lessons == "auto":
        from pathlib import Path

        lessons = "runs/lessons.json" if Path("runs/lessons.json").exists() else None
    if a.bill and (not photon or not email_client):
        raise SystemExit("--bill needs configured Photon and Primitive channels and Photon approval")
    extra = ["--tunnel"] if a.tunnel else []
    if a.swarm_policy:
        if a.bill and a.swarm_policy != "flat":
            raise SystemExit("--bill needs --swarm-policy flat")
        extra.extend(["--swarm-policy", a.swarm_policy])
    cfg = ServiceConfig(
        personal=a.personal,
        bill_id=a.bill,
        extra_run_args=extra,
        size=a.size,
        sandbox="smol" if a.bill else a.sandbox,
        approval=a.approval,
        lessons=lessons,
        port=a.port,
        gateway_url=a.gateway_url or f"http://{s.gateway_host}:{s.gateway_port}/",
        public_url=a.public_url,
        db_path=a.db,
    )
    svc = Service(cfg, settings=s, photon=photon, email_client=email_client, approver_email=approver_email)
    if photon and not getattr(a, "allow_sleep", False) and keep_awake():
        log.info("holding an idle-sleep assertion while listening for iMessage")
    print(
        f"Beehive Bureau Live on http://{a.host}:{a.port}/  photon={'connecting' if photon else 'off'} "
        f"email={'on' if email_client else 'off'} approval={cfg.approval}"
    )
    try:
        # open SSE streams never end on their own: without a timeout a restart hangs forever
        uvicorn.run(
            create_app(svc),
            host=a.host,
            port=a.port,
            log_level="warning",
            timeout_graceful_shutdown=3,
            proxy_headers=not a.personal,
        )
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    return 0
