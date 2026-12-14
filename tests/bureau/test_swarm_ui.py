"""Exercise the production map module offline with Playwright's request interception."""

import re
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

UI = Path(__file__).parents[2] / "src/personalagents/bureau/ui"


def test_agent_focus_and_browser_lifecycle():
    errors, visits = [], []
    with sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("Playwright Chromium is not installed")
        browser = p.chromium.launch()
        page = browser.new_page(reduced_motion="reduce")
        page.on("pageerror", lambda e: errors.append(e))
        page.route(
            "http://local.test/",
            lambda r: r.fulfill(
                content_type="text/html",
                body="""
            <link rel="stylesheet" href="hive/dashboard.css">
            <section id="swarm" style="height:520px"></section>
            <script type="module">
              import {Swarm} from "./hive/swarm.js";
              window.mapView = new Swarm(document.getElementById("swarm"));
            </script>""",
            ),
        )
        page.route("http://local.test/hive/*", lambda r: r.fulfill(path=UI / "hive" / r.request.url.split("/")[-1]))

        def viewer(r):
            visits.append(r.request.url)
            r.fulfill(content_type="text/html", body="<p>Browser</p>")

        page.route("https://viewer.test/*", viewer)
        page.goto("http://local.test/")
        agents = [
            {"id": "a1", "role": "lead", "model": "gpt-6.3-astra", "status": "working"},
            {"id": "a2", "tier": "captain", "model": "gpt-6.2-sol", "parent_id": "a1", "status": "working"},
            {"id": "a3", "tier": "worker", "model": "gpt-6-luna", "parent_id": "a2", "status": "working"},
            {"id": "a4", "role": "executor", "model": "zai.glm-5", "parent_id": "a3", "status": "starting"},
        ]
        state = {"run": {"id": "r1"}, "agents": agents, "browsers": []}

        def render():
            page.evaluate("data => mapView.update(data)", state)

        render()
        bees = page.locator(".h-bee")
        expect(bees).to_have_count(4)
        for i, name in enumerate(["Planner", "Coordinator", "Research", "Executor"]):
            expect(bees.nth(i)).to_contain_text(name)
            assert "-flying" not in bees.nth(i).locator("img").get_attribute("src")
            if i:
                assert bees.nth(i).bounding_box()["x"] > bees.nth(i - 1).bounding_box()["x"]
        bees.nth(2).click()
        agents[2].update(manager_id="a1", history=[{"ts": 3, "text": "Checking the statement"}])
        state["browsers"] = [{"agent_id": f"a{i}", "viewer_url": f"https://viewer.test/{i}"} for i in (3, 4)]
        render()
        expect(page.locator(".h-family:visible")).to_contain_text("Spawned by Coordinator · a2")
        expect(page.locator(".h-family:visible")).to_contain_text("Managed by Planner · a1")
        expect(bees.nth(2)).to_contain_text("Checking the statement")
        expect(page.locator("iframe:visible")).to_have_attribute("src", "https://viewer.test/3")
        for _ in range(3):
            render()
        page.get_by_role("button", name="All agent views").click()
        expect(page.locator("iframe:visible")).to_have_count(2)
        expect(page.locator(".h-card:visible")).to_have_count(4)
        page.locator(".h-card").nth(3).locator("button").click()
        expect(page.locator("iframe:visible")).to_have_attribute("src", "https://viewer.test/4")
        assert sorted(visits) == ["https://viewer.test/3", "https://viewer.test/4"]
        state["browsers"] = []
        render()
        expect(page.locator("iframe")).to_have_count(0)
        page.keyboard.press("Escape")
        expect(page.locator(".h-dock")).to_be_hidden()
        page.set_viewport_size({"width": 390, "height": 844})
        state["run"]["id"] = "r2"
        state["agents"] = agents[:1]
        render()
        expect(bees).to_have_count(1)
        assert not errors
        browser.close()


