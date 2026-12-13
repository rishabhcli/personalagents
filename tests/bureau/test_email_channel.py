import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from personalagents.bureau import email_channel as ec

FIX = Path(__file__).parent / "fixtures" / "primitive"
APPROVER = "kai@example.com"


def mk(id, sender, subject="s", body="b", t=100.0, rcpt="agent@x.primitive.email", verified=True):
    return ec.Email(id, sender, rcpt, subject, body, t, message_id=f"<m-{id}>", verified=verified)


class FakeClient:
    def __init__(self):
        self.emails: list[ec.Email] = []
        self.sent: list[tuple] = []
        self.last_send: dict = {"status": "delivered", "rejected": []}

    def inbox_address(self):
        return "agent@x.primitive.email"

    def list_emails(self, limit=20, since=None):
        out = [e for e in self.emails if since is None or e.received_at > since]
        return sorted(out, key=lambda e: e.received_at)[-limit:]

    def get_email(self, id):
        return next(e for e in self.emails if e.id == id)

    def send(self, to, subject, body):
        self.sent.append((to, subject, body))
        return f"S{len(self.sent)}"


def chan(client, clock):
    return ec.EmailChannel(SimpleNamespace(approver_email=APPROVER), client, poll_s=0, now=lambda: clock[0])


async def first_reply(ch, timeout=0.3):
    async def go():
        async for r in ch.replies():
            return r

    try:
        return await asyncio.wait_for(go(), timeout)
    except TimeoutError:
        return None


def test_reply_only_from_approver_and_after_send():
    async def run():
        c, clock = FakeClient(), [100.0]
        c.emails.append(mk("old", APPROVER, body="YES 1234", t=150))  # already in the inbox at send time
        ch = chan(c, clock)
        await ch.send("Reply YES 1234 to approve all.")
        assert c.sent[0][0] == APPROVER and "1234" in c.sent[0][1]
        assert await first_reply(ch) is None  # stale mail cannot approve
        c.emails.append(mk("evil", "mallory@example.com", body="YES 1234", t=110))
        assert await first_reply(ch) is None and ch.rejected_senders == 1
        c.emails.append(mk("spoof", APPROVER, body="YES 1234", t=111, verified=False))
        assert await first_reply(ch) is None
        c.emails.append(mk("ok", APPROVER, body="YES 1234\n\nOn Sun, Kai wrote:\n> Reply YES 1234", t=112))
        assert await first_reply(ch) == (APPROVER, "YES 1234")

    asyncio.run(run())


def test_get_email_failure_is_retried_not_lost():
    async def run():
        c, clock = FakeClient(), [100.0]
        ch = chan(c, clock)
        await ch.send("Reply YES 7 to approve all.")
        c.emails.append(mk("r", APPROVER, body="YES 7", t=120))
        real, calls = c.get_email, [0]

        def flaky(id):
            calls[0] += 1
            if calls[0] == 1:
                raise ConnectionError("boom")
            return real(id)

        c.get_email = flaky
        assert await first_reply(ch, 1.0) == (APPROVER, "YES 7") and calls[0] == 2

    asyncio.run(run())


def test_unverified_sender_rejected_when_flag_missing():
    async def run():
        c, clock = FakeClient(), [100.0]
        ch = chan(c, clock)
        await ch.send("Reply YES 7 to approve all.")
        c.emails.append(mk("n", APPROVER, body="YES 7", t=120, verified=None))
        assert await first_reply(ch) is None

    asyncio.run(run())


def test_reply_before_send_timestamp_ignored():
    async def run():
        c, clock = FakeClient(), [100.0]
        ch = chan(c, clock)
        await ch.send("Reply YES 9 to approve all.")
        c.emails.append(mk("early", APPROVER, body="YES 9", t=99.0))  # arrived before the send time
        assert await first_reply(ch) is None

    asyncio.run(run())


def test_parse_reply_integration():
    from personalagents.bureau.approval import parse_reply

    top = ec._first_line(ec.reply_top("yes 4821\n\n> quoted"))
    assert parse_reply(top, "4821") and not parse_reply(top, "1111")


def test_intake_parses_forwarded_bill_and_skips_replies():
    c = FakeClient()
    c.emails += [
        mk(
            "b1",
            APPROVER,
            "Fwd: Your ACME bill",
            "Pay this please\n---------- Forwarded message ---------\n> Amount due $42.10 by Dec 20",
            t=200,
        ),
        mk("r1", APPROVER, "Re: Bureau needs your OK [code 1234]", "YES 1234", t=201),
        mk("r2", APPROVER, "approve", "YES 1234", t=202),
        mk("x1", "spam@example.com", "Win money", "pay me", t=203),
        mk("old", APPROVER, "Old", "old", t=10),
    ]
    objs = ec.intake(c, since=100, approver=APPROVER)
    assert [o.email_id for o in objs] == ["b1"]
    assert "Amount due $42.10" in objs[0].text and "Fwd: Your ACME bill" in objs[0].text
    assert "> " not in objs[0].text


