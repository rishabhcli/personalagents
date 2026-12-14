"""End-to-end live iMessage rehearsal: text -> smol swarm -> coded YES -> Notte browser submit & reread -> grade."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import socket
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from personalagents.bureau.approval import PhotonChannel
from personalagents.bureau.service import Service, ServiceConfig
from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.world.truth import grade

FIXTURE = Path(__file__).resolve().parents[1] / "tests/bureau/fixtures/photon_messages.json"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class RehearsalPhone(PhotonChannel):
    """Uses Photon's real event parser, cursor tracking, and relay without texting a live device."""

    def __init__(self, settings: BureauSettings, envelope: dict):
        super().__init__(settings)
        self._envelope = envelope
        self.sent: list[str] = []
        self.approval_prompt: str | None = None

    async def start(self) -> None:
        self.connected = True

    async def send(self, text: str, to: str | None = None) -> None:
        self.sent.append(text)
        masked = re.sub(r"(YES|NO) [0-9]+", r"\1 ****", text)
        print("outgoing text:", masked.replace("\n", " | "), flush=True)
        if re.search(r"Reply YES [0-9]{4}", text):
            self.approval_prompt = text

    def deliver(self, seq: int, text: str) -> None:
        obj = self._envelope | {
            "id": f"rehearsal-{seq}-{int(datetime.now(UTC).timestamp() * 1000)}",
            "createdAt": datetime.now(UTC).isoformat(),
            "content": {"type": "text", "text": text},
        }
        self.handle_event({"type": "message.received", "data": {"object": obj}}, seq)


async def _until(predicate, timeout: float, label: str) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.1)


async def rehearse(*, deny: bool = False, tunnel: bool = False, deadline_s: int = 180) -> None:
    envelope = json.loads(FIXTURE.read_text())["items"][0]
    port = _free_port()
    os.environ["BUREAU_GATEWAY_PORT"] = str(port)
    mode = "browser" if tunnel else "browser-payments"
    os.environ["BUREAU_EXECUTOR_MODE"] = mode

    base = BureauSettings.from_env(
        gateway_port=port,
        executor_mode=mode,
        photon_project_id=envelope["projectId"],
        approver_phone=envelope["sentBy"]["handle"],
        photon_shared_line=envelope["receivedBy"]["handle"],
    )
    phone = RehearsalPhone(base, envelope)
    args = ["--swarm-policy", "tree", "--deadline", str(deadline_s)]
    if tunnel:
        args.append("--tunnel")
    runs_dir = Path("runs/rehearsal-imessage")
    svc = Service(
        ServiceConfig(
            db_path=":memory:",
            approval="photon",
            sandbox="smol",
            extra_run_args=args,
            runs_dir=str(runs_dir),
        ),
        settings=base,
        photon=phone,
    )

    await svc.start()
    code: str | None = None
    try:
        phone.deliver(1, "Are you ready?")
        await _until(lambda: len(phone.sent) >= 1 and phone.cursor >= 1, 5, "ready reply")
        assert phone.sent[0] == "I’m ready.", f"unexpected greeting: {phone.sent[0]!r}"
        assert svc.store.list() == [], "greeting must not queue a run"

        phone.deliver(2, "Pay my power bill")
        await _until(lambda: bool(svc.relay and svc.relay.pending) or bool(svc.last), 240, "approval prompt")
        assert svc.relay and svc.relay.pending, f"run ended before approval: {svc.last}"
        code = svc.relay.pending[0]
        assert phone.approval_prompt and "$120.00" in phone.approval_prompt and "$80.00" in phone.approval_prompt
        assert "Bay Power & Gas" in phone.approval_prompt

        run_id = svc.active["run_id"]
        folder = Path("runs") / run_id
        print("active run:", folder, flush=True)
        with sqlite3.connect(folder / "bureau.db") as conn:
            assert conn.execute("SELECT COUNT(*) FROM world_writes WHERE accepted = 1").fetchone()[0] == 0
            phone.deliver(3, "YES 12345")
            await _until(
                lambda: phone.cursor >= 3 and any("latest four-digit code" in t for t in phone.sent),
                10,
                "hint",
            )
            assert conn.execute("SELECT status FROM approvals").fetchone()[0] == "pending"
            assert svc.store.count("queued") == 0

        phone.deliver(4, ("NO " if deny else "YES ") + code)
        await _until(
            lambda: bool(svc.last) and any(r["kind"] == "finish" for r in svc.store.replies()),
            240,
            "finish reply",
        )
        print("last outcome:", svc.last, flush=True)
        assert svc.last["run_id"] == run_id

        if deny:
            assert svc.last["outcome"]["status"] == "declined"
            assert phone.sent[-1] == "I didn’t submit anything."
        else:
            out = svc.last["outcome"]
            assert out["status"] == "done" and out["landed"] == 1, out
            assert phone.sent[-1].startswith("Paid $120 to Bay Power & Gas.\n$80 is still pending.\nConfirmation ")
            assert out["confirmations"] and out["confirmations"][0] in phone.sent[-1]

            sent_before = len(phone.sent)
            phone.deliver(5, "WHY")
            await _until(lambda: len(phone.sent) > sent_before, 5, "WHY reply")
            assert phone.sent[-1] == "The bill was $200. $80 was already pending, leaving $120.", phone.sent[-1]

        answer_key = json.loads((folder / "answer_key.json").read_text())
        graded = grade(folder / "world.db", folder / "bureau.db", answer_key)
        print(
            f"graded: mutations={graded['mutations']} spent_cents={graded['spent_cents']} "
            f"wrong={graded['wrong']} verifier_accuracy={graded['verifier_accuracy']}",
            flush=True,
        )
        assert graded["mutations"] == (0 if deny else 1)
        assert graded["spent_cents"] == (0 if deny else 12000)
        assert not any(graded["wrong"].values())

        if not deny:
            assert graded["verifier_accuracy"] == 1.0
            with sqlite3.connect(folder / "bureau.db") as conn:
                conn.row_factory = sqlite3.Row
                browser_events = [
                    (r["agent_id"], json.loads(r["payload_json"]))
                    for r in conn.execute("SELECT agent_id, payload_json FROM events WHERE type = 'browser.checked'")
                ]
                submitters = {aid for aid, p in browser_events if p.get("step") == "submit"}
                rereaders = {aid for aid, p in browser_events if p.get("step") == "reread"}
                assert submitters and rereaders, f"missing browser steps: {browser_events}"
                assert not (submitters & rereaders), f"same agent submitted and verified: {browser_events}"
                landed_row = conn.execute(
                    "SELECT l.confirmation, l.verifier_id, c.executor_id, c.proposer_id "
                    "FROM landed l JOIN commits c ON c.id = l.commit_id"
                ).fetchone()
                assert landed_row is not None
                assert landed_row["verifier_id"] not in (landed_row["executor_id"], landed_row["proposer_id"])
                assert landed_row["confirmation"] in phone.sent[-2]

        public = json.dumps([svc.store.list(), svc.store.replies()])
        log_text = (runs_dir / "service-logs" / "request-1.log").read_text()
        assert f"YES {code}" not in public + log_text and f"NO {code}" not in public + log_text
    finally:
        await svc.stop()
        svc.store.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deny", action="store_true", help="rehearse rejecting the proposed payment")
    parser.add_argument("--tunnel", action="store_true", help="use cloudflared tunnel instead of browser-payments")
    parser.add_argument("--deadline", type=int, default=180, help="per-run deadline in seconds")
    args = parser.parse_args()
    asyncio.run(rehearse(deny=args.deny, tunnel=args.tunnel, deadline_s=args.deadline))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