def test_live_dashboard_keeps_the_map_and_public_notes_visible():
    with sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("Playwright Chromium is not installed")
        browser = p.chromium.launch()
        page = browser.new_page(reduced_motion="reduce")
        page.route("http://local.test/", lambda r: r.fulfill(path=UI / "live.html"))
        page.route("http://local.test/hive/*", lambda r: r.fulfill(path=UI / "hive" / r.request.url.split("/")[-1]))
        page.route(
            "http://local.test/api/events",
            lambda r: r.fulfill(
                content_type="text/event-stream",
                body='data: {"type":"snapshot","active":{"request_id":1},"requests":'
                '[{"id":1,"run_id":"r","status":"running","text":"Check my bills."}]}\n\n',
            ),
        )
        page.route(
            "http://local.test/api/runs/r*",
            lambda r: r.fulfill(
                json={
                    "run": {"id": "r", "status": "running", "objective": "Check my bills. Show all receipts."},
                    "agents": [
                        {
                            "id": "a1",
                            "role": "lead",
                            "status": "working",
                            "brief": [{"kind": "announce", "text": "I’ll check what has already cleared."}],
                            "history": [{"text": "Reviewing findings", "ts": 12345678}],
                        },
                        {"id": "a2", "tier": "captain", "parent_id": "a1", "status": "working"},
                    ],
                    "budget": {"cap_cents": 12000},
                    "feed": [{"seq": 1, "text": "Internal step"}],
                }
            ),
        )
        page.goto("http://local.test/")
        expect(page.locator("#objective")).to_have_text("Check my bills")
        expect(page.locator("#thoughts")).to_have_text("I’ll check what has already cleared.")
        expect(page.locator(".h-queen .h-portrait")).to_have_css(
            "background-image", 'url("http://local.test/hive/star.webp")'
        )
        assert not page.locator("input,textarea,[contenteditable=true]").count()
        for label in ("Internal step", "12345678", "Budget", "Show all receipts"):
            expect(page.locator("body")).not_to_contain_text(label)
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator(".h-bee").last.click()
        expect(page.locator(".h-dock")).to_be_in_viewport()
        expect(page.locator(".h-queen")).to_be_in_viewport()
        expect(page.locator("#thoughts")).to_be_in_viewport()
        browser.close()


def test_personal_dashboard_shows_real_task_labels_and_machine_activity():
    import json

    with sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("Playwright Chromium is not installed")
        browser = p.chromium.launch()
        page = browser.new_page(reduced_motion="reduce")
        errors, queued = [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("http://local.test/", lambda r: r.fulfill(path=UI / "live.html"))
        page.route("http://local.test/hive/*", lambda r: r.fulfill(path=UI / "hive" / r.request.url.split("/")[-1]))
        req = {"id": 1, "run_id": "personal-" + "f" * 24, "text": "Find bill clues in Aside", "status": "done"}
        snapshot = {"type": "snapshot", "requests": [req], "channels": {"personal": True}}
        page.route(
            "http://local.test/api/events",
            lambda r: r.fulfill(content_type="text/event-stream", body="data: " + json.dumps(snapshot) + "\n\n"),
        )

        def report(route):
            queued.append(route.request.method)
            route.fulfill(json={"report": "# Results\n- [ ] Verify the statement\n<img src=bad>"})

        page.route("http://local.test/api/personal/*/report", report)
        page.route(
            "http://local.test/api/runs/*",
            lambda r: r.fulfill(
                json={
                    "run": {"id": req["run_id"], "status": "done", "mode": "personal"},
                    "agents": [
                        {"id": "planner", "role": "lead", "job": "Planner", "status": "done", "machine": "This Mac"},
                        {
                            "id": "memory",
                            "role": "helper",
                            "parent_id": "planner",
                            "job": "Memory",
                            "machine": "This Mac",
                            "status": "done",
                            "history": [{"text": "Read 5 sources."}],
                        },
                    ],
                    "steps": [{"job": "Planner", "text": "Check the latest inbox records.", "status": "done"}],
                    "has_result": True,
                }
            ),
        )
        page.goto("http://local.test/")
        assert not page.locator("form,input,textarea,[contenteditable=true]").count()
        assert not queued
        expect(page.locator("#thoughts")).to_contain_text("Check the latest inbox records.")
        width = page.locator("#notes").bounding_box()["width"]
        page.locator("#report summary").click()
        expect(page.locator("#report article")).to_contain_text("Verify the statement")
        assert page.locator("#notes").bounding_box()["width"] > width
        assert not page.locator("#report article img").count()
        page.locator("#report summary").click()
        expect(page.locator("#report article")).to_be_empty()
        assert page.locator("#notes").bounding_box()["width"] == width
        expect(page.locator(".h-bee b")).to_have_text(["Planner", "Memory"])
        page.locator("#machines").click()
        expect(page.locator(".h-machine").last).to_contain_text("This Mac")
        expect(page.locator(".h-machine").last).to_contain_text("Read 5 sources.")
        assert queued == ["GET"]
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 844})
            expect(page.locator("#report")).to_be_in_viewport()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors
        browser.close()


