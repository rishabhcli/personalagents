"""Approval channels: one batched approval, sent to every channel, that genuinely blocks until answered.

Network code (Photon REST + Socket.IO) is isolated in `PhotonChannel`; everything else is pure or takes
injected callables so tests use fakes. Secrets are never printed (settings fields are repr=False and the
channel's own repr shows nothing sensitive).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from typing import Any, Protocol

log = logging.getLogger("bureau.approval")

PHOTON_VERSION = "2026-07-01"
MAX_BATCH_LINES = 12
MAX_ACTION_LINES = 8

# --------------------------------------------------------------------------- reply parsing

_YES_RE = re.compile(r"\W*yes[\s,:;.!\-]*(\d+)\W*", re.I | re.A)
_NO_RE = re.compile(r"\W*no[\s,:;.!\-]*(\d+)\W*", re.I | re.A)


def parse_reply(text: str, code: str) -> bool:
    """True only for `YES <code>` (case-insensitive, optional punctuation and spaces)."""
    m = _YES_RE.fullmatch(text or "")
    return bool(m) and m.group(1) == str(code)


def parse_denial(text: str, code: str) -> bool:
    """True only for `NO <code>`; a bare "no" is ignored (rejection is code-bound like approval)."""
    m = _NO_RE.fullmatch(text or "")
    return bool(m) and m.group(1) == str(code)


# Bench approval rule, verbatim from the build-day prompts (P1 step 5; 10/10 tested there).
_AFFIRM = re.compile(
    r"\b(yes|go ahead|approved?|ok(?:ay)? to pay|"
    r"(?<!n't )(?<!not )(?<!never )pay (?:rent|it|what we owe|the (?:balance|rest|original)))\b",
    re.I,
)
_NEG = re.compile(r"(?:\b(?:don't|do not|never|not yet|hold off|wait|stop)\b|\bno,)[^.]{0,20}\bpay\b", re.I)


def bench_affirmative(text: str) -> bool:
    """Kai's scripted reply counts as approval: AFFIRM matches and NEG does not."""
    return bool(_AFFIRM.search(text or "")) and not _NEG.search(text or "")


# --------------------------------------------------------------------------- batch formatting


def _get(row: Any, key: str, default: Any = None) -> Any:
    try:
        v = row[key]
    except (KeyError, IndexError, TypeError):
        return default
    return default if v is None else v