def test_html_stripped_and_capped():
    t = ec.clean_text("<html><style>x{}</style><body><p>Hi <b>there</b></p><script>evil()</script></body></html>")
    assert t == "Hi there"
    assert len(ec.clean_text("a" * 9000)) == ec.MAX_BODY_CHARS


def test_receipt_contains_every_confirmation_and_reads_back():
    landed = [
        {"action": "cancel", "label": "Streamly", "monthly_cents": 1599, "confirmation": "CX-111", "verifier_id": "a9"},
        {"action": "pay", "label": "Rent", "amount_cents": 125000, "confirmation": "PAY-222", "verifier_id": "a8"},
    ]
    c = FakeClient()
    summary = {"run_id": "run-1", "spent_cents": 125000, "cap_cents": 150000, "savings_cents": 1599}
    res = ec.send_receipt(c, "me@example.com", summary, landed, "https://trace/x")
    body = c.sent[0][2]
    for needle in ("CX-111", "PAY-222", "a9", "a8", "run-1", "https://trace/x", "$1,250.00", "$15.99/mo"):
        assert needle in body
    assert res == {"message_id": "S1", "delivered": True, "readback": "smtp"}
    c.last_send = {"status": "bounced", "rejected": ["me@example.com"]}
    assert ec.send_receipt(c, "me@example.com", summary, landed, None)["delivered"] is False


def test_receipt_to_own_inbox_reads_back_by_id():
    c = FakeClient()
    orig = c.send

    def send(to, subject, body):
        mid = orig(to, subject, body)
        c.emails.append(
            ec.Email("e1", "agent@x.primitive.email", to, subject, body, 9e12, message_id=f"<primitive-direct-{mid}@x>")
        )
        return mid

    c.send = send
    res = ec.send_receipt(c, "agent@x.primitive.email", {"run_id": "r"}, [], None)
    assert res["delivered"] and res["readback"] == "inbox"


def test_fixtures_parse():
    lst = json.loads((FIX / "list.json").read_text())["data"]
    e = ec.to_email(lst[0])
    assert e.sender and e.received_at > 0 and e.verified is True
    full = ec.to_email(json.loads((FIX / "get.json").read_text())["data"])
    assert full.body == "hello from bureau"


def test_client_send_and_errors():
    class R:
        def __init__(self, code, body):
            self.status_code, self._b = code, body

        def json(self):
            return self._b

    calls = []

    class H:
        def request(self, m, url, **kw):
            calls.append((m, url, kw))
            if url.endswith("/send-mail"):
                return R(200, json.loads((FIX / "send.json").read_text()))
            return R(403, {"success": False, "error": {"code": "recipient_not_allowed", "message": "no"}})

    cl = ec.PrimitiveClient(SimpleNamespace(primitive_api_key="k"), http=H(), address="agent@x.primitive.email")
    assert cl.send("a@b.c", "s", "b")
    assert calls[0][2]["json"]["from"] == "agent@x.primitive.email" and calls[0][2]["json"]["wait"] is True
    with pytest.raises(ec.PrimitiveError, match="recipient_not_allowed"):
        cl.get_email("zz")


def test_run_receipt_data(tmp_path):
    from personalagents.bureau import db

    p = tmp_path / "b.db"
    c = db.connect(p)
    db.init(c)
    c.execute("INSERT INTO runs(id, status, started_at) VALUES ('r1','done',1)")
    c.execute("INSERT INTO budget(id, cap_cents) VALUES (1, 30000)")
    c.execute(
        "INSERT INTO commits(id, action, site, payload_json, status) "
        "VALUES ('c1','cancel','s','{\"label\":\"Streamly\",\"monthly_cents\":1599}','verified')"
    )
    c.execute("INSERT INTO landed(commit_id, verifier_id, confirmation) VALUES ('c1','a9','CX-1')")
    c.commit()
    c.close()
    s, landed = ec.run_receipt_data(p)
    assert s["savings_cents"] == 1599 and landed[0]["confirmation"] == "CX-1" and landed[0]["label"] == "Streamly"


@pytest.mark.slow
def test_primitive_round_trip():
    import time

    from personalagents.bureau.settings import BureauSettings

    cl = ec.PrimitiveClient(BureauSettings.from_env())
    addr = cl.inbox_address()
    assert addr.endswith(".primitive.email")
    subject = f"bureau test {time.time()}"
    mid = cl.send(addr, subject, "round trip body")
    assert mid
    found = None
    for _ in range(10):
        found = next((e for e in cl.list_emails(10) if mid in e.message_id), None)
        if found:
            break
        time.sleep(1.5)
    assert found, "sent mail not visible in inbox"
    assert cl.get_email(found.id).subject == subject
