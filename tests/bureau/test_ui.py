import json
import re
from pathlib import Path

HERE = Path(__file__).parent
UI = (HERE.parent.parent / "src/personalagents/bureau/ui/index.html").read_text()
STATE = json.loads((HERE / "fixtures/state.json").read_text())
KEYS = "run counts agents tasks commits approval budget savings spend landed browsers".split()


def test_ui_page_wiring():
    assert 'id="swarm"' in UI
    assert 'fetch("/v1/state")' in UI
    assert 'new EventSource("/v1/events' in UI
    live = (HERE.parent.parent / "src/personalagents/bureau/ui/live.html").read_text()
    for page in (UI, live):
        for marker in ("<form", "<input", "<textarea", "/v1/approve", "/v1/run", "/v1/stop", "POST", "window.open"):
            assert marker not in page
    assert 'id="report"' in live and "/report" in live
    assert "demo" in UI


def test_ui_has_no_external_assets():
    assert not re.search(r"<script[^>]+src=|<link[^>]+href=\"?https?:|@import|https?://[^\"' )]*\.(js|css|woff2?)", UI)


def test_fixture_follows_pinned_shape():
    assert set(STATE) == set(KEYS)
    assert len(STATE["agents"]) >= 200 and len(STATE["tasks"]) >= 200
    assert max(t["depth"] for t in STATE["tasks"]) >= 4
    assert STATE["counts"]["depth_max"] == max(t["depth"] for t in STATE["tasks"])
    assert STATE["counts"]["tasks_total"] == len(STATE["tasks"])
    assert len({c["status"] for c in STATE["commits"]}) >= 4
    assert STATE["approval"]["status"] == "pending" and STATE["approval"]["lines"]
    assert STATE["landed"] and len(STATE["browsers"]) == 2
    assert {"cap_cents", "reserved_cents", "spent_cents", "remaining_cents"} <= set(STATE["budget"])
    assert {"monthly_cents", "baseline_monthly_cents", "pct", "target_pct"} <= set(STATE["savings"])
    assert any(a["delegated"] >= 3 for a in STATE["agents"])


AGENT_STATUS = {"starting", "idle", "working", "done", "failed", "killed"}
TASK_STATUS = {"open", "claimed", "blocked", "done", "verified", "failed", "cancelled"}
COMMIT_STATUS = {
    "proposed",
    "checks_failed",
    "awaiting_approval",
    "approved",
    "rejected",
    "executing",
    "executed",
    "failed",
    "verified",
}


def test_fixture_statuses_are_pinned_values():
    assert {a["status"] for a in STATE["agents"]} <= AGENT_STATUS
    assert {t["status"] for t in STATE["tasks"]} <= TASK_STATUS
    assert {c["status"] for c in STATE["commits"]} <= COMMIT_STATUS
    assert {"killed", "starting", "working"} <= {a["status"] for a in STATE["agents"]}


def test_ui_colours_killed_and_starting_distinctly():
    css = (HERE.parent.parent / "src/personalagents/bureau/ui/hive/swarm.css").read_text()
    colors = set()
    for status in ("starting", "killed"):
        match = re.search(r"\[data-state=" + status + r"\] i\s*\{background:(#[a-f0-9]+)", css)
        assert match
        colors.add(match[1])
    assert len(colors) == 2
