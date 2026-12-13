import json
from pathlib import Path

from fastapi.testclient import TestClient

from personalagents.bureau import db as bdb
from personalagents.bureau import service as svc
from personalagents.bureau.observe import run_view

RUN = "bureau-small-1-20261213-130000"


def make_run(root: Path) -> Path:
    path = root / RUN / "bureau.db"
    c = bdb.connect(path)
    bdb.init(c)
    ev = lambda t, a=None, task=None, **p: c.execute(  # noqa: E731
        "INSERT INTO events(ts, type, agent_id, task_id, payload_json) VALUES (?,?,?,?,?)",
        (100.0 + c.execute("SELECT COUNT(*) FROM events").fetchone()[0], t, a, task, json.dumps(p)),
    )
    c.execute(
        "INSERT INTO runs VALUES (?,?,?,?,?,?,?)", (RUN, "pay my power bill", "small", 100.0, None, "running", "{}")
    )
    c.execute("INSERT INTO budget VALUES (1, 30000, '[]')")
    c.execute(
        "INSERT INTO agents(id, role, status, model, vm) VALUES ('a1','lead','working','openai:gpt-x','sw-a1'),"
        "('a2','executor','done','bedrock:glm','host-a2')"
    )
    c.execute(
        "INSERT INTO commits(id, action, site, payload_json, status) VALUES ('c1','pay','baypower',?, 'verified')",
        (json.dumps({"label": "BayPower Dec", "amount_cents": 12000}),),
    )
    c.execute(
        "INSERT INTO approvals(id, commit_ids_json, summary, code, status, channel, created_at, decided_at)"
        " VALUES ('b1','[\"c1\"]','pay BayPower','4821','approved','photon+ui',110,120)"
    )
    c.execute("INSERT INTO reservations VALUES ('r1','t1','a1','baypower',12000,'spent',105)")
    c.execute("INSERT INTO landed(task_id, commit_id, verifier_id, confirmation) VALUES ('t1','c1','a3','BL-ABC123')")
    c.execute(
        "INSERT INTO llm_usage(agent_id, model, tokens_in, tokens_out, cost_usd) VALUES ('a1','openai:gpt-x',10,5,0.5)"
    )
    ev("run.started", objective="pay my power bill")
    ev("agent.spawned", "a1", role="lead", vm="sw-a1")
    for _ in range(3):
        ev("llm.call", "a1")
    ev("announce", "a1", body="Pay BayPower only")
    ev("commit.proposed", "a1", commit_id="c1")
    ev("approval.requested", batch_id="b1", commits=["c1"], channel="photon+ui")
    ev("approval.decided", batch_id="b1", approved=True, commits=["c1"])
    ev("browser.checked", "a2", commit_id="c1", step="submit")
    ev("landed", "a3", commit_id="c1", confirmation="BL-ABC123")
    c.commit()
    c.close()
    return path


def test_run_view_humanizes_events_and_hides_codes(tmp_path):
    v = run_view(make_run(tmp_path), now=200.0)
    texts = [f["text"] for f in v["feed"]]
    assert texts[0].startswith("Run started")
    assert "lead a1 started in smol microVM sw-a1 · gpt-x" in texts
    assert not any("llm" in t.lower() for t in texts)  # rolled up, not in the feed
    assert any("approve 1 action(s) via iMessage / dashboard" in t for t in texts)
    assert "You approved. Resuming" in texts
    assert any("BL-ABC123" in t and "BayPower Dec ($120.00)" in t for t in texts)
    assert v["llm"]["calls"] == 1 and v["llm"]["cost_usd"] == 0.5
    assert v["stage"] == "verified"
    assert v["budget"] == {"cap_cents": 30000, "reserved_cents": 0, "spent_cents": 12000}
    assert v["counts"]["smol_vms"] == 1 and v["counts"]["browser_steps"] == 1
    assert [a["sandbox"] for a in v["agents"]] == ["smol", "host"]
    assert "4821" not in json.dumps(v)  # the approval code never reaches the dashboard
    assert v["run"]["elapsed_s"] == 100.0


