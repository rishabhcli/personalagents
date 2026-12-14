import asyncio
import json
import stat
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from personalagents.bureau import personal
from personalagents.bureau.personal import PersonalError, github, live, memory, notte, reports
from personalagents.bureau.service import Service, ServiceConfig, create_app


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))


def test_grants_and_files_are_private_and_cannot_be_redirected(tmp_path):
    report = personal.save_report("brief", "sensitive")
    assert stat.S_IMODE(report.stat().st_mode) == 0o600
    assert stat.S_IMODE(report.parent.stat().st_mode) == 0o700
    assert report.read_text() == "sensitive"
    for name in ("../../other", "/tmp", "alias.json", "alias\n"):
        with pytest.raises(PersonalError):
            personal.grant_path(name)
    link = personal.grant_path("github")
    link.symlink_to(tmp_path / "outside")
    with pytest.raises(PersonalError):
        personal.grant_access("github", {})
    assert not (tmp_path / "outside").exists()
    with pytest.raises(PersonalError):
        personal.read_grant("github")
    link.unlink()
    personal.grant_access("github", {"action": "triage"})
    link.chmod(0o644)
    with pytest.raises(PersonalError):
        personal.read_grant("github")


def test_memory_is_read_only_and_limited_to_listed_markdown(monkeypatch):
    calls = []
    rows = [{"absolutePath": "/private/" + p, "path": p} for p in ("note.md", "../escape.md", "file.txt")]
    monkeypatch.setattr(memory, "run_local", lambda argv: json.dumps(rows))

    async def call(name, args):
        calls.append((name, args))
        text = (
            "1. /private/note.md#L2\n2. /private/../escape.md#L7\n3. /private/file.txt#L1"
            if name == "memory_search"
            else "private preference\npassword: sensitive\n\n[Lines 2-7 of 9. Pass offset=8 to read more.]"
        )
        return SimpleNamespace(is_error=False, content=[SimpleNamespace(type="text", text=text)])

    notes = asyncio.run(memory._retrieve(SimpleNamespace(call_tool=call), memory.inventory(), ["goal"]))
    assert notes == [memory.Note("note.md", 2, "private preference")]
    assert calls[1:] == [("memory_read", {"path": "note.md", "offset": 2, "limit": 6})]
    assert "preference" not in repr(notes)


def test_gh_pinned_identity_and_fixed_queries(monkeypatch):
    identity = {"login": "owner", "id": 44, "action": "triage", "provider": "gh"}
    monkeypatch.setattr(github, "_identity", lambda: identity)
    github.connect("owner")
    with pytest.raises(PersonalError):
        github.connect("other")
    result = {
        "viewer": {"login": "owner", "databaseId": 44},
        "search": {"nodes": [], "issueCount": 0, "pageInfo": {"hasNextPage": False}},
    }
    calls = []

    def run(cmd, data):
        assert cmd == ["gh", "api", "--hostname", "github.com", "graphql", "--input", "-"]
        q = json.loads(data)
        assert q["query"].strip().startswith("query ") and "mutation" not in q["query"].lower()
        calls.append(q["variables"]["filter"])
        return json.dumps({"data": result})

    monkeypatch.setattr(github, "run_local", run)
    assert github.open_work() == [] and len(set(calls)) == 5
    result["search"]["issueCount"] = 2
    with pytest.raises(PersonalError, match="incomplete"):
        github.open_work()
    result["viewer"]["databaseId"] = 45
    with pytest.raises(PersonalError, match="mismatch"):
        github.open_work()
    monkeypatch.setattr(github, "_identity", lambda: identity | {"id": 45})
    with pytest.raises(PersonalError, match="mismatch"):
        github.open_work()


