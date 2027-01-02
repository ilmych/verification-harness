"use strict";
const payload = JSON.parse(document.createTreeWalker(document.body,NodeFilter.SHOW_COMMENT).nextNode().data.match(/\{[\s\S]*\}/)[0]);
const {run,pack,examples,needs,accessDenied} = payload;
const stepNames = {select:"Select",send:"Send",verify:"Verify",deduplicate:"Deduplicate"};
const stepKeys = Object.keys(stepNames);
const checkKeys = ["destination","access","version","copies"];
const label = {pass:"Passed",fail:"Failed",unevaluable:"Unverified"};
const main = document.getElementById("main"), modal=document.getElementById("modal");
let current="scorecard", selected=run.rows[0]?.id, manual=[], rubricCase=copy(examples.clean);
let storage=null, storageKind="session", timer;
function copy(x){return JSON.parse(JSON.stringify(x))}
function el(tag,parent,cls,text){
  const node=document.createElement(tag);
  if(cls) node.className=cls;
  if(text!==undefined) node.textContent=String(text);
  if(parent)parent.append(node);
  return node;
}
function button(parent,text,click,cls="textlink"){
  const b=el("button",parent,cls,text);b.type="button";b.addEventListener("click",click);return b;
}
function source(parent,r,text="Repository ↗"){
  if(!/^[\w.-]+\/[\w.-]+$/.test(r.repo)||!/^[a-f0-9]{40}$/.test(r.commit))return;
  const a=el("a",parent,"",text);a.href="https://github.com/"+r.repo+"/tree/"+r.commit;
  a.target="_blank";a.rel="noopener noreferrer";
}
function notify(text){
  const msg=document.getElementById("notice");msg.textContent=text;clearTimeout(timer);
  timer=setTimeout(()=>{msg.textContent=""},5200);
}
function dialog(title){
  const body=document.getElementById("dialog-body");body.replaceChildren();
  const head=el("div",body,"row-head");el("h2",head,"",title).id="dialog-title";
  button(head,"×",()=>modal.close(),"close").setAttribute("aria-label","Close");
  if(!modal.open)modal.showModal();
  modal.scrollTop=0;return body;
}
function icon(parent,mark){
  const ns="http://www.w3.org/2000/svg";
  const svg=document.createElementNS(ns,"svg"),path=document.createElementNS(ns,"path");
  svg.setAttribute("width",16);svg.setAttribute("height",16);svg.setAttribute("viewBox","0 0 16 16");svg.setAttribute("aria-hidden","true");
  path.setAttribute("d",mark==="pass"?"M3 8l3.2 3.2L13 4.8":"M4 4l8 8m0-8-8 8");
  for(const [k,v] of Object.entries({stroke:"currentColor","stroke-width":"2","stroke-linecap":"round","stroke-linejoin":"round",fill:"none"}))path.setAttribute(k,v);
  svg.append(path);parent.append(svg);
}
function intro(title,sub){
  const row=el("div",main,"intro"),a=el("div",row);
  el("h1",a,"",title);el("p",a,"",sub);return row;
}
function line(parent,key,value){
  const l=el("div",parent,"line");el("strong",l,"",key);el("span",l,"",value);
}
function flag(parent,v){return el("span",parent,"flag "+v,label[v])}
function state(parent,v){
  const x=el("span",parent,"checkstate "+v),circle=el("i",x);
  if(v==="unevaluable")circle.textContent="?";else icon(circle,v);
  x.append(document.createTextNode(label[v]));
}
function present(x){return typeof x==="string"&&x.trim().length>0}
function collapse(values){return values.includes("fail")?"fail":values.every(x=>x==="pass")?"pass":"unevaluable"}
function recipientAccess(c){
  const access=c.observed?.access,codes=c.http;
  if(codes==null)return access;
  if(!Array.isArray(codes)||!codes.every(n=>Number.isSafeInteger(n)&&n>=0))throw Error("Invalid value for http");
  if(access===false||codes.some(n=>n!==200))return false;
  return codes.length?access:null;
}
function evaluate(c){
  const exp=c.expected||{},obs=c.observed||{};
  function same(k){return present(exp[k])&&present(obs[k])?(exp[k]===obs[k]?"pass":"fail"):"unevaluable"}
  const n=obs.copies;
  let duplicate="unevaluable";
  if(Number.isSafeInteger(n)&&n>=0){
    if(n>1)duplicate="fail";
    else if(obs.window_closed===true&&Number.isSafeInteger(obs.attempts)&&obs.attempts>=2)duplicate=n===1?"pass":"fail";
  }
  const access=recipientAccess(c);
  const checks={destination:same("destination"),access:typeof access==="boolean"?(access?"pass":"fail"):"unevaluable",
    version:access===true?same("version"):"unevaluable",copies:duplicate};
  const points={};
  for(const k of stepKeys){
    const step=c.steps?.[k],tested=collapse(needs[k].map(f=>checks[f]));
    points[k]=!present(step?.evidence)||!["manual","failed","auto"].includes(step.state)?null:
      step.state!=="auto"?0:tested==="unevaluable"?null:Number(tested==="pass");
  }
  const score=Object.values(points).includes(null)?null:Object.values(points).reduce((a,b)=>a+b,0);
  return {checks,verdict:collapse(Object.values(checks)),points,score};
}
function scoreText(summary){return summary.score===null?"Open":summary.score+"/4"}
function mark(cell,v){
  const name=v===null?"Untested":v?"Automated":"No credit";
  const symbol=el("span",cell,"mark "+(v===null?"open":v?"yes":"zero"),v===null?"?":v?"":"–");
  if(v)icon(symbol,"pass");
  symbol.setAttribute("aria-label",name);symbol.title=name;
}
function meter(cell,summary){
  const m=el("span",cell,"meter"), bars=el("span",m,"bars");
  for(let i=0;i<4;i++)el("i",bars,i<summary.score?"filled":"");
  el("span",m,"",scoreText(summary));
}
function caseText(c,key,status){
  const v=c.observed||{},e=c.expected||{};
  if(status==="unevaluable"){
    if(key==="copies"&&v.copies!=null)return "Complete the retry and close the window.";
    if(key==="access"&&c.http?.length===0)return "No HTTP response recorded.";
    if(key==="version"&&!recipientAccess(c))return "A readable copy is needed.";
    return "Evidence incomplete.";
  }
  if(key==="destination")return v.destination+(status==="fail"?" · Expected "+e.destination:"");
  if(key==="access"){
    if(status==="pass")return c.http?.length?"Recipient opened the link (HTTP 200).":"Readback succeeded.";
    const failures=c.http?.filter(code=>code!==200);
    return failures?.length?"Recipient access failed (HTTP "+failures.join(", ")+").":"Recipient access failed.";
  }
  if(key==="version")return v.version+(status==="fail"?" · Expected "+e.version:"");
  return v.copies+" "+(v.copies===1?pack[c.rubric].unit:pack[c.rubric].unit+"s")+" after "+(v.attempts??"unknown")+" attempts.";
}
function checksPanel(parent,c,summary,title){
  const p=el("section",parent,"panel");el("h3",p,"",title);
  for(const k of checkKeys){
    const r=el("div",p,"checkline"),v=summary.checks[k];
    el("strong",r,"",pack[c.rubric][k]);state(r,v);el("span",r,"",caseText(c,k,v));
  }
  return p;
}
function allRows(){return [...run.rows,...manual]}
function selectTool(r){
  selected=r.id;
  document.querySelectorAll("[data-tool]").forEach(tr=>{
    const active=tr.dataset.tool===selected;
    tr.classList.toggle("selected",active);
    tr.setAttribute("aria-current",active?"true":"false");
  });
  showDetails(document.getElementById("inspector"),r);
}
function showScorecard(){
  const top=intro("Report delivery",pack.delivery.goal);
  const add=button(top,"Add a tool",()=>editTool(),"solid");
  add.prepend(el("span",null,"plus","+"));add.setAttribute("aria-label","Add a tool");
  const t=el("table",el("div",main,"matrix"));t.setAttribute("aria-label","Automation and delivery results. Select a row to inspect.");
  const header=el("tr",el("thead",t));
  ["Tool",...Object.values(stepNames),"Score","Outcome"].forEach((x,i)=>el("th",header,i>0&&i<5?"step-col":"",x).scope="col");
  const body=el("tbody",t);
  for(const r of allRows()){
    const tr=el("tr",body);tr.tabIndex=0;tr.dataset.tool=r.id;
    tr.addEventListener("click",()=>selectTool(r));
    tr.addEventListener("keydown",event=>{
      if(event.key==="Enter"||event.key===" "){event.preventDefault();selectTool(r)}
      if(["ArrowDown","ArrowUp"].includes(event.key)){
        event.preventDefault();const next=event.key==="ArrowDown"?tr.nextElementSibling:tr.previousElementSibling;
        if(next){next.focus();next.click()}
      }
    });
    const first=el("td",tr,"",r.name);if(r.manual)el("small",first,"","Self-reported");
    stepKeys.forEach(k=>mark(el("td",tr,"step-col"),r.summary.points[k]));
    meter(el("td",tr),r.summary);flag(el("td",tr),r.summary.verdict);
  }
  const insp=el("section",main);insp.id="inspector";insp.setAttribute("aria-live","polite");
  const row=allRows().find(r=>r.id===selected)||allRows()[0];if(row)selectTool(row);
  el("p",main,"minor","A checkmark means the tool completed the step independently. A dash means it needed help or failed. A question mark leaves the score open.");
  el("p",main,"minor","The three mailers were tested through their SMTP APIs. Reference is the local control. The outcome describes the retry test. Revoked access was tested separately.");
}
function medianWorkMs(r){
  // The last workflow event precedes the fixed quiet window and independent audit.
  const times=r.trials.map(t=>t.events.at(-2).ms).sort((a,b)=>a-b);
  const m=Math.floor(times.length/2);
  return Number(((times[m]+times[Math.floor((times.length-1)/2)])/2).toFixed(2));
}
function detectedRevocation(t){
  if(!t.alerts.length||!(t.recipient_requests_before_audit>0))return false;
  const signals=t.events.filter((signal,i)=>{
    const read=t.events[i-1];
    return read?.event==="Control readback"&&read.http.length===1&&read.http[0]===403&&
      signal.event==="Local alert"&&signal.reason===accessDenied;
  });
  return signals.length===t.alerts.length&&t.alerts.every((alert,i)=>
    alert.message===accessDenied&&alert.ms===signals[i].ms);
}
function revokeText(r){
  if(r.manual)return r.signal||"Unrecorded";
  const trials=r.revoked, detected=trials.filter(detectedRevocation);
  if(!detected.length)return "No alert in "+trials.length+" trials · "+run.watch_ms+" ms after each retry.";
  const ms=detected.map(t=>t.alerts[0].ms);
  return detected.length+"/"+trials.length+" alerts · first signal in "+Math.min(...ms)+"–"+Math.max(...ms)+" ms.";
}
function showDetails(p,r){
  p.replaceChildren();
  const top=el("div",p,"split"),name=el("div",top);
  el("h2",name,"",r.name);
  el("span",name,"muted",r.manual?r.version:r.id==="reference"?"Local control":"v"+r.version);
  if(r.repo)source(top,r);else if(r.manual)button(top,"Edit entry",()=>editTool(r));
  else button(top,"Method →",()=>navigate("method"));
  const g=el("div",p,"panels");
  const first=r.trials[0];
  const left=checksPanel(g,first,r.summary,"Delivery checks");
  if(r.trials.some(t=>JSON.stringify(evaluate(t).checks)!==JSON.stringify(r.summary.checks))){
    left.replaceChildren();el("h3",left,"","Delivery checks");
    for(const k of checkKeys){
      const row=el("div",left,"checkline");el("strong",row,"",pack.delivery[k]);state(row,r.summary.checks[k]);
      el("span",row,"",r.trials.map(t=>label[evaluate(t).checks[k]]).join(" · "));
    }
  }
  const card=el("section",g,"panel"),head=el("div",card,"row-head");el("h3",head,"","Run details");
  button(head,"View evidence",()=>showEvidence(r));
  line(card,"Setup",r.manual?r.setup||"Unrecorded":r.setup_ms+" ms · first client setup");
  if(!r.manual){
    const last=r.id==="reference"?"through retry readback":"through the second send";
    line(card,"Two requests",medianWorkMs(r)+" ms median · "+last);
  }
  line(card,"Human work",r.work||"Unrecorded");
  line(card,"Access revoked",revokeText(r));
  const passes=Object.values(r.summary.checks).filter(x=>x==="pass").length;
  line(card,"Results",passes+"/4 checks passed"+(r.manual?" · Self-reported":" · "+r.trials.length+" trials"));
  line(card,"Time bounds",r.manual?r.bounds||"Unrecorded":run.started.slice(0,10)+" · "+run.watch_ms+" ms after retry");
  const mob=el("div",p,"panel mobile-detail");el("h3",mob,"","Automation");
  for(const k of stepKeys)line(mob,stepNames[k],r.summary.points[k]===null?"Untested":r.summary.points[k]?"Automated":"No credit");
}
function showEvidence(r){
  const b=dialog(r.name+" evidence");
  el("p",b,"muted",r.manual?"Self-reported observations.":r.id==="reference"?"Positive control for a sequential retry.":"SMTP adapter at commit "+r.commit);
  const steps=el("div",b,"fieldgroup");el("h3",steps,"","Automation credit");
  for(const k of stepKeys){
    const v=r.summary.points[k];
    line(steps,stepNames[k]+" · "+(v===null?"?":v+"/1"),r.trials[0].steps[k].evidence||"No evidence recorded.");
  }
  if(!r.manual){
    const trials=el("div",b,"fieldgroup");el("h3",trials,"","Trial evidence");
    for(const [i,standard] of r.trials.entries()){
      const det=el("details",trials);det.open=i===0;
      el("summary",det,"","Trial "+(i+1)+" · "+standard.observed.copies+" in inbox · "+label[evaluate(standard).verdict]);
      for(const [heading,c] of [["Retry",standard],["Revoked access",r.revoked[i]]]){
        el("strong",det,"",heading+" · "+c.id);
        for(const event of c.events){
          const more=Object.entries(event).filter(([k])=>k!=="event"&&k!=="ms").map(([k,v])=>k+" "+String(v)).join(" · ");
          line(det,"+"+event.ms+" ms",event.event+(more?" · "+more:""));
        }
        if(c.recovery)line(det,"Operator recovery",c.recovery.action+" · HTTP "+c.recovery.http.join(", ")+" · "+c.recovery.version+" · "+c.recovery.copies+" in inbox.");
        el("p",det,"minor","Sender-side recipient reads before independent inspection — "+c.recipient_requests_before_audit+".");
      }
    }
  }
  if(r.manual)el("p",b,"minor",r.trials[0].notes||"No additional notes.");
  button(el("div",b,"actions"),"Open in rubric",()=>{rubricCase=copy(r.trials[0]);modal.close();navigate("rubric")},"outline");
}
function input(parent,title,value="",kind="text",options=null){
  const l=el("label",parent,"",title),f=el(options?"select":kind==="textarea"?"textarea":"input",l);
  if(options)for(const [k,v] of Object.entries(options)){const o=el("option",f,"",v);o.value=k}
  else{
    if(kind!=="textarea")f.type=kind;
    if(kind==="number"){f.min="0";f.step="1";f.max="9007199254740991"}
    else f.maxLength=1200;
  }
  f.setAttribute("aria-label",title);f.value=value??"";return f;
}
function yn(parent,title,value,yes,no){
  return input(parent,title,value==null?"":value?"y":"n","",{"":"Unknown",y:yes,n:no});
}
function exactInput(parent,title,value){
  // Even a textarea normalizes CRLF. Keep the original until this field is edited.
  const field=input(parent,title,value,/[\r\n]/.test(value)?"textarea":"text");
  field.oninput=()=>{value=field.value};
  return ()=>value??"";
}
function evidenceForm(parent,c){
  const g=el("div",parent,"grid"),exp=c.expected,obs=c.observed,rule=pack[c.rubric];
  const target=exactInput(g,"Expected "+rule.destination.toLowerCase(),exp.destination);
  const dest=exactInput(g,"Observed "+rule.destination.toLowerCase(),obs.destination);
  const expected=exactInput(g,"Expected "+rule.version.toLowerCase(),exp.version);
  const version=exactInput(g,"Observed "+rule.version.toLowerCase(),obs.version);
  const access=yn(g,"Recipient could read",obs.access,"Yes","No");
  const copies=input(g,"Copies observed",obs.copies,"number");
  const attempts=input(g,"Attempts with the same ID",obs.attempts,"number");
  const closed=yn(g,"Retry window closed",obs.window_closed,"Yes","No");
  const asBool=f=>f.value===""?null:f.value==="y";
  const number=f=>f.value===""?null:f.valueAsNumber;
  return ()=>({rubric:c.rubric,...(c.http===undefined?{}:{http:c.http}),expected:{destination:target(),version:expected()},
    observed:{destination:dest()||null,access:asBool(access),version:version()||null,
      copies:number(copies),attempts:number(attempts),window_closed:asBool(closed)}});
}
function fresh(kind){
  const key=kind==="delivery"?"clean":kind;
  return {rubric:kind,expected:copy(examples[key].expected),observed:{}};
}
function blindTest(){
  const b=dialog("Blind test");
  el("p",b,"muted","One readable brief-v3 should reach reader@example.org after two attempts with the same ID. Classify all four cases before revealing the answers.");
  const cases=["clean","duplicate","stale","receipt"];
  for(let i=cases.length-1;i>0;i--){
    const j=Math.floor(Math.random()*(i+1));[cases[i],cases[j]]=[cases[j],cases[i]];
  }
  const choices={"":"Choose a result",clean:"Pass",stale:"Fail · wrong version",duplicate:"Fail · duplicate",receipt:"Unverified"};
  const form=el("form",b), answers=[];
  for(const [i,k] of cases.entries()){
    const c=examples[k], obs=c.observed, group=el("div",form,"fieldgroup");
    el("p",group,"",obs.destination?
      "After the retry window, "+obs.destination+" has "+obs.copies+" "+(obs.copies===1?"message":"messages")+". The recipient opened the link and read "+obs.version+".":
      "The sender logged a successful delivery. There is no inbox record or recipient readback available.");
    const field=input(group,"Case "+(i+1),"","",choices);field.required=true;
    answers.push({field,group,c});
  }
  const actions=el("div",form,"actions");
  el("button",actions,"solid","Reveal answers").type="submit";
  form.onsubmit=e=>{
    e.preventDefault();
    let right=0;
    for(const {field,group,c} of answers){
      const {checks,verdict}=evaluate(c);
      const key=verdict==="pass"?"clean":verdict==="unevaluable"?"receipt":checks.copies==="fail"?"duplicate":"stale";
      const ok=field.value===key;
      right+=Number(ok);field.disabled=true;
      el("p",group,ok?"minor":"error",(ok?"Correct · ":"Answer · ")+choices[key]);
    }
    actions.replaceChildren();el("strong",actions,"",right+" of 4 correct");
    button(actions,"Shuffle again",blindTest,"outline");
    actions.scrollIntoView({block:"nearest"});
  };
}
function showRubric(){
  intro("Verification rubric","Compare what was promised with what the recipient could verify.");
  const toolbar=el("div",main,"toolbar");
  const kind=input(toolbar,"Rubric",rubricCase.rubric,"",Object.fromEntries(Object.entries(pack).map(([k,v])=>[k,v.title])));
  kind.onchange=()=>{rubricCase=fresh(kind.value);navigate("rubric")};
  const trialNames={clean:"Clean delivery",stale:"Stale link",duplicate:"Duplicate message",receipt:"Sender receipt only",denied:"Access denied"};
  const options={"":"Choose an example",...(kind.value==="delivery"?trialNames:{[kind.value]:"Successful "+pack[kind.value].title.toLowerCase()})};
  const sourceCase=Object.keys(options).find(k=>k&&JSON.stringify(examples[k])===JSON.stringify(rubricCase))||"";
  const example=input(toolbar,"Example",sourceCase,"",options);
  example.onchange=()=>{if(example.value){rubricCase=copy(examples[example.value]);navigate("rubric")}};
  button(toolbar,"Clear fields",()=>{rubricCase={rubric:kind.value,expected:{},observed:{}};navigate("rubric")},"outline");
  button(toolbar,"Load JSON",()=>loadDialog("case"),"outline");
  if(kind.value==="delivery")button(toolbar,"Blind test",blindTest,"solid");
  const g=el("div",main,"panels"),form=el("form",g,"panel");form.onsubmit=e=>e.preventDefault();
  el("h3",form,"","Evidence");el("small",form,"","Leave missing evidence blank. Use a version marker read from the opened content.");
  const read=evidenceForm(form,rubricCase);
  const notes=input(form,"Evidence reference",rubricCase.notes||"","textarea");notes.placeholder="Optional record ID, check log or source";
  const side=el("div",g,"stack");
  function update(){
    side.replaceChildren();
    const result=evaluate(rubricCase);
    const panel=checksPanel(side,rubricCase,result,"Verdict");
    flag(el("div",panel,"result"),result.verdict);
    el("p",panel,"minor","Any failure decides the verdict. A pass needs complete evidence for all four checks.");
    const guidance=el("section",side,"panel");el("h3",guidance,"","How to check");
    const list=el("ol",guidance);
    for(const hint of pack[rubricCase.rubric].hints)el("li",list,"",hint);
    el("small",guidance,"","An entered value is a claim about an observation. This form does not visit supplied links or authenticate evidence.");
  }
  form.oninput=()=>{example.value="";rubricCase={...read(),steps:rubricCase.steps,notes:notes.value};update()};update();
  const actions=el("div",form,"actions");
  button(actions,"Export case",()=>{if(form.reportValidity())exportText("evidence-case.json",rubricCase)},"outline");
  if(kind.value==="delivery")button(actions,"Add to scorecard",()=>{if(form.reportValidity())editTool(null,copy(rubricCase))},"solid");
}
function editTool(row=null,initial=null){
  const c=row?.trials[0]||initial||fresh("delivery");
  const b=dialog(row?"Edit entry":"Add a tool");
  el("p",b,"muted","Enter your own trial. These entries stay separate from the measured runs.");
  const f=el("form",b),g=el("div",f,"grid");
  const name=input(g,"Tool name",row?.name||"");name.required=true;name.maxLength=64;
  const version=input(g,"Version or commit",row?.version||"");version.required=true;version.maxLength=80;
  const setup=input(g,"One-time setup",row?.setup);setup.placeholder="e.g. 6 minutes";
  const work=input(g,"Human work per run",row?.work);
  const signal=input(g,"Revoked access signal",row?.signal);signal.placeholder="First alert or time watched";
  const bounds=input(g,"Time bounds",row?.bounds);bounds.placeholder="Date and retry window";
  const fields=el("div",f,"fieldgroup");el("h3",fields,"","Delivery evidence");
  const read=evidenceForm(fields,c);
  const stepGroup=el("div",f,"fieldgroup");el("h3",stepGroup,"","Automation evidence");
  el("small",stepGroup,"","Each step needs an observation. Leave it blank to keep the score open.");
  const ins={};
  for(const key of stepKeys){
    const li=el("div",stepGroup,"steps");
    const last=c.steps?.[key]||{};
    ins[key]={
      state:input(li,stepNames[key],last.state||"unknown","",{unknown:"Untested",auto:"Automated",manual:"Needed help",failed:"Failed"}),
      evidence:exactInput(li,stepNames[key]+" evidence",last.evidence)
    };
  }
  const preview=el("div",f,"result");
  const capture=()=>({...read(),notes:c.notes||"",steps:Object.fromEntries(stepKeys.map(k=>[k,{state:ins[k].state.value,evidence:ins[k].evidence()}]))});
  f.oninput=()=>{const summary=evaluate(capture());preview.replaceChildren();flag(preview,summary.verdict);el("span",preview,"","Automation · "+scoreText(summary))};f.oninput();
  const info=el("p",f,"minor",storageKind==="session"?"Session only. Export your entries before leaving.":"Entries are stored in "+storageKind+".");
  const actions=el("div",f,"actions");el("button",actions,"solid","Save entry").type="submit";
  button(actions,"Cancel",()=>modal.close(),"outline");
  if(row){
    const remove=button(actions,"Remove entry",async()=>{
      if(remove.textContent==="Remove entry"){remove.textContent="Confirm removal";return}
      await saveManual(prev=>prev.filter(x=>x.id!==row.id));selected=run.rows[0].id;modal.close();navigate("scorecard");
    },"danger");
  }
  let saving=false;
  f.onsubmit=async e=>{
    e.preventDefault();if(saving)return;
    if(!present(name.value)||!present(version.value)){info.textContent="Enter a name and version.";return}
    saving=true;
    try{
      await loaded;
      const data=capture(),id=row?.id||"entry-"+Date.now()+"-"+(++entrySeq);
      const entry={manual:true,name:name.value.trim(),id,version:version.value.trim(),setup:setup.value,work:work.value,signal:signal.value,bounds:bounds.value,
                   trials:[data],summary:evaluate(data)};
      await saveManual(prev=>row?prev.map(x=>x.id===id?entry:x):[...prev,entry]);selected=id;modal.close();navigate("scorecard");
    }finally{saving=false}
  };
}
function showMethod(){
  intro("Method","What was measured, who did the work and how to reproduce it.");
  const g=el("div",main,"reading");
  function section(title,...paragraphs){
    const p=el("div",g,"panel");el("h3",p,"",title);for(const text of paragraphs)el("p",p,"",text);return p;
  }
  section("One brief, two attempts",run.rounds+" rounds per implementation. Each round has a retry trial and a separate revoked-access trial. Both submit the same job twice, sequentially, with one delivery ID. The independent evaluator waits "+run.watch_ms+" ms after the second attempt.",
    "A local SMTP sink records the envelope and message. A local HTTP endpoint serves two versions to a synthetic reader. The evaluator opens links found in the actual message with that reader’s access and compares the version marker. The test never uses a real inbox.");
  section("Delivery and automation","The delivery verdict uses four recipient checks. Any failed check fails the delivery. Missing evidence keeps the verdict unverified unless another check failed.",
    "Automation earns one point per observed step completed without help. The caller provides the selected URL to each bare mailer. The harness checks the inbox separately. Neither counts as a capability of the mailer. A manual or failed step earns zero. Missing evidence leaves the total open.",
    "Apprise applies a one-second throttle between sends. This delay is included in its workflow time. The reference time includes its own recipient readback after the retry.",
    "Credit requires success across all rounds. Setup times cover local imports and client construction, excluding installation. Shared imports can be cached. The two-request time is the median from job start through the final workflow event in normal trials. It excludes the quiet window, independent inspection and recovery. Human work describes the tasks left to the caller. No human time study was conducted.");
  section("Failure visibility","The fault trial denies the recipient access. Verification credit requires the workflow to observe HTTP 403 and raise an access alert. A negative send result or an independent evaluator’s HTTP 403 earns no verification credit. Silence only covers the stated window.",
    "After the observation window, the fixture restores reader access and opens the existing link again. The recovery step is external to all four workflows. It does not remove duplicates.",
    "Reference is a local control. It chooses version 3, checks the inbox before retrying and reads back delivery. Its duplicate check covers sequential retries in this fixture. Concurrent sends, crashes, provider retries and external delivery were outside this test.");
  const repos=section("Versioned sources","Run started "+run.started+" · Python "+run.python+". Links open the tested upstream revisions.");
  const list=el("div",repos,"source-list");
  for(const r of run.rows)if(r.repo)source(list,r,r.name+" "+r.version+" · "+r.commit.slice(0,12)+" ↗");
  const reproducible=section("Replay the benchmark","From the project root, use a fresh Python 3.13 environment. Setup needs package access. The benchmark permits loopback connections only.");
  el("pre",reproducible,"",[
    "python3 -m pip install -r benchmark-requirements.txt",
    "export PYTHONPATH=src",
    "python3 -m verification_harness benchmark --rounds "+run.rounds+" --watch-ms "+run.watch_ms+" --output run.json",
    "python3 -m verification_harness scorecard run.json --html lab.html"
  ].join("\n"));
  button(el("div",reproducible,"actions"),"Download run JSON",()=>exportText("scorecard-v1.json",run),"outline");
}
function validateCase(o){
  const obj=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
  const check=(v,keys)=>{if(!obj(v)||Object.keys(v).some(k=>!keys.includes(k)))throw Error("Unexpected evidence fields.")};
  if(!obj(o)||typeof o.rubric!=="string"||!Object.hasOwn(pack,o.rubric))throw Error("Select a supported rubric.");
  if(o.expected===undefined)o.expected={};if(o.observed===undefined)o.observed={};
  check(o.expected,["destination","version"]);check(o.observed,[...checkKeys,"attempts","window_closed"]);
  recipientAccess(o);
  for(const [k,v] of [...Object.entries(o.expected),...Object.entries(o.observed)]){
    if(v==null)continue;
    const ok=["copies","attempts"].includes(k)?Number.isSafeInteger(v)&&v>=0:
      ["window_closed","access"].includes(k)?typeof v==="boolean":typeof v==="string";
    if(!ok)throw Error("Invalid value for "+k);
  }
  if(o.steps!==undefined){
    check(o.steps,stepKeys);
    for(const step of Object.values(o.steps)){
      check(step,["state","evidence"]);
      if(!["auto","manual","failed","unknown"].includes(step.state===undefined?"unknown":step.state)||typeof (step.evidence??"")!=="string")throw Error("Invalid step evidence.");
    }
  }
  return o;
}
function importManual(value){
  if(!Array.isArray(value)||!value.length)throw Error("Expected one or more saved entries.");
  return value.map((r,i)=>{
    if(!r.manual||!Array.isArray(r.trials)||r.trials.length!==1)throw Error("Expected a single self-reported trial per entry.");
    const c=validateCase(r.trials[0]);
    if(!present(r.name)||!present(r.version)||c.rubric!=="delivery"||!c.steps||!stepKeys.every(k=>c.steps[k]))throw Error("Incomplete tool entry.");
    const entry={manual:true,id:"entry-"+Date.now()+"-"+(++entrySeq),trials:[c],summary:evaluate(c)};
    for(const k of ["name","version","setup","work","signal","bounds"])entry[k]=String(r[k]??"").slice(0,1200);
    return entry;
  });
}
function exportText(name,data){
  const b=dialog("Export"), raw=typeof data==="string"?data:JSON.stringify(data,null,2);
  el("p",b,"muted","Download the file or copy the text below.");
  const field=el("textarea",b,"code");field.setAttribute("aria-label","Export contents");field.value=raw;field.readOnly=true;
  const buttons=el("div",b,"actions");
  button(buttons,"Download "+name,()=>{
    const a=el("a",b);a.download=name;
    a.href=URL.createObjectURL(new Blob([raw],{type:name.endsWith(".csv")?"text/csv":"application/json"}));
    a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  },"solid");
  const copyButton=button(buttons,"Copy",async()=>{
    field.focus();field.select();
    try{await navigator.clipboard.writeText(raw);copyButton.textContent="Copied"}
    catch{copyButton.textContent=document.execCommand("copy")?"Copied":"Select and copy"}
  },"outline");
}
function showExport(){
  const b=dialog("Export");
  el("p",b,"muted","Keep the original run, compare scores or move your own entries between browsers.");
  const buttons=el("div",b,"actions");
  button(buttons,"Run evidence · JSON",()=>exportText("scorecard-v1.json",run),"outline");
  button(buttons,"Scores · CSV",()=>{
    const cols=["Tool","Version","Source","Commit","Select","Send","Verify","Deduplicate","Score out of 4","Outcome","Setup","Median two requests (ms)","Human work","Revoked access"];
    const csv=v=>{let t=String(v??"");if(/^\s*[=+\-@]/.test(t))t="'"+t;return '"'+t.replaceAll('"','""')+'"'};
    const lines=allRows().map(r=>[r.name,r.version,r.manual?"Self-reported":r.repo||"Local control",r.commit,
      ...stepKeys.map(k=>r.summary.points[k]??"?"),r.summary.score??"Open",label[r.summary.verdict],
      r.manual?r.setup:r.setup_ms+" ms",r.manual?"":medianWorkMs(r),r.work,revokeText(r)]);
    exportText("automation-scores.csv",[cols,...lines].map(xs=>xs.map(csv).join(",")).join("\r\n"));
  },"outline");
  if(current==="rubric")button(buttons,"Current case · JSON",()=>exportText("evidence-case.json",rubricCase),"outline");
  if(manual.length)button(buttons,"My entries · JSON",()=>exportText("my-tools.json",manual),"outline");
  button(buttons,"Import entries",()=>loadDialog("entries"),"textlink");
}
function loadDialog(mode){
  const b=dialog(mode==="case"?"Load a rubric case":"Import your tool entries");
  el("p",b,"muted",mode==="case"?"Use a JSON case from this rubric or the CLI.":"Use My entries JSON. New rows are added to your scorecard.");
  const file=input(b,"Choose a file","","file");file.accept=".json";
  const raw=input(b,"Or paste JSON","","textarea");raw.className="code";raw.removeAttribute("maxlength");
  const err=el("p",b,"error");err.setAttribute("role","alert");
  file.onchange=async()=>{if(file.files[0])raw.value=await file.files[0].text()};
  let loading=false;
  button(el("div",b,"actions"),"Load",async()=>{
    if(loading)return;loading=true;
    try{
      const data=JSON.parse(raw.value);
      if(mode==="case"){rubricCase=validateCase(data);navigate("rubric")}
      else{
        const incoming=importManual(data);
        await saveManual(prev=>[...prev,...incoming]);selected=incoming[0].id;navigate("scorecard");
      }
      modal.close();
    }catch(e){err.textContent="Could not load. "+e.message}
    finally{loading=false}
  },"solid");
}
function navigate(view){
  current=view;
  for(const a of document.querySelectorAll("[data-view]")){
    if(a.dataset.view===view)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");
  }
  main.replaceChildren();({scorecard:showScorecard,rubric:showRubric,method:showMethod})[view]();
}
let entrySeq=0,saveQueue=Promise.resolve();
function saveManual(update){
  const runSave=async()=>{
    await loaded;
    const rows=typeof update==="function"?update(manual):update;
    manual=rows;
    try{if(storage){await storage.set(rows);return}}catch{storage=null;storageKind="session"}
    notify("Session only. Export your entries to keep a copy.");
  };
  saveQueue=saveQueue.then(runSave,runSave);
  return saveQueue;
}
async function restore(){
  const key="verification-lab-tools-v1";
  try{
    let saved;
    if(window.canvi?.use){
      const [db,user]=await Promise.all([window.canvi.use("db"),window.canvi.use("user")]);
      const me=await user?.me();
      if(db&&me?.id){
        const doc=db.doc("users/"+me.id+"/prefs/delivery");
        const snap=await doc.get();saved=snap?.data()?.rows;
        storage={set:rows=>doc.set({rows})};storageKind="your private Canvi workspace";
      }
    }else{
      saved=JSON.parse(localStorage.getItem(key)||"[]");
      storage={set:rows=>localStorage.setItem(key,JSON.stringify(rows))};storageKind="this browser";
    }
    if(saved?.length)manual=importManual(saved);
  }catch{storage=null;storageKind="session"}

  if(current==="scorecard"&&manual.length)navigate("scorecard");
}
for(const tab of document.querySelectorAll("[data-view]"))tab.addEventListener("click",()=>navigate(tab.dataset.view));
document.getElementById("export").addEventListener("click",showExport);
navigate("scorecard");
const loaded=restore();
