"""Broker transitions, stale replies and safety gates, independent of model behavior."""
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
import yaml

from personalagents.bureau import db, outcomes
from personalagents.bureau.broker import Broker, CycleError
from personalagents.bureau.gateway import GatewayState, create_app
from personalagents.bureau.objectives import spending_limit
from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.swarm import Swarm,assignment
from personalagents.bureau.tracing import Tracer
from personalagents.bureau.world.generate import generate
from personalagents.bureau.world.serve import WorldClient


@pytest.fixture
def sw(tmp_path):
    scenario,_=generate(13,"small")
    path=tmp_path/"scenario.yaml"
    path.write_text(yaml.safe_dump(scenario))
    w=WorldClient(path,tmp_path/"world.db")
    conn=db.connect(tmp_path/"bureau.db")
    db.init(conn)
    clock=[1000.]
    b=Broker(conn,cap_cents=30000,do_not_touch=["safehome"],now=lambda:clock[0])
    b.world=w
    settings=BureauSettings(swarm_policy="adaptive",glm_high_verified=True)
    sw=Swarm(b,settings,b.create_task("root","Pay power only","objective"),2000)
    sw.clock=clock
    sw.lead,_=b.register_agent("lead")
    with conn:
        b._touch_agent(sw.lead,tier="lead",task_id=sw.root,status="working",epoch=1)
    yield sw
    asyncio.run(w.aclose())
    conn.close()


def task(sw,parent,title,kind="item",**more):
    return sw.b.delegate(parent,None,[dict(title=title,kind=kind,goal=title,**more)])[0]


def spawn(sw,tid,claim=True):
    t=sw.task(tid)
    aid,token=sw.b.register_agent("helper",sw.manager(t))
    with sw.db:
        sw.b._touch_agent(aid,team_id=t["team_id"],tier=t["required_tier"])
    if claim:
        assert sw.b.claim(aid,tid)
    return aid,token


def setup(sw):
    team=task(sw,sw.lead,"bills","area")
    cap,_=spawn(sw,team)
    tid=task(sw,cap,"power")
    aid,token=spawn(sw,tid)
    return team,cap,tid,aid,token


def test_kill_captain_preserves_inventory_budget_and_one_owner(sw):
    team,cap,tid,worker,_=setup(sw)
    assert sw.task(team)["parent_id"]==sw.root
    with pytest.raises(ValueError):
        sw.b.delegate(worker,team,[dict(kind="item",title="forged")])
    assert sw.b.claim(worker) is None
    sw.db.execute("UPDATE teams SET used=7")
    sw.b.kill_agent(cap)
    new,_=spawn(sw,team)
    assert sw.agent(worker)["manager_id"]==new
    assert sw.agent(worker)["parent_id"]==cap
    assert task(sw,new,"power")==tid
    assert sw.row("SELECT used FROM teams")[0]==7
    sw.b.finish(new,{})
    assert sw.task(team)["status"]=="done"
    sw.b.finish(worker,{"note":"max_turns"})
    assert sw.task(tid)["status"]==sw.task(team)["status"]=="failed"
    assert sw.unverified()


def test_expiry_and_stale_epoch(sw):
    _,_,tid,aid,token=setup(sw)
    sw.b.reserve(aid,tid,"baypower",10)
    sw.clock[0]+=91
    with pytest.raises(ValueError):
        sw.b.renew(aid)
    assert sw.b.reap_expired()==1
    assert sw.b.agent_for_token(token) is None
    assert sw.b._money()==(0,0)
    new,_=spawn(sw,tid)
    assert sw.task(tid)["epoch"]==2
    stamp=assignment.set((new,tid,1))
    try:
        with pytest.raises(ValueError):
            sw.b.finish(new,{})
        with pytest.raises(ValueError):
            sw.b.publish(new,"bills",[],"old reply")
        with pytest.raises(ValueError):
            sw.b.reserve(new,tid,"baypower",10)
    finally:
        assignment.reset(stamp)


def test_two_volunteers_and_restart(sw):
    team,cap,tid,aid,token=setup(sw)
    sw.help(aid,"handoff",dict(checkpoint="carry progress"))
    others=[]
    for name in ("support","research"):
        other=task(sw,sw.lead,name,"area")
        manager,_=spawn(sw,other)
        source=task(sw,manager,name)
        candidate,_=spawn(sw,source)
        sw.help(candidate,"offer_help",{})
        sw.help(candidate,"handoff",dict(checkpoint="recheck later"))
        others.append(candidate)
    sw.help(cap,"request_help",dict(task_id=tid,reason="busy"))
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda a:sw.b.claim(a,tid),others))
    assert sum(bool(x) for x in results)==1
    assert sw.metrics()["moves"][0]["reason"]=="busy"
    assert sw.row("SELECT count(*) FROM assignments WHERE state='active' AND task_id=?",tid)[0]==1
    new=Swarm(sw.b,sw.s,sw.root,sw.deadline)
    new.recover()
    assert new.b.agent_for_token(token) is None
    assert new.task(tid)["status"]=="open" and "carry progress" in new.task(tid)["checkpoint"]
    assert new.row("SELECT count(*) FROM assignments WHERE state='active'")[0]==0
    assert new.row("SELECT count(*) FROM memberships WHERE until IS NULL")[0]==0