@pytest.mark.parametrize("success", [True, False])
def test_managed_auth_enforces_grant_one_session_and_cleanup(monkeypatch, success):
    calls = []

    def request(req):
        calls.append(req.method)
        assert req.url.host == "api.notte.cc"
        if req.url.path == "/managed-auth/connections":
            assert "mistyped" not in str(req.url)
            return httpx.Response(200, json={"items": [{"id": "dedicated"}], "has_next": False})
        if req.method == "POST":
            data = json.loads(req.content)
            assert data["auth_ids"] == ["dedicated"] and data["auth_retry"] == 0
            assert not data["record_session"] and not data["log_session"]
            return httpx.Response(200, json={"session_id": "session", **data})
        if req.method == "GET":
            op = {"connection_id": "dedicated" if success else "other", "status": "succeeded", "authenticated": True}
            return httpx.Response(200, json={"session_id": "session", "status": "active", "operations": [op]})
        return httpx.Response(200, json={"session_id": "session", "status": "closed"})

    def client():
        return httpx.Client(transport=httpx.MockTransport(request), base_url="https://api.notte.cc")

    monkeypatch.setattr(notte, "_client", client)
    with pytest.raises(PersonalError):
        notte.login("unknown")
    with pytest.raises(PersonalError):
        notte.connect("github", "dedicated")
    assert not calls
    with pytest.raises(PersonalError):
        notte.connect("alias", "mistyped")
    assert not personal.grant_path("alias").exists()
    notte.connect("alias", "dedicated")
    if success:
        notte.login("alias")
    else:
        with pytest.raises(PersonalError):
            notte.login("alias")
    assert calls == ["GET", "GET", "POST", "GET", "DELETE"]


def test_personal_phone_bill_is_clues_only_and_never_enters_simulator(monkeypatch):
    notes = [memory.Note("sensitive.md", 8, "Invoice for a confidential project. Amount due $50")]
    monkeypatch.setattr(memory, "search", lambda qs: notes)
    monkeypatch.setattr(reports, "brief", lambda *args: ("private model output", ["private recommendation"]))
    sent = []

    async def send(text):
        sent.append(text)

    async def run():
        config = ServiceConfig(personal=True, db_path=":memory:", approval="ui")
        service = Service(
            config, photon=SimpleNamespace(send=send, connected=True), runner=lambda *args: pytest.fail("simulator")
        )
        text = "Look through my email and absolve any bills"
        req = await service.submit("imessage", "1234", text, external_id="id")
        assert await service.submit("imessage", "1234", text, external_id="id") is None
        await service.run_one(req)
        assert not await service.submit("email", "foo", "Review GitHub")
        job = service.personal_jobs[req["run_id"]]
        assert job.kind == live.BILLS and job.goal == ""
        assert "confidential project" in job.result.read_text() and "current inbox records" in job.result.read_text()
        assert "Confirm each lead" in sent[0] and "Nothing was paid" not in sent[0]
        public = json.dumps([job.view(req["run_id"]), service.store.list(), service.store.replies(), service.status()])
        for data in (text, "sensitive.md", "confidential", "private model output", "$50", str(job.result)):
            assert data not in public
        assert all(" " not in a["job"] for a in job.view("x")["agents"])
        assert await service.submit("ui", None, "Review GitHub") is None
        demo = await service.submit("imessage", "1234", "DEMO Pay my power bill")
        assert demo["run_id"] is None and demo["text"] == "Pay my power bill"
        service.store.close()

    asyncio.run(run())


