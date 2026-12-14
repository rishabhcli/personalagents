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
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from . import imessage

log = logging.getLogger("bureau.approval")

PHOTON_VERSION = "2026-07-01"
MAX_BATCH_LINES = 12
MAX_ACTION_LINES = 8

# --------------------------------------------------------------------------- reply parsing

_YES_RE = re.compile(r"\W*yes[\s,:;.!\-]*([0-9]+)\W*", re.I)
_NO_RE = re.compile(r"\W*no[\s,:;.!\-]*([0-9]+)\W*", re.I)


def _norm_reply(text: str | None) -> str:
    return " ".join((text or "").split())


def parse_reply(text: str, code: str) -> bool:
    """True only for `YES <code>` (case-insensitive, optional punctuation and spaces)."""
    m = _YES_RE.fullmatch(_norm_reply(text))
    return bool(m) and m.group(1) == str(code)


def parse_denial(text: str, code: str) -> bool:
    """True only for `NO <code>`; a bare "no" is ignored (rejection is code-bound like approval)."""
    m = _NO_RE.fullmatch(_norm_reply(text))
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


def format_batch(batch: Any, commits: Sequence[Any], *, phone: bool = False) -> str:
    """At most 12 lines: header, one line per action, totals, and the reply instruction."""
    lines: list[str] = ["Beehive Bureau needs your OK (simulated accounts):"]
    spend = savings = 0
    shown = 0
    note = ""
    for c in commits:
        p = _payload(c)
        action = str(_get(c, "action", "other"))
        proof = json.loads(_get(c, "predicate") or "{}")
        cents = int(proof.get("amount_cents") or p.get("amount_cents") or 0)
        label = str(p.get("label") or _get(c, "site", ""))
        if phone:
            label = imessage.label(proof.get("display_name") or label)
        if action == "cancel":
            monthly = int(p.get("monthly_cents") or 0)
            savings += monthly
            line = f"cancel {label} ({_usd(monthly)}/mo)"
        elif action == "pay":
            spend += cents
            line = f"pay {_usd(cents)} to {label}" if phone else f"pay {label} {_usd(cents)}"
            if proof.get("type") == "payment_posted":
                due = proof["due_cents"]
                if phone:
                    pending = sum(proof.get("pending", {}).values())
                    if len(commits) == 1:
                        line += " from your test bank account"
                        note = f"{_usd(pending)} of {_usd(due)} is already pending. " if pending else ""
                        note += "No fees or add-ons."
                    else:
                        line += " by bank transfer, no extras"
                        if pending:
                            line += f" ({_usd(pending)} pending)"
                else:
                    line += f" by bank, no extras ({_usd(due)} due less {_usd(due - cents)} in transit)"
        elif action == "dispute":
            line = f"dispute the {_usd(cents)} charge from {label}" if phone else f"dispute {_usd(cents)} {label}"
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
    if phone:
        code = _get(batch, "code", "")
        if len(commits) == 1:
            lines = [f"Should I {lines[1]}?" if note else f"Should I {lines[1]} on your test account?"]
            if note:
                lines.append(note)
        else:
            lines[0] = f"Approve all {len(commits)} changes to your test accounts?"
            if totals:
                lines.append(" · ".join(totals))
        lines.append(f"Reply YES {code} or NO {code}.")
        return "\n".join(lines)
    lines.append(" | ".join(totals) if totals else "No money leaves your accounts.")
    # Always offer both choices, including when a long batch fills the line budget.
    decline = f"Reply NO {_get(batch, 'code', '')} to decline."
    if len(lines) + 2 > MAX_BATCH_LINES:
        lines[-1] += " " + decline
    else:
        lines.append(decline)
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


def _phone(value: str | None) -> str:
    """Allow display punctuation and a US local number, never compare international suffixes."""
    digits = re.sub(r"[ ().-]", "", value or "")
    if re.fullmatch(r"[0-9]{10}", digits):
        return "+1" + digits
    if re.fullmatch(r"1[0-9]{10}", digits):
        return "+" + digits
    return digits if re.fullmatch(r"\+[1-9][0-9]{7,14}", digits) else ""


def _same_phone(a: str, b: str) -> bool:
    normalized = _phone(a)
    return bool(normalized) and normalized == _phone(b)


