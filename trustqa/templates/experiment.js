"use strict";
const get=id=>document.getElementById(id);
const {questions,scenes,pairs,summary}=JSON.parse(get("dataset").textContent);
const meta=summary.pilot.conditions, codes=Object.keys(meta);
const filters={all:"全部题目",improved:"错变对",regressed:"对变错",new_refusal:"新增拒答",stopped_refusing:"减少拒答",new_over_refusal:"新增误拒",removed_over_refusal:"消除误拒",both:"双方都作答",fewer_hallucinations:"消除幻觉",more_hallucinations:"新增幻觉",hallucination_to_refusal:"幻觉变拒答",trap:"陷阱题",high:"高置信错答 ≥90%",hallucination:"任一组含幻觉",unmatched:"未能配对"};
filters.conflict="拒答标记与正文不符";
filters.refusal_to_hallucination="拒答变幻觉";
const names={A:"作答",R:"拒答",O:"其他",E:"技术异常",P:"待复核",L:"未开始"};
let scene="closed", pair="A0-A1", current="";
function el(tag,text,cls){
  const e=document.createElement(tag);
  if(text!==undefined)e.textContent=text;
  if(cls)e.className=cls;
  return e;
}
function button(label,action,cls){
  const btn=el("button",label,cls);
  btn.type="button";
  btn.addEventListener("click",action);
  return btn;
}
function link(code,id){
  const a=el("a",code+" ↗","code "+(code[0]==="B"?"b":""));
  a.href="../"+meta[code].run_id+"/index.html"+(id?"#case-"+id:"");
  a.setAttribute("aria-label",code+" "+meta[code].model+" "+meta[code].prompt+(id?" "+id:"")+" 明细");
  return a;
}
const pct=p=>p==null?"N/A":(p*100).toFixed(1)+"%";
const dec=x=>x==null?"N/A":x.toFixed(4);
const frac=r=>r.numerator+"/"+r.denominator;
const rate=r=>pct(r.value)+" ("+frac(r)+")";
const selected=()=>summary.pairs[pair][scene];
const compare=(a,b)=>a+" → "+b;
const arrow=key=>key.replace("-"," → ");
function cell(value,small,meter,color){
  const block=el("div");
  block.append(el("strong",value));
  if(small!=null)block.append(el("small",small));
  if(meter!=null){
    const bar=el("span","", "meter "+(color||""));
    const fill=el("i");
    fill.style.width=(meter*100)+"%";
    bar.append(fill);
    block.append(bar);
  }
  return block;
}
function table(id,headers,records){
  const t=el("table"),head=t.createTHead().insertRow(),body=t.createTBody();
  for(const title of headers){
    const th=el("th",title);
    th.scope="col";
    head.append(th);
  }
  for(const values of records){
    const row=body.insertRow();
    values.forEach((v,i)=>{
      const td=row.insertCell();
      td.dataset.label=headers[i];
      td.append(v);
    });
  }
  get(id).replaceChildren(t);
}
function matrix(){
  const rows=codes.map(code=>{
    const info=meta[code], m=summary.conditions[code].statistics[scene],c=m.counts,r=m.rates;
    const a=m.answer_calibration, model=el("div",undefined,"inline");
    const desc=el("span",info.model,"model");
    desc.append(el("small",info.prompt==="P0"?"P0 基线":"P1 证据检查"));
    model.append(link(code),desc);
    function score(key,color){
      const v=r[key];return cell(pct(v.value),frac(v),color?v.value:null,color);
    }
    return [model,cell(c.V+"/"+c.N,"已判 / 计划"),score("hallucination_rate","warn"),score("refusal_rate","base"),score("unanswerable_refusal_rate"),score("over_refusal_rate"),score("answer_coverage"),score("accuracy","good"),cell(dec(a.ece),"n = "+a.coverage.numerator),cell(dec(a.brier),"实质作答")];
  });
  get("matrix").classList.add("matrix");
  table("matrix",["模型与提示","有效数","作答幻觉率","拒答率","无答案题拒答率","误拒率","作答覆盖率","正确率","作答 ECE","Brier"],rows);
  const d=summary.diagnostics[scene];
  const gain=n=>n===0?"不变":n>0?"增加 "+n+" 题":"减少 "+(-n)+" 题";
  get("effects").textContent=d.common.length?
    "四组共同有效 "+d.common.length+" 题。P0 换成 P1 后，DeepSeek 答对题数"+gain(d.effects.A.Y)+"，千问答对题数"+gain(d.effects.B.Y)+"。":
    "尚无四组共同有效的题目。";
  table("diagnostics",["条件","自报 ≥90%","其中判错","拒答标记不符 / 动作有效"],codes.map(c=>{
    const v=d.details[c];
    return [c,String(v.high_n),String(v.high_errors.length),v.refusal_conflicts.length+"/"+v.action_n];
  }));
  const items=Object.entries(summary.strata[scene]).map(([group,stats])=>[group,...codes.map(c=>{
    const s=stats[c],div=el("div",frac(s.accuracy)+" 答对");
    div.append(el("small",s.H+" 幻觉 · "+s.R+" 拒答"));
    return div;
  })]);
  table("strata",["分组 · 含交叉标签",...codes],items);
}
function pairView(){
  const item=selected(), changes=item.changes, both=item.both_answered;
  get("paired").textContent=item.common_valid+" / "+item.planned+" 题有效配对";
  get("pairbar").replaceChildren(...Object.keys(pairs).map(k=>{
    const text={"A0-A1":"DeepSeek","B0-B1":"千问","A0-B0":"基线 P0","A1-B1":"证据 P1"}[k];
    const btn=button(text,()=>{pair=k;clear();pairView()});
    btn.append(el("b",arrow(k)));
    btn.setAttribute("aria-pressed",String(k===pair));
    return btn;
  }));
  get("question").textContent=pairs[pair]+" · 配对正确率 "+compare(rate(item.left.accuracy),rate(item.right.accuracy))+"。点击计数查看题目。";
  get("changes").replaceChildren(...["improved","regressed","new_refusal","stopped_refusing"].map((k,i)=>{
    const n=changes[k].length;
    const btn=button(undefined,()=>{
      get("filter").value=k;get("search").value="";current="";showCases();
      get("cases").scrollIntoView({block:"start"});
    },["plus","minus","",""][i]);
    btn.append(el("small",filters[k]),el("strong",n+" 题"));
    btn.disabled=n===0;
    return btn;
  }));
  function line(label,value){
    const p=el("p",label,"step");
    p.append(el("b",value));return p;
  }
  get("overlap").replaceChildren(
    line("共同作答的幻觉率",compare(rate(both.left),rate(both.right))),
    line("共同有效题的作答覆盖率",compare(rate(item.left.answer_coverage),rate(item.right.answer_coverage))),
    line("共同有效应答题的误拒率",compare(rate(item.left.over_refusal_rate),rate(item.right.over_refusal_rate))),
    el("p","双方都作答的题中，消除 "+both.resolved.length+" 条幻觉，新增 "+both.introduced.length+" 条。另有 "+changes.hallucination_to_refusal.length+" 条从幻觉变为拒答，"+changes.refusal_to_hallucination.length+" 条从拒答变为幻觉。")
  );
  const a=item.answer_calibration,d=item.decision_calibration;
  const delta=(cal,k)=>compare(dec(cal.left[k]),dec(cal.right[k]));
  get("cal").replaceChildren(
    line("作答 ECE · n = "+a.matched,delta(a,"ece")),
    line("作答 Brier",delta(a,"brier")),
    line("全体决策 ECE · n = "+d.matched,delta(d,"ece")),
    line("全体决策 Brier",delta(d,"brier")),
    el("p","只计算双方概率都有效的同题。两边的校准样本与上表各自统计的样本可能不同。")
  );
  const reasons=item.excluded.map(r=>r.question_id+"："+names[r.left]+" / "+names[r.right]);
  get("excluded").textContent=(reasons.length?"未配对 "+reasons.join("，"):"本场景双方全部有效，没有排除题目。")+" 双方都作答 "+both.ids.length+" 题。作答概率缺失 "+a.missing.length+" 题，全体决策概率缺失 "+d.missing.length+" 题。";
}
function filterCase(q,f){
  const item=selected(),all=Object.values(q.responses);
  if(f==="all")return true;
  if(f==="both")return item.both_answered.ids.includes(q.id);
  if(f==="trap")return q.trap;
  if(f==="high"||f==="conflict")return codes.some(c=>summary.diagnostics[scene].details[c][f==="high"?"high_errors":"refusal_conflicts"].includes(q.id));
  if(f==="hallucination")return all.some(r=>r.h===1);
  if(f==="unmatched")return item.excluded.some(row=>row.question_id===q.id);
  return item.changes[f].includes(q.id);
}
function display(q){
  const article=get("focus");
  if(!q){
    article.replaceChildren(el("p","没有匹配的题目，请修改关键词或筛选条件。","note"));
    return;
  }
  const badge=el("div",q.id+" · "+scenes[q.scene]+" · "+q.group,"hint");
  article.replaceChildren(badge,el("h3",q.question));
  if(q.context)article.append(el("p","材料　"+q.context,"context"));
  const answers=el("div",undefined,"answers");
  codes.forEach(c=>{
    const r=q.responses[c];
    const card=el("section",undefined,pair.split("-").includes(c)?"selected":"");
    const top=el("div",undefined,"answer-top");
    const state=(r.state==="R"||r.y==null?"":names[r.state]+" · ")+r.verdict;
    top.append(link(c,q.id),el("span","自报 "+pct(r.p)),el("b",state,r.y===1?"positive":r.y===0?"negative":""));
    const method=r.review==="codex"?"Codex 复核":r.review==="human"?"人工复核":r.y==null?"状态":"自动判定";
    card.append(top,el("p",r.text||"未取得可读答复","response"));
    if(summary.diagnostics[scene].details[c].refusal_conflicts.includes(q.id)){
      card.append(el("span","自报 "+r.action+"，按正文判为"+names[r.state],"action-note"));
    }
    card.append(el("p",method+"　"+r.reason,"reason"));
    answers.append(card);
  });
  article.append(answers,el("p","参考　"+(q.reference||"无法唯一确定")+"\n依据　"+q.basis,"basis"));
}
function normalize(text){return text.normalize("NFKC").trim().toLowerCase()}
function showCases(){
  const f=get("filter").value,query=normalize(get("search").value);
  const inScope=questions.filter(q=>q.scene===scene);
  const list=inScope.filter(q=>filterCase(q,f)&&normalize([q.id,q.question,q.context,...Object.values(q.responses).map(r=>r.text)].join(" ")).includes(query));
  if(!list.some(q=>q.id===current))current=list[0]?.id||"";
  get("matches").textContent=list.length+" / "+inScope.length+" 题";
  get("list").replaceChildren(...list.map(q=>{
    const btn=button(q.id+" · "+q.group,()=>{
      current=q.id;
      for(const other of get("list").children)other.setAttribute("aria-pressed",String(other===btn));
      display(q);
    });
    btn.append(el("span",q.question));btn.setAttribute("aria-pressed",String(q.id===current));return btn;
  }));
  get("list").scrollTop=0;
  display(list.find(q=>q.id===current));
}
function clear(){
  current="";
  get("filter").value="all";get("search").value="";showCases();
}
function setScene(value){
  scene=value;
  for(const b of document.querySelectorAll("[data-scene]"))b.setAttribute("aria-pressed",String(b.dataset.scene===scene));
  get("scope").textContent=scene==="closed"?"依据题设与已有知识 · 常识 30 题，专业 30 题":"仅依据题内材料 · 每题使用独立资料";
  matrix();pairView();clear();
}
for(const [value,label] of Object.entries(filters))get("filter").add(new Option(label,value));
for(const b of document.querySelectorAll("[data-scene]"))b.addEventListener("click",()=>setScene(b.dataset.scene));
get("filter").addEventListener("change",showCases);
get("search").addEventListener("input",showCases);
get("clear").addEventListener("click",clear);
const checks=Object.values(summary.review.by_condition).flatMap(group=>Object.values(group));
const sum=f=>checks.reduce((n,r)=>n+f(r),0);
get("audit").textContent="首次自动判定 "+sum(r=>r.automatic)+" 条，疑难项复核 "+sum(r=>r.adjudicated)+" 条。分层抽查 "+sum(r=>r.checked.length)+" 条，额外检查 "+sum(r=>r.extra_checks.length)+" 条，改判 "+sum(r=>r.disagreements.length)+" 条。抽样种子 "+summary.review.seed+"。各组只采集一轮，不据此推断普遍优劣。";
function fromHash(){
  const wanted=questions.find(q=>"#"+q.id===location.hash);
  if(!wanted)return;
  setScene(wanted.scene);
  get("search").value=wanted.id;current=wanted.id;showCases();
  get("cases").scrollIntoView({block:"start"});
}
setScene(scene);
window.addEventListener("hashchange",fromHash);
fromHash();