def test_private_service_rejects_external_requests_and_never_returns_file(monkeypatch):
    service = Service(ServiceConfig(personal=True, db_path=":memory:"))
    monkeypatch.setattr(github, "open_work", lambda: [])
    origin = "http://127.0.0.1:8800"
    with TestClient(create_app(service), base_url=origin, client=("127.0.0.1", 55555)) as c:
        for headers in ({}, {"Origin": origin + ".example"}, {"Origin": origin, "X-Forwarded-For": "8.8.8.8"}):
            assert c.post("/api/requests", headers=headers, json={"text": "bad"}).status_code == 403
        response = c.post("/api/requests", headers={"Origin": origin}, json={"text": "Check my GitHub work"})
        assert response.status_code == 405 and not service.store.list()
        assert service.cfg.approval == "photon"
        run = "personal-" + "3" * 24
        service.personal_jobs[run] = job = live.Job("Check my GitHub work", run)
        asyncio.run(job.execute(lambda: None))
        result = c.get("/api/runs/" + run)
        assert result.status_code == 200 and "Check my GitHub work" not in result.text
        assert "GitHub task list" not in result.text
        assert c.post(f"/api/personal/{run}/open", headers={"Origin": origin}).status_code == 404
        assert c.get("/api/status", headers={"host": "external.invalid"}).status_code == 403
        url = f"/api/personal/{run}/report"
        assert c.get(url).status_code == 404
        headers = {"X-Bureau": "report"}
        assert c.get(url, headers={**headers, "sec-fetch-site": "cross-site"}).status_code == 403
        # Only a top-level visit to the page itself may come from the landing page's link.
        link = {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "document"}
        assert c.get("/", headers=link).status_code == 200
        assert c.get("/", headers={**link, "sec-fetch-dest": "iframe"}).status_code == 403
        assert c.get("/api/runs/" + run, headers=link).status_code == 403
        assert c.get(url, headers={**headers, **link}).status_code == 403
        assert c.get("/", headers={**link, "host": "external.invalid"}).status_code == 403
        response = c.get(url, headers=headers)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.json()["report"] == job.result.read_text()
        job.result.unlink()
        job.result.symlink_to(personal.save_report("private", "unrelated file"))
        assert c.get(url, headers=headers).status_code == 404


def test_failure_messages_exclude_provider_output(monkeypatch):
    def fail():
        raise RuntimeError("sensitive provider error")

    monkeypatch.setattr(github, "open_work", fail)
    job = live.Job("GitHub")
    assert asyncio.run(job.execute(lambda: None))["status"] == "failed"
    assert "sensitive" not in json.dumps(job.view("run"))


def test_long_markdown_names_are_not_treated_as_credentials():
    assert memory.clean("work/one-long-project-name-with-many-words-and-useful-context-for-the-user.md")
    assert not memory.clean("access_token: do-not-display")
    assert not memory.clean("a" * 64)


def test_github_pages_and_sources_are_bound_to_each_item(monkeypatch):
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    first = github.Work("team/alpha", 1, "Untrusted ![image](https://example.org)", "assigned issue", now)
    second = github.Work("team/bravo", 2, "Fix checks", "my PR", now, checks="FAILURE")
    notes = [memory.Note("bravo.md", 1, "bravo project")]
    monkeypatch.setattr(github, "open_work", lambda: [first, second])
    monkeypatch.setattr(reports, "_context", lambda items: notes)
    job = live.Job("Review GitHub work")
    assert asyncio.run(job.execute(lambda: None))["status"] == "done"
    assert job.result
    data = job.result.read_text()
    assert data.count("- [ ]") == 2 and data.count(first.url) == data.count(second.url) == 1
    assert data.index(first.url) < data.index(second.url)
    assert "Investigate failing checks" in data and "Note 1" in data
    assert "https://example" not in data and "bravo" not in json.dumps(job.view("run"))


def test_general_request_uses_local_model_and_exposes_only_status(monkeypatch):
    monkeypatch.setattr(memory, "search", lambda qs: [memory.Note("local.md", 3, "Personal fact")])

    def generate(command, *, data, timeout):
        assert command[0] == "/usr/bin/xcrun" and "Personal fact" in data
        assert "Personal fact" not in str(command)
        return json.dumps({"answer": "Private answer", "steps": ["A private step"]})

    monkeypatch.setattr(reports, "run_local", generate)
    job = live.Job("Prepare my project plan")
    assert asyncio.run(job.execute(lambda: None))["status"] == "done"
    assert job.result and "Private answer" in job.result.read_text()
    assert "Private answer" not in json.dumps(job.view("run"))