def _phone_set(value: str | None) -> frozenset[str]:
    """Comma-separated phones (PHOTON_SHARED_LINE, MEMBER_PHONES), normalized; invalid entries are dropped."""
    return frozenset(p for p in (_phone(part) for part in (value or "").split(",")) if p)


def _on_our_line(receiver: Any, shared_line: str | None) -> bool:
    lines = _phone_set(shared_line)
    return not lines or _phone(_sender_phone(receiver)) in lines


def _sender_phone(sent_by: Any) -> str:
    """The sender's phone handle only (never an opaque `pho_usr_` id). Real Photon: `{id, handle, kind}`."""
    if isinstance(sent_by, Mapping):
        for k in ("handle", "address", "phone"):
            if sent_by.get(k):
                return str(sent_by[k])
        return ""
    return str(sent_by or "")


def _parse_ts(value: Any) -> float | None:
    """Parse an ISO-8601 string or epoch seconds into a UTC timestamp, or None."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.timestamp()


def pick_thread(
    items: Sequence[Mapping[str, Any]], approver_phone: str, shared_line: str | None = None
) -> tuple[str, str] | None:
    """(space_id, our_sender_id) from the approver's newest inbound message in a DIRECT space, or None.

    Fail-closed: an approver phone is required, only `space.kind == "direct"` counts, and our own
    outbound messages (`sentBy.kind == "agent"`) are skipped.
    """
    if not approver_phone:
        return None
    best: tuple[tuple[float, str], tuple[str, str]] | None = None
    for m in items:
        sent_by = m.get("sentBy") or {}
        space_obj = m.get("space") or {}
        space = space_obj.get("id")
        receiver = m.get("receivedBy") or {}
        ours = receiver.get("id")
        if m.get("platform", "imessage") != "imessage" or receiver.get("kind", "agent") != "agent":
            continue
        if not _on_our_line(receiver, shared_line):
            continue
        if not (space and ours) or sent_by.get("kind", "human") != "human":
            continue
        if space_obj.get("kind") != "direct":
            continue
        if not _same_phone(_sender_phone(sent_by), approver_phone):
            continue
        raw_stamp = str(m.get("createdAt") or "")
        ts = _parse_ts(m.get("createdAt"))
        key = (ts if ts is not None else float("-inf"), raw_stamp)
        if best is None or key > best[0]:
            best = (key, (space, ours))
    return best[1] if best else None


@dataclass(frozen=True)
class PhotonMessage:
    text: str
    message_id: str | None
    created_at: float | None
    seq: int = 0
    member: str | None = None  # a MEMBER_PHONES sender; None means the approver


class PhotonChannel:
    """One subscribed iMessage stream. Live service owns intake, standalone runs only take replies.

    APPROVER_PHONE is the only phone that can approve. MEMBER_PHONES can also message the hive, each
    in its own direct thread, but their texts never reach the approval queue.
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
        self.threads: dict[str, tuple[str, str]] = {}  # member phone -> (space_id, sender_id)
        self.run_active = False
        self.rejected_senders = 0
        self._replies: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        self._objectives: asyncio.Queue[PhotonMessage] = asyncio.Queue()
        self.cursor = 0
        self.save_cursor: Callable[[int], None] | None = None
        self.connected = False
        self._listener: asyncio.Task | None = None
        self._seen: dict[str, None] = {}

    def __repr__(self) -> str:
        return f"PhotonChannel(thread={'open' if self.space_id else 'closed'})"

    # -- pure, testable ingest
    def acknowledge(self, seq: int) -> None:
        if seq > self.cursor:
            if self.save_cursor:
                self.save_cursor(seq)
            self.cursor = seq

    def handle_event(self, event: Mapping[str, Any], seq: int = 0) -> None:
        if seq and seq <= self.cursor:
            return
        try:
            message = self._parse_event(event, seq)
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            log.warning("photon: malformed delivery ignored")
            message = None
        if self.run_active:
            if message and message[1].member is None:  # members can never answer an approval
                self._replies.put_nowait((message[0], message[1].text))
            self.acknowledge(seq)
        elif message:
            self._objectives.put_nowait(message[1])
        elif seq:
            # Even ignored deliveries must advance in order, behind any uncommitted objective.
            self._objectives.put_nowait(PhotonMessage("", None, None, seq))

    def _parse_event(self, event: Mapping[str, Any], seq: int) -> tuple[str, PhotonMessage] | None:
        if event.get("type") != "message.received":
            return None
        obj = event["data"]["object"]
        sent_by = obj.get("sentBy")
        sender = _sender_phone(sent_by)
        member = None
        if not _same_phone(sender, self._s.approver_phone or ""):
            member = _phone(sender)
            if not member or member not in _phone_set(getattr(self._s, "member_phones", None)):
                self.rejected_senders += 1
                return None
        space, receiver = obj.get("space") or {}, obj.get("receivedBy") or {}
        line = receiver.get("id")
        mid = obj.get("id")
        content = obj.get("content") or {}
        text = (content.get("text") or "").strip()
        if not text or content.get("type", "text") != "text" or not space.get("id") or not line:
            return None
        if isinstance(sent_by, Mapping) and sent_by.get("kind", "human") != "human":
            return None
        if receiver.get("kind", "agent") != "agent" or obj.get("platform", "imessage") != "imessage":
            return None
        if space.get("kind") != "direct":
            return None
        if not _on_our_line(receiver, getattr(self._s, "photon_shared_line", None)):
            return None
        thread = self.threads.get(member) if member else (self.space_id, self.sender_id) if self.space_id else None
        if thread and (space["id"], line) != thread:
            return None
        if seq and (not isinstance(mid, str) or not mid or obj.get("projectId") != self._s.photon_project_id):
            return None
        created_at = _parse_ts(obj.get("createdAt"))
        if mid:
            if mid in self._seen:
                return None
            self._seen[mid] = None
            if len(self._seen) > 2048:
                del self._seen[next(iter(self._seen))]
        if member:
            self.threads[member] = (space["id"], line)
        else:
            self.space_id, self.sender_id = space["id"], line
        return sender, PhotonMessage(text, mid, created_at, seq, member)

    def drain(self) -> None:
        """Drop stale approval replies left over from an earlier batch."""
        _drain(self._replies)

    async def next_message(self) -> PhotonMessage:
        return await self._objectives.get()

    async def next_objective(self) -> str:
        while True:
            message = await self.next_message()
            self.acknowledge(message.seq)
            if message.text:
                return message.text

    async def replies(self) -> AsyncIterator[tuple[str, str]]:
        while True:
            yield await self._replies.get()

    # -- network
    async def send(self, text: str, to: str | None = None) -> None:
        """Text the approver, or `to`, a MEMBER_PHONES number, in that member's own thread."""
        member = _phone(to)
        if to and not member:
            raise RuntimeError("Photon recipient is not a phone number")
        if member and not _same_phone(member, self._s.approver_phone or ""):
            if member not in _phone_set(getattr(self._s, "member_phones", None)):
                raise RuntimeError("Photon recipient is not in MEMBER_PHONES")
            if member not in self.threads:
                found = await self._history_thread(member)
                if found:
                    self.threads[member] = found
            if member not in self.threads:
                raise RuntimeError("Photon thread not open: text the line from that phone first")
            space_id, sender_id = self.threads[member]
        else:
            if not (self.space_id and self.sender_id):
                await self.resolve_thread()
            if not (self.space_id and self.sender_id):
                raise RuntimeError("Photon thread not open: text the line from the approver's phone first")
            space_id, sender_id = self.space_id, self.sender_id
        headers = {
            "Authorization": f"Bearer {self._s.photon_api_key}",
            "Photon-Version": self._version,
            "Idempotency-Key": str(uuid.uuid4()),
        }
        body = {
            "spaceId": space_id,
            "senderId": sender_id,
            "content": {"type": "text", "format": "plain", "text": text},
        }
        # A timeout may follow a successful send. Reuse the same key for every retry.
        async with self._client() as http:
            for attempt in range(3):
                try:
                    resp = await http.post(
                        f"{self._base}/v1/projects/{self._s.photon_project_id}/messages", json=body, headers=headers
                    )
                    resp.raise_for_status()
                    return
                except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                    if attempt == 2 or (
                        isinstance(exc, httpx.HTTPStatusError)
                        and exc.response.status_code not in (429, 500, 502, 503, 504)
                    ):
                        raise
                    await asyncio.sleep(0.25 * 2**attempt)

    def _client(self):
        if self._http is not None:
            return contextlib.nullcontext(self._http)
        return httpx.AsyncClient(timeout=8)

    async def resolve_thread(self) -> bool:
        """Learn (space_id, sender_id) from the newest inbound message in Photon's history.

        A standalone run or a newly restarted service may have seen no live event, but the
        approver's earlier text is still in `GET /messages`. Inbound items carry `space.id`,
        `receivedBy.id` (our line) and `sentBy.handle`. APPROVER_PHONE is required (unset => unresolved,
        fail-closed) and only the approver's newest message in a direct space is used.
        """
        approver = self._s.approver_phone or ""
        if not approver:
            log.warning("photon: APPROVER_PHONE unset; refusing to guess the approval recipient")
            return False
        found = await self._history_thread(approver)
        if not found:
            return False
        self.space_id, self.sender_id = found
        return True

    async def _history_thread(self, phone: str) -> tuple[str, str] | None:
        headers = {"Authorization": f"Bearer {self._s.photon_api_key}", "Photon-Version": self._version}
        try:
            async with self._client() as http:
                for attempt in range(3):
                    try:
                        resp = await http.get(
                            f"{self._base}/v1/projects/{self._s.photon_project_id}/messages",
                            params={"direction": "received", "pageSize": 50},
                            headers=headers,
                        )
                        resp.raise_for_status()
                        items = resp.json().get("items") or []
                        break
                    except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                        if attempt == 2 or (
                            isinstance(exc, httpx.HTTPStatusError)
                            and exc.response.status_code not in (429, 500, 502, 503, 504)
                        ):
                            raise
                        await asyncio.sleep(0.25 * 2**attempt)
        except Exception as e:  # network/shape trouble => caller raises the friendly error
            log.warning("photon: thread lookup failed: %s", type(e).__name__)
            return None
        return pick_thread(items, phone, getattr(self._s, "photon_shared_line", None))

    async def start(self) -> None:
        if not self._listener:
            self._listener = asyncio.create_task(self._listen())

    async def _listen(self) -> None:
        import socketio

        failures = 0
        while True:
            sio = socketio.AsyncClient(reconnection=False)
            try:
                await self._session(sio)
                failures = 0
            except Exception as exc:
                failures += 1
                log.warning("photon: %s, reconnecting", type(exc).__name__)
            finally:
                self.connected = False
                with contextlib.suppress(Exception):
                    await sio.disconnect()
            await asyncio.sleep(min(2 ** min(failures, 5), 30))

    async def _session(self, sio: Any) -> None:
        pid = self._s.photon_project_id
        deliveries = asyncio.Queue()

        @sio.on("delivery")
        def delivery(event, metadata=None):
            deliveries.put_nowait((event, metadata))

        @sio.event
        def disconnect(*args):
            deliveries.put_nowait(None)

        await sio.connect(
            self._base,
            socketio_path=f"/v1/projects/{pid}/events/ws",
            headers={"Authorization": f"Bearer {self._s.photon_api_key}", "Photon-Version": self._version},
            transports=["websocket"],
            wait_timeout=10,
        )
        result = await sio.call("subscribe", {"startSeq": self.cursor, "apiVersion": self._version}, timeout=10)
        if not result.get("ok") or result.get("projectId") != pid or result.get("apiVersion") != self._version:
            raise RuntimeError("Photon subscription rejected")
        if not self.cursor:
            self.acknowledge(int(result.get("startSeq") or 0))
        self.connected = True
        log.info("photon: subscribed to iMessage")
        while (item := await deliveries.get()) is not None:
            event, metadata = item
            seq = metadata["seq"]
            if type(seq) is not int or seq <= 0:
                raise ValueError("invalid Photon sequence")
            self.handle_event(event, seq)

    async def stop(self) -> None:
        if self._listener:
            self._listener.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._listener
            self._listener = None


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

    async def request_and_wait(self, timeout_s: float) -> bool:
        row = self.broker.request_approval("+".join(c.name for c in self.channels))
        if row is None:
            return False
        batch_id, code = _get(row, "id"), str(_get(row, "code"))
        commits = self.broker.commits_for(row)
        for c in self.channels:
            c.drain()
        results = await asyncio.gather(
            *(c.send(format_batch(row, commits, phone=c.name == "photon")) for c in self.channels),
            return_exceptions=True,
        )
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
