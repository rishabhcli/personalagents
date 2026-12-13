"""Exercise the production map module offline with Playwright's request interception."""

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
        for i, name in enumerate(["Astra", "Soul", "Luna", "GLM5"]):
            expect(bees.nth(i)).to_contain_text(name)
            assert "-flying" not in bees.nth(i).locator("img").get_attribute("src")
            if i:
                assert bees.nth(i).bounding_box()["x"] > bees.nth(i - 1).bounding_box()["x"]
        bees.nth(2).click()
        agents[2].update(manager_id="a1", history=[{"ts": 3, "text": "Checking the statement"}])
        state["browsers"] = [{"agent_id": f"a{i}", "viewer_url": f"https://viewer.test/{i}"} for i in (3, 4)]
        render()
        expect(page.locator(".h-family:visible")).to_contain_text("Spawned by Soul · a2")
        expect(page.locator(".h-family:visible")).to_contain_text("Managed by Astra · a1")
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