def test_notte_only_public_pages_and_no_mac_fallback(monkeypatch):
    from datetime import UTC, datetime

    from personalagents.bureau.personal import public_check

    now = datetime.now(UTC)
    items = [
        github.Work("org/repo", 1, "Private", "my PR", now),
        github.Work("org/repo", 2, "Issue", "my issue", now, public=True),
        github.Work("org/repo", 3, "Public", "my PR", now, public=True),
    ]
    assert public_check.targets(items) == [items[2]]
    events = []

    def unavailable():
        events.append("cdp")
        raise RuntimeError("private endpoint")

    session = SimpleNamespace(
        start=lambda **kw: events.append("start"), cdp_url=unavailable, stop=lambda: events.append("stop")
    )
    monkeypatch.setattr(public_check, "_session", lambda: session)
    monkeypatch.setattr(github, "open_work", lambda: items)
    monkeypatch.setattr(reports, "_context", lambda _: [])
    job = live.Job("What on GitHub is worth tackling tomorrow?")
    assert asyncio.run(job.execute(lambda: None))["status"] == "done"
    assert events == ["start", "cdp", "stop"]
    assert job.agents["Browser"]["status"] == "failed"
    assert job.frame is None and "private endpoint" not in str(job.view("x"))
    assert job.counts.public_requested == 1 and job.counts.public_verified == 0


def test_review_gets_counters_only(monkeypatch):
    from personalagents.bureau.personal.review import Counts

    class Team:
        agents = {}
        digest = "Three steps."
        problem = ""

        async def run(self, category, counts, notify):
            counts = await counts
            assert category == "Billing"
            assert counts == Counts(1, 1, 1, amount_signals=1)
            assert all(type(v) is int for v in counts.public().values())

    monkeypatch.setattr(memory, "search", lambda qs: [memory.Note("hidden.md", 3, "Hidden invoice due $51")])
    job = live.Job("My confidential bills")
    assert asyncio.run(job.execute(lambda: None, Team()))["status"] == "done"
    public = json.dumps(job.view("run"))
    assert "hidden" not in public.lower() and "confidential" not in public and "$51" not in public
    with pytest.raises(ValueError):
        Counts("private", 1, 1).public()


@pytest.mark.parametrize("category", ["Billing", "GitHub", "Brief", "Inbox"])
def test_parallel_review_rolls_each_finding_up_its_own_branch(tmp_path, category):
    from collections import Counter

    from personalagents.bureau.personal.review import Team
    from personalagents.bureau.settings import BureauSettings

    team = Team(BureauSettings(max_specialists=2), "personal-" + "1" * 24, tmp_path, 8800)
    running = set()
    questions = []
    peak = 0

    async def spawn(aid, token, url):
        nonlocal peak
        if team.agents[aid]["tier"] == "specialist":
            running.add(aid)
            peak = max(peak, len(running))
        return "vm-" + aid

    async def kill(aid):
        running.remove(aid)

    async def ask(aid, question, evidence):
        questions.append((aid, dict(evidence)))
        await asyncio.sleep(0)
        return f"Finding from {aid}"

    team.sandbox = SimpleNamespace(spawn=spawn, kill=kill)
    team.tracer = SimpleNamespace(agent=lambda *_: None, end_agent=lambda *_: None)
    team.notify = lambda: None
    team._ask = ask
    asyncio.run(team._tree(category))

    assert len(questions) == 23 and questions[0] == ("lead", {}) and questions[-1][0] == "lead"
    assert peak == 2 and not running and team.digest == "Finding from lead"
    assert Counter(a["tier"] for a in team.agents.values()) == {"lead": 1, "captain": 3, "worker": 6, "specialist": 12}
    assert len({a["job"] for a in team.agents.values() if " " not in a["job"]}) == 22
    for aid, evidence in questions[1:]:
        node = team.agents[aid]
        children = [a for a in team.agents.values() if a["parent_id"] == aid]
        assert len(children) == {"lead": 3, "captain": 2, "worker": 2, "specialist": 0}[node["tier"]]
        assert evidence == {a["job"]: f"Finding from {a['id']}" for a in children}
        assert node["status"] == "done"


def _fake_team(tmp_path, settings, answer):
    from personalagents.bureau.personal.review import Team

    team = Team(settings, "personal-" + "3" * 24, tmp_path, 8800)
    spawns = []

    async def spawn(aid, token, url):
        spawns.append(aid)
        return "vm-" + aid

    async def kill(aid):
        return None

    async def ask(aid, question, evidence):
        await asyncio.sleep(0)
        return answer(aid, spawns)

    team.sandbox = SimpleNamespace(spawn=spawn, kill=kill)
    team.tracer = SimpleNamespace(agent=lambda *_: None, end_agent=lambda *_: None)
    team.notify = lambda: None
    team._ask = ask
    return team, spawns


