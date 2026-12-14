// Shared by the persistent dashboard and the per-run operator console.
import {browserSessions,showImage} from './browsers.js';
const icons = {
  map: '<path d="M8 12h3c3 0 2-6 5-6m-5 6c3 0 2 6 5 6"/><circle cx="5" cy="12" r="2.5"/><circle cx="18.5" cy="6" r="2.5"/><circle cx="18.5" cy="18" r="2.5"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.6"/><rect x="14" y="3" width="7" height="7" rx="1.6"/><rect x="3" y="14" width="7" height="7" rx="1.6"/><rect x="14" y="14" width="7" height="7" rx="1.6"/>',
  open: '<path d="M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5"/>',
  shrink: '<path d="M4 9h5V4m6 0v5h5M4 15h5v5m6 0v-5h5"/>',
  plus: '<path d="M5 12h14M12 5v14"/>', minus: '<path d="M5 12h14"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  browser: '<rect x="2" y="4" width="20" height="16" rx="3"/><path d="M2 9h20M6 6.5h.1m3 0h.1"/>',
  back: '<path d="m14 6-6 6 6 6"/>', next: '<path d="m10 6 6 6-6 6"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  pause: '<path d="M8 5v14m8-14v14"/>', play: '<path d="m6 4 13 8-13 8z"/>'
};
const icon = key => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="2" aria-hidden="true">'+icons[key]+'</svg>';
const button = (key, title, label = '') => `<button type="button" data-action="${key}" aria-label="${title}" title="${title}">${icon(key)}${label}</button>`;
const escape = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const set = (element,text) => { if(element.textContent !== text) element.textContent = text; };
const clamp = (v,lo,hi) => Math.max(lo,Math.min(hi,v));
const sprites = {tool:'star',lead:'astra',captain:'soul',worker:'luna',specialist:'glm5',executor:'glm5',verifier:'astra'};
const active = a => ['working','starting','running'].includes(a.status);
export function job(a) {
  if(a.job)return a.job;
  const task=a.task||a.last_task||'';
  if(a.role==='lead'&&!task)return 'Planner';
  if(a.role==='verifier')return /pay|bill/i.test(task)?'Receipts':'Verification';
  if(a.role==='executor')return /pay|bill/i.test(task)?'Payment':/cancel/i.test(task)?'Cancellation':task?'Submission':'Executor';
  if(a.tier==='specialist'){
    for(const [re,label] of [[/^Identity /i,'Identity'],[/^Status /i,'Status'],[/bank/i,'Transfers'],[/inbox|mail/i,'Receipts'],[/bill/i,'Balance'],
      [/subscription/i,'Usage'],[/charge/i,'Charges'],[/preview/i,'Preview']])if(re.test(task))return label;
  }
  const subject=task.match(/\b[A-Z][a-z]+[A-Z][A-Za-z]+\b/)?.[0];
  if(subject)return subject;
  const common=/^(?:a|the|for|to|from|at|of|my|our|your|all|any|and|with|what|this|requested|open|one|check|inspect|find|review|prepare|read|handle|manage|investigate|compare|audit|reconcile|confirm|verify|pay|look|through|only|item|task|area|team|source|evidence|work|new|current|recent|pending|existing|their|active|every|these|each|using|me|out|how|much|still|owe|cut|reduce|match|identify|validate|research|assess|search|resolve|collect|summarize|report|on|an|is|are|can|should|must|do|not|we|that|have|it|you|in|by)$/i;
  for(const [pattern,label] of [
    [/github|pull request/i,'GitHub'],[/review request/i,'Reviews'],[/renewal/i,'Renewals'],
    [/pricing|prices?/i,'Pricing'],[/fees?/i,'Fees'],[/terms/i,'Terms'],[/receipt/i,'Receipts'],
    [/inbox|mail/i,'Inbox'],[/streaming/i,'Streaming'],[/cloud|news/i,'Services'],
    [/utility|utilities/i,'Utilities'],[/bank|pending|transfer/i,'Banking'],
    [/statement|invoice/i,'Statements'],[/disput|fraud|charge/i,'Disputes'],
    [/insurance/i,'Insurance'],[/power|electric/i,'Power'],[/water/i,'Water'],
    [/subscri|membership|cancel/i,'Subscriptions'],[/pay|bill/i,'Billing'],
    [/calendar|schedule/i,'Calendar'],[/merchant/i,'Merchants'],[/audit|verify/i,'Audit']
  ])if(pattern.test(task))return label;
  const word=task.match(/[a-z]{3,}/ig)?.find(w=>!common.test(w)&&w.length<=15);
  if(word)return word[0].toUpperCase()+word.slice(1);
  if(a.role==='lead')return 'Planning';
  return a.tier==='captain'?'Coordinator':a.tier==='specialist'?'Analyst':'Research';
}
function identify(a) {
  const model = (a.route || a.model || '').split(':').pop();
  const match = /astra|soul|(?:^|-)sol\b|luna|glm[.-]?5/i.exec(model)?.[0].toLowerCase();
  const sprite = match?.includes('sol') ? 'soul' : match?.includes('glm') ? 'glm5' :
    match || sprites[a.tier || a.role] || 'star';
  return {model,sprite:a.role==='lead'?'star':sprite,name:job(a)};
}
function computer(n,grid) {
  const system=n.machine||(n.vm&&!n.vm.startsWith('host-')?'smol microVM':'Host process');
  const place=n.vm?[system,n.vm].join(' · '):system;
  if(grid && n.machine==='smol microVM' && n.assignment) {
    const finding=n.history?.[0]?.text || n.assignment;
    const label=n.status==='done'?'Finding':n.status==='failed'?'Review':'Assignment';
    return '<section class="h-machine h-finding"><b>'+label+'</b><p>'+escape(finding)+'</p>'+
      '<small>'+escape(system)+(n.calls?' · '+Number(n.calls)+(n.calls===1?' call':' calls'):'')+'</small></section>';
  }
  const events=(n.history||[]).slice(0,8).map(e=>{
    const time=e.ts?new Date(e.ts*1000).toLocaleTimeString([], {hour12:false}):'';
    return '<li><time>'+escape(time)+'</time><span>'+escape(e.text)+'</span></li>';
  }).join('');
  const browser=n.viewer?'Notte cloud':n.tier==='lead'?'Coordinate the review and compare findings':n.assignment||'';
  return '<section class="h-machine"><b>'+escape(place)+'</b><small>'+escape(browser)+'</small>'+
    (events?'<ol>'+events+'</ol>':'')+'</section>';
}
function oneLine(a, pending) {
  if (a.status === 'starting') return 'Starting up…';
  if (pending && a.role === 'lead') return 'Waiting for approval';
  if (a.status === 'idle') return 'Ready for work';
  const latest = a.history?.[0]?.text;
  if (a.status === 'failed' || a.status === 'killed') return (a.status==='failed'?'Failed':'Stopped')+(latest?' · '+latest:'');
  if (latest?.startsWith('Review · ')) return latest.endsWith('final') ? (active(a)?'Checking results':'Reviewed results') : 'Reviewing proposals';
  if (latest?.startsWith('Delegated · ') && a.kids.length) return (active(a)?'Coordinating ':'Coordinated ')+a.kids.length+(a.kids.length===1?' bee':' bees');
  if (latest?.startsWith('Confirmed · ')) return 'Receipt verified';
  if(a.model && a.machine==='smol microVM'){
    const model=a.model.split(':').pop().split('-').pop();
    const label=model==='5'?'GLM-5':model[0].toUpperCase()+model.slice(1);
    return label+' · '+(active(a)?'Reviewing':a.status==='done'?'Done':a.status);
  }
  if (latest) return latest;
  if (a.role==='lead') return active(a)?'Planning the work':'Plan complete';
  if (a.task) return a.task;
  if (!active(a)) return 'Finished';
  return {lead:'Planning the work',captain:'Coordinating tasks',worker:'Checking records',
    executor:'Preparing the action',verifier:'Checking the result'}[a.tier||a.role] || 'Thinking…';
}

