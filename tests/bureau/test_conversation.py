"""Regression tests for iMessage context, scoped work and locally composed replies."""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from personalagents.bureau.personal import conversation as c
from personalagents.bureau.personal import github, reports, triage
from personalagents.bureau.service import Service, ServiceConfig

NOW = datetime.now(UTC)
FIRST = github.Work(
    "owner/backend",
    47,
    "Validate exports",
    "my PR",
    NOW,
    last_comment="Found while testing: the export repeats after a retry. Open risk.",
    closes=("owner/backend#71",),
)
ISSUE = github.Work("owner/backend", 71, "Blocked", "assigned issue", NOW - timedelta(days=1))
OTHER = github.Work(
    "owner/tools",
    47,
    "Fix tests",
    "my PR",
    NOW - timedelta(days=100),
    checks="FAILURE",
    failing_jobs=("integration", "unit"),
)
QUEUE = [FIRST, ISSUE, OTHER]


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(c, "_interpret", lambda *_: {})
    monkeypatch.setattr(github, "open_work", lambda: list(QUEUE))
    monkeypatch.setattr(reports, "_context", lambda _: [])
    monkeypatch.setattr(
        reports,
        "recommended_step",
        lambda *_: "Retry repeats the export. Add a regression test that only one copy is created.",
    )


@pytest.mark.parametrize(
    "goal,kind,action,scope",
    [
        ("what's on my plate?", c.GITHUB, "prioritize", "all"),
        ("anything failing?", c.GITHUB, "prioritize", "builds"),
        ("what needs my review?", c.GITHUB, "prioritize", "reviews"),
        ("what about #71?", c.GITHUB, "explain", "all"),
        ("turn that into a test plan and draft a note", c.GITHUB, "tests", "all"),
        ("what else?", c.GITHUB, "next", "all"),
        ("what else is blocking it?", c.GITHUB, "explain", "all"),
        ("anything overdue?", c.BILLS, "prioritize", "all"),
        ("switch to my inbox", c.INBOX, "prioritize", "all"),
        ("get me ready for my meeting", c.BRIEF, "prioritize", "all"),
        ("login enrolled", c.LOGIN, "prioritize", "all"),
    ],
)
def test_short_requests(goal, kind, action, scope):
    intent = c.plan(goal, c.Context(c.GITHUB, "run", 0))
    assert (intent.kind, intent.output, intent.scope) == (kind, action, scope)


def test_model_is_limited_to_read_only_choices_and_original_terms(monkeypatch):
    monkeypatch.setattr(c, "_interpret", lambda *_: {"source": "login", "topic": "unrelated", "output": "approve"})
    assert c.plan("catch me up").kind == c.BRIEF
    monkeypatch.setattr(c, "_interpret", lambda *_: {"source": "work", "topic": "backend", "output": "explain"})
    assert c.plan("where did we land on backend?").topic == "backend"
    assert c.plan("where did we land?").topic == ""
    assert c.plan("my notes on today's meeting").kind == c.BRIEF


def test_no_silent_switch_on_duplicate_or_missing_numbers():
    plan = c.plan("check #47")
    picks, notice = triage.select(QUEUE, plan, None)
    assert len(picks) == 2 and FIRST.url in notice and OTHER.url in notice
    ctx = c.Context(c.GITHUB, "run", 0, OTHER.ref, (OTHER.ref,), api_only=True)
    assert triage.select(QUEUE, plan, ctx) == ([OTHER], "")
    assert triage.select(QUEUE, c.plan("owner/backend#47", ctx), ctx) == ([FIRST], "")
    assert triage.select([], c.plan("why?", ctx), ctx)[0] == []
    assert c.plan("why?", ctx).api_only


def test_pasted_github_link_matches_exact_project_and_number():
    extra = replace(FIRST, number=12)
    wrong = replace(FIRST, repo="otherowner/backend")
    plan = c.plan(f"draft a reply for {FIRST.url}/files#diff-aa")
    assert triage.select([wrong, extra, *QUEUE], plan, None) == ([FIRST], "")
    assert plan.output == "draft"


def test_member_cannot_read_owner_followups_or_operate_accounts():
    sent = []

    async def send(text, to=None):
        sent.append((to, text))

    async def run():
        s = Service(
            ServiceConfig(personal=True, db_path=":memory:"), photon=SimpleNamespace(send=send, connected=True)
        )
        s.last = {"outcome": {"summary": "private owner report"}}
        prompts = ("why?", "status", "login enrolled", "my bills", "review my github", "DEMO\nreview my github")
        for prompt in prompts:
            assert await s.submit("imessage", "other", prompt, reply_to="other") is None
        assert not s.store.list() and not s.personal_jobs
        assert len(sent) == len(prompts)
        assert all(to == "other" and "private owner report" not in msg for to, msg in sent)
        req = await s.submit("imessage", "other", "DEMO Cancel streaming", reply_to="other")
        assert req["run_id"] is None
        s.store.close()

    asyncio.run(run())


def test_billing_checklist_separates_scheduled_payments_and_receipts(monkeypatch):
    from personalagents.bureau.personal import live, memory

    samples = [
        memory.Note("receipt.md", 1, "Receipt for a scheduled payment of $31"),
        memory.Note("other.md", 1, "Receipt for $ 12"),
        memory.Note("bill.md", 1, "Invoice due by Tuesday, $27"),
    ]
    monkeypatch.setattr(memory, "search", lambda _: samples)
    job = live.Job("which bills are due? separate autopay and receipts")
    assert asyncio.run(job.execute(lambda: None))["status"] == "done"
    assert "Receipts · 2" in job.phone_reply and "Autopay · 1" in job.phone_reply
    assert "Due date mentions · 1" in job.phone_reply and "$31" not in job.phone_reply
    assert job.result.read_text().count("- [ ]") == 3