@pytest.mark.parametrize("machines", [3, 6, 7, 9, 12, 40])
def test_every_spawner_gets_at_least_two_subagents(tmp_path, machines):
    from personalagents.bureau.personal.review import MIN_CHILDREN
    from personalagents.bureau.settings import BureauSettings

    team, _ = _fake_team(tmp_path, BureauSettings(max_vms=machines), lambda aid, _: f"Finding from {aid}")
    asyncio.run(team._tree("Billing"))
    parents = {a["parent_id"] for a in team.agents.values() if a["parent_id"]}
    if machines < 7:
        assert not team.agents and not team.digest and "needs 7 machines" in team.problem
        return
    assert parents
    for parent in parents:
        assert sum(a["parent_id"] == parent for a in team.agents.values()) >= MIN_CHILDREN
    assert team.digest == "Finding from lead"


def test_failed_check_is_retried_on_a_fresh_machine(tmp_path):
    from personalagents.bureau.settings import BureauSettings

    def answer(aid, spawns):
        # The first machine for this check never returns a finding.
        return None if aid == "scope" and spawns.count("scope") == 1 else f"Finding from {aid}"

    team, spawns = _fake_team(tmp_path, BureauSettings(), answer)
    asyncio.run(team._tree("Billing"))
    assert spawns.count("scope") == 2
    assert team.agents["scope"]["status"] == "done"
    assert any("fresh machine" in h["text"] for h in team.agents["scope"]["history"])
    assert team.digest == "Finding from lead" and not team.problem


def test_parents_never_report_done_on_partial_evidence(tmp_path):
    from personalagents.bureau.settings import BureauSettings

    team, spawns = _fake_team(tmp_path, BureauSettings(), lambda aid, _: None if aid == "scope" else f"Found {aid}")
    asyncio.run(team._tree("Billing"))
    assert spawns.count("scope") == 2
    for aid in ("scope", "sources", "discovery", "lead"):
        assert team.agents[aid]["status"] == "failed", aid
    assert team.agents["sources"]["history"][0]["text"].startswith("Incomplete · 1 of 2")
    assert team.agents["statements"]["status"] == "done"
    assert not team.digest and team.problem == "Incomplete review · 2 of 3 teams verified."


def test_review_duration_does_not_authorize_invented_counts():
    from personalagents.bureau.personal.review import supported_numbers

    facts = {"older_items": 28, "matches": 36}
    assert supported_numbers("28 of 36 items are older than 90 days.", facts)
    assert not supported_numbers("90 records are older than 90 days.", facts)
    assert not supported_numbers("90 days", {"matches": 36})


def test_unverified_review_gets_one_bounded_retry(tmp_path):
    from personalagents.bureau.personal.review import Team
    from personalagents.bureau.settings import BureauSettings

    team = Team(BureauSettings(), "personal-" + "2" * 24, tmp_path, 8800)
    team.notify = lambda: None
    team.tracer = SimpleNamespace(end_agent=lambda aid: None)
    agent = team.agents["queue"] = {"calls": 0, "history": [], "assignment": "Check the queue"}

    async def ask(aid, question, findings):
        agent["calls"] += 1
        assert aid == "queue" and findings == {}
        return "One assignment." if agent["calls"] == 2 else None

    team._ask = ask
    assert asyncio.run(team._finish("queue", {})) == "One assignment."
    assert agent["calls"] == 2 and agent["status"] == "done"
    assert asyncio.run(team._finish("queue", {})) is None
    assert agent["calls"] == 4 and agent["status"] == "failed"


