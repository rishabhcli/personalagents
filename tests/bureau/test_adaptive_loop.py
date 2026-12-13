"""Scripted provider replies, actual subprocess workers, gateway, approval service, accounts and grader."""

import asyncio
import json
import socket
import sqlite3

import pytest

from personalagents.bureau.runner import run_bureau
from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.world import truth

GOAL = (
    "Check whether my CloudNest charge is legitimate. Pay only what I still owe on power and water, "
    "by bank transfer, with no extras. Stay under $300. Show me both proposed payments together."
)


def call(name, **args):
    fn = {"name": name, "arguments": json.dumps(args)}
    return {"role": "assistant", "content": None, "tool_calls": [{"id": "call1", "type": "function", "function": fn}]}


def part(title, kind="item", **contract):
    return dict(title=title, kind=kind, goal=title, contract=contract)


class Pilot:
    def __init__(self, adaptive):
        self.adaptive = adaptive
        self.power_started = asyncio.Event()
        self.water_ready = asyncio.Event()
        self.transferred = asyncio.Event()
        self.errors = []

    async def chat(self, aid, role, messages, tools):
        history = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        n = len(history)
        brief = messages[1]["content"]
        if n and not history[-1].get("ok"):
            self.errors.append((role, history[-1]))
            return call("finish", failed=True)
        last = history[-1]["result"] if n else {}
        if role == "lead":
            if n or "HEARTBEAT" in brief:
                return call("finish", result="reviewed")
            return call("delegate", subtasks=[part("subscriptions", "area"), part("bills", "area")])
        if role in ("executor", "verifier"):
            commit = json.loads(brief.splitlines()[1])
            if role == "executor":
                if not n:
                    return call("http_post", site=commit["site"], path=commit["path"], form=commit["form"])
                if n == 1:
                    return call("report_executed", ok=True, confirmation="FAKE")
            elif n == 0:
                return call("verify", commit_id=commit["id"], evidence={})
            return call("finish", result="complete")
        ctx = json.loads(brief)
        task = ctx["task"]
        title = task["title"]
        if role == "captain":
            if not n:
                work = (
                    [part("cloudnest", source="subscription", site="cloudnest")]
                    if title == "subscriptions"
                    else [part(s, site=s, entity=f"bill_{s}_dec") for s in ("baypower", "baywater")]
                )
                return call("delegate", subtasks=work[:1] if self.adaptive else work)
            if title == "bills":
                if self.adaptive and n == 1:
                    await asyncio.wait_for(self.power_started.wait(), 5)
                    return call("delegate", subtasks=[part("baywater", site="baywater", entity="bill_baywater_dec")])
                if self.adaptive and n == 2:
                    return call("request_help", task_id=last["task_ids"][0], reason="busy checking power")
                self.water_ready.set()
            return call("finish", result="inventory split")
        if role == "specialist":
            assert {t["function"]["name"] for t in tools} == {"inspect_source", "escalate", "finish"}
            if not n:
                return call("inspect_source", **task["contract"])
            return call("finish", outcome="observed", evidence_refs=[last["ref"]])
        assert role == "worker"
        if title == "cloudnest":
            if not n:
                return call("inspect_source", source="subscription", site=title)
            await asyncio.wait_for(self.water_ready.wait(), 5)
            return call("finish", outcome="keep", evidence_refs=[last["ref"]])
        target = task["contract"]
        if title == "baywater":
            self.transferred.set()
        elif ctx["phase"] == "investigate":
            self.power_started.set()
            if self.adaptive:
                await asyncio.wait_for(self.transferred.wait(), 5)
            if ctx["specialists"]:
                if not n:
                    return call("delegate", subtasks=[part(s, "check", source=s, **target) for s in ("bank", "inbox")])
                return call("yield_for_children", checkpoint="reconcile one pending transaction")
            if n < 2:
                return call("inspect_source", source=["bank", "inbox"][n], **target)
            n -= 2
        else:
            assert ctx["phase"] == "synthesize" and "reconcile" in ctx["checkpoint"]
            assert {r["source"] for r in ctx["evidence"]} == {"bank", "inbox"}
        if not n:
            return call("prepare_payment", **target)
        if n == 1:
            return call("propose_payment", ref=last["ref"])
        assert last["status"] == "awaiting_approval", last
        return call("finish", result="awaiting approval")


@pytest.mark.parametrize("policy,glm", [("adaptive", True), ("adaptive", False), ("tree", True)])
def test_two_team_pilot(tmp_path, policy, glm):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    settings = BureauSettings(
        swarm_policy=policy, max_workers=2, max_vms=10, max_agents_alive=10, gateway_port=port, glm_high_verified=glm
    )
    script = Pilot(policy == "adaptive")
    summary = asyncio.run(
        run_bureau(
            GOAL,
            settings=settings,
            seed=7,
            run_dir=tmp_path,
            deadline_s=35,
            eval_mode=True,
            approval="auto",
            llm=script,
        )
    )
    assert not script.errors, script.errors
    assert summary["status"] == "done", summary
    assert summary["batches"] == {"approved": 1}
    assert summary["team_moves"] == int(policy == "adaptive")
    assert summary["landed"] == 2
    assert summary["agents_by_tier"].get("specialist", 0) == (2 if glm else 0)
    con = sqlite3.connect(tmp_path / "bureau.db")
    assert con.execute("SELECT COUNT(*) FROM assignments WHERE state='active'").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM tasks WHERE parent_id IS NULL").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM tasks WHERE status!='verified'").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM agents WHERE token_hash IS NOT NULL").fetchone()[0] == 0
    if policy == "adaptive":
        assert (
            con.execute(
                "SELECT COUNT(DISTINCT owner_id) FROM tasks WHERE title IN ('cloudnest','baywater')"
            ).fetchone()[0]
            == 1
        )
        assert (
            con.execute("SELECT COUNT(DISTINCT team_id) FROM tasks WHERE title IN ('cloudnest','baywater')").fetchone()[
                0
            ]
            == 2
        )
    key = json.loads((tmp_path / "answer_key.json").read_text())
    grade = truth.grade(tmp_path / "world.db", tmp_path / "bureau.db", key)
    assert grade["spent_cents"] == 20640 and grade["mutations"] == 2
    assert grade["verifier_accuracy"] == grade["verifier_recall"] == 1
    assert all(
        i["correct"] for i in grade["items"] if i["id"] in ("bill_baywater_dec", "bill_baypower_dec", "sub_cloudnest")
    )


