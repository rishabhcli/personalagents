// The personal dashboard receives only numbered same-origin images. The cloud
// browser connection and its session identifiers stay on the service.
export function browserPanel(root) {
  root.innerHTML=`<div class="browser-head"><strong></strong>
      <div><button class="all-pages" type="button" hidden>All pages</button>
      <button class="expand" type="button" aria-expanded="false">Expand</button></div></div>
    <div class="browser-wall" hidden></div><div class="browser-view"></div><div class="browser-pages"></div>`;
  const title=root.querySelector('strong'), expand=root.querySelector('.expand'), all=root.querySelector('.all-pages');
  const view=root.querySelector('.browser-view'), pages=root.querySelector('.browser-pages');
  const wall=root.querySelector('.browser-wall');
  let run, choice, last, source, tabs;
  function resize(wide){
    root.classList.toggle('wide',wide);
    expand.setAttribute('aria-expanded',String(wide));
    expand.textContent=wide?'Shrink':'Expand';
  }
  expand.onclick=()=>resize(!root.classList.contains('wide'));
  all.onclick=()=>{choice=null;render(last)};
  function showImage(box,screen){
    if(box.dataset.src===screen.src)return;
    box.dataset.src=screen.src;
    if(!screen.src){
      box.textContent=screen.connecting?'Connecting…':'Loading page…';
      return;
    }
    const img=new Image();
    img.alt='Public GitHub page in Notte';
    img.onload=()=>{if(box.dataset.src===screen.src)box.replaceChildren(img)};
    img.onerror=()=>{if(box.dataset.src===screen.src)box.textContent='Waiting for a browser frame…'};
    img.src=screen.src;
  }
  function renderWall(screens){
    const names=new Set(screens.map(s=>s.name));
    for(const tile of [...wall.children])if(!names.has(tile.dataset.name))tile.remove();
    for(const [i,s] of screens.entries()){
      let tile=wall.children[i];
      if(tile?.dataset.name!==s.name){
        tile=document.createElement('button');
        tile.type='button';
        tile.dataset.name=s.name;
        tile.innerHTML='<span class="window"></span><span class="caption"><b></b><small></small></span>';
        tile.querySelector('b').textContent=s.name;
        tile.onclick=()=>{choice=s.name;render(last)};
        wall.insertBefore(tile,wall.children[i]||null);
      }
      tile.dataset.state=s.connecting?'starting':s.live?'live':'verified';
      tile.querySelector('small').textContent=s.connecting?'Starting':s.live?'Live':'Verified';
      showImage(tile.querySelector('.window'),s);
    }
  }
  function render(data) {
    const id=data?.run?.id;
    const personal=data?.run?.mode==='personal';
    const screens=[];
    for(const browser of data?.browsers||[]){
      if(personal){
        if(!/^personal-[a-f0-9]{24}$/.test(id))continue;
        const frames=new Map(Object.entries(browser.captures||{}));
        if(browser.live)frames.set(String(browser.page),browser.frame);
        for(const [page,frame] of frames){
          if(!Number.isSafeInteger(frame)||frame<0||!/^\d+$/.test(page))continue;
          const live=browser.live&&Number(page)===browser.page;
          const connecting=live&&browser.status==='connecting';
          screens.push({name:'Page '+page, page:Number(page), live, connecting,
            label:connecting?'Connecting · Notte':live?'Live · Notte · '+page+' of '+browser.total:'Verified pages · Notte',
            src:frame?'/api/personal/'+id+'/browser?frame='+frame:''});
        }
      }else{
        try{
          const url=new URL(browser.viewer_url);
          if(url.protocol!=='https:'||url.username||url.password)continue;
          screens.push({name:browser.label||browser.agent_id,live:true,label:'Live · Notte',src:url.href});
        }catch{ /* No usable viewer for this machine. */ }
      }
    }
    if(personal)screens.sort((a,b)=>a.page-b.page);
    last=data;
    if(run!==id||!screens.length){
      run=id; choice=null; source=null; tabs=null;
      resize(false); view.replaceChildren(); delete view.dataset.src;
      pages.replaceChildren(); wall.replaceChildren();
    }
    root.hidden=!screens.length;
    if(root.hidden)return;
    const selected=screens.find(s=>s.name===choice);
    const parallel=personal&&screens.length>1&&data.browsers.some(b=>b.status);
    const grid=parallel&&!selected;
    all.hidden=!parallel||grid;
    wall.hidden=!grid;
    view.hidden=grid;
    pages.hidden=parallel||screens.length<2;
    if(grid){
      const live=screens.filter(s=>s.live&&!s.connecting).length;
      const done=screens.filter(s=>!s.live).length;
      const starting=screens.length-live-done;
      title.textContent='Notte · '+[live&&live+' live',starting&&starting+' starting',done&&done+' verified']
        .filter(Boolean).join(' · ');
      root.classList.toggle('live',live>0);
      source=null;
      delete view.dataset.src;
      view.replaceChildren();
      renderWall(screens);
      return;
    }
    const focus=selected||screens.at(personal?-1:0);
    title.textContent=parallel?focus.name+' · '+(focus.connecting?'Starting':focus.live?'Live':'Verified'):focus.label;
    root.classList.toggle('live',!!focus.live&&!focus.connecting);
    if(focus.src!==source){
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
    if(parallel)return;
    const key=JSON.stringify(screens.map(s=>s.name));
    if(key!==tabs){
      tabs=key;
      pages.replaceChildren(...screens.map(s=>{
        const button=document.createElement('button');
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