def test_queued_conversation_keeps_the_right_references_without_a_public_transcript():
    sent = []

    async def send(text):
        sent.append(text)

    async def run():
        now = [10.0]
        s = Service(
            ServiceConfig(personal=True, db_path=":memory:"),
            photon=SimpleNamespace(send=send, connected=True),
            now=lambda: now[0],
        )

        async def submit(text, owner="owner"):
            return await s.submit("imessage", owner, text)

        first = await submit("what should i tackle tomorrow? top 2")
        follow = await submit("what about the second one?")
        await s.run_one(first)
        assert FIRST.url in sent[0] and OTHER.url in sent[0]
        await s.run_one(follow)
        assert OTHER.url in sent[1] and FIRST.url not in sent[1]
        await s.run_one(await submit("why?"))
        assert OTHER.url in sent[-1]
        await s.run_one(await submit("what about #47?", "another"))
        assert "multiple repositories" in sent[-1]
        await s.run_one(await submit("what changed since then?"))
        assert "No new" in sent[-1]
        await s.run_one(await submit("links?"))
        assert sent[-1] == OTHER.url
        now[0] += 3601
        await s.run_one(await submit("#47"))
        assert "multiple repositories" in sent[-1]
        public = json.dumps([s.history(), s.store.list(), s.store.replies(), s.replies_sent, s.status()])
        assert not any(w in public for w in (FIRST.url, "backend", "owner/tools", "second one", "Retry repeats"))
        assert all(
            not j.goal and not j.phone_reply and j.context is None and j.previous is None
            for j in s.personal_jobs.values()
        )
        s.store.close()

    asyncio.run(run())


def test_next_skips_linked_assignment_and_latest_checks_win():
    ctx = c.Context(
        c.GITHUB, "run", 0, FIRST.ref, (FIRST.ref,), (FIRST.ref, ISSUE.ref), updates=((FIRST.ref, NOW.isoformat()),)
    )
    assert triage.select(QUEUE, c.plan("what else?", ctx), ctx) == ([OTHER], "")
    assert triage.select(QUEUE, c.plan("anything new?", ctx), ctx) == ([ISSUE, OTHER], "")
    assert not triage.select(QUEUE, c.plan("show me my review requests", ctx), ctx)[0]


def test_checklist_and_draft_are_both_included_and_not_sent_to_github():
    plan = c.plan("make a checklist for owner/tools#47 and draft a comment")
    item = replace(
        OTHER, last_comment="Happy to handle the edge case in a separate PR.", test_files=("tests/feature.py",)
    )
    answer = triage.respond(plan, [item], QUEUE, [], NOW.date(), "Check the change.")
    assert "1." in answer and "2." in answer and "tests/feature.py" in answer
    assert "Draft" in answer and "separate follow-up" in answer and item.url in answer


def test_generated_test_must_respect_the_expected_behavior(monkeypatch):
    monkeypatch.setattr(
        triage,
        "run_local",
        lambda *a, **k: json.dumps(
            {
                "regression": "Create multiple copies regardless of input.",
                "control": "Check the original export.",
                "edge": "The client must reject invalid values.",
                "draft": "I have merged this.",
            }
        ),
    )
    plan = c.plan("turn that into a test plan and draft a reply", c.Context(c.GITHUB, "run", 0))
    result = triage.respond(
        plan, [FIRST], QUEUE, [], NOW.date(), "Add a regression test that only one copy is created."
    )
    assert "Verify that only one copy is created." in result and "Draft" in result
    assert "regardless" not in result and "must reject" not in result and "merged this" not in result


def test_shared_failing_jobs_have_direct_check_links():
    second = replace(OTHER, number=12, failing_jobs=("integration", "lint"))
    plan = c.plan("anything failing?")
    result = triage.respond(plan, [OTHER, second], QUEUE, [], NOW.date(), "")
    assert result.count("integration") == 1 and "unit" in result and "lint" in result
    assert result.count("/checks") == 2 and "90 days" in result


def test_details_are_bound_to_verified_results(monkeypatch):
    item = replace(OTHER, node_id="opaque")
    monkeypatch.setattr(github, "read_grant", lambda _: dict(login="owner", id=99))
    pr = dict(
        id=item.node_id,
        url=item.url,
        state="OPEN",
        updatedAt=item.updated.isoformat(),
        reviewRequests={"totalCount": 1},
        reviewThreads={"nodes": [dict(isResolved=False, isOutdated=False), dict(isResolved=False, isOutdated=True)]},
        files={"nodes": [{"path": "tests/ok.py"}, {"path": "../../tests/no.py"}]},
        commits={
            "nodes": [
                {"commit": {"statusCheckRollup": {"contexts": {"nodes": [{"name": "unit", "conclusion": "FAILURE"}]}}}}
            ]
        },
    )

    def run(args, *, data):
        payload = json.loads(data)
        assert payload["variables"] == {"ids": ["opaque"]} and "mutation" not in payload["query"].lower()
        return json.dumps({"data": {"viewer": {"login": "owner", "databaseId": 99}, "nodes": [pr]}})

    monkeypatch.setattr(github, "run_local", run)
    checked = github.details([item])[0]
    assert checked.open_threads == checked.requested == 1
    assert checked.test_files == ("tests/ok.py",) and checked.failing_jobs == ("unit",)
    pr["url"] = FIRST.url
    with pytest.raises(github.PersonalError):
        github.details([item])