def test_sponsor_chain_shows_the_hive_tasks_and_public_explanations():
    import json

    with sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("Playwright Chromium is not installed")
        browser = p.chromium.launch()
        page = browser.new_page(reduced_motion="reduce")
        page.route("http://local.test/", lambda r: r.fulfill(path=UI / "live.html"))
        page.route("http://local.test/hive/*", lambda r: r.fulfill(path=UI / "hive" / r.request.url.split("/")[-1]))
        req = {"id": 1, "status": "done", "run_id": "personal-" + "1" * 24}
        snapshot = {"type": "snapshot", "requests": [req], "channels": {"personal": True}}
        page.route(
            "http://local.test/api/events",
            lambda r: r.fulfill(content_type="text/event-stream", body="data: " + json.dumps(snapshot) + "\n\n"),
        )
        tiers = ["lead", "captain", "worker", "specialist"]
        models = ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna", "zai.glm-5"]
        summary = "Three clues came from old notes. Check current statements before acting."
        agents = [
            {
                "id": tier,
                "tier": tier,
                "parent_id": tiers[i - 1] if i else None,
                "model": models[i],
                "machine": "smol microVM",
                "job": ["Billing", "Sources", "Statements", "Balances"][i],
                "role": "lead" if not i else "helper",
                "status": "done",
                "history": [{"text": ["Summary ready", "Read matching notes", "Check statements", "Counts agree"][i]}],
            }
            for i, tier in enumerate(tiers)
        ]
        view = {
            "run": {"id": req["run_id"], "status": "done", "mode": "personal"},
            "agents": agents,
            "review": summary,
            "has_result": True,
        }
        page.route("http://local.test/api/runs/*", lambda r: r.fulfill(json=view))
        page.goto("http://local.test/")
        expect(page.locator("#reasoning")).to_contain_text(summary)
        expect(page.locator(".h-bee b")).to_have_text(["Billing", "Sources", "Statements", "Balances"])
        expect(page.locator(".h-queen img")).to_have_attribute("src", "hive/star.webp")
        expect(page.locator(".h-queen img")).to_be_hidden()
        assert page.locator(".h-bee").evaluate_all("bees=>bees.map(b=>b.dataset.parent)") == ["", *tiers[:3]]
        expect(page.locator("#team")).to_contain_text("Counts agree")
        page.locator("#team button").last.click()
        expect(page.locator(".h-family:visible")).not_to_contain_text("Subagents")
        page.get_by_role("button", name="Close agent views").click()
        page.set_viewport_size({"width": 390, "height": 844})
        expect(page.locator("#reasoning")).to_be_in_viewport()
        expect(page.locator(".h-queen")).to_be_in_viewport()
        browser.close()


def test_parallel_review_shows_the_complete_tree_and_grouped_findings():
    import json

    from personalagents.bureau.personal.review import BRANCHES, CROSS_CHECKS

    agents = []

    def agent(name, tier, parent=None):
        agents.append(
            {
                "id": name,
                "job": name,
                "tier": tier,
                "parent_id": parent,
                "role": "helper" if parent else "lead",
                "assignment": f"Check {name}",
                "status": "done",
                "machine": "smol microVM",
                "history": [{"text": f"{name} finding"}],
            }
        )

    agent("Summary", "lead")
    for captain, _, tasks in BRANCHES["Billing"]:
        agent(captain, "captain", "Summary")
        for worker, _, specialist, _ in tasks:
            agent(worker, "worker", captain)
            agent(specialist, "specialist", worker)
            agent(CROSS_CHECKS["Billing"][worker][0], "specialist", worker)
    req = {"id": 1, "status": "done", "run_id": "personal-" + "2" * 24}
    view = {
        "run": {"id": req["run_id"], "status": "done", "mode": "personal", "objective": "Bill review"},
        "agents": agents,
        "review": "Check the latest statements for the three billing leads.",
        "steps": [{"job": "Memory", "text": "Read the matching notes.", "status": "done"}],
        "has_result": True,
    }
    snapshot = {"type": "snapshot", "requests": [req]}
    with sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("Playwright Chromium is not installed")
        browser = p.chromium.launch()
        page = browser.new_page(reduced_motion="reduce")
        page.route("http://local.test/", lambda r: r.fulfill(path=UI / "live.html"))
        page.route("http://local.test/hive/*", lambda r: r.fulfill(path=UI / "hive" / r.request.url.split("/")[-1]))
        page.route(
            "http://local.test/api/events",
            lambda r: r.fulfill(content_type="text/event-stream", body="data: " + json.dumps(snapshot) + "\n\n"),
        )
        page.route("http://local.test/api/runs/*", lambda r: r.fulfill(json=view))
        page.goto("http://local.test/")
        expect(page.locator(".h-bee")).to_have_count(22)
        expect(page.locator(".h-count")).to_have_text("22 bees")
        expect(page.locator("#team > button b")).to_have_text(["Discovery", "Statements", "Payments"])
        expect(page.locator("#team details")).to_have_count(3)
        expect(page.locator("#team button:visible")).to_have_count(3)
        page.locator("#team summary").first.click()
        expect(page.locator("#team details[open] button b")).to_have_text(
            ["Sources", "Scope", "Recency", "Matches", "Coverage", "Criteria"]
        )
        expect(page.locator(".h-bee[data-parent=Sources] b")).to_have_text(["Scope", "Recency"])
        assert not page.locator("form,input,textarea,a[target=_blank],[contenteditable=true]").count()
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 844})
            expect(page.locator(".h-queen")).to_be_in_viewport()
            expect(page.locator(".h-bee").last).to_be_in_viewport()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()


