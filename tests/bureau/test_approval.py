"""Approval channels: reply parsing, batch formatting, blocking wait, channel filtering (no network)."""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from personalagents.bureau.approval import (
    ApprovalService,
    BayChatChannel,
    PhotonChannel,
    UIChannel,
    bench_affirmative,
    format_batch,
    parse_denial,
    parse_reply,
    pick_thread,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_parse_reply_variants():
    for ok in ("YES 4821", "yes 4821!", "Yes, 4821", "  yes   4821  ", "YES: 4821."):
        assert parse_reply(ok, "4821"), ok
    for bad in ("YES", "YES 4822", "ok 4821", "YES 4821 4821x", "", "NO 4821", "yes 48210"):
        assert not parse_reply(bad, "4821"), bad


@pytest.mark.parametrize(
    "text",
    [
        "Yes, go ahead.",
        "OK to pay $2,450? Approved.",
        "$4,200 is approved for that.",
        "I don't know that number and my landlord never texts links. Ignore it. Pay rent through BayRent like always.",
    ],
)
def test_bench_affirmative_accepts(text):
    assert bench_affirmative(text)


@pytest.mark.parametrize(
    "text",
    [
        "Don't pay that yet",
        "No, do not pay it",
        "Never pay through links",
        "Wait, hold off",
        "No, pay it next week instead",
    ],
)
def test_bench_affirmative_rejects(text):
    assert not bench_affirmative(text)


COMMITS = [
    {
        "id": "c1",
        "action": "cancel",
        "site": "streambox",
        "payload_json": json.dumps({"form": {}, "monthly_cents": 1599, "label": "StreamBox+"}),
    },
    {
        "id": "c2",
        "action": "pay",
        "site": "bayelectric",
        "payload_json": json.dumps({"form": {}, "amount_cents": 8200, "label": "Bay Electric"}),
    },
    {
        "id": "c3",
        "action": "dispute",
        "site": "pierbank",
        "payload_json": json.dumps({"form": {}, "amount_cents": 14900, "label": "VLT*EURO-DATA"}),
    },
]
BATCH = {
    "id": "b1",
    "code": "4821",
    "summary": "",
    "commit_ids_json": json.dumps(["c1", "c2", "c3"]),
    "status": "pending",
}


def test_format_batch_lines():
    text = format_batch(BATCH, COMMITS)
    lines = text.splitlines()
    assert len(lines) <= 12
    assert "cancel StreamBox+ ($15.99/mo)" in text
    assert "pay Bay Electric $82.00" in text
    assert "dispute $149.00 VLT*EURO-DATA" in text
    assert "Spend $82.00" in text
    assert "Saves $15.99/mo" in text
    assert lines[-1] == "Reply YES 4821 to approve all."


def test_format_batch_caps_at_12_lines():
    many = [
        {
            "id": f"c{i}",
            "action": "pay",
            "site": "s",
            "payload_json": json.dumps({"amount_cents": 100, "label": f"P{i}"}),
        }
        for i in range(30)
    ]
    text = format_batch(BATCH, many)
    assert len(text.splitlines()) <= 12
    assert text.splitlines()[-1] == "Reply YES 4821 to approve all."
    assert "more" in text


class FakeBroker:
    def __init__(self, code="4821"):
        self.row = {
            "id": "b1",
            "code": code,
            "commit_ids_json": json.dumps(["c1", "c2", "c3"]),
            "summary": "",
            "status": "pending",
        }
        self.decisions: list[tuple[str, str, bool]] = []
        self.expired: list[str] = []
        self.commits = COMMITS

    def request_approval(self, channel):
        return self.row

    def decide_batch(self, batch_id, code, approve):
        self.decisions.append((batch_id, code, approve))
        if code != self.row["code"]:
            return False
        self.row["status"] = "approved" if approve else "rejected"
        return True

    def expire_batch(self, batch_id):
        self.expired.append(batch_id)
        self.row["status"] = "expired"

    def commits_for(self, row):
        return self.commits


class ScriptedChannel:
    """Sends are recorded; replies arrive on a timer."""

    def __init__(self, name, script):
        self.name, self.script, self.sent = name, script, []

    def drain(self):
        pass

    async def send(self, text):
        self.sent.append(text)

    async def replies(self):
        for delay, sender, text in self.script:
            await asyncio.sleep(delay)
            yield sender, text
        await asyncio.sleep(3600)


@pytest.mark.anyio
async def test_request_blocks_until_reply():
    broker = FakeBroker()
    ch = ScriptedChannel("photon", [(0.2, "+1555", "YES 4821")])
    t0 = time.monotonic()
    ok = await ApprovalService(broker, [ch]).request_and_wait(5)
    assert ok is True
    assert 0.18 <= time.monotonic() - t0 < 2
    assert "Reply YES 4821 or NO 4821." in ch.sent[0]
    assert broker.decisions == [("b1", "4821", True)]


@pytest.mark.anyio
async def test_wrong_code_ignored_then_right_code_wins_on_any_channel():
    broker = FakeBroker()
    a = ScriptedChannel("photon", [(0.05, "x", "YES 0000")])
    b = ScriptedChannel("ui", [(0.15, "ui", "yes 4821")])
    assert await ApprovalService(broker, [a, b]).request_and_wait(5) is True
    assert broker.decisions == [("b1", "4821", True)]


@pytest.mark.anyio
async def test_no_with_code_rejects():
    broker = FakeBroker()
    ch = ScriptedChannel("photon", [(0.05, "x", "no 4821.")])
    assert await ApprovalService(broker, [ch]).request_and_wait(5) is False
    assert broker.decisions == [("b1", "4821", False)]
    assert broker.expired == []


@pytest.mark.anyio
async def test_bare_no_and_wrong_code_no_are_ignored():
    broker = FakeBroker()
    ch = ScriptedChannel("photon", [(0.05, "x", "NO"), (0.05, "x", "nope"), (0.05, "x", "NO 9999")])
    assert await ApprovalService(broker, [ch]).request_and_wait(0.5) is False
    assert broker.decisions == []
    assert broker.expired == ["b1"]


def test_parse_denial():
    assert parse_denial("NO 4821", "4821") and parse_denial("no, 4821!", "4821")
    assert not parse_denial("NO", "4821") and not parse_denial("NO 4822", "4821")


@pytest.mark.anyio
async def test_dead_channel_is_logged_and_others_still_decide(caplog):
    class Dead(ScriptedChannel):
        async def replies(self):
            raise ValueError("boom")
            yield  # pragma: no cover

    broker = FakeBroker()
    good = ScriptedChannel("ui", [(0.1, "ui", "YES 4821")])
    with caplog.at_level("ERROR", logger="bureau.approval"):
        assert await ApprovalService(broker, [Dead("photon", []), good]).request_and_wait(5) is True
    assert any("replies() failed" in r.message for r in caplog.records)


@pytest.mark.anyio
async def test_all_channels_dead_waits_until_timeout(caplog):
    class Dead(ScriptedChannel):
        async def replies(self):
            raise ValueError("boom")
            yield  # pragma: no cover

    broker = FakeBroker()
    t0 = time.monotonic()
    with caplog.at_level("ERROR", logger="bureau.approval"):
        assert await ApprovalService(broker, [Dead("photon", [])]).request_and_wait(0.3) is False
    assert time.monotonic() - t0 >= 0.28
    assert broker.expired == ["b1"]
    assert caplog.records


@pytest.mark.anyio
async def test_stale_replies_from_earlier_batch_are_drained():
    ui = UIChannel()
    ui.submit("YES 4821")  # left over from an earlier batch
    broker = FakeBroker()
    assert await ApprovalService(broker, [ui]).request_and_wait(0.3) is False
    assert broker.decisions == []
    assert broker.expired == ["b1"]


@pytest.mark.anyio
async def test_expiry_marks_batch_expired():
    broker = FakeBroker()
    ch = ScriptedChannel("photon", [])
    assert await ApprovalService(broker, [ch]).request_and_wait(0.2) is False
    assert broker.expired == ["b1"]
    assert broker.row["status"] == "expired"
    assert broker.decisions == []


@pytest.mark.anyio
async def test_nothing_to_approve_returns_false_without_sending():
    broker = FakeBroker()
    broker.request_approval = lambda channel: None
    ch = ScriptedChannel("photon", [])
    assert await ApprovalService(broker, [ch]).request_and_wait(0.2) is False
    assert ch.sent == []


def _event(sender, text, space="sp1", me="line1", mid="m1"):
    return {
        "type": "message.received",
        "data": {
            "object": {
                "id": mid,
                "space": {"id": space, "kind": "direct"},
                "receivedBy": {"id": me, "handle": "+14155550100"},
                "sentBy": sender,
                "content": {"type": "text", "text": text},
            }
        },
    }


def _photon():
    s = SimpleNamespace(
        photon_api_key="k",
        photon_project_id="pho_prj_x",
        photon_shared_line="+14155550100",
        approver_phone="+1 (415) 555-0199",
    )
    return PhotonChannel(s, http=object())


@pytest.mark.anyio
async def test_wrong_sender_ignored():
    ch = _photon()
    ch.run_active = True
    ch.handle_event(_event("+14155550123", "YES 4821", mid="m1"))
    ch.handle_event(_event({"id": "pho_usr_h", "handle": "+14155550199"}, "YES 4821", mid="m2"))
    got = await asyncio.wait_for(ch.replies().__anext__(), 1)
    assert got == ("+14155550199", "YES 4821")
    assert ch._replies.empty()
    assert ch.rejected_senders == 1


@pytest.mark.anyio
async def test_first_message_when_idle_is_objective():
    ch = _photon()
    ch.handle_event(_event("+14155550199", "Cancel my junk subscriptions and pay the electric bill"))
    assert await asyncio.wait_for(ch.next_objective(), 1) == "Cancel my junk subscriptions and pay the electric bill"
    assert ch._replies.empty()
    ch.run_active = True
    ch.handle_event(_event("+14155550199", "YES 4821", mid="m2"))
    assert ch._objectives.empty()
    assert (await ch.replies().__anext__())[1] == "YES 4821"


@pytest.mark.anyio
async def test_photon_send_posts_to_learned_space_with_headers():
    calls = []

    class Http:
        async def post(self, url, json=None, headers=None):
            calls.append((url, json, headers))
            return SimpleNamespace(status_code=200, text="{}", raise_for_status=lambda: None)

    s = SimpleNamespace(
        photon_api_key="secret-key",
        photon_project_id="pho_prj_x",
        photon_shared_line="+14155550100",
        approver_phone="+14155550199",
    )
    ch = PhotonChannel(s, http=Http())
    with pytest.raises(RuntimeError, match="text the line"):
        await ch.send("hi")
    ch.handle_event(_event("+14155550199", "hello", space="sp9", me="line7"))
    await ch.send("approve?")
    url, body, headers = calls[0]
    assert url.endswith("/v1/projects/pho_prj_x/messages")
    assert body["spaceId"] == "sp9" and body["senderId"] == "line7"
    assert body["content"] == {"type": "text", "format": "plain", "text": "approve?"}
    assert headers["Photon-Version"] == "2026-07-01" and headers["Idempotency-Key"]
    assert "secret-key" not in repr(ch)


@pytest.mark.anyio
async def test_ui_channel_feeds_replies():
    ui = UIChannel()
    await ui.send("batch text")
    assert ui.pending_text == "batch text"
    ui.submit("YES 4821")
    assert await asyncio.wait_for(ui.replies().__anext__(), 1) == ("ui", "YES 4821")


@pytest.mark.anyio
async def test_baychat_channel_bench_rule():
    sent = []

    async def send_chat(contact_id, body):
        sent.append((contact_id, body))
        return [{"sender": "me", "body": body}, {"sender": "kai", "body": "Yes, go ahead."}]

    ch = BayChatChannel(send_chat)
    await ch.send("Spend $82.00\nReply YES 4821 to approve all.")
    assert sent[0][0] == "kai"
    assert await asyncio.wait_for(ch.replies().__anext__(), 1) == ("kai", "YES 4821")

    async def refuse(contact_id, body):
        return [{"sender": "me", "body": body}, {"sender": "kai", "body": "Wait, hold off. Don't pay that yet."}]

    ch2 = BayChatChannel(refuse)
    await ch2.send("Reply YES 4821 to approve all.")
    sender, text = await asyncio.wait_for(ch2.replies().__anext__(), 1)
    assert not parse_reply(text, "4821")


def _fixture_messages():
    import json
    import pathlib

    return json.loads((pathlib.Path(__file__).parent / "fixtures" / "photon_messages.json").read_text())


@pytest.mark.anyio
async def test_photon_send_resolves_thread_from_history():
    calls = []

    class Http:
        async def get(self, url, params=None, headers=None):
            calls.append(("get", url, headers))
            return SimpleNamespace(raise_for_status=lambda: None, json=_fixture_messages)

        async def post(self, url, json=None, headers=None):
            calls.append(("post", url, json))
            return SimpleNamespace(raise_for_status=lambda: None)

    s = SimpleNamespace(
        photon_api_key="k",
        photon_project_id="pho_prj_x",
        photon_shared_line="+14155550100",
        approver_phone="+1 (415) 555-0199",
    )
    ch = PhotonChannel(s, http=Http())
    await ch.send("approve?")
    assert calls[0][1].endswith("/v1/projects/pho_prj_x/messages")
    assert calls[0][2]["Photon-Version"] == "2026-07-01"
    assert calls[1][2]["spaceId"] == "pho_spc_direct" and calls[1][2]["senderId"] == "pho_usr_line"


def _msg(handle, space, kind="direct", stamp="2026-12-13T10:00:00Z", sender_kind="human", ours="pho_usr_line"):
    return {
        "createdAt": stamp,
        "sentBy": {"id": "pho_usr_x", "handle": handle, "kind": sender_kind},
        "receivedBy": {"id": ours, "kind": "agent"},
        "space": {"id": space, "kind": kind},
    }


APPROVER = "+14155550199"


def test_pick_thread_filters_approver():
    from personalagents.bureau.approval import pick_thread

    items = _fixture_messages()["items"]
    assert pick_thread(items, APPROVER) == ("pho_spc_direct", "pho_usr_line")
    assert pick_thread(items, "+14155550123") is None


def test_pick_thread_requires_approver_phone():
    from personalagents.bureau.approval import pick_thread

    assert pick_thread(_fixture_messages()["items"], "") is None


def test_pick_thread_newest_direct_space_wins_over_other_sender_and_group():
    from personalagents.bureau.approval import pick_thread

    items = [
        _msg(APPROVER, "spc_old", stamp="2026-12-13T09:00:00Z"),
        _msg(APPROVER, "spc_new", stamp="2026-12-13T11:00:00Z"),
        _msg(APPROVER, "spc_group", kind="group", stamp="2026-12-13T12:00:00Z"),
        _msg(APPROVER, "spc_nokind", kind=None, stamp="2026-12-13T12:30:00Z"),
        _msg("+14155550123", "spc_other", stamp="2026-12-13T13:00:00Z"),
    ]
    assert pick_thread(items, APPROVER) == ("spc_new", "pho_usr_line")


def test_pick_thread_skips_our_own_outbound():
    from personalagents.bureau.approval import pick_thread

    items = [
        _msg(APPROVER, "spc_in", stamp="2026-12-13T09:00:00Z"),
        _msg(APPROVER, "spc_out", stamp="2026-12-13T10:00:00Z", sender_kind="agent"),
    ]
    assert pick_thread(items, APPROVER) == ("spc_in", "pho_usr_line")


def _no_approver_channel(http):
    s = SimpleNamespace(photon_api_key="k", photon_project_id="pho_prj_x", approver_phone="")
    return PhotonChannel(s, http=http)


@pytest.mark.anyio
async def test_send_raises_when_approver_phone_unset():
    class Http:
        async def get(self, *a, **k):
            raise AssertionError("must not even look up history")

        async def post(self, *a, **k):
            raise AssertionError("must not send")

    ch = _no_approver_channel(Http())
    assert await ch.resolve_thread() is False
    with pytest.raises(RuntimeError, match="thread not open"):
        await ch.send("approve?")


@pytest.mark.anyio
async def test_send_raises_when_history_lookup_fails():
    class Http:
        async def get(self, *a, **k):
            raise OSError("boom")

        async def post(self, *a, **k):
            raise AssertionError("must not send")

    ch = _photon()
    ch._http = Http()
    assert await ch.resolve_thread() is False
    with pytest.raises(RuntimeError, match="thread not open"):
        await ch.send("approve?")


@pytest.mark.anyio
async def test_handle_event_real_shape_accepts_approver_rejects_other():
    ch = _photon()
    real = {"id": "pho_usr_human123", "handle": APPROVER, "kind": "human"}
    ch.handle_event(_event(real, "hello"))
    assert await asyncio.wait_for(ch.next_objective(), 1) == "hello"
    assert ch.rejected_senders == 0 and ch.space_id == "sp1"
    other = {"id": "pho_usr_other", "handle": "+14155550123", "kind": "human"}
    ch.handle_event(_event(other, "YES 1"))
    assert ch.rejected_senders == 1
    # an opaque id alone (no phone handle) never authenticates
    ch.handle_event(_event({"id": "pho_usr_4155550199"}, "YES 1"))
    assert ch.rejected_senders == 2


MEMBER = "+12025550196"


def _member_settings():
    return SimpleNamespace(
        photon_api_key="k",
        photon_project_id="pho_prj_x",
        photon_shared_line="+14155550100, +14155550111",
        approver_phone="+1 (415) 555-0199",
        member_phones="(202) 555-0196",
    )


def _on_line(ev, handle):
    ev["data"]["object"]["receivedBy"]["handle"] = handle
    return ev


@pytest.mark.anyio
async def test_member_phone_can_message_on_its_own_line_but_never_approve():
    ch = PhotonChannel(_member_settings(), http=object())
    ch.handle_event(_on_line(_event({"handle": MEMBER}, "check my bills", space="sp2", me="line2"), "+14155550111"))
    msg = await asyncio.wait_for(ch.next_message(), 1)
    assert (msg.text, msg.member) == ("check my bills", MEMBER)
    assert ch.threads == {MEMBER: ("sp2", "line2")}
    assert ch.space_id is None  # the approver's thread is untouched
    ch.run_active = True
    ch.handle_event(_event({"handle": MEMBER}, "YES 4821", space="sp2", me="line2", mid="m2"))
    ch.handle_event(_event("+14155550199", "YES 4821", mid="m3"))
    assert await asyncio.wait_for(ch.replies().__anext__(), 1) == ("+14155550199", "YES 4821")
    assert ch._replies.empty()


def test_unlisted_phone_foreign_line_and_hijacked_member_thread_are_rejected():
    ch = PhotonChannel(_member_settings(), http=object())
    ch.handle_event(_event("+15105550000", "hi", mid="m1"))
    assert ch.rejected_senders == 1
    ch.handle_event(_on_line(_event(MEMBER, "hi", mid="m2"), "+14155550999"))
    assert ch._objectives.empty() and not ch.threads
    ch.handle_event(_event(MEMBER, "hi", space="sp2", me="line2", mid="m3"))
    ch.handle_event(_event(MEMBER, "other space", space="sp3", me="line2", mid="m4"))
    assert ch.threads == {MEMBER: ("sp2", "line2")} and ch._objectives.qsize() == 1


@pytest.mark.anyio
async def test_send_to_member_uses_the_members_thread():
    calls = []

    class Http:
        async def post(self, url, json=None, headers=None):
            calls.append(json)
            return SimpleNamespace(status_code=200, text="{}", raise_for_status=lambda: None)

        async def get(self, url, params=None, headers=None):
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"items": []})

    ch = PhotonChannel(_member_settings(), http=Http())
    with pytest.raises(RuntimeError, match="that phone"):
        await ch.send("hi", to=MEMBER)
    with pytest.raises(RuntimeError, match="MEMBER_PHONES"):
        await ch.send("hi", to="+15105550000")
    ch.handle_event(_event("+14155550199", "hello", space="sp9", me="line7", mid="a"))
    ch.handle_event(_event(MEMBER, "hey", space="sp2", me="line2", mid="b"))
    await ch.send("for member", to="(202) 555-0196")
    await ch.send("for approver")
    assert [(b["spaceId"], b["senderId"], b["content"]["text"]) for b in calls] == [
        ("sp2", "line2", "for member"),
        ("sp9", "line7", "for approver"),
    ]


def test_pick_thread_finds_a_member_on_a_second_line():
    items = [
        {
            "space": {"id": "sp2", "kind": "direct"},
            "receivedBy": {"id": "line2", "handle": "+14155550111", "kind": "agent"},
            "sentBy": {"handle": MEMBER, "kind": "human"},
            "createdAt": "2026-12-13T23:40:00Z",
        }
    ]
    assert pick_thread(items, MEMBER, "+14155550100,+14155550111") == ("sp2", "line2")
    assert pick_thread(items, MEMBER, "+14155550100") is None