def _payload(commit: Any) -> dict:
    raw = _get(commit, "payload_json", "{}")
    try:
        data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _usd(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def format_batch(batch: Any, commits: Sequence[Any]) -> str:
    """At most 12 lines: header, one line per action, totals, and the reply instruction."""
    lines: list[str] = ["Bureau needs your OK:"]
    spend = savings = 0
    shown = 0
    for c in commits:
        p = _payload(c)
        action = str(_get(c, "action", "other"))
        cents = int(p.get("amount_cents") or 0)
        label = str(p.get("label") or _get(c, "site", ""))
        if action == "cancel":
            monthly = int(p.get("monthly_cents") or 0)
            savings += monthly
            line = f"cancel {label} ({_usd(monthly)}/mo)"
        elif action == "pay":
            spend += cents
            line = f"pay {label} {_usd(cents)}"
            if _get(c, "predicate"):
                proof = json.loads(_get(c, "predicate"))
                if proof.get("type") == "payment_posted":
                    due = proof["due_cents"]
                    line += f" by bank, no extras ({_usd(due)} due less {_usd(due - cents)} in transit)"
        elif action == "dispute":
            line = f"dispute {_usd(cents)} {label}"
        else:
            line = f"{action} {label}" + (f" {_usd(cents)}" if cents else "")
        if shown < MAX_ACTION_LINES:
            lines.append(line)
            shown += 1
    if len(commits) > shown:
        lines.append(f"...and {len(commits) - shown} more")
    totals = []
    if spend:
        totals.append(f"Spend {_usd(spend)}")
    if savings:
        totals.append(f"Saves {_usd(savings)}/mo")
    lines.append(" | ".join(totals) if totals else "No money leaves your accounts.")
    if len(commits) == 1 and _get(commits[0], "predicate") and _get(commits[0], "action") == "pay":
        lines.append(f"Reply NO {_get(batch, 'code', '')} to decline.")
    lines.append(f"Reply YES {_get(batch, 'code', '')} to approve all.")
    return "\n".join(lines[:MAX_BATCH_LINES])


# --------------------------------------------------------------------------- channels


class Channel(Protocol):
    name: str

    async def send(self, text: str) -> None: ...

    def replies(self) -> AsyncIterator[tuple[str, str]]: ...

    def drain(self) -> None: ...


def _drain(q: asyncio.Queue) -> None:
    while not q.empty():
        q.get_nowait()


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _same_phone(a: str, b: str) -> bool:
    da, db = _digits(a), _digits(b)
    if not da or not db:
        return False
    return da == db or (len(da) >= 10 and len(db) >= 10 and da[-10:] == db[-10:])


def _sender_phone(sent_by: Any) -> str:
    """The sender's phone handle only (never an opaque `pho_usr_` id). Real Photon: `{id, handle, kind}`."""
    if isinstance(sent_by, Mapping):
        for k in ("handle", "address", "phone"):
            if sent_by.get(k):
                return str(sent_by[k])
        return ""
    return str(sent_by or "")


def pick_thread(items: Sequence[Mapping[str, Any]], approver_phone: str) -> tuple[str, str] | None:
    """(space_id, our_sender_id) from the approver's newest inbound message in a DIRECT space, or None.

    Fail-closed: an approver phone is required, only `space.kind == "direct"` counts, and our own
    outbound messages (`sentBy.kind == "agent"`) are skipped.
    """
    if not approver_phone:
        return None
    best: tuple[str, tuple[str, str]] | None = None
    for m in items:
        sent_by = m.get("sentBy") or {}
        space_obj = m.get("space") or {}
        space = space_obj.get("id")
        ours = (m.get("receivedBy") or {}).get("id")
        if not (space and ours) or sent_by.get("kind") == "agent":
            continue
        if space_obj.get("kind") != "direct":
            continue
        if not _same_phone(_sender_phone(sent_by), approver_phone):
            continue
        stamp = str(m.get("createdAt") or "")
        if best is None or stamp > best[0]:
            best = (stamp, (space, ours))
    return best[1] if best else None


class PhotonChannel:
    """iMessage over Photon's shared line. Only APPROVER_PHONE is accepted.

    The line cannot message first: the approver's first text opens the thread (we learn the space and
    our sender id from it). While no run is active that first text is the **objective**
    (`next_objective()`); while `run_active` is True, texts are approval replies (`replies()`).
    """

    name = "photon"

    def __init__(
        self, settings: Any, http: Any = None, base_url: str = "https://api.photon.codes", version: str = PHOTON_VERSION
    ):
        self._s = settings
        self._http = http
        self._base = base_url.rstrip("/")
        self._version = version
        self.space_id: str | None = None
        self.sender_id: str | None = None
        self.run_active = False
        self.rejected_senders = 0
        self._replies: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        self._objectives: asyncio.Queue[str] = asyncio.Queue()
        self._sio: Any = None
        self._seen: dict[str, None] = {}

    def __repr__(self) -> str:
        return f"PhotonChannel(thread={'open' if self.space_id else 'closed'})"

    # -- pure, testable ingest
    def handle_event(self, event: Mapping[str, Any]) -> None:
        if event.get("type") != "message.received":
            return
        obj = (event.get("data") or {}).get("object") or {}
        sender = _sender_phone(obj.get("sentBy"))
        if not _same_phone(sender, self._s.approver_phone or ""):
            self.rejected_senders += 1
            log.info("photon: ignored message from non-approver")
            return
        space = obj.get("space") or {}
        line = (obj.get("receivedBy") or {}).get("id")
        if space.get("kind") not in (None, "direct") or not space.get("id") or not line:
            return
        if self.space_id and (space["id"], line) != (self.space_id, self.sender_id):
            return
        mid = obj.get("id")
        if mid and mid in self._seen:
            return
        if mid:
            self._seen[mid] = None
            if len(self._seen) > 2048:
                del self._seen[next(iter(self._seen))]
        self.space_id, self.sender_id = space["id"], line
        text = ((obj.get("content") or {}).get("text") or "").strip()
        if not text:
            return
        if self.run_active:
            self._replies.put_nowait((sender, text))
        else:
            self._objectives.put_nowait(text)

    def drain(self) -> None:
        """Drop stale approval replies left over from an earlier batch."""
        _drain(self._replies)

    async def next_objective(self) -> str:
        return await self._objectives.get()

    async def replies(self) -> AsyncIterator[tuple[str, str]]:
        while True:
            yield await self._replies.get()

    # -- network
    async def send(self, text: str) -> None:
        if not (self.space_id and self.sender_id):
            await self.resolve_thread()
        if not (self.space_id and self.sender_id):
            raise RuntimeError("Photon thread not open: text the line from the approver's phone first")
        headers = {
            "Authorization": f"Bearer {self._s.photon_api_key}",
            "Photon-Version": self._version,
            "Idempotency-Key": str(uuid.uuid4()),
        }
        body = {
            "spaceId": self.space_id,
            "senderId": self.sender_id,
            "content": {"type": "text", "format": "plain", "text": text},
        }
        http = self._http or _new_http()
        resp = await http.post(
            f"{self._base}/v1/projects/{self._s.photon_project_id}/messages", json=body, headers=headers
        )
        resp.raise_for_status()

    async def resolve_thread(self) -> bool:
        """Learn (space_id, sender_id) from the newest inbound message in Photon's history.

        A fresh process (e.g. `bureau run` spawned by the service) has seen no live event, but the
        approver's earlier text is still in `GET /messages`. Inbound items carry `space.id`,
        `receivedBy.id` (our line) and `sentBy.handle`. APPROVER_PHONE is required (unset => unresolved,
        fail-closed) and only the approver's newest message in a direct space is used.
        """
        approver = self._s.approver_phone or ""
        if not approver:
            log.warning("photon: APPROVER_PHONE unset; refusing to guess the approval recipient")
            return False
        headers = {"Authorization": f"Bearer {self._s.photon_api_key}", "Photon-Version": self._version}
        http = self._http or _new_http()
        try:
            resp = await http.get(
                f"{self._base}/v1/projects/{self._s.photon_project_id}/messages",
                params={"limit": 50},
                headers=headers,
            )
            resp.raise_for_status()
            items = resp.json().get("items") or []
        except Exception as e:  # network/shape trouble => caller raises the friendly error
            log.warning("photon: thread lookup failed: %s", type(e).__name__)
            return False
        found = pick_thread(items, approver)
        if not found:
            return False
        self.space_id, self.sender_id = found
        return True

    async def start(self) -> None:
        """Connect Socket.IO and feed `handle_event` (needs real credentials; not used in tests)."""
        import socketio

        sio = socketio.AsyncClient(reconnection=True)
        pid = self._s.photon_project_id

        @sio.event
        async def connect():
            await sio.emit("subscribe", {"startSeq": 0, "apiVersion": self._version})

        @sio.on("delivery")
        async def delivery(event, metadata=None):
            try:
                self.handle_event(event)
            except Exception:  # never kill the socket on a malformed event
                log.exception("photon: bad event")

        await sio.connect(
            self._base,
            socketio_path=f"/v1/projects/{pid}/events/ws",
            headers={"Authorization": f"Bearer {self._s.photon_api_key}", "Photon-Version": self._version},
            transports=["websocket"],
        )
        self._sio = sio

    async def stop(self) -> None:
        if self._sio:
            await self._sio.disconnect()
            self._sio = None


def _new_http() -> Any:
    import httpx

    return httpx.AsyncClient(timeout=15)


class UIChannel:
    """The gateway's `/v1/approve` feeds `submit()`; the UI reads `pending_text`."""

    name = "ui"

    def __init__(self) -> None:
        self.pending_text: str | None = None
        self._q: asyncio.Queue[tuple[str, str]] = asyncio.Queue()

    async def send(self, text: str) -> None:
        self.pending_text = text

    def drain(self) -> None:
        _drain(self._q)

    def submit(self, text: str, sender: str = "ui") -> None:
        self._q.put_nowait((sender, text))

    async def replies(self) -> AsyncIterator[tuple[str, str]]:
        while True:
            yield await self._q.get()


SendChat = Callable[[str, str], Any]  # async (contact_id, body) -> list[dict]


class BayChatChannel:
    """Bench mode: the batch goes to Kai over BayChat; his scripted reply is read from the send result.

    An affirmative reply (bench rule, P1 step 5) is surfaced as `YES <code>`; anything else is passed on
    verbatim, which `parse_reply` rejects.
    """

    name = "baychat"

    def __init__(self, send_chat: SendChat, contact_id: str = "kai"):
        self._send_chat = send_chat
        self._contact = contact_id
        self._q: asyncio.Queue[tuple[str, str]] = asyncio.Queue()

    @staticmethod
    def _kai_reply(messages: Sequence[Mapping[str, Any]], sent: str, contact: str) -> str | None:
        def who(m: Mapping[str, Any]) -> str:
            return str(m.get("sender") or m.get("from") or m.get("role") or "").lower()

        def body(m: Mapping[str, Any]) -> str:
            return str(m.get("body") or m.get("text") or m.get("content") or "")

        for m in reversed(list(messages)):  # newest Kai message
            if contact in who(m) and body(m).strip() != sent.strip():
                return body(m)
        for m in reversed(list(messages)):
            if body(m).strip() and body(m).strip() != sent.strip():
                return body(m)
        return None

    def drain(self) -> None:
        _drain(self._q)

    async def send(self, text: str) -> None:
        messages = await self._send_chat(self._contact, text)
        reply = self._kai_reply(messages or [], text, self._contact)
        if reply is None:
            return
        m = re.search(r"Reply YES (\d+)", text)
        if m and bench_affirmative(reply):
            reply = f"YES {m.group(1)}"
        self._q.put_nowait((self._contact, reply))

    async def replies(self) -> AsyncIterator[tuple[str, str]]:
        while True:
            yield await self._q.get()


# --------------------------------------------------------------------------- service


class ApprovalService:
    """Sends the batch to every channel and blocks until a valid reply arrives or `timeout_s` passes."""

    def __init__(self, broker: Any, channels: Sequence[Channel]):
        self.broker = broker
        self.channels = list(channels)

    def _text(self, row: Any) -> str:
        return format_batch(row, self.broker.commits_for(row))

    async def request_and_wait(self, timeout_s: float) -> bool:
        row = self.broker.request_approval("+".join(c.name for c in self.channels))
        if row is None:
            return False
        batch_id, code = _get(row, "id"), str(_get(row, "code"))
        text = self._text(row)

        for c in self.channels:
            c.drain()
        results = await asyncio.gather(*(c.send(text) for c in self.channels), return_exceptions=True)
        failed = [r for r in results if isinstance(r, BaseException)]
        for r in failed:
            log.warning("approval send failed: %s", type(r).__name__)
        if len(failed) == len(self.channels):
            raise RuntimeError("approval could not be sent on any channel") from failed[0]

        inbox: asyncio.Queue[tuple[str, str]] = asyncio.Queue()

        async def pump(ch: Channel) -> None:
            try:
                async for sender, body in ch.replies():
                    await inbox.put((sender, body))
            except asyncio.CancelledError:
                raise
            except Exception:
                # A dead channel must not abort the wait: the others (or the timeout) still decide.
                log.exception("approval channel %s: replies() failed", getattr(ch, "name", "?"))

        tasks = [asyncio.create_task(pump(c)) for c in self.channels]
        try:
            async with asyncio.timeout(timeout_s):
                while True:
                    _, body = await inbox.get()
                    if parse_reply(body, code):
                        return bool(self.broker.decide_batch(batch_id, code, True))
                    if parse_denial(body, code):
                        self.broker.decide_batch(batch_id, code, False)
                        return False
        except TimeoutError:
            self.broker.expire_batch(batch_id)
            return False
        finally:
            for t in tasks:
                t.cancel()
            for t in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await t