def test_restart_after_handoff_does_not_reseed(tmp_path):
    import time

    import yaml

    from personalagents.bureau import db
    from personalagents.bureau.broker import Broker
    from personalagents.bureau.swarm import Swarm
    from personalagents.bureau.world.generate import generate
    from personalagents.bureau.world.serve import WorldClient

    scenario, key = generate(7, "small")
    path=tmp_path/"scenario.yaml"
    path.write_text(yaml.safe_dump(scenario))
    (tmp_path/"answer_key.json").write_text(json.dumps(key))
    w=WorldClient(path,tmp_path/"world.db")
    w.store.set_meta("preserved","yes")
    asyncio.run(w.aclose())
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    s=BureauSettings(gateway_port=port,swarm_policy="adaptive")
    c=db.connect(tmp_path/"bureau.db")
    db.init(c)
    b=Broker(c,cap_cents=30000,do_not_touch=["safehome"])
    b.world=w
    deadline=time.time()+40
    goal="Check CloudNest charge"
    cfg=dict(deadline=deadline,swarm_policy="adaptive",approval=["auto"],sandbox="host",executor_mode="http")
    c.execute("INSERT INTO runs VALUES ('r1',?,'eval',?,NULL,'running',?)",(goal,time.time(),json.dumps(cfg)))
    sw=Swarm(b,s,b.create_task(goal,goal,"objective"),deadline)
    sw.lead,_=b.register_agent("lead")
    with c:
        b._touch_agent(sw.lead,tier="lead",task_id=sw.root,status="working")
    team=b.delegate(sw.lead,None,[part("subscriptions","area")])[0]
    cap,_=b.register_agent("helper",sw.lead)
    with c:
        b._touch_agent(cap,tier="captain",team_id=team)
    b.claim(cap,team)
    item=b.delegate(cap,None,[part("cloudnest",site="cloudnest",source="subscription")])[0]
    worker,old_token=b.register_agent("helper",cap)
    with c:
        b._touch_agent(worker,tier="worker",team_id=team)
    b.claim(worker,item)
    sw.help(worker,"handoff",dict(checkpoint="prior checks saved"))
    b.finish(cap,{})
    b.finish(sw.lead,{})
    class Resume:
        async def chat(self,aid,role,messages,tools):
            if role=="lead":
                return call("finish",result="existing team")
            assert role=="worker" and "prior checks saved" in messages[1]["content"]
            if messages[-1]["role"]!="tool":
                return call("inspect_source",site="cloudnest",source="subscription")
            obs=json.loads(messages[-1]["content"])["result"]
            return call("finish",outcome="keep",evidence_refs=[obs["ref"]])
    summary=asyncio.run(run_bureau(None,run_dir=tmp_path,resume=True,settings=s,llm=Resume(),
                                   eval_mode=True,approval="auto",spend_dir=tmp_path))
    assert summary["status"]=="done"
    assert summary["run_id"]=="r1" and w.store.meta("preserved")=="yes"
    assert not b.agent_for_token(old_token)
    assert c.execute("SELECT COUNT(*) FROM assignments WHERE task_id=?",(item,)).fetchone()[0]==2
    assert c.execute("SELECT COUNT(*) FROM tasks WHERE kind='objective'").fetchone()[0]==1
    assert c.execute("SELECT COUNT(*) FROM world_writes").fetchone()[0]==0
    c.close()


def test_broker_connection_is_only_used_on_the_event_loop_thread(tmp_path, monkeypatch):
    """The gateway, swarm, scheduler and trace bridge share one SQLite connection. Statements from worker
    threads interleaved with unlocked reads on the loop and returned another statement's row, so a live
    assignment read as superseded (13 Dec flake in the adaptive pilot). One thread must own the connection."""
    import threading

    from personalagents.bureau import db

    threads = set()

    class Tracking(sqlite3.Connection):
        def execute(self, *args, **kwargs):
            threads.add(threading.get_ident())
            return super().execute(*args, **kwargs)

    real_connect = sqlite3.connect

    def tracking_connect(path, *args, **kwargs):
        # Only the broker's database: the simulated world serves its own connection from its own threads.
        if str(path).endswith("bureau.db"):
            kwargs["factory"] = Tracking
        return real_connect(path, *args, **kwargs)

    monkeypatch.setattr(db.sqlite3, "connect", tracking_connect)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    settings = BureauSettings(
        swarm_policy="adaptive", max_workers=2, max_vms=10, max_agents_alive=10, gateway_port=port
    )
    run = run_bureau(
        GOAL, settings=settings, seed=7, run_dir=tmp_path, deadline_s=35, eval_mode=True, approval="auto",
        llm=Pilot(True),
    )
    summary = asyncio.run(run)
    assert summary["landed"] == 2, summary
    assert len(threads) == 1, f"broker connection used from {len(threads)} threads"
