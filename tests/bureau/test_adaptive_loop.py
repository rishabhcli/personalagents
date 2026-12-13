"""Scripted provider replies, actual subprocess workers, gateway, approval service, accounts and grader."""
import asyncio
import json
import socket
import sqlite3

import pytest

from personalagents.bureau.runner import run_bureau
from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.world import truth

GOAL = ("Check whether my CloudNest charge is legitimate. Pay only what I still owe on power and water, "
        "by bank transfer, with no extras. Stay under $300. Show me both proposed payments together.")


def call(name, **args):
    fn={"name":name,"arguments":json.dumps(args)}
    return {"role":"assistant","content":None,"tool_calls":[{"id":"call1","type":"function","function":fn}]}


def part(title,kind="item",**contract):
    return dict(title=title,kind=kind,goal=title,contract=contract)


class Pilot:
    def __init__(self,adaptive):
        self.adaptive=adaptive
        self.power_started=asyncio.Event()
        self.water_ready=asyncio.Event()
        self.transferred=asyncio.Event()
        self.errors=[]

    async def chat(self,aid,role,messages,tools):
        history=[json.loads(m["content"]) for m in messages if m["role"]=="tool"]
        n=len(history)
        brief=messages[1]["content"]
        if n and not history[-1].get("ok"):
            self.errors.append((role,history[-1]))
            return call("finish",failed=True)
        last=history[-1]["result"] if n else {}
        if role=="lead":
            if n or "HEARTBEAT" in brief:
                return call("finish",result="reviewed")
            return call("delegate",subtasks=[part("subscriptions","area"),part("bills","area")])
        if role in ("executor","verifier"):
            commit=json.loads(brief.splitlines()[1])
            if role=="executor":
                if not n:
                    return call("http_post",site=commit["site"],path=commit["path"],form=commit["form"])
                if n==1:
                    return call("report_executed",ok=True,confirmation="FAKE")
            elif n==0:
                return call("verify",commit_id=commit["id"],evidence={})
            return call("finish",result="complete")
        ctx=json.loads(brief)
        task=ctx["task"]
        title=task["title"]
        if role=="captain":
            if not n:
                work=[part("cloudnest",source="subscription",site="cloudnest")] if title=="subscriptions" else [
                    part(s,site=s,entity=f"bill_{s}_dec") for s in ("baypower","baywater")]
                return call("delegate",subtasks=work[:1] if self.adaptive else work)
            if title=="bills":
                if self.adaptive and n==1:
                    await asyncio.wait_for(self.power_started.wait(),5)
                    return call("delegate",subtasks=[part("baywater",site="baywater",entity="bill_baywater_dec")])
                if self.adaptive and n==2:
                    return call("request_help",task_id=last["task_ids"][0],reason="busy checking power")
                self.water_ready.set()
            return call("finish",result="inventory split")
        if role=="specialist":
            assert {t["function"]["name"] for t in tools}=={"inspect_source","escalate","finish"}
            if not n:
                return call("inspect_source",**task["contract"])
            return call("finish",outcome="observed",evidence_refs=[last["ref"]])
        assert role=="worker"
        if title=="cloudnest":
            if not n:
                return call("inspect_source",source="subscription",site=title)
            await asyncio.wait_for(self.water_ready.wait(),5)
            return call("finish",outcome="keep",evidence_refs=[last["ref"]])
        target=task["contract"]
        if title=="baywater":
            self.transferred.set()
        elif ctx["phase"]=="investigate":
            self.power_started.set()
            if self.adaptive:
                await asyncio.wait_for(self.transferred.wait(),5)
            if ctx["specialists"]:
                if not n:
                    return call("delegate",subtasks=[part(s,"check",source=s,**target) for s in ("bank","inbox")])
                return call("yield_for_children",checkpoint="reconcile one pending transaction")
            if n<2:
                return call("inspect_source",source=["bank","inbox"][n],**target)
            n-=2
        else:
            assert ctx["phase"]=="synthesize" and "reconcile" in ctx["checkpoint"]
            assert {r["source"] for r in ctx["evidence"]}=={"bank","inbox"}
        if not n:
            return call("prepare_payment",**target)
        if n==1:
            return call("propose_payment",ref=last["ref"])
        assert last["status"]=="awaiting_approval",last
        return call("finish",result="awaiting approval")


@pytest.mark.parametrize("policy,glm", [("adaptive",True),("adaptive",False),("tree",True)])
def test_two_team_pilot(tmp_path,policy,glm):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    settings=BureauSettings(swarm_policy=policy,max_workers=2,max_vms=10,max_agents_alive=10,
                            gateway_port=port,glm_high_verified=glm)
    script=Pilot(policy=="adaptive")
    summary=asyncio.run(run_bureau(GOAL,settings=settings,seed=7,run_dir=tmp_path,deadline_s=35,
                                    eval_mode=True,approval="auto",llm=script))
    assert not script.errors,script.errors
    assert summary["status"]=="done",summary
    assert summary["batches"]=={"approved":1}
    assert summary["team_moves"]==int(policy=="adaptive")
    assert summary["landed"]==2
    assert summary["agents_by_tier"].get("specialist",0)==(2 if glm else 0)
    con=sqlite3.connect(tmp_path/"bureau.db")
    assert con.execute("SELECT COUNT(*) FROM assignments WHERE state='active'").fetchone()[0]==0
    assert con.execute("SELECT count(*) FROM tasks WHERE parent_id IS NULL").fetchone()[0]==1
    assert con.execute("SELECT count(*) FROM tasks WHERE status!='verified'").fetchone()[0]==0
    assert con.execute("SELECT count(*) FROM agents WHERE token_hash IS NOT NULL").fetchone()[0]==0
    if policy=="adaptive":
        assert con.execute("SELECT COUNT(DISTINCT owner_id) FROM tasks WHERE title IN ('cloudnest','baywater')").fetchone()[0]==1
        assert con.execute("SELECT COUNT(DISTINCT team_id) FROM tasks WHERE title IN ('cloudnest','baywater')").fetchone()[0]==2
    key=json.loads((tmp_path/"answer_key.json").read_text())
    grade=truth.grade(tmp_path/"world.db",tmp_path/"bureau.db",key)
    assert grade["spent_cents"]==20640 and grade["mutations"]==2
    assert grade["verifier_accuracy"]==grade["verifier_recall"]==1
    assert all(i["correct"] for i in grade["items"] if i["id"] in ("bill_baywater_dec","bill_baypower_dec","sub_cloudnest"))