def test_run_view_incremental(tmp_path):
    db = make_run(tmp_path)
    full = run_view(db)
    later = run_view(db, after=full["feed"][3]["seq"])
    assert [f["seq"] for f in later["feed"]] == [f["seq"] for f in full["feed"][4:]]
    assert run_view(db, after=full["max_seq"])["feed"] == []


def test_run_endpoint_and_reply_thread(tmp_path):
    make_run(tmp_path)
    s = svc.Service(svc.ServiceConfig(db_path=str(tmp_path / "service.db"), runs_dir=str(tmp_path)))
    with TestClient(svc.create_app(s), base_url="http://localhost:8800") as c:
        r = c.get(f"/api/runs/{RUN}")
        assert r.status_code == 200 and r.json()["landed"][0]["confirmation"] == "BL-ABC123"
        assert r.json()["browsers"] == []
        assert c.get("/api/runs/..%2F..%2Fetc").status_code == 404
        assert c.get("/api/runs/bureau-small-1-20991231-000000").status_code == 404
        assert c.get("/api/status").json()["channels"]["sandbox"] == "host"
    rep = s.store.add_reply(1, "queued", "On it", 5.0)
    assert s.store.replies() == [rep]


def test_adaptive_map_retains_last_claim_across_pages(tmp_path):
    run_id = RUN + "-adaptive-0102fa"
    db = make_run(tmp_path)
    db.parent.rename(tmp_path / run_id)
    db = tmp_path / run_id / "bureau.db"
    c = bdb.connect(db)
    predicate = {"type": "payment_posted", "due_cents": 20000, "pending": {"ref": 8000}, "amount_cents": 12000}
    c.execute("UPDATE commits SET predicate=?", (json.dumps(predicate),))
    c.execute("UPDATE runs SET id=?", (run_id,))
    c.execute("UPDATE agents SET parent_id='a1', manager_id='a3', team_id='t2' WHERE id='a2'")
    c.execute("INSERT INTO tasks(id,title) VALUES ('t7','Check the account')")
    c.execute("INSERT INTO events(ts, type, agent_id, task_id) VALUES (125,'task.claimed','a2','t7')")
    c.execute(
        "INSERT INTO events(ts, type, agent_id, payload_json) VALUES (126,'llm.call','a2',?)",
        (json.dumps({"action": "browser_open", "model": "bedrock:zai.glm-5", "args": "PRIVATE"}),),
    )
    c.commit()
    c.close()
    s = svc.Service(svc.ServiceConfig(db_path=str(tmp_path / "service.db"), runs_dir=str(tmp_path)))
    with TestClient(svc.create_app(s)) as client:
        assert client.get("/hive/swarm.js").status_code == 200
        v = client.get(f"/api/runs/{run_id}?after=1000").json()
        assert v["run"]["id"] == run_id and v["feed"] == []
        assert "PRIVATE" not in json.dumps(v)
        lead, worker = v["agents"]
        assert lead["brief"] == [{"kind": "announce", "text": "Pay BayPower only"}]
        assert (
            lead["reconciliation"]
            == "Of the $200.00 on the bill, $80.00 was already on the way. That left $120.00 to pay."
        )
        assert lead["input_tokens"] == 10 and lead["output_tokens"] == 5
        assert (worker["parent_id"], worker["manager_id"], worker["team_id"]) == ("a1", "a3", "t2")
        assert worker["route"] == "zai.glm-5"
        assert worker["last_task"] == "Check the account"
        assert worker["history"][0]["text"] == "Opening the browser"
        assert client.get(f"/api/runs/{RUN}-adaptive-wrong").status_code == 404
        assert svc.RUN_ID_RE.search(f"Started {RUN}-tree-abccde/bureau.db")[0] == RUN + "-tree-abccde"
