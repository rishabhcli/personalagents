import {browserPanel,browserSessions} from './browsers.js';
import {Swarm,job} from './swarm.js';

const $ = id => document.getElementById(id);
const text = (node,value) => {if(node.textContent!==value)node.textContent=value};
const svg = content => '<svg viewBox="0 0 24 24" width="19" height="19" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">'+content+'</svg>';
const symbols = {
  plan:svg('<path d="m12 2 2.6 7.4L22 12l-7.4 2.6L12 22l-2.6-7.4L2 12l7.4-2.6Z"/>'),
  check:svg('<path d="m4 13 5 5L20 6"/>'),
  look:svg('<circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/>'),
  wait:svg('<circle cx="12" cy="12" r="9"/><path d="M10 9v6m4-6v6"/>'),
  history:svg('<path d="M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2"/>'),
  side:svg('<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M15 4v16"/>')
};

// Use the lead's published notes and recorded decisions only. This is not a transcript.
function notes(data,lead,ended) {
  if(data?.run?.mode==='personal'){
    const steps=data.steps||[];
    const compact=new Map(steps.map(s=>[s.job,s]));
    const rows=[];
    if(data.review_problem)rows.push({label:'Review limit',mark:'wait',body:data.review_problem});
    const result=compact.get('Planner');
    if(result&&!data.review)rows.push({label:ended?'Result':result.status==='done'?'Report ready':'Plan',
      body:result.text,mark:result.status==='failed'?'wait':result.status==='done'?'check':'plan'});
    for(const s of compact.values())if(s!==result)rows.push({label:s.job,body:s.text,mark:
      s.status==='failed'?'wait':s.status==='done'?'check':'look'});
    return rows;
  }
  const brief=lead?.brief||[];
  const rows=[];
  const add=(mark,body)=>{if(body&&!rows.some(r=>r.body===body))rows.push({mark,body})};
  const plan=brief.find(e=>e.kind==='announce');
  const tasks=brief.filter(e=>e.kind==='task.created').reverse();
  if(plan) add('plan',plan.text);
  else if(tasks.length) {
    const parts=tasks.slice(0,3).map(t=>t.text.replace(/[.\s]+$/,'')+'.');
    add('plan',parts.join(' '));
  }
  for(const e of brief.filter(e=>e.kind==='note').slice(0,2).reverse())add('look',e.text);
  if(lead?.review_limit)add('wait',lead.review_limit);
  const decision=brief.find(e=>e.kind.startsWith('payment.'));
  if(lead?.reconciliation)add('look',lead.reconciliation);
  if(decision&&(!lead?.reconciliation||decision.kind==='payment.hold'))add(decision.kind==='payment.hold'?'wait':'look',decision.text);
  const review=brief.find(e=>e.kind==='lead.review');
  if(review?.text==='before approval')add('look','Checking the proposed actions against the request before asking for approval.');
  const a=data?.approval;
  if(a?.status==='rejected'||a?.status==='expired')add('wait',a.status==='rejected'?'Approval was declined.':'The approval request expired.');
  const refused=(data?.commits||[]).filter(c=>c.status==='checks_failed').length;
  if(refused)add('wait',refused+' proposed '+(refused===1?'action failed':'actions failed')+' the required checks. Those actions were blocked.');
  if(data?.counts?.browser_failures)add('wait','Browser verification pending. Check the result before retrying.');
  if(ended&&data?.run?.status!=='done'&&!data?.landed?.length)
    add('wait','Review the last completed step before retrying.');
  const receipts=data?.landed||[];
  if(receipts.length) {
    const open=(data.commits||[]).filter(c=>['executed','executing','approved'].includes(c.status)).length;
    const verified=receipts.length===1?'One action was independently verified.':receipts.length+' actions were independently verified.';
    add('check',verified+(open?' Still checking the remaining work.':''));
  } else if(review?.text==='final') add('look',ended?'The planner reviewed the results.':'Checking the results against the request.');
  if(!rows.length&&lead) {
    const last=lead.history?.[0]?.text;
    add('plan',last || (ended?'Review the task summary.':lead.task||'Reading the request.'));
  }
  return rows;
}

