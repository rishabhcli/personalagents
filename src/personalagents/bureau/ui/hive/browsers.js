// Keep the observer mounted across status updates. Personal runs only expose
// same-origin images of the signed-out public browser.
export function browserPanel(root) {
  root.innerHTML=`<div class="browser-head"><strong></strong><button type="button" aria-expanded="false">Expand</button></div>
    <div class="browser-view"></div><div class="browser-pages"></div>`;
  const title=root.querySelector('strong'), expand=root.querySelector('button');
  const view=root.querySelector('.browser-view'), pages=root.querySelector('.browser-pages');
  let run, choice, last, source, tabs;
  function resize(wide){
    root.classList.toggle('wide',wide);
    expand.setAttribute('aria-expanded',String(wide));
    expand.textContent=wide?'Shrink':'Expand';
  }
  expand.onclick=()=>resize(!root.classList.contains('wide'));
  function render(data) {
    const id=data?.run?.id;
    const personal=data?.run?.mode==='personal';
    let screens=[];
    for(const browser of data?.browsers||[]){
      if(personal){
        if(!/^personal-[a-f0-9]{24}$/.test(id))continue;
        const frames=browser.live?[[browser.page,browser.frame]]:Object.entries(browser.captures||{});
        for(const [page,frame] of frames){
          if(!Number.isSafeInteger(frame)||frame<0)continue;
          screens.push({name:'Page '+page, live:browser.live,
            label:browser.live?'Live · Notte'+(page?' · '+page+' of '+browser.total:''):'Verified pages · Notte',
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
    last=data;
    if(run!==id||!screens.length){
      run=id; choice=null; source=null; tabs=null;
      resize(false); view.replaceChildren(); pages.replaceChildren();
    }
    root.hidden=!screens.length;
    if(root.hidden)return;
    const selected=screens.find(s=>s.name===choice)||screens.at(personal?-1:0);
    title.textContent=selected.label;
    root.classList.toggle('live',!!selected.live);
    if(selected.src!==source){
      source=selected.src;
      if(!source)view.textContent='Connecting to the cloud browser…';
      else if(personal){
        const img=new Image();
        img.alt='Public GitHub page in Notte';
        img.onload=()=>{if(source===selected.src)view.replaceChildren(img)};
        img.onerror=()=>{if(source===selected.src)view.textContent='Waiting for a browser frame…'};
        img.src=source;
      }else{
        const frame=document.createElement('iframe');
        frame.title='Notte · '+selected.name;
        frame.sandbox='allow-scripts allow-same-origin';
        frame.referrerPolicy='no-referrer';
        frame.inert=true;
        frame.src=source;
        view.replaceChildren(frame);
      }
    }
    const key=JSON.stringify(screens.map(s=>s.name));
    if(key!==tabs){
      tabs=key;
      pages.hidden=screens.length<2;
      pages.replaceChildren(...screens.map(s=>{
        const button=document.createElement('button');
        button.textContent=s.name;
        button.onclick=()=>{choice=s.name;render(last)};
        return button;
      }));
    }
    for(const [i,button] of [...pages.children].entries())
      button.setAttribute('aria-pressed',String(screens[i]===selected));
  }
  return render;
}
