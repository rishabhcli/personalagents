"""Bureau Live: an always-on service that queues iMessage requests and runs them one at a time.

Private jobs run locally. Each simulation runs in its own `bureau run` subprocess.
The service streams progress to the dashboard over SSE. iMessage gets approvals and results.
Senders are masked in the feed, logs and queue.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import signal
import sqlite3
import sys
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import imessage
from .photon_relay import PhotonRelay

log = logging.getLogger("bureau.service")

UI_PATH = Path(__file__).parent / "ui" / "live.html"
MAX_REPLIES = 3
MEMBER_CANNOT_APPROVE = "Only the approver's phone can approve payments. Your message reached the hive."
RUN_ID_RE = re.compile(r"\bbureau-(?:small|stage|full)-\d+-\d{8}-\d{6}(?:-(?:tree|adaptive)-[a-f0-9]{6})?\b(?!-)")
PRIVATE_RUN = re.compile(r"personal-[0-9a-f]{24}")
APPROVAL_SHAPED = re.compile(r"\W*(?:yes|no)[\s,:;.!\-]*[0-9]+\W*", re.I)
_ACK_COMMANDS = frozenset(
    {
        "thanks",
        "thank you",
        "thanks so much",
        "thx",
        "ty",
        "got it",
        "sounds good",
        "cool",
        "great",
        "awesome",
        "perfect",
        "nice",
        "k",
        "no thanks",
        "never mind",
        "nevermind",
    }
)
_PENDING_APPROVAL_PHRASES = frozenset(
    {
        "yes go ahead",
        "yes, go ahead",
        "go ahead",
        "do it",
        "approve it",
        "approved",
        "sounds good",
        "sure",
        "ok go ahead",
        "okay go ahead",
        "cancel it",
        "cancel that",
        "never mind",
        "nevermind",
        "don't pay it",
        "do not pay it",
        "hold on",
        "wait",
        "stop",
        "no thanks",
    }
)
STATUSES = ("queued", "running", "done", "failed")

SCHEMA = """
CREATE TABLE IF NOT EXISTS photon_cursors (
  project TEXT PRIMARY KEY,
  seq INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel TEXT NOT NULL,
  sender TEXT NOT NULL,
  text TEXT NOT NULL,
  received_at REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  run_id TEXT,
  outcome_json TEXT,
  external_id TEXT,
  replies INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS requests_external ON requests(channel, external_id) WHERE external_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS replies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  request_id INTEGER NOT NULL,
  kind TEXT NOT NULL,
  text TEXT NOT NULL,
  sent_at REAL NOT NULL
);
"""


# --------------------------------------------------------------------------- pure helpers


def mask_sender(channel: str, raw: str | None) -> str:
    """Phone: last 4 digits. Email: first letter + domain. Anything else: just the channel."""
    raw = (raw or "").strip()
    if channel == "email" and "@" in raw:
        local, _, domain = raw.rpartition("@")
        return f"{local[:1]}***@{domain.lower()}"
    if channel == "imessage":
        digits = re.sub(r"\D", "", raw)
        return f"***{digits[-4:]}" if digits else "***"
    return "dashboard" if channel == "ui" else "***"


_DEMO_PREFIX = re.compile(r"^demo(?: +|[:\-] +)(.*)$", re.I | re.S)


def _demo_objective(text: str) -> tuple[bool, str]:
    """Return (is_demo, objective) for personal-mode simulation requests."""
    if text.casefold() == "demo":
        return True, ""
    m = _DEMO_PREFIX.match(text)
    if not m:
        return False, text
    return True, m.group(1).strip()


def is_approval_shaped(text: str) -> bool:
    """A coded response can never be a new objective."""
    return bool(APPROVAL_SHAPED.fullmatch(" ".join((text or "").split())))


def parse_run_output(stdout: str) -> dict[str, Any]:
    """Pull the summary JSON and `run_id:` line out of a `bureau run` stdout (logs may surround them)."""
    run_id: str | None = None
    for m in re.finditer(r"^run_id:\s*(\S+)", stdout, re.M):
        run_id = m.group(1)
    summary: dict[str, Any] | None = None
    dec = json.JSONDecoder()
    for m in re.finditer(r"^\{\s*$", stdout, re.M):  # a top-level `{` on its own line starts the summary
        try:
            obj, _ = dec.raw_decode(stdout, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict) and "run_id" in obj:
            summary = obj
    if summary and not run_id:
        run_id = summary.get("run_id")
    return {"run_id": run_id, "summary": summary}


def _usd(cents: Any) -> str:
    return f"${int(cents or 0) / 100:,.2f}"


def build_outcome(parsed: dict[str, Any], returncode: int | None, extra: dict[str, Any] | None = None) -> dict:
    s = parsed.get("summary") or {}
    receipt = s.get("receipt") or {}
    out: dict[str, Any] = {
        "status": s.get("status") or ("no summary" if returncode else "unknown"),
        "landed": int(s.get("landed") or 0),
        "returncode": returncode,
        "elapsed_s": s.get("elapsed_s"),
        "openai_usd": s.get("openai_usd"),
        "agents_total": s.get("agents_total"),
        "receipt_emailed": bool(receipt.get("sent") and receipt.get("delivered", True)),
    }
    batches = s.get("batches") or {}
    if not out["landed"] and not batches.get("approved"):
        if batches.get("rejected"):
            out["status"] = "declined"
        elif batches.get("expired"):
            out["status"] = "approval expired"
    if returncode and out["status"] == "done":
        out["status"] = "failed"
    out.update(extra or {})
    return out


def outcome_line(o: dict[str, Any]) -> str:
    if o.get("personal"):
        return o["summary"]
    if o.get("payment") and o.get("status") == "done" and int(o.get("landed") or 0) == 1:
        from .email_channel import payment_receipt

        line = "Simulation complete. " + payment_receipt(o["payment"])
        if o.get("receipt_status"):
            line += f" Email {o['receipt_status']}."
        return line
    if o.get("status") == "declined":
        return "Declined. Nothing was submitted."
    if o.get("status") == "approval expired":
        return "Approval expired. Nothing was submitted."
    if o.get("status") == "stopped: no work delegated":
        return "I couldn’t identify a chore. Nothing was submitted. Try “Pay my power bill” or text HELP."
    if o.get("status") == "no summary":
        return "The run stopped without a verified result. Check Mission Control before trying again."
    n = int(o.get("landed") or 0)
    bits = [f"{n} chore{'s' if n != 1 else ''} landed"]
    if o.get("savings_cents"):
        bits.append(f"saves {_usd(o['savings_cents'])}/mo")
    if o.get("spent_cents") is not None and o.get("cap_cents"):
        bits.append(f"spent {_usd(o['spent_cents'])} of {_usd(o['cap_cents'])} cap")
    line = ", ".join(bits)
    status = str(o.get("status") or "")
    if status and status != "done":
        line = f"Run {status}: {line}"
    else:
        line = f"Done: {line}"
    if o.get("confirmations") and not o.get("payment"):
        line += ". Confirmed: " + ", ".join(o["confirmations"])
    if o.get("receipt_emailed"):
        line += ", receipt emailed"
    return line


# --------------------------------------------------------------------------- store


class RequestStore:
    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._c = sqlite3.connect(str(path), check_same_thread=False)
        self._c.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._c.executescript(SCHEMA)
            self._c.commit()

    @staticmethod
    def _row(r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        d["outcome"] = json.loads(d.pop("outcome_json")) if d.get("outcome_json") else None
        d.pop("external_id", None)
        return d

    def add(
        self,
        channel: str,
        sender: str,
        text: str,
        now: float,
        external_id: str | None = None,
        *,
        run_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Insert a queued request; None when `external_id` was already ingested."""
        with self._lock:
            try:
                cur = self._c.execute(
                    "INSERT INTO requests(channel, sender, text, received_at, external_id, run_id) "
                    "VALUES (?,?,?,?,?,?)",
                    (channel, sender, text, now, external_id, run_id),
                )
            except sqlite3.IntegrityError:
                self._c.rollback()
                return None
            self._c.commit()
            return self.get_locked(cur.lastrowid)

    def cursor(self, project: str) -> int:
        with self._lock:
            r = self._c.execute("SELECT seq FROM photon_cursors WHERE project=?", (project,)).fetchone()
            return r[0] if r else 0

    def save_cursor(self, project: str, seq: int) -> None:
        with self._lock, self._c:
            self._c.execute(
                "INSERT INTO photon_cursors VALUES (?,?) ON CONFLICT(project) DO UPDATE SET seq=max(seq,excluded.seq)",
                (project, seq),
            )

    def external_id(self, rid: int) -> str | None:
        with self._lock:
            row = self._c.execute("SELECT external_id FROM requests WHERE id=?", (rid,)).fetchone()
            return row[0] if row else None

    def get_locked(self, rid: int | None) -> dict[str, Any] | None:
        r = self._c.execute("SELECT * FROM requests WHERE id = ?", (rid,)).fetchone()
        return self._row(r) if r else None

    def get(self, rid: int) -> dict[str, Any] | None:
        with self._lock:
            return self.get_locked(rid)

    def list(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._c.execute("SELECT * FROM requests ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._row(r) for r in rows]

    def add_reply(self, rid: int, kind: str, text: str, now: float) -> dict[str, Any]:
        with self._lock:
            cur = self._c.execute(
                "INSERT INTO replies(request_id, kind, text, sent_at) VALUES (?,?,?,?)", (rid, kind, text, now)
            )
            self._c.commit()
            return {"id": cur.lastrowid, "request_id": rid, "kind": kind, "text": text, "sent_at": now}

    def replies(self, limit: int = 600) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._c.execute("SELECT * FROM replies ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in reversed(rows)]

    def next_queued(self) -> dict[str, Any] | None:
        with self._lock:
            r = self._c.execute("SELECT * FROM requests WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
            return self._row(r) if r else None

    def count(self, status: str) -> int:
        with self._lock:
            return self._c.execute("SELECT COUNT(*) FROM requests WHERE status = ?", (status,)).fetchone()[0]

    def update(self, rid: int, **fields: Any) -> dict[str, Any] | None:
        if "outcome" in fields:
            fields["outcome_json"] = json.dumps(fields.pop("outcome"))
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._lock:
            self._c.execute(f"UPDATE requests SET {cols} WHERE id = ?", (*fields.values(), rid))  # noqa: S608
            self._c.commit()
            return self.get_locked(rid)

    def bump_replies(self, rid: int) -> int:
        """Atomically take one of the MAX_REPLIES slots; returns the new count, or -1 when exhausted."""
        with self._lock:
            cur = self._c.execute(
                "UPDATE requests SET replies = replies + 1 WHERE id = ? AND replies < ?", (rid, MAX_REPLIES)
            )
            self._c.commit()
            if cur.rowcount == 0:
                return -1
            return self._c.execute("SELECT replies FROM requests WHERE id = ?", (rid,)).fetchone()[0]

    def fail_stale_running(self) -> int:
        with self._lock:
            cur = self._c.execute(
                "UPDATE requests SET status = 'failed', outcome_json = ? WHERE status = 'running'",
                (json.dumps({"status": "service restarted", "landed": 0}),),
            )
            self._c.commit()
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            self._c.close()


# --------------------------------------------------------------------------- runner


@dataclass
class RunResult:
    returncode: int
    stdout: str


Runner = Callable[[dict[str, Any], list[str], Callable[[str], None]], Awaitable[RunResult]]


async def subprocess_runner(
    req: dict[str, Any],
    argv: list[str],
    on_run_id: Callable[[str], None],
    runs_dir: Path = Path("runs"),
    relay: PhotonRelay | None = None,
    env_overrides: dict[str, str] | None = None,
) -> RunResult:
    """Each service-launched Photon run gets its own socket, closed before the next job starts."""
    async with relay.link() if relay else contextlib.nullcontext() as child:
        env = os.environ.copy()
        if env_overrides:
            env.update(env_overrides)
        pass_fds = ()
        if child:
            pass_fds = (child.fileno(),)
            env["BUREAU_PHOTON_FD"] = str(child.fileno())
        else:
            env.pop("BUREAU_PHOTON_FD", None)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
            pass_fds=pass_fds,
            start_new_session=True,
        )
        if child:
            child.close()
        try:
            return await _read_run(proc, runs_dir, req["id"], on_run_id)
        finally:
            if proc.returncode is None:
                # asyncio.run unwinds on SIGINT, giving the runner time to release its detached VMs.
                # SIGTERM can exit the interpreter before the sandbox's finally block runs.
                with contextlib.suppress(ProcessLookupError):
                    proc.send_signal(signal.SIGINT)
                try:
                    await asyncio.wait_for(proc.communicate(), 15)
                except TimeoutError:
                    with contextlib.suppress(ProcessLookupError):
                        proc.kill()
                    await proc.communicate()


async def _read_run(proc, runs_dir: Path, request_id: int, on_run_id: Callable[[str], None]) -> RunResult:
    log_dir = runs_dir / "service-logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    announced = False
    with open(log_dir / f"request-{request_id}.log", "w") as f:
        assert proc.stdout is not None
        async for raw in proc.stdout:
            line = raw.decode("utf-8", "replace")
            lines.append(line)
            f.write(line)
            f.flush()
            if len(lines) > 20000:
                del lines[:5000]
            # Only the child's explicit announcement identifies this run. Other runs may be concurrent.
            if not announced and line.startswith("run_id: "):
                match = RUN_ID_RE.fullmatch(line.split()[1])
                if match:
                    announced = True
                    on_run_id(match.group())
    rc = await proc.wait()
    return RunResult(rc, "".join(lines))


# --------------------------------------------------------------------------- service


@dataclass
class ServiceConfig:
    personal: bool = False
    size: str = "small"
    sandbox: str = "host"
    approval: str = "photon"
    lessons: str | None = None
    port: int = 8800
    gateway_url: str = "http://127.0.0.1:8790/"
    public_url: str | None = None
    db_path: str = "runs/service.db"
    runs_dir: str = "runs"
    extra_run_args: list[str] = field(default_factory=list)
    bill_id: str | None = None


class Service:
    MAX_MESSAGE_ATTEMPTS = 5  # then a sequenced iMessage that keeps failing is skipped (logged, never silently)

    def __init__(
        self,
        cfg: ServiceConfig,
        settings: Any = None,
        photon: Any = None,
        email_client: Any = None,
        approver_email: str | None = None,
        runner: Runner | None = None,
        now: Callable[[], float] = time.time,
        store: RequestStore | None = None,
    ):
        self.cfg = cfg
        cfg.approval = "photon"
        self.personal_jobs = {}
        self.conversations = {}
        self.reply_to: dict[int, str] = {}  # request id -> MEMBER_PHONES sender; absent means the approver
        self.review = None
        self.settings = settings
        self.photon = photon
        self.email_client = email_client if cfg.bill_id else None
        self.approver_email = (approver_email or os.environ.get("APPROVER_EMAIL") or "").strip().lower()
        self.now = now
        self.store = store or RequestStore(cfg.db_path)
        self.relay = PhotonRelay(photon) if photon else None
        env_overrides = (
            {"BUREAU_EXECUTOR_MODE": settings.executor_mode} if getattr(settings, "executor_mode", None) else None
        )
        self.runner: Runner = runner or (
            lambda r, a, cb: subprocess_runner(r, a, cb, Path(cfg.runs_dir), self.relay, env_overrides=env_overrides)
        )
        self.active: dict[str, Any] | None = None  # {request_id, run_id, started_at}
        self.last: dict[str, Any] | None = None  # {request_id, run_id, outcome, finished_at}
        self._subs: set[asyncio.Queue] = set()
        self._wake = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self._email_since = now()
        self._ownership = None
        self.stopping = False
        self.loop_retry_s = 1.0
        self.replies_sent: list[tuple[int, str, str]] = []  # (request id, kind, text) — for tests and the audit

    def status(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "last": {k: v for k, v in self.last.items() if k != "outcome"} if self.last else None,
            "queued": self.store.count("queued"),
            "gateway_url": self.cfg.gateway_url,
            "channels": {
                "personal": self.cfg.personal,
                "imessage": bool(self.photon and self.photon.connected),
                "email": self.email_client is not None,
                "traceroot": bool(getattr(self.settings, "traceroot_api_key", None)),
                "notte": bool(getattr(self.settings, "notte_api_key", None)),
                "executor_mode": (
                    "browser"
                    if "--tunnel" in self.cfg.extra_run_args
                    else getattr(self.settings, "executor_mode", "http")
                ),
                "sandbox": self.cfg.sandbox,
                "approval": self.cfg.approval,
            },
        }

    async def live_browsers(self, run_id: str) -> list[dict[str, Any]]:
        """Notte live-viewer URLs of the active run, from its gateway (they only live in that process). Best effort."""
        try:
            import httpx

            async with httpx.AsyncClient(timeout=1.0, trust_env=False) as c:
                r = await c.get(self.cfg.gateway_url.rstrip("/") + "/v1/viewers")
                r.raise_for_status()
                data = r.json()
            # Agent IDs are recycled between runs. Never surface a previous run's session.
            if data["run_id"] != run_id or (self.active or {}).get("run_id") != run_id:
                return []
            return [
                {"agent_id": b["agent_id"], "label": b.get("label", ""), "viewer_url": b["viewer_url"]}
                for b in data["browsers"]
                if b.get("agent_id") and str(b.get("viewer_url") or "").startswith("https://")
            ]
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return []

    # -- events (SSE)
    def _emit(self, event: dict[str, Any]) -> None:
        for q in list(self._subs):
            q.put_nowait(event)

    @staticmethod
    def observation(req: dict[str, Any]) -> dict[str, Any]:
        # Dashboard history needs the task label and run reference, never the conversation.
        return {k: req[k] for k in ("id", "channel", "text", "received_at", "status", "run_id")}

    def history(self):
        return [self.observation(req) for req in self.store.list()]

    def _emit_request(self, req: dict[str, Any] | None) -> None:
        if req:
            self._emit({"type": "request", "request": self.observation(req)})
        self._emit({"type": "status", **self.status()})

    async def sse_iter(self, heartbeat_s: float = 15.0) -> AsyncIterator[str]:
        """Server-sent events: a snapshot first, then one event per change. Cancel to end."""
        q: asyncio.Queue = asyncio.Queue()
        self._subs.add(q)
        try:
            snap = {"type": "snapshot", "requests": self.history(), **self.status()}
            yield f"data: {json.dumps(snap)}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), heartbeat_s)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"data: {json.dumps(ev)}\n\n"
        finally:
            self._subs.discard(q)

    # -- intake
    async def _phone_notice(self, text: str, to: str | None = None) -> None:
        # Photon already retries transient sends with a stable key. Replaying this control
        # message would mint a new key and block newer decisions behind a failed notice.
        try:
            await (self.photon.send(text, to=to) if to else self.photon.send(text))
        except Exception as exc:
            log.warning("iMessage notice unavailable: %s", type(exc).__name__)

    async def _phone_hint(self) -> None:
        await self._phone_notice("Reply YES or NO with the latest four-digit code.")

    async def _phone_command(self, text: str, to: str | None = None) -> bool:
        """Conversation controls never start a model run or enter the public request feed.

        `to` is a MEMBER_PHONES sender: answers go to their thread, and they never get the approval hint.
        """
        command = " ".join(text.casefold().split()).rstrip(".?! ").replace("’", "'")
        reply = imessage.greeting(command, bool(self.cfg.bill_id))
        is_demo, demo_text = _demo_objective(text) if self.cfg.personal else (False, text)
        if self.cfg.personal and to:
            # A member can exercise the simulator, but has no grant for the owner's
            # account, memory or previous task (including STATUS and WHY).
            if is_demo and demo_text:
                return False
            if command in {"thanks", "thank you"}:
                return True
            if not reply or is_demo or command in {"help", "what can you do", "how does this work"}:
                reply = "Personal accounts are private to the owner. Try “DEMO Cancel streaming” for a test run."
            await self._phone_notice(reply, to=to)
            return True
        if self.cfg.personal and is_demo and not demo_text:
            await self._phone_notice("Start a test request with DEMO, for example: “DEMO Pay my power bill”.")
            return True
        if self.cfg.personal and command in {"help", "what can you do", "how does this work"}:
            reply = (
                "Ask about your project notes, say “Review my GitHub work” or “Find bill clues”. "
                "Follow progress and read your report in Beehive Bureau Live. "
                "Start a test request with DEMO."
            )
        if reply:
            await self._phone_notice(reply, to=to)
            return True
        job = self.personal_jobs.get((self.active or self.last or {}).get("run_id"))
        if command == "why" and job and job.status == "done":
            from .personal.conversation import GITHUB

            if job.kind == GITHUB:
                return False
        if job and command in {
            "status",
            "update",
            "why",
            "any updates",
            "how is it going",
            "how's it going",
            "what's the status",
        }:
            reply = job.summary
            if command == "why":
                if job.team and job.team.outputs:
                    reply = "\n".join(f"{name} · {result}" for name, result in job.team.outputs.items())
                else:
                    reply = "\n".join(f"{s['job']} · {s['text']}" for s in job.steps[-4:]) or job.summary
        elif command in {"status", "update", "any updates", "how is it going", "how's it going", "what's the status"}:
            if self.active:
                reply = "I’m waiting for your approval." if self.relay and self.relay.pending else "I’m still on it."
            elif self.last:
                reply = imessage.outcome(self.last["outcome"])
            else:
                reply = "Nothing in progress."
        elif command == "why":
            if self.active:
                reply = "I’m waiting for your approval." if self.relay and self.relay.pending else "I’m still on it."
            else:
                last_outcome = (self.last or {}).get("outcome") or {}
                reply = imessage.why(last_outcome.get("payment"), last_outcome.get("payments"))
        elif command in {"thanks", "thank you", "thanks so much", "thx", "ty"}:
            return True
        elif (
            re.fullmatch(
                r"(?:yes|no|approve|decline|deny|confirm|okay|ok)(?:\s+[0-9]+)?(?:\s+please)?|[0-9]{4}", command
            )
            or re.match(r"^(?:yes|no|approve|decline|deny|confirm|okay|ok)\b[\s,.:!-]*[0-9]", command)
            or re.match(r"^(?:cancel|reject)\b[\s,.:!-]*[0-9]+\b", command)
            or (self.relay and self.relay.pending and command in _PENDING_APPROVAL_PHRASES)
        ):
            if self.relay and self.relay.pending:
                await (self._phone_notice(MEMBER_CANNOT_APPROVE, to=to) if to else self._phone_hint())
            return True
        elif command in _ACK_COMMANDS:
            return True
        else:
            return False
        await self._phone_notice(reply, to=to)
        return True

    async def submit(
        self,
        channel: str,
        raw_sender: str | None,
        text: str,
        external_id: str | None = None,
        reply_to: str | None = None,
    ) -> dict[str, Any] | None:
        text = (text or "").strip()
        if channel != "imessage" or not text or is_approval_shaped(text):
            return None
        if self.cfg.personal and reply_to and not self.photon:
            return None
        if self.photon and await self._phone_command(text, to=reply_to):
            return None
        if not self.cfg.personal:
            # Only personal mode needs the DEMO prefix. Here every request is simulated, so drop the prefix rather
            # than run the word itself as an objective.
            is_demo, demo_text = _demo_objective(text)
            if is_demo and not demo_text:
                await self._phone_notice("Text the chore itself, for example “Pay my power bill”.", to=reply_to)
                return None
            text = demo_text if is_demo else text
        if self.cfg.personal:
            from .personal.live import Job

            is_demo, demo_text = _demo_objective(text)
            if is_demo:
                text = demo_text
                if not text:
                    return None
            else:
                run_id = "personal-" + secrets.token_hex(12)
                job = Job(text, run_id, browser_limit=getattr(self.settings, "max_browsers", None))
                job.sender_key = hashlib.sha256((raw_sender or "").encode()).digest()
                req = self.store.add(
                    channel, mask_sender(channel, raw_sender), job.kind, self.now(), external_id, run_id=run_id
                )
                if req:
                    if reply_to:
                        self.reply_to[req["id"]] = reply_to
                    self.personal_jobs[run_id] = job
                    self._emit_request(req)
                    self._wake.set()
                return req
        if self.cfg.bill_id:
            from . import email_channel as ec

            if not self.email_client or not self.approver_email:
                return None
            if not re.fullmatch(r"pay my forwarded bill[.!]?", text, re.I):
                return None
            statement = await asyncio.to_thread(
                ec.forwarded_statement,
                self.email_client,
                self.approver_email,
                self.cfg.bill_id,
                max(self._email_since, self.now() - 600),
            )
            if not statement:
                await self._phone_notice("Please forward the latest statement so I can verify the bill.", to=reply_to)
                return None
            external_id, total = statement
            # Save a bounded request only. The external email ID stays out of the public dashboard.
            text = f"Pay {self.cfg.bill_id} by bank, no extras. Forwarded statement total {total} cents."
        req = self.store.add(channel, mask_sender(channel, raw_sender), text, self.now(), external_id)
        if req is None:
            return None
        if reply_to:
            self.reply_to[req["id"]] = reply_to
        log.info("request #%s queued via %s from %s", req["id"], channel, req["sender"])
        self._emit_request(req)
        self._wake.set()
        return req

    async def _photon_loop(self) -> None:
        assert self.photon is not None
        phone = getattr(self.settings, "approver_phone", None)
        message = None
        attempts = 0
        while not self.stopping:
            try:
                if message is None:
                    message = await self.photon.next_message()
                member = getattr(message, "member", None)
                if is_approval_shaped(message.text):
                    if member:  # only APPROVER_PHONE answers approvals
                        if self.relay and self.relay.pending:
                            await self._phone_notice(MEMBER_CANNOT_APPROVE, to=member)
                    elif self.relay:
                        accepted = await self.relay.reply(message.text, message.created_at)
                        if not accepted and self.relay.pending:
                            await self._phone_hint()
                elif message.text:
                    extra = {"reply_to": member} if member else {}
                    req = await self.submit(
                        "imessage", member or phone, message.text, external_id=message.message_id, **extra
                    )
                    if req and member:
                        self.reply_to[req["id"]] = member
                self.photon.acknowledge(message.seq)
                message, attempts = None, 0
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("photon loop error: %s", type(e).__name__)
                # Retry durable deliveries in order. The unique message ID also covers a crash before checkpoint.
                attempts = attempts + 1 if message else 0
                if message and not message.seq:
                    message, attempts = None, 0
                elif message and attempts >= self.MAX_MESSAGE_ATTEMPTS:
                    # One message that always fails must not block every later text, including YES/NO replies.
                    log.warning("photon: skipping message seq %s after %s failed attempts", message.seq, attempts)
                    self.photon.acknowledge(message.seq)
                    message, attempts = None, 0
                await asyncio.sleep(self.loop_retry_s)

    # -- replies (at most MAX_REPLIES per request, enforced in the store)
    async def _reply(self, req: dict[str, Any], kind: str, text: str, *, audit: str | None = None) -> bool:
        if req["channel"] != "imessage" or self.photon is None:
            return False
        if any(r[0] == req["id"] and r[1] == kind for r in self.replies_sent):
            return False
        if self.store.bump_replies(req["id"]) < 0:
            return False
        to = self.reply_to.get(req["id"])
        try:
            await (self.photon.send(text, to=to) if to else self.photon.send(text))
        except Exception as e:
            log.warning("reply %s for #%s failed: %s", kind, req["id"], type(e).__name__)
            return False
        recorded = text if audit is None else audit
        self.replies_sent.append((req["id"], kind, recorded))
        self.store.add_reply(req["id"], kind, recorded, self.now())
        return True

    # -- the run queue
    def build_argv(self, req: dict[str, Any]) -> list[str]:
        c = self.cfg
        argv = [
            sys.executable,
            "-m",
            "personalagents.bureau.cli",
            "run",
            f"--objective={req['text']}",  # one token: text starting with '-' must not be parsed as a flag
            "--size",
            c.size,
            "--sandbox",
            c.sandbox,
            "--approval",
            c.approval,
        ]
        if c.lessons:
            argv += ["--lessons", c.lessons]
        if c.bill_id:
            matched = re.fullmatch(
                rf"Pay {re.escape(c.bill_id)} by bank, no extras\. Forwarded statement total (\d+) cents\.", req["text"]
            )
            if not matched or req["channel"] != "imessage" or not self.store.external_id(req["id"]):
                raise ValueError("unpaired bill request")
            argv += ["--bill", c.bill_id, "--statement-cents", matched[1], "--no-receipt"]
        else:
            argv.append("--no-receipt")
        return argv + list(c.extra_run_args)

    async def run_one(self, req: dict[str, Any]) -> None:
        rid = req["id"]
        if req["channel"] != "imessage":
            # Older queues can still hold tasks submitted through retired inputs.
            self._emit_request(self.store.update(rid, status="failed", outcome={"status": "requires iMessage"}))
            return
        started = self.now()
        if PRIVATE_RUN.fullmatch(req.get("run_id") or ""):
            run_id = req["run_id"]
            self.active = {"request_id": rid, "run_id": run_id, "started_at": started}
            self._emit_request(self.store.update(rid, status="running"))
            job = self.personal_jobs.get(run_id)
            if job is None:
                outcome = {
                    "status": "failed",
                    "personal": True,
                    "summary": "Private task interrupted. Please ask again.",
                }
            else:
                if self.cfg.sandbox == "smol" and self.settings:
                    from .personal.review import Team

                    self.review = Team(self.settings, run_id, self.cfg.runs_dir, self.cfg.port)
                # Resolve at execution, so a follow-up queued during a long run sees its completed result.
                key = job.sender_key
                self.conversations = {k: v for k, v in self.conversations.items() if self.now() - v.finished < 3600}
                job.previous = self.conversations.get(key)
                try:
                    outcome = await job.execute(lambda: self._emit({"type": "progress", "id": rid}), self.review)
                    if outcome["status"] == "done" and job.context:
                        self.conversations[key] = replace(job.context, finished=self.now())
                    elif outcome["status"] == "failed" or not job.context:
                        self.conversations.pop(key, None)
                    self.store.update(rid, text=job.objective)
                finally:
                    job.context = None
                    job.sender_key = None
                    self.review = None
            self.last = {"request_id": rid, "run_id": run_id, "outcome": outcome, "finished_at": self.now()}
            self.active = None
            self._emit_request(self.store.update(rid, status=outcome["status"], outcome=outcome))
            # Never copy private GitHub names, titles or URLs to the activity feed or reply audit.
            direct = job.phone_reply if job and outcome["status"] == "done" else ""
            try:
                await self._reply(req, "finish", direct or outcome["summary"], audit=outcome["summary"])
            finally:
                if job:
                    job.phone_reply = ""
            for key, old in list(self.personal_jobs.items())[:-100]:
                if old.status in {"failed", "done"}:
                    del self.personal_jobs[key]
            return
        self.active = {"request_id": rid, "run_id": None, "started_at": started}
        self._emit_request(self.store.update(rid, status="running"))
        announced: list[str] = []

        def on_run_id(run_id: str) -> None:
            if announced or self.active is None:
                return
            announced.append(run_id)
            self.active["run_id"] = run_id
            self._emit_request(self.store.update(rid, run_id=run_id))

        result: RunResult | None = None
        outcome: dict[str, Any]
        try:
            result = await self.runner(req, self.build_argv(req), on_run_id)
            parsed = parse_run_output(result.stdout)
            extra = await self._receipt_figures(parsed)
            outcome = build_outcome(parsed, result.returncode, extra)
            run_id = parsed.get("run_id") or (announced[0] if announced else None)
            ok = bool(parsed.get("summary")) and outcome["status"] == "done" and result.returncode == 0
            if self.cfg.bill_id and ok:
                from . import email_channel as ec

                summary = parsed["summary"]
                ok = bool(
                    summary.get("payment") and summary.get("bill_id") == self.cfg.bill_id and outcome["landed"] == 1
                )
                if ok:
                    payment = outcome["payment"] = summary["payment"]
                    try:
                        await asyncio.to_thread(
                            self.email_client.reply, self.store.external_id(rid), ec.payment_receipt(payment)
                        )
                        outcome["receipt_status"] = "reply accepted"
                    except Exception:
                        outcome["receipt_status"] = "reply unconfirmed"
                else:
                    outcome["status"] = "unverified"
        except asyncio.CancelledError:
            self.store.update(rid, status="failed", outcome={"status": "service stopped", "landed": 0})
            raise
        except Exception as e:  # a broken runner must not stop the queue
            log.exception("run for #%s crashed", rid)
            outcome = {"status": f"crashed: {type(e).__name__}", "landed": 0}
            run_id, ok = (announced[0] if announced else None), False
        updated = self.store.update(rid, status="done" if ok else "failed", run_id=run_id, outcome=outcome)
        self.last = {"request_id": rid, "run_id": run_id, "outcome": outcome, "finished_at": self.now()}
        self.active = None
        self._emit_request(updated)
        await self._reply(req, "finish", imessage.outcome(outcome))

    async def _receipt_figures(self, parsed: dict[str, Any]) -> dict[str, Any]:
        """Spent / cap / monthly savings from the finished run's own database (never from model text)."""
        s = parsed.get("summary") or {}
        run_dir = s.get("run_dir")
        if not run_dir or not (Path(run_dir) / "bureau.db").exists():
            return {}
        from personalagents.bureau import email_channel as ec

        try:
            data, landed = await asyncio.to_thread(ec.run_receipt_data, Path(run_dir) / "bureau.db", s.get("run_id"))
        except Exception as e:
            log.warning("receipt figures unavailable: %s", type(e).__name__)
            return {}
        extra = {k: data.get(k) for k in ("spent_cents", "cap_cents", "savings_cents")}
        extra["results"] = [
            {key: row.get(key) for key in ("action", "label", "amount_cents", "monthly_cents")} for row in landed[:3]
        ]
        extra["confirmations"] = [r["confirmation"] for r in landed if r.get("confirmation")][:8]
        payments = [r["payment"] for r in landed if r.get("payment")]
        if not self.cfg.bill_id and len(payments) == 1:
            extra["payment"] = payments[0]
        elif not self.cfg.bill_id and len(payments) > 1:
            extra["payments"] = payments
        if not landed:
            from .progress import unfinished

            try:
                extra.update(await asyncio.to_thread(unfinished, run_dir))
            except Exception as e:  # the reply still goes out, just without the breakdown
                log.warning("run progress unavailable: %s", type(e).__name__)
        return extra

    async def _worker(self) -> None:
        while not self.stopping:
            req = self.store.next_queued()
            if req is None:
                self._wake.clear()
                if self.store.next_queued() is None:
                    await self._wake.wait()
                continue
            await self.run_one(req)

    # -- lifecycle
    async def start(self) -> None:
        if self.cfg.db_path != ":memory:":
            # A second server must not mark a live request as interrupted or race its worker.
            lock = Path(f"{self.cfg.db_path}.lock").open("a")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                lock.close()
                raise RuntimeError("Beehive Bureau Live is already running with this queue") from None
            self._ownership = lock
        stale = self.store.fail_stale_running()
        if stale:
            log.warning("%d request(s) were running when the service last stopped: marked failed", stale)
        if self.photon is not None:
            project = self.settings.photon_project_id
            self.photon.cursor = self.store.cursor(project)
            self.photon.save_cursor = lambda seq: self.store.save_cursor(project, seq)
            await self.photon.start()
            self._tasks.append(asyncio.create_task(self._photon_loop()))
        self._tasks.append(asyncio.create_task(self._worker()))

    async def stop(self) -> None:
        self.stopping = True
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        self._tasks.clear()
        if self.photon is not None:
            with contextlib.suppress(Exception):
                await self.photon.stop()
        if self._ownership:
            self._ownership.close()
            self._ownership = None


# --------------------------------------------------------------------------- web app


def create_app(service: Service):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(_app):
        await service.start()
        try:
            yield
        finally:
            await service.stop()

    app = FastAPI(title="Beehive Bureau Live", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/hive", StaticFiles(directory=UI_PATH.parent / "hive"), name="hive")

    if service.cfg.personal:
        from .personal import result_path

        @app.middleware("http")
        async def local_only(request: Request, call_next):
            if service.review is not None and (tier := service.review.identity(request)):
                if request.method != "POST" or request.url.path not in {"/v1/agent/next", "/v1/llm", "/v1/finish"}:
                    return JSONResponse({"error": "review only"}, status_code=403)
                try:
                    return JSONResponse(await service.review.handle(request, tier))
                except HTTPException as exc:
                    return JSONResponse({"error": "review unavailable"}, status_code=exc.status_code)
            host = request.headers.get("host")
            allowed = {f"{name}:{service.cfg.port}" for name in ("127.0.0.1", "localhost", "[::1]")}
            # The landing page links here. A top-level visit to the static page carries no private
            # data, and every API call it then makes is same-origin. Everything else stays local.
            opening = (
                request.method == "GET"
                and request.url.path == "/"
                and request.headers.get("sec-fetch-mode") == "navigate"
                and request.headers.get("sec-fetch-dest") == "document"
            )
            sites = {"same-origin", "none", "same-site", "cross-site"} if opening else {"same-origin", "none"}
            if (
                host not in allowed
                or not request.client
                or request.client.host not in {"127.0.0.1", "::1"}
                or any(k in request.headers for k in ("forwarded", "x-forwarded-for", "cf-connecting-ip"))
                or request.headers.get("sec-fetch-site", "same-origin") not in sites
                or request.headers.get("origin", f"http://{host}") != f"http://{host}"
                or (request.method == "POST" and request.headers.get("origin") != f"http://{host}")
            ):
                return JSONResponse({"error": "local dashboard only"}, status_code=403)
            response = await call_next(request)
            response.headers.update(
                {"Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"}
            )
            return response

        @app.get("/api/personal/{run_id}/browser")
        async def public_browser_frame(run_id: str, frame: int | None = None):
            from fastapi import Response

            job = service.personal_jobs.get(run_id)
            data = job.frames.get(frame if frame is not None else job.frame_no) if job else None
            if not data:
                raise HTTPException(404, "no public browser frame")
            return Response(data, media_type="image/jpeg", headers={"X-Content-Type-Options": "nosniff"})

        @app.get("/api/personal/{run_id}/report")
        async def read_report(run_id: str, request: Request):
            from .personal import read_report_text

            if not PRIVATE_RUN.fullmatch(run_id) or request.headers.get("x-bureau") != "report":
                raise HTTPException(404, "Unknown report")
            job = service.personal_jobs.get(run_id)
            ready = (
                job.result
                if job
                else any(r["run_id"] == run_id and r["status"] == "done" for r in service.store.list())
            )
            if not ready:
                raise HTTPException(404, "Report pending")
            try:
                content = await asyncio.to_thread(read_report_text, run_id)
            except (OSError, ValueError, UnicodeError):
                raise HTTPException(404, "Report unavailable") from None
            return JSONResponse({"report": content}, headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        return UI_PATH.read_text()

    @app.get("/api/requests")
    async def requests_feed() -> JSONResponse:
        return JSONResponse({"requests": service.history(), **service.status()})

    @app.get("/api/runs/{run_id}")
    async def run_detail(run_id: str, after: int = 0) -> JSONResponse:
        """One run's live view (feed, agents, gates, proof), read from the run's own database."""
        if PRIVATE_RUN.fullmatch(run_id) and service.cfg.personal:
            job = service.personal_jobs.get(run_id)
            if job:
                return JSONResponse(job.view(run_id))
            previous = next((r for r in service.store.list() if r["run_id"] == run_id), None)
            if not previous:
                raise HTTPException(404, "no private task")
            return JSONResponse(
                {
                    "run": {
                        "id": run_id,
                        "status": previous["status"],
                        "mode": "personal",
                        "objective": previous["text"],
                    },
                    "has_result": previous["status"] == "done" and result_path(run_id).is_file(),
                    "steps": [
                        {"job": "Planner", "text": (previous["outcome"] or {}).get("summary", "Task interrupted.")}
                    ],
                    "agents": [],
                    "browsers": [],
                    **(previous["outcome"] or {}).get("activity", {}),
                }
            )
        if not RUN_ID_RE.fullmatch(run_id):
            raise HTTPException(404, "no such run")
        db = Path(service.cfg.runs_dir) / run_id / "bureau.db"
        if not db.exists():
            raise HTTPException(404, "run has no database yet")
        from personalagents.bureau.observe import run_view

        try:
            view = await asyncio.to_thread(run_view, db, max(0, after))
        except sqlite3.Error as e:  # the run may be creating its schema this very second
            raise HTTPException(503, f"run database busy: {type(e).__name__}") from None
        active = service.active or {}
        view["browsers"] = await service.live_browsers(run_id) if active.get("run_id") == run_id else []
        return JSONResponse(view)

    @app.get("/api/status")
    async def status() -> JSONResponse:
        return JSONResponse(service.status())

    @app.get("/api/events")
    async def events() -> StreamingResponse:
        return StreamingResponse(
            service.sse_iter(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app
