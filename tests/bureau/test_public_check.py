"""Concurrent signed-out Notte checks, without a network or local browser."""

import asyncio
import json
import threading
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from personalagents.bureau.personal import github, live, public_check, reports

PR = github.Work("org/repo", 1, "A public title", "my PR", datetime.now(UTC), public=True)


@pytest.fixture(autouse=True)
def driver(monkeypatch):
    @asynccontextmanager
    async def fake():
        yield SimpleNamespace(chromium=object())

    monkeypatch.setattr(public_check, "async_playwright", fake)
    monkeypatch.setenv("BUREAU_MAX_BROWSERS", "20")


@pytest.mark.parametrize("limit", [0, 1, 3, 20])
def test_parallel_workers_respect_cap_reuse_slots_and_preserve_order(monkeypatch, limit):
    monkeypatch.setenv("BUREAU_MAX_BROWSERS", str(limit))
    work = [replace(PR, number=i) for i in range(1, 24)]
    other = [PR, replace(PR, public=False, number=24), replace(PR, role="my issue"), replace(PR, repo="org/..")]
    assert public_check.targets(work + other) == work
    opened, closed, seen = [], [], []
    gate = asyncio.Event()

    @asynccontextmanager
    async def remote(chromium):
        identity = object()
        opened.append(identity)
        try:
            yield identity
        finally:
            closed.append(identity)

    async def verify(page, item, publish):
        seen.append((page, item.number))
        if len(seen) == limit:
            gate.set()
        await asyncio.wait_for(gate.wait(), 2)
        if item.number == 2:
            raise RuntimeError("one interrupted check")
        if item.number == 3:
            return False
        publish(b"test", verified=True)
        return True

    monkeypatch.setattr(public_check, "_remote", remote)
    monkeypatch.setattr(public_check, "_verify", verify)
    result = asyncio.run(public_check.check(work + other, lambda *_: None, lambda *_, **kw: None))
    assert len(opened) == len(closed) == limit
    assert len({page for page, _ in seen[:limit]}) == limit
    if limit:
        assert sorted(n for _, n in seen) == list(range(1, 24))
        assert result == [i for i in work if i.number not in {2, 3}]
    else:
        assert not seen and not result


def test_cancellation_during_notte_start_stops_the_remote_session(monkeypatch):
    events = []
    started, release = threading.Event(), threading.Event()

    def start(**kwargs):
        started.set()
        release.wait(3)
        events.append("created")

    session = SimpleNamespace(start=start, stop=lambda: events.append("stopped"))
    monkeypatch.setattr(public_check, "_session", lambda: session)

    async def run():
        task = asyncio.create_task(public_check.check([PR], lambda *_: None, lambda *_: None))
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert events == ["created", "stopped"]


def test_parallel_frames_are_owned_by_their_worker_and_only_verified_stills_survive(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    items = [PR, replace(PR, number=2), replace(PR, number=3)]
    monkeypatch.setattr(github, "open_work", lambda: items)
    monkeypatch.setattr(reports, "_context", lambda _: [])
    job = live.Job("Review GitHub")

    async def read(pages, progress, frame, *, limit):
        for slot in (1, 2, 3):
            progress(slot, slot, "live")
            frame(slot, slot, bytes([slot]))
        for _ in range(7):
            frame(2, 2, b"other")
        frame(1, 2, b"wrong worker")
        browsers = job.view("test")["browsers"]
        assert [job.frames[b["frame"]] for b in browsers] == [b"\x01", b"other", b"\x03"]
        assert len(job.frames) == 4
        assert len({b["agent_id"] for b in browsers}) == 3
        for i in (2, 1):
            frame(i, i, bytes([i]), verified=True)
            progress(i, i, "verified")
            progress(i, 0, "closed")
        progress(3, 3, "unavailable")
        progress(3, 0, "closed")
        return items[:2]

    monkeypatch.setattr(public_check, "check", read)
    assert asyncio.run(job.execute(lambda: None))["status"] == "done"
    view = job.view("test")
    assert len(view["browsers"]) == 2 and all(not b["live"] for b in view["browsers"])
    assert all(word not in json.dumps(view) for word in (PR.title, PR.repo, "viewer_url", "cdp_url"))
    assert len(job.frames) == 2 and set(job.frames.values()) == {b"\x01", b"\x02"}
    assert (job.counts.public_verified, job.counts.public_requested) == (2, 3)


@pytest.mark.parametrize(("prompt", "limit"), [("Review GitHub API only", None), ("Review GitHub", 0)])
def test_api_only_never_allocates_a_browser(tmp_path, monkeypatch, prompt, limit):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(github, "open_work", lambda: [PR])
    monkeypatch.setattr(reports, "_context", lambda _: [])
    monkeypatch.setattr(public_check, "_session", lambda: pytest.fail("API only"))
    job = live.Job(prompt, browser_limit=limit)
    assert asyncio.run(job.execute(lambda: None))["status"] == "done"
    assert not job.browsers and job.counts.public_requested == 0


@pytest.mark.parametrize(
    ("state", "draft", "verified"),
    [("Open", False, True), ("Draft", True, True), ("Closed", True, False), ("Draft", False, False)],
)
def test_worker_only_reads_its_public_assignment(state, draft, verified):
    item = replace(PR, draft=draft)
    context = SimpleNamespace(route=AsyncMock(), unroute=AsyncMock())
    page = SimpleNamespace(context=context, url=item.url, screenshot=AsyncMock(return_value=b"page"))
    heading = SimpleNamespace(first=SimpleNamespace(inner_text=AsyncMock(return_value=f"{item.title} #{item.number}")))
    badge = SimpleNamespace(
        count=AsyncMock(return_value=1), first=SimpleNamespace(inner_text=AsyncMock(return_value=state))
    )
    page.locator = lambda name: heading if name == "h1" else SimpleNamespace(filter=lambda **_: badge)

    async def goto(url, **kw):
        handler = context.route.call_args.args[1]
        for method, dest in [("GET", url), ("POST", url), ("GET", url + "0"), ("GET", "https://other.test/")]:
            req = SimpleNamespace(url=dest, resource_type="document", method=method)
            route = SimpleNamespace(request=req, abort=AsyncMock(), continue_=AsyncMock())
            await handler(route)
            assert route.continue_.await_count == int(method == "GET" and dest == item.url)
            assert route.abort.await_count + route.continue_.await_count == 1
        return SimpleNamespace(status=200)

    page.goto = goto
    frames = []
    assert asyncio.run(public_check._verify(page, item, lambda data, **kw: frames.append(data))) is verified
    assert frames == ([b"page"] if verified else [])
    context.unroute.assert_awaited_once_with("**/*", context.route.call_args.args[1])