def test_cloud_browser_stays_beside_the_hive_and_verified_links_open_in_report():
    import json

    run = "personal-" + "a" * 24
    req = {"id": 1, "run_id": run, "status": "running"}
    snapshot = {"type": "snapshot", "requests": [req, {"id": 2, "run_id": "newer", "status": "done"}]}
    view = {
        "run": {"id": run, "status": "running", "mode": "personal"},
        "agents": [{"id": "lead", "tier": "lead", "role": "lead", "status": "working", "job": "Planning"}],
        "steps": [{"job": "Browser", "text": "Checking public pull requests.", "status": "working"}],
        "browsers": [{"live": True, "page": 1, "total": 2, "frame": 1, "viewer_url": "https://invalid.test"}],
    }
    url = "https://github.com/org/repo/pull/32"
    markdown = f"- [ ] **Check the status** · [org/repo#32]({url})  \n- [ ] **View** · [org/wrong#32]({url})"
    with sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("Playwright Chromium is not installed")
        browser = p.chromium.launch()
        page = browser.new_page(reduced_motion="reduce")
        errors = []
        page.on("pageerror", lambda e: errors.append(e))
        page.route("http://local.test/?*", lambda r: r.fulfill(path=UI / "live.html"))
        page.route("http://local.test/hive/*", lambda r: r.fulfill(path=UI / "hive" / r.request.url.split("/")[-1]))
        page.route(
            "http://local.test/api/events",
            lambda r: r.fulfill(content_type="text/event-stream", body="data: " + json.dumps(snapshot) + "\n\n"),
        )
        page.route("http://local.test/api/runs/*", lambda r: r.fulfill(json=view))
        page.route("http://local.test/api/personal/*/browser?*", lambda r: r.fulfill(path=UI / "hive" / "star.webp"))
        page.route("http://local.test/api/personal/*/report", lambda r: r.fulfill(json={"report": markdown}))
        page.goto("http://local.test/?run=" + run + "#report")
        expect(page.locator("#notes #reasoning")).to_contain_text("Checking public")
        expect(page.locator("#notes #browser strong")).to_contain_text("Live")
        src = f"/api/personal/{run}/browser?frame="
        expect(page.locator("#browser img")).to_have_attribute("src", src + "1")
        assert not page.locator("iframe,.h-home span,.h-dock:visible").count()
        expect(page.locator(".h-queen")).to_be_in_viewport()
        view["browsers"][0].update(frame=2, page=2)
        expect(page.locator("#browser img")).to_have_attribute("src", src + "2")
        view["browsers"][0].update(live=False, captures={"1": 1, "2": 2})
        view["has_result"] = True
        expect(page.locator("#browser strong")).to_contain_text("Verified pages")
        page.get_by_role("button", name="Page 1").click()
        expect(page.locator("#browser img")).to_have_attribute("src", src + "1")
        expect(page.locator("#report article a")).to_have_count(1)
        expect(page.locator("#report article a")).to_have_attribute("href", url)
        view["browsers"] = [
            {
                "agent_id": f"browser-{i}", "status": "live", "live": True, "page": i, "frame": i, "total": 20,
                "viewer_url": "https://invalid.test/private",
            }
            for i in range(1, 21)
        ]
        # The sidebar keeps the main agent's browser. Every browser is a card in Computers.
        expect(page.locator("#browser strong")).to_contain_text("Browser 1 · Live")
        expect(page.locator("#browser .browser-view img")).to_have_attribute("src", src + "1")
        expect(page.locator("#machines")).to_contain_text("Browsers · 20")
        page.get_by_role("button", name=re.compile("All 20 browsers")).click()
        cards = page.locator("#swarm .h-webcard")
        expect(cards).to_have_count(20)
        expect(page.locator(".h-section[data-kind=browsers]")).to_have_text("Browsers · 20")
        expect(page.locator(".h-section[data-kind=computers]")).to_have_text("Computers · 1")
        expect(cards.locator("img")).to_have_count(20)
        card = page.locator(".h-webcard[data-browser=browser-19]")
        expect(card.locator("small")).to_contain_text("Live · Page 19 of 20")
        view["browsers"][18].update(live=False, status="closed", captures={"19": 41, "7": 30})
        expect(card.locator("small")).to_contain_text("Verified · Page 19")
        expect(card.locator("img")).to_have_attribute("src", src + "41")
        card.get_by_role("button", name="Page 7 ✓").click()
        expect(card.locator("img")).to_have_attribute("src", src + "30")
        card.get_by_role("button", name="Enlarge browser").click()
        expect(card).to_have_class(re.compile("h-open"))
        assert not page.locator("#browser iframe,.h-webcard iframe").count()
        assert "invalid.test" not in page.locator("#app").inner_html()
        assert not errors
        browser.close()