// Resolve membership first so a transfer moves the existing bee. A partial snapshot
// (or a malformed cycle) must never hide a worker or trap the layout in a loop.
function organize(agents) {
  const nodes = new Map(agents.map(a=>[a.id,{...a,...identify(a),kids:[]}]));
  const roots = [];
  for (const n of nodes.values()) {
    // Legacy flat runs attached broker-created executors to GLM proposers.
    // Keep those independent actions separate instead of drawing a fictitious delegation.
    const parent = [nodes.get(n.manager_id),nodes.get(n.parent_id)].find(p=>p && p.sprite!=='glm5' && p.tier!=='specialist');
    let p = parent;
    while (p && p !== n) p = p.parent;
    if (parent && !p) {
      parent.kids.push(n);
      n.parent = parent;
    } else roots.push(n);
  }
  return {nodes,roots};
}

// Give each subtree as many slots as its widest generation requires. Sibling leaves
// in a very wide fan share a compact formation, keeping the map usable at 300 agents.
function formation(roots, w, h, count) {
  const columns = [];
  const pack = count > 6 ? Math.ceil(Math.sqrt(count * Math.min(2.4,w/h) / 3)) : 1;
  function measure(n, depth) {
    n.depth = depth;
    const flat = n.kids.length > 5 && n.kids.every(k=>!k.kids.length);
    n.lanes = flat ? Math.min(pack, Math.ceil(n.kids.length / 4)) : 1;
    columns[depth] = Math.max(columns[depth] || 1, n.lanes);
    n.slots = Math.max(1, Math.ceil(n.kids.reduce((sum,k)=>sum+measure(k,depth+1),0)/n.lanes));
    return n.slots;
  }
  const slots = roots.reduce((sum,r)=>sum+measure(r,0),0);
  const levels = [];
  function place(n,row,col) {
    n.middle = row+n.slots/2;
    (levels[col]??=[]).push(n);
    let cursor = row;
    n.kids.forEach((child,i)=>{
      if (n.lanes===1) {
        place(child,cursor,col+columns[n.depth]);
        cursor += child.slots;
      } else {
        place(child,row+i%n.slots,col+1+Math.floor(i/n.slots));
      }
    });
  }
  let row=0;
  for(const r of roots) {place(r,row,0);row+=r.slots}
  // Different subtrees can end at different depths. Reclaim empty vertical
  // space while keeping each column ordered and at least one slot apart.
  const rows = Math.max(...levels.map(group=>group.length)), cols = levels.length;
  // Reserve enough space for wrapped captions when the fit is width-limited.
  const narrow=w<580;
  const widthFit=narrow?clamp((w-12)/(cols*146),.35,1):1;
  const paired=cols===4&&rows>=10&&count<=26;
  const rowH = clamp((h-16)/rows/widthFit,paired?78:narrow?128:106,narrow?205:192);
  const height = rows*rowH;
  const verticalFit = Math.min(1,(h-8)/height);
  const colW = clamp((w-40)/cols/verticalFit,w<580?146:202,cols<4?358:420);
  const width = cols*colW;
  const fit = Math.min(verticalFit,(w-12)/width);
  levels.forEach((group,col)=>{
    let next = .5;
    group.forEach((n,i)=>{
      const mid = clamp(n.middle/slots*rows,next,rows-group.length+i+.5);
      const pitch = rows/group.length;
      n.x=(col+.5)*colW;
      if(n.parent?.lanes>1) {
        n.x+=((i%2)-.5)*Math.min(36,colW*.17);
        n.packed=n.x-n.parent.x>colW*1.2;
      }
      const leaf=paired&&n.depth===3;
      n.y=(.6*(i+.5)*pitch+.4*mid)*rowH-(leaf?10:17);
      const room = rowH*(.6*pitch+.4);
      n.size = Math.round(Math.min(room-(leaf?28:narrow?64:42),colW*(n.role==='lead'?.82:.65),n.role==='lead'?204:n.sprite==='soul'?125:110));
      next=mid+1;
    });
  });
  return {width,height,fit,colW,paired};
}

