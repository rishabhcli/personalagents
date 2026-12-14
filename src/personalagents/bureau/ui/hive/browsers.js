// The personal dashboard receives only numbered same-origin images. The cloud
// browser connection and its session identifiers stay on the service.

// One entry per browser session, shared by the sidebar and the Computers view.
// Personal runs: numbered frames per page. Swarm runs: a read-only https viewer.
export function browserSessions(data) {
  const id=data?.run?.id;
  const personal=data?.run?.mode==='personal';
  const agents=new Map((data?.agents||[]).map(a=>[a.id,a]));
  const sessions=[];
  for(const [index,browser] of (data?.browsers||[]).entries()){
    if(personal){
      if(!/^personal-[a-f0-9]{24}$/.test(id))continue;
      const slot=Number(/^browser-(\d+)$/.exec(browser.agent_id||'')?.[1])||index+1;
      const frames=new Map(Object.entries(browser.captures||{}));
      if(browser.live)frames.set(String(browser.page),browser.frame);
      const screens=[];
      for(const [page,frame] of frames){
        if(!Number.isSafeInteger(frame)||frame<0||!/^\d+$/.test(page))continue;
        const live=!!browser.live&&Number(page)===browser.page;
        const connecting=live&&browser.status==='connecting';
        screens.push({name:'Page '+page,page:Number(page),live,connecting,
          label:connecting?'Connecting · Notte':live?'Live · Notte · '+page+' of '+browser.total:'Verified pages · Notte',
          src:frame?'/api/personal/'+id+'/browser?frame='+frame:''});
      }
      screens.sort((a,b)=>a.page-b.page);
      if(!screens.length)continue;
      const current=screens.find(s=>s.live)||screens.at(-1);
      sessions.push({key:'browser-'+slot,slot,name:'Browser '+slot,screens,current,total:browser.total,
        state:current.connecting?'starting':current.live?'live':'verified',
        verified:screens.filter(s=>!s.live).length});
    }else{
      try{
        const url=new URL(browser.viewer_url);
        if(url.protocol!=='https:'||url.username||url.password)continue;
        const agent=agents.get(browser.agent_id);
        const screen={name:browser.label||browser.agent_id,live:true,label:'Live · Notte',src:url.href};
        sessions.push({key:String(browser.agent_id||index),slot:index+1,name:screen.name,screens:[screen],current:screen,
          state:'live',verified:0,viewer:true,main:agent?.role==='lead'||agent?.tier==='captain'});
      }catch{ /* No usable viewer for this machine. */ }
    }
  }
  return sessions.sort((a,b)=>a.slot-b.slot);
}

// The main agents' browsers: the lead's or a captain's, else the first browser.
export function mainSessions(sessions) {
  const main=sessions.filter(s=>s.main);
  if(main.length)return main;
  if(sessions.some(s=>s.viewer))return sessions;
  return sessions.slice(0,1);
}

export function showImage(box,screen,alt='Public GitHub page in Notte'){
  if(box.dataset.src===screen.src)return;
  box.dataset.src=screen.src;
  if(!screen.src){
    box.textContent=screen.connecting?'Connecting…':'Loading page…';
    return;
  }
  const img=new Image();
  img.alt=alt;
  img.onload=()=>{if(box.dataset.src===screen.src)box.replaceChildren(img)};
  img.onerror=()=>{if(box.dataset.src===screen.src)box.textContent='Waiting for a browser frame…'};
  img.src=screen.src;
}

// Evidence & decisions shows the main agents' browser. Every browser is in Computers.
export function browserPanel(root,{onAll}={}) {
  root.innerHTML=`<div class="browser-head"><strong></strong>
      <div><button class="all-pages" type="button" hidden></button>
      <button class="expand" type="button" aria-expanded="false">Expand</button></div></div>
    <div class="browser-view"></div><div class="browser-pages"></div>`;
  const title=root.querySelector('strong'), expand=root.querySelector('.expand'), all=root.querySelector('.all-pages');
  const view=root.querySelector('.browser-view'), pages=root.querySelector('.browser-pages');
  let run, choice, last, source, tabs;
  function resize(wide){
    root.classList.toggle('wide',wide);
    expand.setAttribute('aria-expanded',String(wide));
    expand.textContent=wide?'Shrink':'Expand';
  }
  expand.onclick=()=>resize(!root.classList.contains('wide'));
  all.onclick=()=>onAll?.();
  function render(data) {
    const id=data?.run?.id;
    const personal=data?.run?.mode==='personal';
    const sessions=browserSessions(data);
    const main=mainSessions(sessions);
    // A single personal browser lists its pages; several main viewers list the browsers.
    const screens=personal?(main[0]?.screens||[]):main.map(s=>s.current);
    last=data;
    if(run!==id||!screens.length){
      run=id; choice=null; source=null; tabs=null;
      resize(false); view.replaceChildren(); delete view.dataset.src;
      pages.replaceChildren();
    }
    root.hidden=!screens.length;
    if(root.hidden)return;
    all.hidden=sessions.length<2;
    if(!all.hidden){
      const live=sessions.filter(s=>s.state==='live').length;
      all.textContent='All '+sessions.length+' browsers'+(live?' · '+live+' live':'')+' ›';
    }
    const selected=screens.find(s=>s.name===choice);
    const focus=selected||(personal?main[0].current:screens[0]);
    const label=focus.label;
    title.textContent=sessions.length>1&&personal?main[0].name+' · '+label.replace(' · Notte',''):label;
    root.classList.toggle('live',!!focus.live&&!focus.connecting);
    if(focus.src!==source||!view.firstChild){
      source=focus.src;
      if(personal)showImage(view,focus);
      else{
        const frame=document.createElement('iframe');
        frame.title='Notte · '+focus.name;
        frame.sandbox='allow-scripts allow-same-origin';
        frame.referrerPolicy='no-referrer';
        frame.inert=true;
        frame.src=source;
        view.replaceChildren(frame);
      }
    }
    pages.hidden=screens.length<2;
    const key=JSON.stringify(screens.map(s=>s.name));
    if(key!==tabs){
      tabs=key;
      pages.replaceChildren(...screens.map(s=>{
        const button=document.createElement('button');
        button.type='button';
        button.textContent=s.name;
        button.onclick=()=>{choice=s.name;render(last)};
        return button;
      }));
    }
    for(const [i,button] of [...pages.children].entries())
      button.setAttribute('aria-pressed',String(screens[i]===focus));
  }
  return render;
}