def test_phone_prioritizes_a_newer_linked_risk_without_copying_it_to_activity(monkeypatch):
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    issue = github.Work("org/private", 8, "Export is blocked", "assigned issue", now - timedelta(days=4))
    pr = github.Work(
        "org/private",
        12,
        "CSV export",
        "my PR",
        now,
        review="REVIEW_REQUIRED",
        description="Export (#8)\nQA confirmed the export works.",
        last_comment="The original bug is fixed.\nFound while testing: duplicate rows appear after a retry. Open risk.",
        closes=(issue.ref,),
    )
    monkeypatch.setattr(github, "open_work", lambda: [issue, pr])
    monkeypatch.setattr(reports, "_context", lambda items: [])

    def local(cmd, *, data, timeout):
        assert cmd[-1] == "--ticket" and "duplicate rows" in data
        return json.dumps({"reason": "New finding.", "action": "Verify retries produce a single row."})

    monkeypatch.setattr(reports, "run_local", local)
    sent = []

    async def send(text):
        sent.append(text)

    async def run():
        service = Service(
            ServiceConfig(personal=True, db_path=":memory:"), photon=SimpleNamespace(send=send, connected=True)
        )
        req = await service.submit("imessage", "1234", "What's worth doing on GitHub tomorrow?", external_id="test")
        await service.run_one(req)
        assert len(sent) == 1
        message = sent[0]
        assert "Duplicate rows" in message and "regression test" in message
        assert "QA confirmed the export works" in message
        assert message.index(pr.url) < message.index(issue.url)
        assert "Full report" not in message and "Partial review" not in message
        job = service.personal_jobs[req["run_id"]]
        assert not job.phone_reply and job.counts.confirmed_retests == job.counts.linked_pr_risks == 1
        assert job.result.read_text().count("- [ ]") == 2
        public = json.dumps(
            [job.view(req["run_id"]), service.store.list(), service.store.replies(), service.replies_sent]
        )
        for private in ("org/private", "CSV export", "Duplicate rows", "single row", "https://github.com/"):
            assert private not in public
        service.store.close()

    asyncio.run(run())


def test_untrusted_ticket_cannot_supply_links_or_invent_a_setting(monkeypatch):
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    item = github.Work("org/repo", 8, "Fix delay", "assigned issue", now, description="The preview is slow.")
    for action in (
        "See https://untrusted.test.",
        "Change EXTRA_TIMEOUT to 6.",
        "Check the `madeUp` flag.",
        "Truncated",
    ):
        monkeypatch.setattr(
            reports, "run_local", lambda *a, action=action, **kw: json.dumps({"reason": "Slow.", "action": action})
        )
        assert reports.recommended_step(item, now.date()) == reports._action(item, now.date())


def test_stream_only_keeps_verified_frames_and_serves_versions_locally(monkeypatch):
    from datetime import UTC, datetime

    from personalagents.bureau.personal import public_check

    pr = github.Work("org/project", 2, "New page", "my PR", datetime.now(UTC), public=True)
    monkeypatch.setattr(github, "open_work", lambda: [pr])
    monkeypatch.setattr(reports, "_context", lambda items: [])
    service = Service(ServiceConfig(personal=True, db_path=":memory:"))
    run = "personal-" + "f" * 24
    job = service.personal_jobs[run] = live.Job("Review GitHub", run)
    versions = []

    async def stream(items, progress, frame, *, limit):
        progress(1, 1, "connecting")
        progress(1, 1, "live")
        for image in (b"loading", b"ready", b"extra"):
            frame(1, 1, image, verified=image == b"ready")
            versions.append(job.view(run)["browsers"][0]["frame"])
        progress(1, 1, "verified")
        progress(1, 0, "closed")
        return [pr]

    monkeypatch.setattr(public_check, "check", stream)
    with TestClient(create_app(service), base_url="http://127.0.0.1:8800", client=("127.0.0.1", 55555)) as client:
        assert asyncio.run(job.execute(lambda: None))["status"] == "done"
        assert versions == [1, 2, 3]
        assert job.frames == {2: b"ready"} and job.captures == {1: 2}
        assert not job.view(run)["browsers"][0]["live"]
        url = f"/api/personal/{run}/browser?frame="
        assert client.get(url + "1").status_code == 404
        assert client.get(url + "2", headers={"sec-fetch-site": "cross-site"}).status_code == 403
        result = client.get(url + "2")
        assert result.content == b"ready" and result.headers["cache-control"] == "no-store"