// A shallow swoop of pollen, with a different bend for each departure.
function curve(p,n,bend) {
  const dx = n.x-p.x, dy = n.y-p.y;
  const arc = (Math.abs(dy)>18?Math.sign(dy):bend) * Math.min(21,Math.abs(dx)*.09);
  return [p,{x:p.x+dx*.4,y:p.y+arc},{x:p.x+dx*.62,y:n.y+arc},n];
}
function point([a,b,c,d], t) {
  const s = 1-t;
  return {x:s*s*s*a.x+3*s*s*t*b.x+3*s*t*t*c.x+t*t*t*d.x,
          y:s*s*s*a.y+3*s*s*t*b.y+3*s*t*t*c.y+t*t*t*d.y};
}
function path(points) {
  const [start,...rest] = points.map(p=>p.x.toFixed(1)+','+p.y.toFixed(1));
  return 'M'+start+' C'+rest.join(' ');
}

export class Swarm {
  constructor(el) {
    this.el = el;
    el.classList.add('hive');
    el.innerHTML = `
      <div class="h-tools">
        <div class="h-count"></div>
        <div class="h-actions">
          <div class="h-switch">${button('map','Swarm map','Map')}${button('grid','All agent views','Computers')}</div>
          <div class="h-zoom">${button('minus','Zoom out')}<button type="button" data-action="fit" title="Fit all agents" aria-label="Fit all agents">Fit</button>${button('plus','Zoom in')}</div>
          ${button('pause','Pause motion')}${button('open','Expand swarm')}
        </div>
      </div>
      <div class="h-space">
        <div class="h-pan"><div class="h-bounds"><div class="h-plane">
          <svg class="h-routes" aria-hidden="true"></svg>
        </div></div></div>
        <div class="h-idle">
          <div class="h-home"><img src="hive/star.webp" alt="Astra’s hive"></div>
          <strong></strong><p></p>
        </div>
        <div class="h-tip" hidden></div>
      </div>
      <aside class="h-dock" hidden aria-label="Agent views">
        <div class="h-dockbar"><b></b>${button('back','Previous agent')}${button('next','Next agent')}${button('close','Close agent views')}</div>
        <div class="h-cards"></div>
      </aside>`;
    this.get = cls=>el.querySelector('.h-'+cls);
    this.pan = this.get('pan');
    this.plane = this.get('plane');
    this.dock = this.get('dock');
    this.items = new Map();
    this.cards = new Map();
    this.webcards = new Map();
    this.web = [];
    this.autoOpen = true;
    this.nodes = new Map();
    this.roots = [];
    this.media = matchMedia('(prefers-reduced-motion: reduce)');
    this.media.onchange = ()=>this.motion(this.media.matches);
    this.motion(this.media.matches);
    this.reset();
    el.addEventListener('click', e=>this.click(e));
    document.addEventListener('keydown', e=>{
      if(e.key==='Escape' && !this.dock.hidden) this.select(null);
      else if(e.key==='Escape' && el.classList.contains('h-full')) this.expand(false);
    });
    this.pan.onpointerdown = e=>{
      if(e.pointerType==='touch'||e.target.closest('button')||e.button!==0) return;
      this.pan.setPointerCapture(e.pointerId);
      this.drag = {x:e.clientX,y:e.clientY,left:this.pan.scrollLeft,top:this.pan.scrollTop};
    };
    this.pan.onpointermove = e=>{
      if(!this.drag) return;
      this.pan.scrollTo(this.drag.left+this.drag.x-e.clientX,this.drag.top+this.drag.y-e.clientY);
    };
    this.pan.onlostpointercapture = ()=>this.drag=null;
    new ResizeObserver(()=>this.layout()).observe(this.pan);
    this.update(null);
  }
  reset() {
    cancelAnimationFrame(this.frame);
    this.origin = null;
    this.items.forEach(i=>{ i.el.remove();i.line.remove() });
    this.items.clear();
    this.cards.clear();
    this.webcards.clear();
    this.web = [];
    this.get('cards').replaceChildren();
    this.zoom = 1;
    this.mode = 'map';
    this.selected = this.autoKey = null;
    this.focus(null);
  }
  motion(paused) {
    this.paused = paused;
    this.el.classList.toggle('h-paused',paused);
    const btn = this.el.querySelector('[data-action=pause]');
    btn.innerHTML = icon(paused?'play':'pause');
    btn.title = paused?'Resume motion':'Pause motion';
    btn.setAttribute('aria-label',btn.title);
    this.layout();
  }
  expand(full) {
    this.el.classList.toggle('h-full',full);
    const btn=this.el.querySelector('[data-action=open]');
    btn.innerHTML=icon(full?'shrink':'open');
    btn.title=full?'Exit expanded view':'Expand swarm';
    btn.setAttribute('aria-label',btn.title);
  }
  click(e) {
    const b=e.target.closest('button');
    const web=e.target.closest('.h-webcard');
    if(web) {
      // A browser card opens wide on click. A page chip switches its picture.
      if(b?.dataset.page) {web.choice=b.dataset.page;this.views()}
      else if(!b) web.classList.toggle('h-open');
      else if(b.dataset.action==='wide') web.classList.toggle('h-open');
      return;
    }
    if(!b) {
      const card=e.target.closest('.h-card');
      if(card && !this.selected && !e.target.closest('a')) this.select(card.dataset.id);
      return;
    }
    if(b.dataset.id) return this.select(b.dataset.id);
    switch(b.dataset.action) {
      case 'grid': this.select(null,'grid');break;
      case 'map': case 'close': this.select(null); break;
      case 'pause': this.motion(!this.paused);break;
      case 'open': this.expand(!this.el.classList.contains('h-full'));break;
      case 'next': case 'back': {
        const ids=[...this.nodes.keys()], delta=b.dataset.action==='next'?1:-1;
        this.select(ids[(ids.indexOf(this.selected)+delta+ids.length)%ids.length]);break;
      }
      case 'fit': case 'plus': case 'minus': {
        this.zoom = b.dataset.action==='fit'?1:clamp(this.zoom * (b.dataset.action==='plus'?1.35:1/1.35),1,this.maxZoom);
        this.layout(true);break;
      }
    }
  }
  select(id,mode='map') {
    this.selected=id;
    this.mode=mode;
    this.focus(id);
    this.views();
    if(id) {
      this.get('cards').scrollTop=0;
      this.dock.querySelector('[data-action=close]').focus({preventScroll:true});
    } else {
      this.items.get(this.lastSelected)?.el.focus({preventScroll:true});
    }
    this.lastSelected=id;
  }
  focus(id) {
    this.hovered=id;
    for(const item of this.items.values()) {
      const n=item.n;
      item.line.classList.toggle('h-emphasis',!!id && (n.id===id||(!n.packed&&n.parent?.id===id)));
      item.el.setAttribute('aria-pressed',String(n.id===this.selected));
    }
    const n=id?this.nodes.get(id):null,tip=this.get('tip');
    tip.hidden=!n || id===this.selected;
    if(!tip.hidden) tip.textContent=(n.tier||n.role)+' · '+n.status+'  —  '+n.line;
  }
  create(n,i) {
    const el=document.createElement('button');
    el.className='h-bee';el.type='button';el.dataset.id=n.id;
    el.style.setProperty('--delay',-(i*.397%3)+'s');
    el.innerHTML='<span class="h-portrait"><img alt="" draggable="false"><i></i></span><b></b><small></small>';
    el.onpointerenter=el.onfocus=()=>this.focus(n.id);
    el.onpointerleave=el.onblur=()=>this.focus(this.selected);
    const line=document.createElementNS('http://www.w3.org/2000/svg','g');
    line.innerHTML='<path class="h-trail"/><path class="h-signal"/>';
    line.style.animationDelay=-(i%7)*.48+'s';
    this.get('routes').append(line);
    this.plane.append(el);
    const item={el,line,img:el.querySelector('img'),badge:el.querySelector('i'),index:i};
    this.items.set(n.id,item);
    return item;
  }
  update(data,empty='Your swarm is ready') {
    const run=data?.run?.id;
    if(run!==this.run) {this.reset();this.run=run}
    const agents=data?.agents||[];
    const {nodes,roots}=organize(agents);
    this.nodes=nodes;this.roots=roots;
    for(const [id,item] of this.items) {
      if(!nodes.has(id)){item.el.remove();item.line.remove();this.items.delete(id)}
    }
    const viewers=new Map();
    for(const v of data?.browsers||[]) {
      if(!nodes.has(v.agent_id)) continue;
      if(data.run?.mode==='personal' && /^personal-[a-f0-9]{24}$/.test(run) && Number.isSafeInteger(v.frame)){
        viewers.set(v.agent_id,new URL('/api/personal/'+run+'/browser?frame='+v.frame,location.origin).href);
        continue;
      }
      try {
        const url = new URL(v.viewer_url);
        if(url.protocol==='https:' && !url.username && !url.password) viewers.set(v.agent_id,url.href);
      } catch { /* missing viewer */ }
    }
    this.web=browserSessions(data).filter(s=>!s.viewer&&!nodes.has(s.key));
    let i=0;
    for(const n of nodes.values()) {
      n.viewer=viewers.get(n.id);
      n.readonlyFrame=!!n.viewer && data.run?.mode==='personal';
      n.line=oneLine(n,data?.approval?.status==='pending');
      const item=this.items.get(n.id)||this.create(n,i);
      const {el,line,badge}=item;
      item.n=n;
      el.dataset.state=n.status;
      el.dataset.tier=n.tier||n.role;
      el.dataset.parent=n.parent?.id||'';
      el.dataset.model=n.model;
      el.classList.toggle('h-queen',n.role==='lead'&&n.tier!=='tool');
      el.classList.toggle('h-waiting',n.role==='lead'&&data?.approval?.status==='pending');
      el.setAttribute('aria-label',[n.name,n.id,n.tier||n.role,n.status,n.line,n.viewer?'Open browser':'Inspect agent'].join(', '));
      const title=el.querySelector('b');
      set(title,n.name);
      el.title=[n.name,n.model,n.task||n.last_task,n.line].filter(Boolean).join(' · ');
      const sub=el.querySelector('small');
      if(sub.textContent!==n.line){
        set(sub,n.line);
        if(item.pos&&!this.paused)sub.animate([{opacity:.35,transform:'translateY(3px)'},{opacity:1,transform:'none'}],{duration:310});
      }
      const mark=n.viewer?icon('browser'):n.status==='done'?icon('check'):['killed','failed'].includes(n.status)?'!':'';
      if(badge.innerHTML!==mark)badge.innerHTML=mark;
      badge.classList.toggle('h-has-view',!!n.viewer);
      line.classList.toggle('h-active',active(n));
      line.style.display=n.parent?'':'none';
      i++;
    }
    const idle=this.get('idle');
    idle.hidden=!!i;
    set(idle.querySelector('strong'),empty);
    set(idle.querySelector('p'),data?'Waiting for activity.':'Waiting for an iMessage.');
    this.el.classList.toggle('h-empty',!i);
    const count=this.get('count');
    const browsing=this.web.length;
    const label=viewers.size?`<button data-action="grid" title="Show all views">${icon('browser')}${viewers.size} live</button>`:
      browsing?`<button data-action="grid" title="Computers and browsers">${icon('browser')}${browsing} ${browsing===1?'browser':'browsers'}</button>`:
      i>4?`<b>${i} bees</b>`:'';
    if(count.innerHTML!==label)count.innerHTML=label;
    if(this.selected&&!nodes.has(this.selected)) this.selected=null;
    const key=[...viewers.keys()].sort().join(',');
    if(this.autoOpen && !this.selected && this.mode!=='grid' && key && key!==this.autoKey) this.mode='browsers';
    if(!key && this.mode==='browsers') this.mode='map';
    this.autoKey=key;
    this.views();
    this.layout();
    this.focus(this.hovered);
  }
  sprite(item,flying) {
    const {n,img}=item;
    const pose=this.paused?'':(flying||n.status==='starting')?'-flying':active(n)?'-working':'';
    const src='hive/'+n.sprite+(n.sprite==='star'?'':pose)+'.webp';
    img.alt=n.role==='lead'&&n.tier!=='tool'?'Astra hive':'';
    if(img.getAttribute('src')!==src) img.src=src;
  }
  layout(center=false) {
    const {pan,plane,items}=this;
    if(!pan||!items.size||!pan.clientWidth||!pan.clientHeight)return;
    const w=pan.clientWidth,h=pan.clientHeight;
    const {width,height,fit,colW,paired}=formation(this.roots,w,h,items.size);
    this.maxZoom=2.2/fit;
    this.zoom=Math.min(this.zoom,this.maxZoom);
    const scale=fit*this.zoom;
    const cx=(pan.scrollLeft+w/2)/pan.scrollWidth, cy=(pan.scrollTop+h/2)/pan.scrollHeight;
    const projectedW=Math.round(scale*width), projectedH=Math.round(scale*height);
    const x=Math.max(0,(w-projectedW)/2), y=Math.max(0,(h-projectedH)/2);
    Object.assign(plane.style,{width:width+'px',height:height+'px',transform:'scale('+scale+')',
      left:x+'px',top:y+'px'});
    const old = this.origin;
    const shifted=old && !center && (old.x!==x || old.y!==y || old.scale!==scale);
    this.origin={x,y,scale};
    // The unscaled plane must not enlarge the scrollable area in fit mode.
    this.pan.style.setProperty('--pw',projectedW+'px');
    this.pan.style.setProperty('--ph',projectedH+'px');
    this.el.classList.toggle('h-dense',scale<.75);
    this.el.style.setProperty('--type-scale',Math.min(1.35,1/scale));
    this.el.classList.toggle('h-paired',paired);
    this.el.classList.toggle('h-tiny',scale<(paired?.32:.39));
    this.el.classList.toggle('h-zoomed',this.zoom>1);
    this.el.querySelector('[data-action=minus]').disabled=this.zoom<=1;
    this.el.querySelector('[data-action=plus]').disabled=this.zoom>=this.maxZoom;
    if(center) {
      const chosen=this.nodes.get(this.selected);
      pan.scrollTo(chosen?chosen.x*scale-w/2:cx*projectedW-w/2,chosen?chosen.y*scale-h/2:cy*projectedH-h/2);
    }
    const now=performance.now();
    for(const item of items.values()) {
      const {el,n}=item;
      item.line.classList.toggle('h-packed',!!n.packed);
      el.style.setProperty('--bee',n.size+'px');
      el.style.width=Math.min(colW-12-(n.parent?.lanes>1?36:0),298)+'px';
      if(!item.pos&&(!n.parent||!active(n)))item.pos={x:n.x,y:n.y};
      if(!item.pos) {
        const from=n.parent||{x:n.x-65,y:n.y+26};
        item.pos={x:from.x,y:from.y};
        const parent=this.items.get(n.parent?.id);
        const ready=parent?.flight?.end || now;
        const wait=Math.max(0,ready-now-145)+Math.min(320,(n.parent?.kids.indexOf(n)||0)*87);
        const duration=items.size>48?390:725;
        item.flight={start:now+wait,end:now+wait+duration};
      }
      // Preserve the bee's screen position when adding a generation changes the fit.
      if(shifted && !item.flight) {
        item.pos={x:(item.pos.x*old.scale+old.x-x)/scale,y:(item.pos.y*old.scale+old.y-y)/scale};
      }
      if(shifted||item.tx!==n.x||item.ty!==n.y) {
        item.from=item.pos;item.tx=n.x;item.ty=n.y;item.moved=now;
      }
      if(this.paused) {item.flight=null;item.moved=0}
      this.sprite(item,!!item.flight);
    }
    cancelAnimationFrame(this.frame);
    this.draw(now);
  }
  draw(now) {
    let moving=false;
    for(const item of this.items.values()) {
      const {n,el,index,line,flight}=item;
      const start=this.items.get(n.parent?.id)?.pos;
      const bend=index%2?1:-1;
      const route=start?curve(start,n,bend):null;
      let tilt=0, opacity=1, size=1;
      if(flight) {
        const t=clamp((now-flight.start)/(flight.end-flight.start),0,1);
        const progress=t*t*(3-2*t);
        item.pos=point(route||curve(item.from,n,bend),progress);
        opacity=Math.min(1,t*5);size=.26+.74*progress+.15*Math.sin(Math.PI*t);
        tilt=Math.sin(t*Math.PI)*clamp((n.y-(start?.y||0))*.06,-16,16);
        if(t===1){item.flight=null;this.sprite(item,false)}
        else moving=true;
      } else {
        const t=this.paused?1:clamp((now-item.moved)/560,0,1);
        const k=(1-t)**3;
        item.pos={x:n.x+(item.from.x-n.x)*k,y:n.y+(item.from.y-n.y)*k};
        if(t<1)moving=true;
      }
      el.style.opacity=opacity;
      el.style.transform=`translate(${item.pos.x}px,${item.pos.y}px) translate(-50%,-50%) rotate(${tilt}deg) scale(${size})`;
      if(start) {
        // Cut the track at each sprite's edge. During takeoff draw only the travelled distance.
        const dist=item.pos.x-start.x;
        const takeoff=Math.min(dist*.35,n.parent.size*.46),landing=Math.min(dist*.35,n.size*.46);
        const points=curve({...start,x:start.x+takeoff},{...item.pos,x:item.pos.x-landing},bend);
        const d=path(points);
        line.style.opacity=dist<15?0:opacity;
        for(const p of line.children) if(p.getAttribute('d')!==d)p.setAttribute('d',d);
      }
    }
    if(moving)this.frame=requestAnimationFrame(t=>this.draw(t));
  }
  // Computers lists each agent's machine, then every browser as its own card.
  sections(grid) {
    const cards=this.get('cards');
    const heads=[['computers','Computers',this.nodes.size],['browsers','Browsers',this.web.length]];
    for(const [kind,title,count] of heads) {
      let head=cards.querySelector('.h-section[data-kind='+kind+']');
      if(!head) {
        head=document.createElement('h3');
        head.className='h-section';
        head.dataset.kind=kind;
        cards.prepend(head);
      }
      head.hidden=!grid||!count;
      set(head,title+' · '+count);
    }
    const keys=new Set(this.web.map(s=>s.key));
    for(const [key,card] of this.webcards) {
      if(!keys.has(key)){card.remove();this.webcards.delete(key)}
    }
    for(const s of this.web) {
      let card=this.webcards.get(s.key);
      if(!card) {
        card=document.createElement('article');
        card.className='h-card h-webcard';
        card.dataset.browser=s.key;
        card.innerHTML='<div class="h-identity"><span class="h-webid">'+icon('browser')+'<span><b></b><small></small></span></span>'+
          '<button type="button" data-action="wide" title="Enlarge browser" aria-label="Enlarge browser">'+icon('open')+'</button>'+
          '</div><div class="h-view"></div><div class="h-pages"></div>';
        this.webcards.set(s.key,card);
        cards.append(card);
      }
      card.hidden=!grid;
      card.dataset.state=s.state;
      if(!grid)continue;
      const screen=s.screens.find(x=>x.name===card.choice)||s.current;
      set(card.querySelector('b'),s.name);
      const where=screen.connecting?'Starting':screen.live?'Live · '+screen.name+(s.total?' of '+s.total:''):'Verified · '+screen.name;
      set(card.querySelector('small'),'Notte cloud · '+where);
      showImage(card.querySelector('.h-view'),screen,s.name+' · '+screen.name);
      const chips=card.querySelector('.h-pages');
      const markup=s.screens.map(x=>`<button type="button" data-page="${escape(x.name)}" aria-pressed="${x===screen}">${escape(x.name)}${x.live?'':' ✓'}</button>`).join('');
      if(chips.markup!==markup){chips.innerHTML=markup;chips.markup=markup}
      chips.hidden=s.screens.length<2;
    }
  }
  views() {
    const {mode,nodes,selected,dock,el}=this;
    const grid=mode==='grid', auto=mode==='browsers';
    el.classList.toggle('h-grid',grid);
    el.classList.toggle('h-browsers',auto);
    el.classList.toggle('h-inspect',!!selected && !nodes.get(selected)?.viewer);
    dock.hidden=!(selected||auto||grid);
    el.classList.toggle('h-split',!dock.hidden&&!grid);
    this.get('dockbar').querySelector('b').textContent=grid?'Computers & browsers':auto?'Live browsers':'Agent view';
    for(const name of ['back','next']) dock.querySelector('[data-action='+name+']').hidden=!selected||nodes.size<2;
    for(const name of ['map','grid']) el.querySelector('[data-action='+name+']').setAttribute('aria-pressed',String(grid===(name==='grid')));
    for(const [id,card] of this.cards) {
      if(!nodes.has(id)){card.remove();this.cards.delete(id)}
    }
    this.sections(grid);
    for(const n of nodes.values()) {
      const show=grid||selected===n.id||(auto&&n.viewer);
      const old=this.cards.get(n.id);
      if(!show && !old)continue;
      const card=old||document.createElement('article');
      if(!old){
        this.cards.set(n.id,card);
        card.className='h-card';
        card.dataset.id=n.id;
        card.innerHTML='<div class="h-identity"></div><div class="h-view"></div><div class="h-detail"></div>';
        this.get('cards').append(card);
      }
      card.hidden=!show;
      const view=card.querySelector('.h-view');
      if(view.firstChild && view.firstChild.src!==n.viewer) view.replaceChildren();
      if(!show)continue;
      const id=escape(n.id);
      const caption=a=>escape(a.name)+(a.machine==='smol microVM'?'':' · '+escape(a.id));
      const jump = a=>`<button data-id="${escape(a.id)}">${caption(a)}</button>`;
      const head=card.querySelector('.h-identity');
      const content=`<button data-id="${id}" ${selected?'disabled':''}><img src="hive/${n.sprite}.webp" alt=""><span><b>${caption(n)}</b><small>${escape(n.model||n.tier||n.role)} · ${escape(n.status)}</small></span></button>`+
        (n.viewer?'<small>Notte · read only</small>':'');
      if(head.markup!==content) {head.innerHTML=content;head.markup=content}
      if(n.viewer && view.firstChild?.src!==n.viewer){
        const frame=document.createElement(n.readonlyFrame?'img':'iframe');
        frame.title='Live browser for '+n.name+' '+n.id;
        if(n.readonlyFrame)frame.alt='Latest public page checked by Notte';
        else frame.setAttribute('sandbox','allow-scripts allow-same-origin');
        frame.inert=true;
        frame.referrerPolicy='no-referrer';
        frame.src=n.viewer;
        view.replaceChildren(frame);
      }
      const task=n.task||n.last_task;
      const details=card.querySelector('.h-detail');
      const recorded=nodes.get(n.parent_id);
      const parent=recorded?.sprite==='glm5'||recorded?.tier==='specialist'?null:recorded;
      const info=`<strong>${escape(n.line)}</strong>`+
        (selected&&task&&task!==n.line?`<p>${escape(task)}</p>`:'')+
        computer(n,grid)+
        (selected?`<div class="h-family">${parent?'<span>Spawned by '+jump(parent)+'</span>':''}
          ${n.parent&&parent!==n.parent?'<span>Managed by '+jump(n.parent)+'</span>':''}
          ${n.kids.length?'<span>Subagents '+n.kids.map(jump).join(' ')+'</span>':''}</div>`:'')+
        (selected&&(n.model||n.vm)?`<details class="h-meta"><summary>Model details</summary>${escape(n.model)}${n.vm?'<br>'+escape(n.vm):''}${n.calls!=null?'<br>'+Number(n.calls)+' calls':''}</details>`:'');
      if(details.markup!==info) {
        const expanded=details.querySelector('details')?.open;
        details.innerHTML=info;
        if(expanded)details.querySelector('details')?.setAttribute('open','');
        details.markup=info;
      }
    }
  }
}
