"""`bureau inbox`: Bureau's Primitive email inbox (address, watch for objectives, send a run receipt)."""

from __future__ import annotations

import argparse
import asyncio
import time
from pathlib import Path

from personalagents.bureau.cli import register_group


@register_group
def _inbox_group(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("inbox", help="Beehive Bureau's Primitive email inbox")
    s = p.add_subparsers(dest="inbox_cmd", required=True)
    s.add_parser("address", help="print the address to email (the approver must email it once)").set_defaults(
        func=_address
    )
    w = s.add_parser("watch", help="poll for objectives emailed by APPROVER_EMAIL")
    w.add_argument("--start", action="store_true", help="start a run per objective, then email the receipt")
    w.add_argument("--once", action="store_true", help="poll once and exit")
    w.add_argument("--poll", type=float, default=5.0)
    w.add_argument("--approval", default="ui", help="e.g. ui or photon,email (passed to run_bureau)")
    w.add_argument("--size", default="small")
    w.set_defaults(func=_watch)
    r = s.add_parser("receipt", help="email the receipt for a finished run from its db")
    r.add_argument("--run", required=True)
    r.add_argument("--to", help="default APPROVER_EMAIL")
    r.add_argument("--db", help="default runs/<run>/bureau.db")
    r.add_argument("--trace-url")
    r.set_defaults(func=_receipt)


def _client():
    from personalagents.bureau.email_channel import PrimitiveClient
    from personalagents.bureau.settings import BureauSettings

    return PrimitiveClient(BureauSettings.from_env())


def _address(a: argparse.Namespace) -> int:
    addr = _client().inbox_address()
    print(addr)
    print(
        f"Email {addr} once from APPROVER_EMAIL: Primitive only lets new accounts send to addresses that emailed first."
    )
    return 0


def _receipt(a: argparse.Namespace) -> int:
    import os

    from personalagents.bureau import email_channel as ec

    to = a.to or os.environ.get("APPROVER_EMAIL")
    if not to:
        print("need --to or APPROVER_EMAIL")
        return 2
    db = Path(a.db) if a.db else Path("runs") / a.run / "bureau.db"
    summary, landed = ec.run_receipt_data(db, a.run)
    summary["run_id"] = a.run
    res = ec.send_receipt(_client(), to, summary, landed, a.trace_url)
    print(res)
    return 0 if res["delivered"] else 1


def _watch(a: argparse.Namespace) -> int:
    import os

    from personalagents.bureau import email_channel as ec

    client = _client()
    approver = os.environ.get("APPROVER_EMAIL", "")
    if not approver:
        print("APPROVER_EMAIL is not set")
        return 2
    print(f"watching {client.inbox_address()} for mail from the approver")
    since = time.time()
    done: set[str] = set()
    while True:
        for obj in ec.intake(client, since, approver):
            if obj.email_id in done:
                continue
            done.add(obj.email_id)
            print(f"objective from email {obj.email_id}: {obj.text[:200]!r}")
            if a.start:
                from personalagents.bureau.runner import run_bureau

                summary = asyncio.run(run_bureau(obj.text, size=a.size, approval=a.approval, suppress_receipt=True))
                run_dir = Path(summary.get("run_dir", ""))
                if (run_dir / "bureau.db").exists():
                    s, landed = ec.run_receipt_data(run_dir / "bureau.db", run_dir.name)
                    client.reply(obj.email_id, ec.receipt_text(s, landed, summary.get("trace_url")))
        if a.once:
            return 0
        time.sleep(a.poll)