def test_proven_keep_releases_dependent_and_cycles_fail(sw):
    team,cap,tid,aid,_=setup(sw)
    other=task(sw,cap,"CloudNest",contract={"site":"cloudnest","source":"subscription"})
    helper,_=spawn(sw,other)
    with pytest.raises(CycleError):
        sw.b.depend(tid,team,"would wait on parent",agent_id=aid)
    assert sw.b.depend(tid,other,"need receipt",agent_id=aid)
    assert sw.task(tid)["status"]=="blocked"
    obs=sw.observe(helper,"subscription","cloudnest")
    assert "m_cloudnest_parent" in obs["data"]["receipts"].values()
    sw.b.finish(helper,dict(outcome="keep",evidence_refs=[obs["ref"]]))
    assert sw.task(other)["status"]=="verified"
    assert sw.task(tid)["status"]=="open"
    assert sw.b.claim(aid,tid)


def test_specialist_scope_and_join(sw):
    _,_,tid,aid,_=setup(sw)
    contract=dict(source="bank",site="baypower",entity="bill_baypower_dec")
    child=task(sw,aid,"read bank","check",contract=contract)
    sw.help(aid,"yield_for_children",{"checkpoint":"compare"})
    specialist,_=spawn(sw,child)
    with pytest.raises(ValueError):
        sw.b.reserve(specialist,child,"baypower",1)
    with pytest.raises(ValueError):
        task(sw,specialist,"nested","check")
    assert sw.b.claim(aid,tid) is None
    obs=sw.observe(specialist,**contract)
    sw.b.finish(specialist,dict(outcome="observed",evidence_refs=[obs["ref"]]))
    assert sw.b.claim(aid,tid)["phase"]=="synthesize"
    assert sw.b.claim(aid,tid) is None


def test_gateway_retry_and_late_messages(sw):
    _,_,tid,aid,token=setup(sw)
    state=GatewayState(sw.b,None,sw.b.world,None,sw.s,None,Tracer.from_settings(sw.s))
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)),base_url="http://test",
                                     headers={"Authorization":"Bearer "+token}) as c:
            data=dict(task_id=tid,epoch=1,request_id="one",name="reserve",args={"payee":"baypower","cents":35})
            r=await c.post("/v1/tool",json=data)
            assert r.json()["ok"]
            assert (await c.post("/v1/tool",json=data)).json()==r.json()
            assert sw.b._money()==(35,0)
            data["args"]["cents"]=20
            assert (await c.post("/v1/tool",json=data)).status_code==409
            sw.help(aid,"handoff",dict(checkpoint="saved"))
            assert sw.b.claim(aid,tid)
            for path in ("llm","tool","finish"):
                assert (await c.post("/v1/"+path,json=dict(data,messages=[],request_id=path))).status_code==409
            assert sw.b._money()==(0,0)
            sw.b.stopped=True
            assert (await c.post("/v1/agent/next")).status_code==401
    asyncio.run(run())


@pytest.mark.parametrize("site,path",[("cloudnest","/cancel/confirm"),("dailyledger","/cancel/reason")])
def test_unjustified_or_incomplete_cancellation(sw,site,path):
    _,_,tid,aid,_=setup(sw)
    sw.db.execute("UPDATE tasks SET goal='Cancel unused subscriptions' WHERE id=?",(sw.root,))
    cid=sw.b.propose_commit(aid,tid,"cancel",site,"POST",path,{"form":{}},None,sw.b.facts())
    r=sw.row("SELECT status,checks_json FROM commits WHERE id=?",cid)
    assert r["status"]=="checks_failed" and "outcome_contract" in r["checks_json"]
    assert not sw.b.request_approval("ui")


def test_batch_hash_denial_or_change(sw):
    _,cap,tid,aid,_=setup(sw)
    preview=sw.observe(aid,"preview","baypower","bill_baypower_dec")
    assert preview["data"]["state"]=="unsubmitted"
    assert preview["data"]["still_owed_after_pending_cents"]==12000
    cid=sw.propose_payment(aid,preview["ref"])["commit_id"]
    assert sw.propose_payment(aid,preview["ref"])["commit_id"]==cid
    assert sw.b._money()==(12000,0)
    assert sw.b.request_approval("ui") is None
    for agent in (aid,cap,sw.lead):
        sw.b.finish(agent,{})
    batch=sw.b.request_approval("ui")
    assert batch
    with sw.db:
        sw.db.execute("UPDATE commits SET path='/pay/other'")
    assert not sw.b.decide_batch(batch["id"],batch["code"],True)
    assert sw.b._money()==(0,0)
    assert sw.row("SELECT status FROM commits")[0]=="rejected"
    assert sw.unverified()


def test_balance_disagreement_and_limit(sw):
    w=sw.b.world
    w.store._db.execute("""UPDATE objects SET data=json_set(data,'$.body','remaining balance $200.00')
                            WHERE kind='message' AND id='m_baypower_pending'""")
    with pytest.raises(ValueError):
        outcomes.payment(w,"baypower","bill_baypower_dec")
    assert spending_limit("Stay under $120.00",30000)==11999
    assert spending_limit("at most $95",30000)==9500
