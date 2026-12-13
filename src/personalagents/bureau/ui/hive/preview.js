// Local, explicitly labeled preview for make ui. Never connects to a gateway.
export function preview(show,stress=false) {
  const work=[
    ['lead',0,'Reviewing the request'],
    ['captain',1,'Checking subscriptions'],
    ['captain',1,'Reviewing invoices'],
    ['worker',2,'Matching renewal dates'],
    ['worker',2,'Reading plan terms'],
    ['worker',3,'Finding receipts'],
    ['specialist',4,'Comparing prices'],
    ['specialist',5,'Checking fees'],
    ['specialist',6,'Matching charges'],
  ];
  const plan='I’ll compare renewal dates with recent charges. A lower price only helps if switching plans won’t add fees.';
  let tick=0;
  function frame(){
    const count=stress?Math.min(321,1+tick*10):Math.min(work.length,1+tick);
    const agents=Array.from({length:count},(_,i)=>{
      const [tier,parent,task]=work[i]||['worker',1,'Reviewing a record'];
      const a={id:'a'+(i+1),tier,role:i?'helper':'lead',parent_id:parent?'a'+parent:null,task,status:'working'};
      if(!i) {
        a.brief=[{kind:'announce',text:plan}];
        a.history=[{text:tick<4?'Reading the request':'Reviewing findings'}];
        if(tick>5)a.brief.unshift({kind:'note',text:'A charge can appear twice while it’s still pending. I’ll check which payments actually posted.'});
      }
      if(tick>10&&i===6){a.status='done';a.task='Prices compared'}
      return a;
    });
    show({run:{id:'preview',objective:'Find ways to save on my subscriptions',status:'running'},agents});
    if(++tick<(stress?34:12))setTimeout(frame,1050);
  }
  frame();
}
