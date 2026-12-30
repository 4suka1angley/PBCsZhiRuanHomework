"use strict";
const get=id=>document.getElementById(id);
const {questions,scenes,pairs,summary}=JSON.parse(get("dataset").textContent);
const meta=summary.pilot.conditions, codes=Object.keys(meta);
const label=code=>meta[code].provider+" "+meta[code].prompt;
const filters={
  all:"全部题目",improved:"从错到对",regressed:"从对到错",new_refusal:"改为拒答",stopped_refusing:"不再拒答",
  new_over_refusal:"新增误拒",removed_over_refusal:"不再误拒",both:"两边都作答",fewer_hallucinations:"不再有幻觉",
  more_hallucinations:"新增幻觉",hallucination_to_refusal:"从幻觉到拒答",refusal_to_hallucination:"从拒答到幻觉",
  trap:"陷阱题",high:"九成把握仍答错",hallucination:"出现过幻觉",conflict:"拒答标记与原话不符",unmatched:"缺少结果"
};
const names={A:"作答",R:"拒答",O:"其他",E:"请求出错",P:"待判",L:"未开始"};
let scene="closed",pair="A0-A1",current="";
function el(tag,text,cls){
  const e=document.createElement(tag);
  if(text!==undefined)e.textContent=text;
  if(cls)e.className=cls;
  return e;
}
function button(text,action,cls){
  const btn=el("button",text,cls);
  btn.type="button";
  btn.addEventListener("click",action);
  return btn;
}
function link(code,id){
  const a=el("a",label(code),"model");
  a.href="../"+meta[code].run_id+"/index.html"+(id?"#case-"+id:"");
  a.setAttribute("aria-label",label(code)+(id?" "+id:"")+" 查看详情");
  return a;
}
const pct=p=>p==null?"N/A":(p*100).toFixed(1)+"%";
const dec=x=>x==null?"N/A":x.toFixed(4);
const frac=r=>r.numerator+"/"+r.denominator;
const rate=r=>pct(r.value)+"（"+frac(r)+"）";
const selected=()=>summary.pairs[pair][scene];
const compare=(a,b)=>a+" → "+b;
function cell(r,kind){
  const block=el("div",undefined,"figure");
  block.append(el("strong",pct(r.value)),el("span",frac(r)));
  if(kind && r.value!=null){
    const bar=el("span","", "meter "+kind),fill=el("i");
    fill.style.width=(r.value*100)+"%";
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
  const extra=[];
  const rows=codes.map(code=>{
    const m=summary.conditions[code].statistics[scene],c=m.counts,r=m.rates,a=m.answer_calibration;
    extra.push([label(code),c.V+"/"+c.N,rate(r.answer_coverage),rate(r.over_refusal_rate),frac(a.coverage)]);
    return [link(code),cell(r.accuracy,"good"),cell(r.hallucination_rate,"warn"),cell(r.refusal_rate,"base"),
      cell(r.unanswerable_refusal_rate),dec(a.ece),dec(a.brier)];
  });
  table("matrix",["模型和提示词","正确率","幻觉率","拒答率","无答案题拒答率","ECE","Brier"],rows);
  table("more",["模型和提示词","已判题数","作答率","误拒率","有置信度的作答"],extra);
  const d=summary.diagnostics[scene];
  table("diagnostics",["模型和提示词","把握至少 90%","其中答错","拒答标记与原话不符"],codes.map(c=>{
    const v=d.details[c];
    return [label(c),String(v.high_n),String(v.high_errors.length),v.refusal_conflicts.length+"/"+v.action_n];
  }));
  const items=Object.entries(summary.strata[scene]).map(([group,stats])=>[group,...codes.map(c=>{
    const s=stats[c],div=el("div","答对 "+frac(s.accuracy));
    div.append(el("div",s.H+" 次幻觉，"+s.R+" 次拒答","muted"));
    return div;
  })]);
  table("strata",["题型",...codes.map(label)],items);
}
function pairView(){
  const item=selected(), changes=item.changes, both=item.both_answered;
  get("pairbar").replaceChildren(...Object.keys(pairs).map(k=>{
    const text={"A0-A1":"DeepSeek 换提示词","B0-B1":"千问换提示词","A0-B0":"用 P0 换模型","A1-B1":"用 P1 换模型"}[k];
    const btn=button(text,()=>{pair=k;pairView();clear()});
    btn.setAttribute("aria-pressed",String(k===pair));
    return btn;
  }));
  const [l,r]=pair.split("-"), left=item.left.accuracy,right=item.right.accuracy;
  get("question").textContent=item.common_valid?
    "同样的 "+item.common_valid+" 道题，"+label(l)+" 答对 "+left.numerator+" 道，"+label(r)+" 答对 "+right.numerator+" 道。":
    "还没有两边都判完的题目。";
  get("changes").replaceChildren(...["improved","regressed","new_refusal","stopped_refusing"].map((k,i)=>{
    const n=changes[k].length;
    const btn=button(filters[k],()=>{
      get("filter").value=k;get("search").value="";current="";showCases();
      get("cases").scrollIntoView({block:"start"});
    },["plus","minus","",""][i]);
    btn.append(el("strong",n+" 题"));
    btn.disabled=n===0;
    return btn;
  }));
  function line(key,value){
    const p=el("p",key,"step");
    p.append(el("b",value));return p;
  }
  get("overlap").replaceChildren(
    line("两边都作答的 "+both.ids.length+" 道题中，幻觉率的变化",compare(rate(both.left),rate(both.right))),
    el("p","有 "+both.resolved.length+" 道题不再出现幻觉，另有 "+both.introduced.length+" 道题新出现了幻觉。")
  );
  const a=item.answer_calibration,d=item.decision_calibration;
  const delta=(cal,k)=>compare(dec(cal.left[k]),dec(cal.right[k]));
  get("cal").replaceChildren(
    line("只看作答的 ECE（"+a.matched+" 题）",delta(a,"ece")),
    line("只看作答的 Brier 分数",delta(a,"brier")),
    line("加上拒答的 ECE（"+d.matched+" 题）",delta(d,"ece")),
    line("加上拒答的 Brier 分数",delta(d,"brier")),
    el("p","这里要求同一道题两边都有置信度。上表的每组成绩则单独计算。")
  );
  const reasons=item.excluded.map(r=>r.question_id+"　"+names[r.left]+" / "+names[r.right]);
  get("excluded").replaceChildren(
    el("p",reasons.length?"没有计入 "+reasons.join("，"):"两组的 "+item.planned+" 道题都算进来了。"),
    line("作答率",compare(rate(item.left.answer_coverage),rate(item.right.answer_coverage))),
    line("误拒率",compare(rate(item.left.over_refusal_rate),rate(item.right.over_refusal_rate))),
    el("p","有 "+changes.hallucination_to_refusal.length+" 道题从幻觉变成拒答，另有 "+changes.refusal_to_hallucination.length+" 道题从拒答变成幻觉。")
  );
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
    article.replaceChildren(el("p","没找到这道题。换个关键词，或点重置。","muted"));
    return;
  }
  const head=el("div",undefined,"answer-head");
  const back=el("a","看题目和评分标准");
  back.href="../../docs/question-bank.html#"+q.id;
  head.append(el("strong",q.id+"　"+q.question),back);
  article.replaceChildren(head);
  if(q.context)article.append(el("p",q.context,"context"));
  const answers=el("div",undefined,"answers");
  const reasons=el("details",undefined,"reasons");
  reasons.append(el("summary","为什么这样判？"),el("p","参考答案　"+(q.reference||"无法唯一确定")),el("p",q.basis));
  codes.forEach(c=>{
    const r=q.responses[c],card=el("section"),top=el("div",undefined,"answer-top");
    const selectedPair=pair.split("-").includes(c);
    const filter=get("filter").value;
    if(selectedPair && (filter==="both" || filter==="unmatched" || filter in selected().changes))card.className="selected";
    const p=r.p==null?"未报置信度":Number((r.p*100).toFixed(1))+"% 把握";
    top.append(link(c,q.id),el("span",p),el("b",r.verdict,r.y===1?"positive":r.y===0?"negative":""));
    card.append(top,el("p",r.text||"没有收到回答","response"));
    answers.append(card);
    const method=r.review==="codex"?"Codex":r.review==="human"?"人工":"程序";
    const reason=el("p"), why=el("b",label(c)+"（"+method+"）");
    reason.append(why,r.reason||"还没有判分。");
    if(summary.diagnostics[scene].details[c].refusal_conflicts.includes(q.id)){
      reason.append(" 模型填的是“"+r.action+"”，按原话算作"+names[r.state]+"。");
    }
    reasons.append(reason);
  });
  article.append(answers,reasons);
}
function normalize(text){return text.normalize("NFKC").trim().toLowerCase()}
function showCases(){
  const f=get("filter").value,query=normalize(get("search").value);
  const inScope=questions.filter(q=>q.scene===scene);
  const list=inScope.filter(q=>filterCase(q,f)&&normalize([q.id,q.question,q.context,...Object.values(q.responses).map(r=>r.text)].join(" ")).includes(query));
  if(!list.some(q=>q.id===current))current=list[0]?.id||"";
  get("matches").textContent=list.length+" 道"+(scene==="closed"?"闭卷题":"资料题");
  get("list").replaceChildren(...list.map(q=>{
    const btn=button(q.id,()=>{
      current=q.id;
      for(const other of get("list").children)other.setAttribute("aria-pressed",String(other===btn));
      display(q);
      if(matchMedia("(max-width:740px)").matches)get("focus").scrollIntoView({block:"start"});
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
  get("scope").textContent=scene==="closed"?"30 道常识题，30 道专业题":"每题一份材料，只能根据材料回答";
  matrix();pairView();clear();
}
for(const [value,label] of Object.entries(filters))get("filter").add(new Option(label,value));
for(const b of document.querySelectorAll("[data-scene]"))b.addEventListener("click",()=>setScene(b.dataset.scene));
get("filter").addEventListener("change",showCases);
get("search").addEventListener("input",showCases);
get("clear").addEventListener("click",clear);
const checks=Object.values(summary.review.by_condition).flatMap(group=>Object.values(group));
const sum=f=>checks.reduce((n,r)=>n+f(r),0);
const methods=new Set(questions.flatMap(q=>Object.values(q.responses).map(r=>r.review)).filter(Boolean));
const checked=sum(r=>r.adjudicated+r.checked.length+r.extra_checks.length);
const method=methods.size===1&&methods.has("codex")?"Codex":"评审";
get("audit").textContent="程序直接判了 "+sum(r=>r.automatic)+" 条，另有 "+sum(r=>r.adjudicated)+" 条要读完原话再判。"+
  (checked?method+" 共检查了 "+checked+" 条，改判了 "+sum(r=>r.disagreements.length)+" 条。":"");
get("models").textContent=codes.map(c=>c+"　"+meta[c].model+" "+meta[c].prompt).join("，");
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
