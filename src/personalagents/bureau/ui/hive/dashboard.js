import {Swarm} from './swarm.js';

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
  const decision=brief.find(e=>e.kind.startsWith('payment.'));
  if(lead?.reconciliation)add('look',lead.reconciliation);
  if(decision&&(!lead?.reconciliation||decision.kind==='payment.hold'))add(decision.kind==='payment.hold'?'wait':'look',decision.text);
  const review=brief.find(e=>e.kind==='lead.review');
  if(review?.text==='before approval')add('look','Checking the proposed actions against the request before asking for approval.');
  const a=data?.approval;
  if(a?.status==='rejected'||a?.status==='expired')add('wait',a.status==='rejected'?'Approval was declined.':'The approval request expired.');
  const receipts=data?.landed||[];
  if(receipts.length) {
    const open=(data.commits||[]).filter(c=>['executed','executing','approved'].includes(c.status)).length;
    const verified=receipts.length===1?'One action was independently verified.':receipts.length+' actions were independently verified.';
    add('check',verified+(open?' Still checking the remaining work.':''));
  } else if(review?.text==='final') add('look',ended?'Astra reviewed the results.':'Checking the results against the request.');
  if(!rows.length&&lead) {
    const last=lead.history?.[0]?.text;
    add('plan',last || (ended?'Astra left no notes for this task.':lead.task||'Reading the request.'));
  }
  return rows;
}

export function dashboard({live=false,preview=false}={}) {
  const swarm=new Swarm($('swarm'));
  const sidebar=$('notes');
  const header=document.createElement('header');
  header.innerHTML=`
    <div class="mast"><div class="brand"><img src="hive/glm5.webp" alt="">Bureau</div>
      ${preview?'<span class="preview">Preview</span>':''}
      <div id="state" role="status"></div>
      ${live?`<button id="follow" hidden>Follow live</button>
        <button class="round" id="history" title="Recent tasks" aria-label="Recent tasks" popovertarget="recent">${symbols.history}</button>
        <div id="recent" popover><strong>Recent tasks</strong><div id="requests"></div></div>`:''}
      <button class="round" id="toggle" title="Toggle Astra’s notes" aria-expanded="true" aria-label="Toggle Astra’s notes" aria-controls="notes">${symbols.side}</button>
    </div>
    <h1 id="objective"></h1>`;
  $('app').prepend(header);
  sidebar.insertAdjacentHTML('afterbegin',`
    <div class="note-head"><img src="hive/astra.webp" alt=""><h2>Astra’s reasoning</h2></div>
    <div id="thoughts" aria-live="polite"></div>
    <div id="receipts"></div>`);
  $('toggle').onclick=()=>{
    sidebar.hidden=!sidebar.hidden;
    $('toggle').setAttribute('aria-expanded',String(!sidebar.hidden));
  };
  let previous='';
  return function render(data,request=null) {
    const agents=data?.agents||[];
    const lead=agents.find(a=>a.role==='lead');
    const pending=data?.approval?.status==='pending';
    const status=data?.run?.status||request?.status;
    const ended=['failed','done','stopped','cancelled','crashed'].includes(status);
    const failed=ended && status!=='done';
    const label=pending?'Awaiting approval':failed?'Stopped':ended?'Complete':
      status==='queued'?'Queued':!request&&!data?'Standby':agents.length?'Working':'Starting';
    const state=$('state');
    text(state,label);
    state.dataset.mood=pending?'wait':failed?'error':ended?'done':!request&&!data?'idle':'busy';
    const title=(data?.run?.objective||request?.text||'').trim();
    const heading=title.split(/(?:[.!?]\s+|\n)/,1)[0];
    text($('objective'),heading);
    $('objective').title=heading;
    $('objective').hidden=!title;
    const list=notes(data,lead,ended);
    const receipts=(data?.landed||[]).map(r=>r.confirmation).filter(Boolean);
    const key=JSON.stringify([list,receipts,!!request]);
    if(key!==previous){
      previous=key;
      const box=$('thoughts');
      box.replaceChildren();
      if(!list.length){
        const p=document.createElement('p');
        p.className='no-notes';
        p.textContent=request||data?'Waiting for Astra’s first update.':'Astra’s plan and decisions will appear here when a task starts.';
        box.append(p);
      }
      for(const row of list){
        const p=document.createElement('div');
        p.className='thought '+row.mark;
        p.innerHTML='<i>'+symbols[row.mark]+'</i><p></p>';
        p.querySelector('p').textContent=row.body;
        box.append(p);
      }
      const proof=$('receipts');
      proof.replaceChildren();
      if(receipts.length) {
        const details=document.createElement('details');
        details.innerHTML='<summary>View confirmations</summary>';
        for(const value of receipts){const p=document.createElement('p');p.textContent=value;details.append(p)}
        proof.append(details);
      }
    }
    const empty=!data&&!request?'Astra’s hive':ended?'No bees recorded':status==='queued'?'Waiting to start':'Gathering the swarm…';
    swarm.update(data,empty);
  };
}
