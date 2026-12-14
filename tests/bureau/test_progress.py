"""The phone reply when nothing landed still says what the run got ready and which teams did not finish."""

import json
import sqlite3

from personalagents.bureau import db, imessage
from personalagents.bureau.broker import Broker
from personalagents.bureau.progress import unfinished


def _run(tmp_path, commits, teams, approvals=()):
    conn = db.connect(tmp_path / "bureau.db")
    db.init(conn)
    b = Broker(conn, cap_cents=30000, do_not_touch=[])
    root = b.create_task("root", "goal", "objective")
    for title, status in teams:
        tid = b.create_task(title, "g", "area", parent_id=root)
        with conn:
            conn.execute("UPDATE tasks SET status=? WHERE id=?", (status, tid))
    item = b.create_task("item", "g", "item", parent_id=root)
    with conn:
        for i, (action, site, status) in enumerate(commits):
            conn.execute(
                "INSERT INTO commits(id, task_id, action, site, status, payload_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (f"c{i}", item, action, site, status, json.dumps({"label": f"{site} sub_{site}"}), i),
            )
        for status in approvals:
            conn.execute("INSERT INTO approvals(id, status) VALUES (?, ?)", (f"b-{status}", status))
    conn.close()
    world = sqlite3.connect(tmp_path / "world.db")
    world.execute("CREATE TABLE objects(kind TEXT, id TEXT, data TEXT)")
    for kind, slug, name in (("sub_brand", "streamly", "Streamly"), ("sub_brand", "cloudbox", "CloudBox Storage")):
        world.execute("INSERT INTO objects VALUES (?, ?, ?)", (kind, slug, json.dumps({"name": name})))
    world.commit()
    world.close()
    return tmp_path


def test_demo_deadline_reply_lists_what_was_ready_and_what_did_not_finish(tmp_path):
    run = _run(
        tmp_path,
        commits=[("cancel", "streamly", "awaiting_approval"), ("cancel", "cloudbox", "awaiting_approval")],
        teams=[
            ("Subscriptions — identify and cancel unused services", "done"),
            ("Bills — bank-transfer payment batch", "failed"),
            ("Card — investigate and dispute the unauthorized charge", "failed"),
        ],
    )
    progress = unfinished(run)
    assert [p["name"] for p in progress["prepared"]] == ["Streamly", "CloudBox Storage"]
    text = imessage.outcome({"status": "stopped: deadline", "landed": 0, **progress})
    assert text.splitlines() == [
        "I ran out of time before I could ask for your approval. Nothing was submitted.",
        "Ready to go: cancel Streamly and CloudBox Storage.",
        "Finished: Subscriptions. Didn’t finish: Bills and Card.",
    ]


def test_executed_but_unverified_work_is_never_called_unsubmitted(tmp_path):
    run = _run(tmp_path, commits=[("cancel", "streamly", "executed")], teams=[("Subscriptions — x", "done")])
    text = imessage.outcome({"status": "stopped: deadline", "landed": 0, **unfinished(run)})
    assert "Nothing was submitted" not in text
    assert text.splitlines()[0] == "I ran out of time before I could confirm the result."


def test_reply_without_run_details_is_unchanged():
    assert imessage.outcome({"status": "stopped: deadline", "landed": 0}) == (
        "I ran out of time before I could confirm the result."
    )


def test_missing_run_dir_gives_no_details(tmp_path):
    assert unfinished(tmp_path / "nope") == {}