export function dashboard({live=false,preview=false}={}) {
  const swarm=new Swarm($('swarm'));
  // The sidebar already shows the main browser. Every other view opens on request.
  swarm.autoOpen=false;
  const sidebar=$('notes');
  const header=document.createElement('header');
  header.innerHTML=`
    <div class="mast"><div class="brand"><img src="hive/star.webp" alt="">Beehive Bureau</div>
      ${preview?'<span class="preview">Preview</span>':''}
      <div id="state" role="status"></div>
      ${live?`<button id="follow" hidden>Follow live</button>
        <button class="round" id="history" title="Recent tasks" aria-label="Recent tasks" popovertarget="recent">${symbols.history}</button>
        <div id="recent" popover><strong>Recent tasks</strong><div id="requests"></div></div>`:''}
      <button class="round" id="toggle" title="Toggle activity" aria-expanded="true" aria-label="Toggle activity" aria-controls="notes">${symbols.side}</button>
    </div>
    <h1 id="objective"></h1>`;
  $('app').prepend(header);
  sidebar.insertAdjacentHTML('afterbegin',`
    <div class="note-head"><img src="hive/star.webp" alt=""><h2>Evidence & decisions</h2></div>
    <section id="reasoning" hidden aria-live="polite"><b></b><p></p></section>
    <section id="browser" hidden aria-label="Cloud browser"></section>
    <button id="machines" hidden></button>
    <div id="thoughts" aria-live="polite"></div>
    <div id="team" hidden></div>
    <div id="receipts"></div>`);
  const browser=browserPanel($('browser'),{onAll:()=>swarm.select(null,'grid')});
  $('toggle').onclick=()=>{
    sidebar.hidden=!sidebar.hidden;
    $('toggle').setAttribute('aria-expanded',String(!sidebar.hidden));
  };
  $('machines').onclick=()=>swarm.select(null,'grid');
  if($('report'))$('machines').after($('report'));
  let previous='';
  return function render(data,request=null) {
    const agents=(data?.agents||[]).filter(a=>a.tier!=='tool');
    const lead=agents.find(a=>a.role==='lead');
    const pending=data?.approval?.status==='pending';
    const status=request?.status==='failed'?'failed':data?.run?.status||request?.status;
    const ended=['failed','done','stopped','cancelled','crashed'].includes(status);
    const failed=ended && status!=='done';
    const label=pending?'Awaiting approval':failed?'Stopped':ended?'Complete':
      status==='queued'?'Queued':!request&&!data?'Standby':agents.length?'Working':'Starting';
    const state=$('state');
    const privateRun=data?.run?.mode==='personal'||request?.run_id?.startsWith('personal-');
    const reviewers=agents.filter(a=>a.tier!=='tool'&&a.history?.length&&(a!==lead||(privateRun&&!data?.review)));
    const prevHadTeam=!$('team').hidden;
    const team=$('team');
    const rows=reviewers.map(a=>{
      const description=a.task||a.last_task;
      const last=a.history[0].text;
      const detail=description&&description!==last?description+' · '+last:last;
      return [a.id,job(a),(a.route||a.model)?.split(':').pop(),a.task_status||a.status,detail];
    });
    const teamKey=JSON.stringify([data?.run?.id,rows]);
    if(team.key!==teamKey){
      const open=new Set([...team.querySelectorAll('details[open]')].map(d=>d.dataset.branch));
      team.key=teamKey;
      team.hidden=!rows.length;
      team.replaceChildren();
      const head=document.createElement('h3');
      head.textContent='Team findings';
      team.append(head);
      const items=new Map();
      for(const [id,name,model,status,detail] of rows){
        const item=document.createElement('button');
        item.type='button';
        const label=document.createElement('b');
        const meta=document.createElement('small');
        const body=document.createElement('span');
        label.textContent=name;
        meta.textContent=[model,status].filter(Boolean).join(' · ');
        body.textContent=detail;
        item.append(label,meta,body);
        item.dataset.status=status;
        item.onclick=()=>swarm.select(id);
        items.set(id,item);
      }
      const branches=reviewers.filter(a=>a.tier==='captain');
      if(privateRun&&branches.length>1){
        if(lead&&items.has(lead.id))team.append(items.get(lead.id));
        for(const branch of branches){
          team.append(items.get(branch.id));
          const children=reviewers.filter(a=>a.parent_id===branch.id);
          const tasks=children.flatMap(worker=>[worker,...reviewers.filter(a=>a.parent_id===worker.id)]);
          if(!tasks.length)continue;
          const group=document.createElement('details');
          group.dataset.branch=branch.id;
          group.open=open.has(branch.id);
          const summary=document.createElement('summary');
          summary.textContent=tasks.filter(a=>a.status==='done').length+' of '+tasks.length+' subtasks complete';
          group.append(summary,...tasks.map(a=>items.get(a.id)));
          team.append(group);
        }
      }else team.append(...items.values());
    }
    if(!prevHadTeam&&reviewers.length)sidebar.scrollTop=0;
    browser(data);
    const browsers=browserSessions(data).length;
    $('machines').hidden=!agents.length&&!browsers;
    text($('machines'),'Computers · '+agents.length+(browsers?' · Browsers · '+browsers:'')+' ›');
    text(state,label);
    state.dataset.mood=pending?'wait':failed?'error':ended?'done':!request&&!data?'idle':'busy';
    const title=(data?.run?.objective||request?.text||'').trim();
    const heading=title.split(/(?:[.!?]\s+|\n)/,1)[0];
    text($('objective'),heading);
    $('objective').title=heading;
    $('objective').hidden=!title;
    const list=notes(data,lead,ended);
    // Surface the latest decision and its basis beside the hive, even with the inspector closed.
    const panel=$('reasoning');
    const recent=agents.filter(a=>a.history?.length).sort((a,b)=>(b.history[0].ts||0)-(a.history[0].ts||0));
    const current=recent.find(a=>a.status==='done'||a.history.length>1);
    const step=privateRun&&data?.steps?.at(-1);
    const reason=data?.review||lead?.reconciliation||lead?.review_limit||
      (privateRun ? current?.history[0].text||step?.text : list.at(-1)?.body)||list[0]?.body;
    const titleText=data?.review?'Astra · Summary':current&&privateRun?job(current)+' · '+(current.status==='done'?'Finding':'In progress'):
      step?step.job+' · '+(ended?'Result':'In progress'):'Astra · Decision';
    panel.hidden=!reason;
    text(panel.querySelector('b'),titleText);
    text(panel.querySelector('p'),reason||'');
    const receipts=(data?.landed||[]).map(r=>r.confirmation).filter(Boolean);
    const key=JSON.stringify([list,receipts,!!request]);
    if(key!==previous){
      previous=key;
      const box=$('thoughts');
      box.replaceChildren();
      if(!list.length&&!reviewers.length){
        const p=document.createElement('p');
        p.className='no-notes';
        p.textContent=request||data?'Waiting for the first update.':'Waiting for an iMessage.';
        box.append(p);
      }
      for(const row of list){
        const p=document.createElement('div');
        p.className='thought '+row.mark;
        p.innerHTML='<i>'+symbols[row.mark]+'</i><p></p>';
        p.querySelector('p').textContent=row.body;
        if(row.label){
          const label=document.createElement('strong');
          label.textContent=row.label;
          p.querySelector('p').prepend(label);
        }
        box.append(p);
      }
      if(privateRun&&!data?.review && box.firstChild){
        box.firstChild.classList.add('digest');
      }
      if((privateRun&&ended)||data?.review)sidebar.scrollTop=0;
      const proof=$('receipts');
      proof.replaceChildren();
      if(receipts.length) {
        const details=document.createElement('details');
        details.innerHTML='<summary>View confirmations</summary>';
        for(const value of receipts){const p=document.createElement('p');p.textContent=value;details.append(p)}
        proof.append(details);
      }
    }
    const empty=!data&&!request?'Astra’s hive':ended?'Activity summary':status==='queued'?'Waiting to start':'Gathering the swarm…';
    swarm.update(data?{...data,agents}:null,empty);
  };
}
