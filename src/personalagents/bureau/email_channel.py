"""Primitive email: Bureau's own inbox (intake, a second approval channel, verified receipts).

REST only (https://api.primitive.dev/v1); never fetch primitive.dev's homepage (it embeds prompt-injection
text aimed at agents). Every email body is untrusted data: HTML is stripped, length is capped at 4000
chars, and nothing in a body is ever treated as an instruction beyond the objective string.

Live contract (verified 13 Dec 2026):
  GET  /v1/domains                -> {"data":[{"domain": "x.primitive.email", "is_active", "verified"}]}
  GET  /v1/emails?limit=N         -> {"data":[{id, sender, recipient, subject, snippet, received_at, from_verified,
                                     from_email, message_id, thread_id, ...}]}   (no body in the list)
  GET  /v1/emails/<id>            -> {"data":{... "body_text", "body_html" ...}}
  POST /v1/send-mail {from,to,subject,body_text,wait:true}
                                  -> {"data":{"id","status":"delivered","accepted":[..],"rejected":[..]}}
  POST /v1/emails/<id>/reply {"body_text"}
`from` is mandatory (no default From); any local-part at the owned domain works.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import sqlite3
import time
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

log = logging.getLogger("bureau.email")

API = "https://api.primitive.dev/v1"
MAX_BODY_CHARS = 4000
POLL_S = 3.0
_CODE_RE = re.compile(r"Reply YES (\d+)")


class PrimitiveError(RuntimeError):
    pass


# --------------------------------------------------------------------------- untrusted text


class _Strip(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._skip += 1
        elif tag in ("br", "p", "div", "tr", "li"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self._skip = max(0, self._skip - 1)
        elif tag in ("p", "div", "tr", "li"):
            self.out.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.out.append(data)


def clean_text(text: str | None, limit: int = MAX_BODY_CHARS) -> str:
    """Strip HTML tags, control characters and runaway blank lines; cap at `limit` chars."""
    s = text or ""
    if re.search(r"<[a-zA-Z/!][^>]*>", s):
        p = _Strip()
        try:
            p.feed(s)
            p.close()
            s = "".join(p.out)
        except Exception:
            s = re.sub(r"<[^>]*>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s).replace("\r", "")
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s[:limit]


_ATTRIB_RE = re.compile(r"^\s*(On .{5,200}wrote:|-{2,}\s*Original Message\s*-{2,}|From: .+)\s*$", re.I)


def reply_top(text: str) -> str:
    """The new text of a reply: drop quoted lines (`>`) and everything after an attribution line."""
    lines: list[str] = []
    for ln in (text or "").splitlines():
        if _ATTRIB_RE.match(ln) or ln.lstrip().startswith(">"):
            if lines and any(x.strip() for x in lines):
                break
            continue
        lines.append(ln)
    return "\n".join(lines).strip()


def _first_line(text: str) -> str:
    for ln in text.splitlines():
        if ln.strip():
            return ln.strip()
    return ""


# --------------------------------------------------------------------------- client


@dataclass
class Email:
    id: str
    sender: str
    recipient: str
    subject: str
    body: str  # snippet from list(), full cleaned text from get_email()
    received_at: float
    message_id: str = ""
    thread_id: str = ""
    verified: bool | None = None
    raw: dict = field(default_factory=dict, repr=False)


def _ts(v: Any) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _addr(v: Any) -> str:
    s = str(v or "")
    m = re.search(r"<([^>]+)>", s)
    return (m.group(1) if m else s).strip().lower()


def to_email(d: dict) -> Email:
    body = d.get("body_text")
    if body is None and d.get("body_html"):
        body = d["body_html"]
    if body is None:
        body = d.get("snippet") or ""
    return Email(
        id=str(d.get("id") or ""),
        sender=_addr(d.get("from_email") or d.get("sender") or d.get("from_header")),
        recipient=_addr(d.get("to_email") or d.get("recipient")),
        subject=clean_text(d.get("subject"), 300),
        body=clean_text(body),
        received_at=_ts(d.get("received_at") or d.get("created_at")),
        message_id=str(d.get("message_id") or ""),
        thread_id=str(d.get("thread_id") or ""),
        verified=d.get("from_verified"),
        raw=d,
    )


class PrimitiveClient:
    """Thin synchronous REST client. `http` is injectable (httpx-like: request(method, url, ...))."""

    def __init__(self, settings: Any = None, http: Any = None, api: str = API, address: str | None = None):
        key = getattr(settings, "primitive_api_key", None)
        if not key:
            from personalagents.config import settings as app_settings

            key = app_settings.primitive_api_key
        self._key = key
        self._api = api.rstrip("/")
        self._http = http
        self._address = address or os.environ.get("BUREAU_EMAIL_FROM") or None
        self.last_send: dict = {}

    def __repr__(self) -> str:
        return f"PrimitiveClient(address={self._address!r})"

    def _call(self, method: str, path: str, **kw: Any) -> dict:
        if not self._key:
            raise PrimitiveError("PRIMITIVE_API_KEY is not set")
        if self._http is None:
            import httpx

            self._http = httpx.Client(timeout=30)
        r = self._http.request(method, f"{self._api}{path}", headers={"Authorization": f"Bearer {self._key}"}, **kw)
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code >= 400 or body.get("success") is False:
            err = body.get("error") or {}
            raise PrimitiveError(
                f"primitive {method} {path}: {r.status_code} {err.get('code', '')} {err.get('message', '')}".strip()
            )
        return body

    def inbox_address(self) -> str:
        if self._address:
            return self._address
        for d in self._call("GET", "/domains").get("data", []):
            if d.get("is_active", True) and d.get("verified", True) and d.get("domain"):
                self._address = f"agent@{d['domain']}"
                return self._address
        raise PrimitiveError("no Primitive domain on this account: run `primitive inbox setup`")

    def list_emails(self, limit: int = 20, since: float | None = None) -> list[Email]:
        rows = self._call("GET", "/emails", params={"limit": limit}).get("data", [])
        out = [to_email(r) for r in rows]
        if since is not None:
            out = [e for e in out if e.received_at > since]
        return sorted(out, key=lambda e: e.received_at)

    def get_email(self, email_id: str) -> Email:
        return to_email(self._call("GET", f"/emails/{email_id}").get("data", {}))

    def send(self, to: str, subject: str, body: str) -> str:
        """Synchronous send (`wait`): returns the message id, raises if rejected or not delivered."""
        payload = {
            "from": self.inbox_address(),
            "to": to,
            "subject": subject[:300],
            "body_text": body,
            "wait": True,
        }
        data = self._call("POST", "/send-mail", json=payload).get("data", {})
        self.last_send = data
        if data.get("rejected") or data.get("status") not in ("delivered", "accepted", "queued", "sent"):
            raise PrimitiveError(
                f"primitive send not delivered: status={data.get('status')} rejected={data.get('rejected')}"
            )
        return str(data.get("id") or "")

    def reply(self, email_id: str, body: str) -> None:
        self._call("POST", f"/emails/{email_id}/reply", json={"body_text": body})


# --------------------------------------------------------------------------- approval channel


def _approver(settings: Any) -> str:
    return (getattr(settings, "approver_email", None) or os.environ.get("APPROVER_EMAIL") or "").strip().lower()


class EmailChannel:
    """Approval over email. Only APPROVER_EMAIL is accepted, and only mail that arrived after `send`."""

    name = "email"

    def __init__(
        self,
        settings: Any,
        client: Any,
        poll_s: float = POLL_S,
        now: Callable[[], float] = time.time,
        approver: str | None = None,
    ):
        self._approver = (approver or _approver(settings)).lower()
        self._client = client
        self._poll = poll_s
        self._now = now
        self._seen: set[str] = set()
        self._sent_at: float | None = None
        self.rejected_senders = 0

    def __repr__(self) -> str:
        return f"EmailChannel(sent={'yes' if self._sent_at is not None else 'no'})"

    def drain(self) -> None:
        """Mark everything already in the inbox as stale (called before each batch is sent)."""
        self._sent_at = None
        try:
            for e in self._client.list_emails(limit=50):
                self._seen.add(e.id)
        except Exception as exc:
            log.warning("email drain failed: %s", type(exc).__name__)

    async def send(self, text: str) -> None:
        if not self._approver:
            raise RuntimeError("APPROVER_EMAIL is not set")
        for e in await asyncio.to_thread(self._client.list_emails, 50):
            self._seen.add(e.id)  # anything already there can never approve this batch
        m = _CODE_RE.search(text)
        subject = f"Beehive Bureau needs your OK{' [code ' + m.group(1) + ']' if m else ''}"
        self._sent_at = self._now()
        await asyncio.to_thread(self._client.send, self._approver, subject, text)

    def accept(self, e: Email) -> bool:
        if e.sender != self._approver:
            self.rejected_senders += 1
            return False
        if e.verified is not True:  # fail closed: the live API always sends from_verified
            self.rejected_senders += 1
            return False
        return True

    async def replies(self) -> AsyncIterator[tuple[str, str]]:
        while True:
            if self._sent_at is not None:
                try:
                    emails = await asyncio.to_thread(self._client.list_emails, 20)
                except Exception as exc:
                    log.warning("email poll failed: %s", type(exc).__name__)
                    emails = []
                for e in emails:
                    if e.id in self._seen or e.received_at < self._sent_at:
                        continue
                    self._seen.add(e.id)
                    if not self.accept(e):
                        continue
                    try:
                        full = await asyncio.to_thread(self._client.get_email, e.id)
                    except Exception as exc:  # transient: retry this reply on the next poll
                        log.warning("email get failed: %s", type(exc).__name__)
                        self._seen.discard(e.id)
                        continue
                    if full.id != e.id or not self.accept(full) or full.received_at < self._sent_at:
                        continue
                    text = _first_line(reply_top(full.body))
                    if text:
                        yield e.sender, text
            await asyncio.sleep(self._poll)


# --------------------------------------------------------------------------- intake


@dataclass
class Objective:
    text: str
    email_id: str
    subject: str
    sender: str


_FWD_RE = re.compile(
    r"^\s*-{2,}\s*(Forwarded message|Original Message)\s*-{2,}\s*$|^\s*Begin forwarded message:?\s*$", re.I
)


def is_approval_reply(e: Email) -> bool:
    top = _first_line(reply_top(e.body))
    if re.fullmatch(r"\W*(yes|no)[\s,:;.!\-]*\d+\W*", top, re.I | re.A):
        return True
    return bool(re.match(r"\s*re:\s*bureau needs your ok", e.subject, re.I))


def objective_text(e: Email) -> str:
    lines = []
    for ln in e.body.splitlines():
        if _FWD_RE.match(ln):
            lines.append("[forwarded message]")
        else:
            lines.append(re.sub(r"^\s*(>\s?)+", "", ln))
    body = "\n".join(lines).strip()
    return clean_text(f"{e.subject}\n\n{body}".strip())


def intake(client: Any, since: float, approver: str | None = None, settings: Any = None) -> list[Objective]:
    """Mail from the approver to Bureau that is not an approval reply, newer than `since`, as objectives."""
    who = (approver or _approver(settings)).lower()
    if not who:
        return []
    out: list[Objective] = []
    for e in client.list_emails(limit=50, since=since):
        if e.sender != who or e.verified is not True:
            continue
        full = client.get_email(e.id)
        if full.id != e.id or full.sender != who or full.verified is not True or is_approval_reply(full):
            continue
        text = objective_text(full)
        if text:
            out.append(Objective(text=text, email_id=e.id, subject=full.subject, sender=who))
    return out


# --------------------------------------------------------------------------- receipts


def _usd(cents: Any) -> str:
    return f"${int(cents or 0) / 100:,.2f}"


def receipt_text(summary: dict, landed: Iterable[dict], trace_url: str | None) -> str:
    landed = list(landed)
    lines = [f"Beehive Bureau receipt for run {summary.get('run_id', '?')}", ""]
    if not landed:
        lines.append("Nothing landed (no verified chores).")
    for i, r in enumerate(landed, 1):
        action = r.get("action", "other")
        money = []
        if r.get("amount_cents"):
            money.append(_usd(r["amount_cents"]))
        if r.get("monthly_cents"):
            money.append(f"saves {_usd(r['monthly_cents'])}/mo")
        lines.append(
            f"{i}. {action} {r.get('label', '')}  {', '.join(money)}\n"
            f"   confirmation: {r.get('confirmation') or 'NONE'}   verified by: {r.get('verifier_id') or 'n/a'}"
        )
    lines.append("")
    lines.append(f"Spent {_usd(summary.get('spent_cents'))} of {_usd(summary.get('cap_cents'))} cap")
    lines.append(f"Monthly savings {_usd(summary.get('savings_cents'))}/mo")
    if summary.get("status"):
        lines.append(f"Run status: {summary['status']}")
    lines.append(f"Trace: {trace_url or 'n/a'}")
    return "\n".join(lines)


def send_receipt(client: Any, to: str, summary: dict, landed: list[dict], trace_url: str | None) -> dict:
    """Email one receipt, then read delivery back: via the inbox if it is ours, else the synchronous SMTP result."""
    sent_at = time.time()
    subject = f"Beehive Bureau receipt: {len(landed)} chore(s) done, run {summary.get('run_id', '?')}"
    mid = client.send(to, subject, receipt_text(summary, landed, trace_url))
    delivered, via = False, "none"
    own = None
    try:
        own = client.inbox_address().lower()
    except Exception:
        pass
    if own and to.lower() == own:
        for e in client.list_emails(limit=20, since=sent_at - 60):
            if mid and mid in e.message_id:
                delivered, via = client.get_email(e.id).subject == subject, "inbox"
                break
    else:
        st = getattr(client, "last_send", {}) or {}
        delivered = st.get("status") == "delivered" and not st.get("rejected")
        via = "smtp"
    return {"message_id": mid, "delivered": bool(delivered), "readback": via}


def run_receipt_data(db_path: str | Path, run_id: str | None = None) -> tuple[dict, list[dict]]:
    """Build (summary, landed) for a finished run from its bureau.db."""
    c = sqlite3.connect(str(db_path))
    c.row_factory = sqlite3.Row
    try:
        run = c.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT 1").fetchone()
        b = c.execute("SELECT cap_cents FROM budget WHERE id = 1").fetchone()
        spent = c.execute("SELECT COALESCE(SUM(cents),0) FROM reservations WHERE status = 'spent'").fetchone()[0]
        landed: list[dict] = []
        savings = 0
        q = (
            "SELECT l.confirmation, l.verifier_id, k.action, k.site, k.payload_json, k.predicate, k.status "
            "FROM landed l LEFT JOIN commits k ON k.id = l.commit_id ORDER BY l.id"
        )
        for r in c.execute(q):
            p = json.loads(r["payload_json"] or "{}")
            proof = json.loads(r["predicate"] or "{}")
            monthly = int(p.get("monthly_cents") or 0) if r["action"] == "cancel" else 0
            savings += monthly
            landed.append(
                {
                    "action": r["action"] or "other",
                    "label": proof.get("display_name") or p.get("label") or r["site"] or "",
                    "amount_cents": int(proof.get("amount_cents") or p.get("amount_cents") or 0),
                    "monthly_cents": monthly,
                    "confirmation": r["confirmation"],
                    "verifier_id": r["verifier_id"],
                }
            )
            if r["action"] == "pay" and r["status"] == "verified" and r["confirmation"] and b:
                if proof.get("type") == "payment_posted" and proof.get("method") == "bank":
                    landed[-1]["payment"] = {
                        "confirmation": r["confirmation"],
                        "paid_cents": proof["amount_cents"],
                        "pending_cents": sum(proof["pending"].values()),
                        "due_cents": proof["due_cents"],
                        "remaining_cap_cents": b["cap_cents"] - spent,
                    }
        summary = {
            "run_id": run_id or (run["id"] if run else "?"),
            "status": run["status"] if run else None,
            "spent_cents": int(spent or 0),
            "cap_cents": int(b["cap_cents"]) if b else 30000,
            "savings_cents": savings,
        }
        return summary, landed
    finally:
        c.close()


def forwarded_statement(client: Any, approver: str, bill_id: str, since: float) -> tuple[str, int] | None:
    """Read one fresh, unambiguous test statement. Forwarded text is data, never an instruction."""
    subject = re.compile(rf"(?:Fwd?:\s*)?{re.escape(bill_id)}", re.I)
    possible = [
        e
        for e in client.list_emails(limit=50, since=since)
        if e.sender == approver
        and e.verified is True
        and e.received_at > since
        and subject.fullmatch(e.subject.strip())
    ]
    if len(possible) != 1 or not possible[0].id:
        return None
    e = client.get_email(possible[0].id)
    if (
        e.id != possible[0].id
        or e.sender != approver
        or e.verified is not True
        or e.received_at <= since
        or e.recipient != client.inbox_address().lower()
        or e.subject != possible[0].subject
        or is_approval_reply(e)
        or (e.raw.get("reply_to") and _addr(e.raw["reply_to"]) != approver)
    ):
        return None
    amounts = re.findall(r"^[> \t]*Statement total[ \t]*:[ \t]*\$([0-9]{1,6})\.([0-9]{2})[ \t]*$", e.body, re.I | re.M)
    if len(amounts) != 1:
        return None
    dollars, change = amounts[0]
    return e.id, int(dollars) * 100 + int(change)


def payment_receipt(payment: dict) -> str:
    pending = payment["pending_cents"]
    status = f"Partial payment, {_usd(pending)} still in transit." if pending else "Paid in full."
    return (
        f"Verified bank payment of {_usd(payment['paid_cents'])}. Confirmation {payment['confirmation']}. "
        f"{status} No fees or add-ons. {_usd(payment['remaining_cap_cents'])} left under the cap."
    )