def test_new_message_replaces_the_task_and_reset_clears_the_dashboard():
    import json

    runs = {n: "personal-" + c * 24 for n, c in ((1, "b"), (2, "c"), (3, "d"))}
    titles = {1: "Find the next priority", 2: "Prepare a regression test plan", 3: "Triage requested reviews"}
    reqs = {n: {"id": n, "run_id": runs[n], "status": "done", "text": "GitHub", "received_at": 100.0 * n} for n in runs}
    known = [reqs[1]]
    views = {
        runs[n]: {"run": {"id": runs[n], "status": "done", "mode": "personal", "objective": titles[n]}, "agents": []}
        for n in runs
    }

    def events(route):
        body = "retry: 200\n\ndata: " + json.dumps({"type": "snapshot", "requests": known[:1]}) + "\n\n"
        for req in known[1:]:
            body += "data: " + json.dumps({"type": "request", "request": req}) + "\n\n"
        route.fulfill(content_type="text/event-stream", body=body)

    with sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("Playwright Chromium is not installed")
        browser = p.chromium.launch()
        page = browser.new_page(reduced_motion="reduce")
        errors = []
        page.on("pageerror", lambda e: errors.append(e))
        page.route(re.compile(r"http://local\.test/(\?.*)?$"), lambda r: r.fulfill(path=UI / "live.html"))
        page.route("http://local.test/hive/*", lambda r: r.fulfill(path=UI / "hive" / r.request.url.split("/")[-1]))
        page.route("http://local.test/api/events", events)
        page.route(
            "http://local.test/api/runs/*",
            lambda r: r.fulfill(json=views[r.request.url.split("/")[-1].split("?")[0]]),
        )
        # An older task was opened explicitly. A new message still takes over the screen.
        page.goto("http://local.test/?run=" + runs[1])
        expect(page.locator("#objective")).to_have_text(titles[1])
        known.append(reqs[2])
        expect(page.locator("#objective")).to_have_text(titles[2])
        assert "?run=" not in page.url
        reset = page.get_by_role("button", name="Reset dashboard")
        box = reset.bounding_box()
        assert box["x"] < 60 and box["y"] > page.viewport_size["height"] - 60
        reset.click()
        expect(page.locator("#state")).to_have_text("Standby")
        expect(page.locator("#objective")).to_be_hidden()
        expect(page.locator(".h-idle strong")).to_have_text("Astra’s hive")
        page.reload()
        expect(page.locator("#state")).to_have_text("Standby")
        known.append(reqs[3])
        expect(page.locator("#objective")).to_have_text(titles[3])
        # Recent tasks still open a cleared task on request.
        page.get_by_role("button", name="Recent tasks").click()
        page.locator("#requests button").last.click()
        expect(page.locator("#objective")).to_have_text(titles[1])
        assert not errors
        browser.close()
