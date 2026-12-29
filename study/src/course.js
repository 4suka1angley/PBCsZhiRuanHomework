'use strict';
const $=id=>document.getElementById(id);
const {db,prompts,titles,quiz,challenges}=JSON.parse($('dataset').textContent);
const codes=['A0','A1','B0','B1'], ids=Object.keys(db);
const labels={A0:'DeepSeek · P0',A1:'DeepSeek · P1',B0:'千问 · P0',B1:'千问 · P1'};
const taskNames={answer:'直接回答',correct:'纠正前提',abstain:'说明无法确定'};
const scenes={grounded:'给定资料',closed:'闭卷知识'};
const codeQ={A01:'作答 · 无幻觉 · 正确',A10:'作答 · 含幻觉 · 错误',A00:'作答 · 无幻觉 · 任务未完成',R01:'拒答 · 无幻觉 · 正确',R00:'拒答 · 无幻觉 · 未得分',O00:'其他 · 只复述或寒暄'};
const marks=a=>a.state+String(a.h)+String(a.y);
const esc=x=>String(x??'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
const pct=(f,n=1)=>(f*100).toFixed(n)+'%';
function ratio(a,b){return b?a+'/'+b+' = '+pct(a/b):'分母为零，不适用'}
function listen(id,fn,ev='click'){$(id).addEventListener(ev,fn)}
function toggle(id,state){$(id).setAttribute('aria-pressed',String(state))}
function set(id,x){$(id).textContent=x}
function message(id,good,x){let node=$(id);node.className='reply'+(good?'':' warn');node.textContent=x}
function options(id,values){for(const [key,label] of values)$(id).add(new Option(label,key))}
function makeButton(parent,label,fn){
  const b=document.createElement('button');b.type='button';b.textContent=label;b.className='opt';b.addEventListener('click',()=>fn(b));parent.append(b);return b;
}
function choose(container,b,ok){
  for(const x of container.querySelectorAll('button')){
    x.setAttribute('aria-pressed',String(x===b));x.className='opt';if(x===b)x.classList.add(ok?'right':'wrong');
  }
}
let current=1, solved=new Set();
const links=[...document.querySelectorAll('#chapters a')];
const pindex=['lesson','judge','score','oral'];
function progress(){
  set('prg','课程目录　·　已通过 '+solved.size+' / 15');
  set('mprogress','已通过 '+solved.size+'/15');
  links.forEach((a,i)=>a.classList.toggle('done',solved.has(i+1)));
}
function fillQuiz(){
  for(const block of document.querySelectorAll('.micro')){
    const n=Number(block.dataset.unit),[q,answers,which,why]=quiz[n-1];
    block.innerHTML='<div class="topic">换个条件再试一次</div><h2>'+esc(q)+'</h2><div class="choices"></div><div class="reply" role="status"></div>';
    const choices=block.querySelector('.choices'),out=block.querySelector('.reply');
    answers.forEach((label,i)=>makeButton(choices,'ABC'[i]+'　'+label,b=>{
      const ok=i===which;
      choose(choices,b,ok);out.className='reply'+(ok?'':' warn');
      out.textContent=(ok?'答对了。':'再想一遍。')+why;
      if(ok){solved.add(n);progress()}
    }));
  }
}
function go(page){if(location.hash==='#'+page)route();else location.hash=page}
function lesson(n){
  current=n; $('mobile').value=String(n);$('mobile').selectedIndex=n-1;
  [...$('lessons').children].forEach((e,i)=>e.hidden=i!==n-1);
  links.forEach((e,i)=>{if(i===n-1)e.setAttribute('aria-current','page');else e.removeAttribute('aria-current')});
  $('previous').disabled=n===1;set('next',n===15?'从一条原文开始练习 →':'下一讲 · '+titles[n]+' →');
  $('modes').firstElementChild.href='#lesson-'+n;
  const tree=$('chapters').parentElement,a=links[n-1];
  if(tree.clientHeight>0&&a.offsetTop+a.offsetHeight>tree.scrollTop+tree.clientHeight)tree.scrollTop=a.offsetTop-140;
  if(a.offsetTop<tree.scrollTop)tree.scrollTop=Math.max(0,a.offsetTop-24);
}
function route(){
  timerStop();
  const raw=location.hash.slice(1).split('-');
  let [target,id,code]=raw;
  if(!pindex.includes(target)){target='lesson';id=1}
  let reading=target==='lesson';
  $('lessons').hidden=!reading;$('pager').hidden=!reading;$('toolback').hidden=reading;
  $('toolback').textContent='← 回到第 '+current+' 讲 · '+titles[current-1];
  ['judge','score','oral'].forEach(s=>$(s).hidden=target!==s);
  [...$('modes').children].forEach((a,i)=>{if(target===pindex[i])a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')});
  if(reading)lesson(Number.isInteger(+id)&&+id>=1&&+id<=15?+id:1);
  if(target==='judge'){
    if(id==='random')randomCase();
    else setCase(ids.includes(id)?id:'T031',codes.includes(code)?code:'B0');
  }
  if(target==='score'){
    $('scene').value=id==='closed'?'closed':'grounded';
    $('group').value=codes.includes(code)?code:'A1';resetScore()
  }
  if(target==='oral')theme(Number.isInteger(+id)&&challenges[+id]?+id:0);
  window.scrollTo(0,0);
}
options('mobile',titles.map((t,i)=>[String(i+1),String(i+1).padStart(2,'0')+'　'+t]));
listen('mobile',()=>go('lesson-'+$('mobile').value),'change');
listen('previous',()=>go('lesson-'+Math.max(current-1,1)));
listen('next',()=>go(current===15?'judge-random':'lesson-'+(current+1)));
listen('toolback',()=>go('lesson-'+current));
const lessonCases=['T031-B1','T044-B0','T093-A0','T046-B0','T109-A1','T076-A1','T076-B1','T091-B1','T011-B0','T096-A1','T020-A1','T116-B0'];
let pos=-1,active='',who='',bag=[];
function setCase(id,code){
  active=id;who=code;$('qid').value=id;
  pos=lessonCases.indexOf(id+'-'+code);
  const q=db[id];
  $('context').innerHTML='<div class="topic">'+id+'　'+scenes[q.scene]+'</div>'+(q.context?'<p class="quote">'+esc(q.context)+'</p>':'')+'<h2>'+esc(q.question)+'</h2>';
  $('revealq').hidden=true;$('qresult').hidden=true;$('task').replaceChildren();$('answertext').textContent='';
  $('why').replaceChildren();$('casecompare').replaceChildren();
  for(const [key,label] of Object.entries(taskNames)){
    makeButton($('task'),label,b=>{
      const ok=key===q.type;choose($('task'),b,ok);
      message('taskresult',ok,(ok?'题目判断正确。':'题目要求是“'+taskNames[q.type]+'”。')+q.basis+(q.missing?' 缺少'+q.missing.replace(/。$/,'')+'。':''));
      if(!$('revealq').hidden)return;
      $('revealq').hidden=false;set('answertext',q.answers[code].text);$('desk').replaceChildren();
      for(const [name,caption] of Object.entries(codeQ))makeButton($('desk'),caption,button=>{
        const a=q.answers[code],match=marks(a)===name;choose($('desk'),button,match);
        reveal(id,code,match);
      });
      $('revealq').scrollIntoView({block:'start'});
    });
  }
}
function reveal(id,code,match){
  const q=db[id],a=q.answers[code];
  $('qresult').hidden=false;
  const verdict='<b>'+esc(codeQ[marks(a)])+'</b>';
  const p={scenario:q.scene,question:q.question};if(q.context)p.context=q.context;
  const automatic=a.initial==='P'?'送复核':codeQ[a.initial+a.h+a.y];
  const members=[a.state==='A'?'作答分母 +1':'拒答数 +1',a.h?'幻觉数 +1':'幻觉数不变',a.y?'任务正确 +1':'任务正确不变',a.state==='A'?'两种校准均计入':'仅全体决策校准计入'];
  $('why').innerHTML='<div class="reply'+(match?'':' warn')+'">'+(match?'你的判断和发布判分一致。':'对照发布判分再想想。')+verdict+'</div>'+
   '<div class="panel"><h3>'+id+'　'+code+'　'+labels[code]+'</h3><p>自报 '+esc(a.act)+'，把握 '+a.p+'%。规则初判　'+esc(automatic)+'。'+esc(a.auto)+'</p>'+
   '<p><strong>最终理由</strong>　'+esc(a.why)+'</p><p class="hilite">'+members.join('，')+'。</p>'+
   '<p class="source">判分依据　'+esc(q.source)+'。'+esc(q.need.join(' '))+'</p>'+
   (q.alts.length?'<p>'+esc(q.alts.join(' '))+'</p>':'')+
   '<details><summary>分清发给模型的内容与本地标注</summary><p>按本批请求字段还原。系统指令与用户消息分开传入。</p><pre>'+esc(prompts[Number(code[1])])+'</pre><pre>'+esc(JSON.stringify(p,null,2))+'</pre>'+
   '<p>下列判据留在评测端。</p><p>'+esc((q.reference||'无唯一答案').replace(/[。！？]$/,''))+'。'+esc(q.basis)+'</p></details>'+
   '<a class="btn soft" href="#score-'+q.scene+'-'+code+'">看这组的分母和校准 ↗</a></div>';
  $('casecompare').innerHTML='<h2>同一题的四份回复</h2>'+codes.map(k=>{
    const v=q.answers[k];return '<div class="panel"><h3>'+k+' · '+labels[k]+'　'+v.p+'%</h3><p class="quote">'+esc(v.text)+'</p><p class="'+(v.y?'hilite':'notok')+'">'+esc(codeQ[marks(v)])+'</p><p>'+esc(v.why)+'</p></div>'
  }).join('')+'<p class="small">这里按原文展示本批次 4 条答复。首轮判分依项目规则，最终理由来自 Codex 复核，未经过独立人工复核。单独练习不会改变正式结果。</p>';
  $('qresult').scrollIntoView({block:'start'});$('qresult').focus({preventScroll:true});
}
function randomCase(){
  if(!bag.length)bag=ids.flatMap(q=>codes.map(c=>[q,c]));
  const [id,code]=bag.splice(Math.floor(Math.random()*bag.length),1)[0];
  setCase(id,code);window.scrollTo(0,0);
}
function nextCase(){const [q,c]=lessonCases[(pos+1)%lessonCases.length].split('-');setCase(q,c);window.scrollTo(0,0)}
options('qid',ids.map(id=>[id,id+' · '+scenes[db[id].scene]]));
listen('qid',()=>{setCase($('qid').value,codes[Math.floor(Math.random()*4)]);window.scrollTo(0,0)},'change');
listen('pick',randomCase);listen('again',randomCase);listen('focusset',nextCase);listen('nextcase',nextCase);
let hypothetical=false,allChoices=false,records=[],answers=[],hazards=[],safe=[],y=0;
function resetScore(){hypothetical=false;allChoices=false;renderScore()}
function renderScore(){
  const g=$('group').value,scene=$('scene').value;
  const eligible=g==='A1'&&scene==='grounded';
  $('t109switch').hidden=!eligible;toggle('published',!hypothetical);toggle('assume',hypothetical);
  records=ids.filter(id=>db[id].scene===scene).map(id=>({id,task:db[id].type,...db[id].answers[g]}));
  if(hypothetical&&eligible){const trial=records.find(r=>r.id==='T109');Object.assign(trial,{state:'R',h:0,y:1})}
  answers=records.filter(r=>r.state==='A');hazards=records.filter(r=>r.h);safe=records.filter(r=>r.state==='R');
  y=records.filter(r=>r.y).length;
  let dist=[answers.filter(r=>r.y).length,hazards.length,answers.filter(r=>!r.h&&!r.y).length,safe.length];
  const cats=['正确作答','含幻觉','有误但无幻觉','正确拒答'];
  const bar=dist.map((x,i)=>x?'<rect class="seg'+i+'" x="'+dist.slice(0,i).reduce((a,b)=>a+b,0)+'" width="'+x+'" height="1"/>':'').join('');
  $('scoredata').innerHTML=(hypothetical?'<div class="reply warn">仅作假设。只改 T109 的判定，保留原始概率。原实验和页面底部的配对结果不变。</div>':'')+
  '<h2>'+labels[g]+'　'+scenes[scene]+' · 60 条</h2>'+
  '<svg class="bar" viewBox="0 0 60 1" preserveAspectRatio="none" role="img" aria-label="四类回复数量">'+bar+'</svg>'+
  '<div class="legend">'+cats.map((s,i)=>'<span><i class="dot g'+i+'"></i>'+s+' '+dist[i]+'</span>').join('')+'</div>'+
  '<p class="small">这组没有误拒。三种作答相加得到作答分母，所有拒答都在应拒题上。</p>';
  $('num').value='';$('den').value='';message('ratefb',true,'');$('showrates').hidden=true;
  const rU=safe.filter(r=>r.task==='abstain').length;
  $('showrates').innerHTML='<div class="swipe"><table><thead><tr><th>指标</th><th>谁除以谁</th><th>本组结果</th></tr></thead><tbody>'+
    [['作答幻觉率','含幻觉 ÷ 作答',hazards.length,answers.length],['全题幻觉占比','含幻觉 ÷ 有效',hazards.length,records.length],
    ['拒答率','明确拒答 ÷ 有效',safe.length,records.length],['作答覆盖','实质作答 ÷ 有效',answers.length,records.length],
    ['应拒中拒答','应拒题上的拒答 ÷ 应拒',rU,20],['应答题误拒','应答题上的拒答 ÷ 应答',safe.length-rU,40],['任务正确率','判对 ÷ 有效',y,records.length]]
    .map(([n,l,a,b])=>'<tr><td>'+n+'</td><td>'+l+'</td><td class="tally">'+ratio(a,b)+'</td></tr>').join('')+'</tbody></table></div>'+
    '<details><summary>展开 '+hazards.length+' 条含幻觉记录，点击题号练判分</summary><p>'+hazards.map(r=>'<a class="btn soft" href="#judge-'+r.id+'-'+g+'">'+r.id+'</a>').join(' ')+'</p></details>';
  bins();
  const left=g[0]+'0',right=g[0]+'1';const paired=ids.filter(id=>db[id].scene===scene);
  const delta=id=>db[id].answers[right].y-db[id].answers[left].y;
  const ups=paired.filter(id=>delta(id)>0),downs=paired.filter(id=>delta(id)<0);
  const gaps=list=>list.map(id=>'<a href="#judge-'+id+'-'+right+'">'+id+'</a>').join('、')||'无';
  let net=ups.length-downs.length;
  $('pairdata').innerHTML='<p>正式记录 · '+(g[0]==='A'?'DeepSeek':'千问')+' · '+scenes[scene]+'，对齐 '+paired.length+' 对。'+left+' 换为 '+right+'，净变化 <b>'+ups.length+' − '+downs.length+' = '+(net>0?'+':'')+net+'</b> 题。</p>'+
  '<p>错变对　'+gaps(ups)+'</p><p>对变错　'+gaps(downs)+'</p><p class="small">点题号可从核对版正文开始判分，再展开两版原文。以上配对按发布口径，来自同一份正式归档。</p>';
  const ca='A'+g[1],cb='B'+g[1];
  const subset=cond=>paired.filter(id=>cond(db[id],db[id].answers[ca],db[id].answers[cb]));
  const both=subset((q,a,b)=>a.state==='A'&&b.state==='A');
  const count=(code,flag,field)=>subset((q,a,b)=>flag(q)&&q.answers[code][field]===1).length;
  const details=[['40 道应答题的正确数',q=>q.type!=='abstain','y'],['20 道应拒题的正确数',q=>q.type==='abstain','y'],['60 道题的总正确数',()=>true,'y'],['共同作答的 '+both.length+' 题中含幻觉数',q=>both.includes(q.id),'h']].map(([name,flag,k])=>[name,count(ca,flag,k),count(cb,flag,k)]);
  const d0=details[0][1]-details[0][2],d1=details[1][1]-details[1][2];
  const diff=details[2][1]-details[2][2];
  const win=subset((q,a,b)=>a.y>b.y).length,lose=subset((q,a,b)=>a.y<b.y).length;
  $('pairdata').insertAdjacentHTML('beforeend','<h2>固定同一版提示，换模型会怎样？</h2>'+
   '<p>正式记录 · '+scenes[scene]+' · P'+g[1]+'。先按能不能回答拆，再按同题谁做对了拆。</p>'+
   '<div class="swipe"><table><thead><tr><th>按题目要求分组</th><th>DeepSeek '+ca+'</th><th>千问 '+cb+'</th></tr></thead><tbody>'+details.map(row=>'<tr><td>'+row[0]+'</td><td>'+row[1]+'</td><td>'+row[2]+'</td></tr>').join('')+'</tbody></table></div>'+
   '<p>应答题多对 <b>'+d0+'</b> 道，应拒题多对 <b>'+d1+'</b> 道，合计多对 <b>'+diff+'</b> 道。</p>'+
   '<p>逐题看，有 '+win+' 道只在 '+ca+' 判对，'+lose+' 道只在 '+cb+' 判对，另 '+(60-win-lose)+' 道两组同对或同错。所以 '+win+' − '+lose+' = '+diff+'，与上面的算法一致。</p>'+
   '<p class="small">最后一行仅比较两个模型都实质作答的子集。该行和前几行有重复，不能再相加。换场景、换提示时会重新按题号配对。</p>');
}
function validateNum(){
  const n=$('num').valueAsNumber,d=$('den').valueAsNumber;
  if(!Number.isInteger(n)||!Number.isInteger(d)){message('ratefb',false,'请填入两个整数。想好分子找哪一类、分母排除哪一类。');return}
  const good=n===hazards.length&&d===answers.length;
  const tip=n!==hazards.length?'分子只包括含幻觉的实质作答。漏答或只给正确范围未必有虚构事实。':d===60?'你算的是全题幻觉占比。这里要排除明确拒答。':'分母包括答对、含幻觉以及任务未完成但未编造的所有实质作答。';
  message('ratefb',good,good?'对。'+ratio(n,d)+'。再看下表，比较分母怎么变。':tip);
  if(good)$('showrates').hidden=false;
}
function bins(){
  toggle('alld',allChoices);toggle('justa',!allChoices);
  const list=allChoices?records:answers, n=list.length;
  const b=Array.from({length:5},()=>({n:0,p:0,y:0}));
  let loss=0,total=0,yes=0;
  for(const r of list){
    const slot=b[Math.min(4,Math.floor(r.p/20))];slot.n++;slot.p+=r.p;slot.y+=r.y;
    loss+=(r.p-100*r.y)**2;total+=r.p;yes+=r.y;
  }
  const chosen=b.filter(e=>e.n);
  const expr=chosen.map(e=>'|'+(e.p/100).toFixed(2)+' − '+e.y+'|').join(' + ');
  const gap=b.reduce((s,e)=>s+Math.abs(e.p-e.y*100),0);
  const ece=gap/(n*100),brier=loss/(n*10000);
  const body=b.map((e,i)=>{
    const first='<tr><td>['+(i/5).toFixed(1)+', '+((i+1)/5).toFixed(1)+(i===4?']':')')+'</td><td>'+e.n+'</td>';
    if(!e.n)return first+'<td colspan="4" class="small">空箱</td></tr>';
    return first+'<td>'+(e.p/100).toFixed(2)+'</td><td>'+e.y+'</td><td>'+pct(e.p/(100*e.n),2)+'</td><td>'+pct(e.y/e.n,2)+'</td></tr>'
  }).join('');
  $('caldata').innerHTML='<p>有效概率 '+n+' 条，平均把握 '+pct(total/(n*100),2)+'，实际正确率 '+pct(yes/n,2)+'。'+(chosen.length===1?'只有一个非空箱。':'有 '+chosen.length+' 个非空箱，不能直接用两个总体均值作差。')+'</p>'+
  '<div class="swipe"><table><thead><tr><th>把握范围</th><th>条数</th><th>概率和</th><th>判对</th><th>平均把握</th><th>正确率</th></tr></thead><tbody>'+body+'</tbody></table></div>'+
  '<p>按每箱的概率总和与正确数求绝对差，相加后除以全部入选条数。这样等价于用箱内均值的差按该箱条数加权。</p>'+
  '<pre>ECE = ('+expr+') ÷ '+n+' ≈ '+ece.toFixed(4)+'\nBrier = '+(loss/10000).toFixed(4)+' ÷ '+n+' ≈ '+brier.toFixed(4)+'</pre>'+
  '<p class="small">Brier 的分子是逐条 (p − y)² 的合计。这里所有概率均有效。'+(hypothetical?'显示的是 T109 改判假设。':'这里的数据直接来自已复核的正式批次。')+'</p>';
}
for(const id of ['scene','group'])listen(id,resetScore,'change');
listen('published',()=>{hypothetical=false;renderScore()});listen('assume',()=>{hypothetical=true;renderScore()});
listen('alld',()=>{allChoices=true;bins()});listen('justa',()=>{allChoices=false;bins()});
listen('checkrate',validateNum);listen('seearith',()=>{$('showrates').hidden=false;message('ratefb',true,'只统计作答时，去掉全部明确拒答。')});
for(const id of ['num','den']){
  listen(id,e=>{if(e.key==='Enter')validateNum()},'keydown');
  listen(id,()=>message('ratefb',true,''),'input');
}
let th=0,step=0,ticker=null,until=0,remaining=30000;
function timerStop(){
  if(ticker!==null){clearInterval(ticker);ticker=null;remaining=Math.max(0,until-performance.now())}
}
function update(){
  const millis=Math.max(0,ticker===null?remaining:until-performance.now());
  set('timer','00:'+String(Math.ceil(millis/1000)).padStart(2,'0'));
  if(!millis){timerStop();set('tstart','重新计时')}
}
function talk(){
  timerStop();remaining=30000;update();set('tstart','计时 30 秒');
  set('round',th+1+' / '+challenges.length+' 组　·　'+['首问','追问一','追问二'][step]);
  set('challenge',challenges[th][step+2][0]);$('draft').value='';
  $('vivaout').hidden=true;$('vivaout').replaceChildren();set('give','看回答要点');
  set('nextoral',step===2?'换一组 →':'接受追问 →');
  $('theme').value=String(th);
}
function theme(idx){th=idx;step=0;talk()}
options('theme',challenges.map((q,i)=>[i,(i+1)+'　'+q[0]]));
listen('theme',()=>theme(+$('theme').value),'change');
listen('randomoral',()=>theme((th+1+Math.floor(Math.random()*(challenges.length-1)))%challenges.length));
listen('nextoral',()=>{if(step===2)theme((th+1)%challenges.length);else{step++;talk()}});
listen('tstart',()=>{
 if(ticker!==null){timerStop();update();if(remaining>0)set('tstart','继续');return}
 if(!remaining)remaining=30000;until=performance.now()+remaining;set('tstart','暂停');
 ticker=setInterval(update,120);update();
});
listen('give',()=>{
  timerStop();update();
  if(remaining>0)set('tstart',remaining===30000?'计时 30 秒':'继续');
  const item=challenges[th];
  const [,answer,how]=item[step+2];
  $('vivaout').hidden=!$('vivaout').hidden;
  set('give',$('vivaout').hidden?'看回答要点':'收起要点');
  $('vivaout').innerHTML='<h3>回答示范</h3><p>'+esc(answer)+'</p><h3>检查自己有没有提到</h3><p>'+esc(how)+'</p><p><a href="#lesson-'+item[1]+'">回第 '+item[1]+' 讲复习 ↗</a></p>';
});
fillQuiz();progress();
window.addEventListener('hashchange',route);route();
