/* Descriptive historical screen. The input to predict() is only the vector of endpoints. */
(function(g){
'use strict';
const names={strict:'Все точки',any_positive:'Хотя бы одна',always_positive:'Всегда «+»'};
const groupNames={company:'Компании',committee:'Комитеты FDA'};
const keys=Object.keys(names);
const ratio=(n,d)=>d?n/d:null;
function predict(xs){
 if(!Array.isArray(xs)||!xs.length||xs.some(x=>x!==0&&x!==1))throw Error('Нужны значения 0 или 1 для всех первичных точек');
 const has=xs.includes(1);
 return {strict:has?(xs.includes(0)?null:1):-1,any_positive:has?1:-1,always_positive:1};
}
function wilson(k,n){
 if(!n)return null;
 const z=1.959963984540054, q=z*z, p=k/n, d=1+q/n, center=(p+q/(2*n))/d, offset=z*Math.sqrt(p*(1-p)/n+q/(4*n*n))/d;
 return [k===0?0:Math.max(0,center-offset),k===n?1:Math.min(1,center+offset)];
}
function cleanDate(v){
 if(!/^\d{4}-\d{2}-\d{2}$/.test(v))throw Error('Проверьте формат даты');
 const t=Date.parse(v+'T00:00:00Z');
 if(!Number.isFinite(t)||new Date(t).toISOString().slice(0,10)!==v)throw Error('Некорректная дата события');
 return t;
}
function calculate(data,group,days=Infinity){
 if(!Object.hasOwn(groupNames,group)||!Array.isArray(data?.[group])||!(days>=0))throw Error('Нет подходящей группы');
 const seen=new Set(), rows=[];
 for(const row of data[group]){
  const lag=(cleanDate(row.date)-cleanDate(row.cutoff))/86400000;
  if(lag<=0||!row.asset||![-1,1].includes(row.outcome)||row.source?.split('#')[0]===row.url?.split('#')[0]||![row.source,row.url].every(v=>/^https:\/\//.test(v)))throw Error('Событию необходимы разные документы и более ранний источник');
  if(seen.has(row.asset))throw Error('Повторная программа внутри группы');
  seen.add(row.asset);
  if(group==='committee'&&(!Array.isArray(row.votes)||row.votes.length!==3||row.votes.some(x=>!Number.isInteger(x)||x<0)||Math.sign(row.votes[0]-row.votes[1])!==row.outcome))throw Error('Голоса не согласуются с итогом');
  if(lag<=days)rows.push({asset:row.asset,lag,signals:predict(row.endpoints),outcome:row.outcome});
 }
 const total=rows.length, positives=rows.filter(r=>r.outcome===1).length;
 const rules=keys.map(rule=>{
  const replies=rows.filter(r=>r.signals[rule]!==null), n=replies.length;
  const hits=replies.filter(r=>r.signals[rule]===r.outcome).length;
  const base=replies.filter(r=>r.outcome===1).length;
  const lost=replies.filter(r=>r.signals[rule]===-1&&r.outcome===1).length;
  const won=replies.filter(r=>r.signals[rule]===-1&&r.outcome===-1).length;
  const minus=rows.filter(r=>r.outcome===-1&&r.signals[rule]===null).length;
  const loo=n>1?[(hits-(hits>0?1:0))/(n-1),(hits-(n===hits?1:0))/(n-1)]:null;
  return {rule,total,n,hits,miss:n-hits,silent:total-n,abstainedNegative:minus,coverage:ratio(n,total),agreement:ratio(hits,n),allHits:ratio(hits,total),base,won,lost,change:ratio(hits-base,n),interval:wilson(hits,n),loo};
 });
 return {group,total,positives,negatives:total-positives,filtered:data[group].length-total,rules,rows};
}
const pct=x=>x==null?'—':(100*x).toLocaleString('ru-RU',{maximumFractionDigits:1})+'%';
const bounds=b=>b?pct(b[0])+'–'+pct(b[1]):'—';
const css=`
.hsx{border-top:1px solid #394643;margin-top:26px;padding-top:22px;color:#f2f1e9;container-type:inline-size}
.hsx .hsbar,.hsx .hspick,.hsx .hslegend{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.hsx .hsbar{justify-content:space-between;gap:14px}
.hsx .hsbar h2{font-size:clamp(21px,3cqw,30px);line-height:1.15;margin:0}
.hsx .hspick button,.hsx .hsbar button{background:transparent;border-radius:4px;padding:6px 9px;font:13px/1.35 Arial,sans-serif;color:#b8c2bd;border:1px solid #45544f;cursor:pointer}
.hsx .hspick button[aria-pressed=true]{color:#101414;background:#dffc84;border-color:#dffc84}
.hsx .hslegend{gap:8px 20px;color:#b8c2bd;margin:16px 0;font-size:13px}
.hsx .hslegend b{color:var(--h);}
.hsx .hsrule{display:grid;align-items:center;grid-template-columns:minmax(115px,1fr) minmax(0,3fr) minmax(125px,1fr);gap:18px;padding:14px 0;border-top:1px solid #35413f}
.hsx .hsrule b{font-size:16px;font-weight:600}
.hsx .hsrule small{display:block;color:#b8c2bd;font:13px/1.45 Consolas,monospace;margin-top:2px}
.hsx .hstrack{display:flex;gap:4px;min-width:0}
.hsx .hstrack span{flex:1;background:var(--h);color:#101414;height:28px;display:grid;place-items:center;font:bold 16px/1 Consolas,monospace}
.hsx .hsrule>div:last-child{text-align:right}
.hsx .hsrule>div:last-child b{color:#dffc84;font-size:18px}
.hsx .hsread{margin-top:10px;border-left:2px solid #9bbffc;padding:12px 16px;background:#17201e;line-height:1.5;font-size:15px}
.hsx p,.hsx details{margin:12px 0;color:#b8c2bd;font-size:14px;line-height:1.5}
.hsx summary{color:#9bbffc;cursor:pointer}
.hsx .hsdiag{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;padding-top:14px}
.hsx .hsdiag>div{border-top:1px solid #43524c;padding-top:10px}
.hsx .hsdiag b{color:#f2f1e9}
@container(max-width:640px){.hsx .hsrule{grid-template-columns:1fr 1fr;gap:7px}.hsx .hstrack{grid-column:1/-1;grid-row:2}.hsx .hsdiag{grid-template-columns:1fr}.hsx .hsrule small{font-size:11px}.hsx .hsrule b{font-size:14px}.hsx .hslegend{font-size:12px}.hsx .hspick{gap:5px}}
`;
function mount(el,data){
 let group='company',windowDays=Infinity;
 const attached=el.parentElement?.querySelector('.prhist');
 const block=document.createElement('section');block.className='hsx';el.replaceChildren(block);
 const controls=(tag,opts)=>'<div class="hspick" role="group" aria-label="'+(tag==='group'?'События':'Срок от данных до решения')+'">'+Object.entries(opts).map(([v,t])=>'<button type="button" data-hs-'+tag+'="'+v+'">'+t+'</button>').join('')+'</div>';
 block.innerHTML='<style>'+css+'</style><div class="hsbar"><h2>Как часто совпадают решения?</h2>'+controls('group',groupNames)+'</div><p>Срок от публикации до решения. График выше показывает всю выборку.</p>'+controls('days',{90:'До 90 дней',365:'До года',Infinity:'Все сроки'})+'<div class="hsresult" aria-live="polite"></div>';
 const view=block.querySelector('.hsresult');
 function render(){
  block.querySelectorAll('[data-hs-group]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.hsGroup===group)));
  block.querySelectorAll('[data-hs-days]').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.hsDays===windowDays)));
  let stats;try{stats=calculate(data,group,windowDays)}catch(e){view.textContent=e.message;return}
  const {total,negatives,positives,rules}=stats;
  if(!total){view.innerHTML='<p>За этот срок событий нет. Выберите более длинный период.</p>';return}
  const one=rules[0], colors=['#dffc84','#9bbffc','#d5b3f5'], signs=['✓','×','·'], labels=['Совпало','Разошлось','Нет ответа'];
  const cap=(r)=>'Совпало '+r.hits+', расхождений '+r.miss+', без ответа '+r.silent;
  const graph=rules.map(r=>'<div class="hsrule"><div><b>'+names[r.rule]+'</b><small>Ответы '+r.n+' / '+total+'</small></div><div role="img" aria-label="'+cap(r)+'" class="hstrack">'+[r.hits,r.miss,r.silent].map((n,i)=>('<span style="--h:'+colors[i]+'" aria-hidden="true">'+signs[i]+'</span>').repeat(n)).join('')+'</div><div><b>'+r.hits+' / '+r.n+'</b><small>из всех '+r.hits+' / '+total+'</small></div></div>').join('');
  const desc=one.n?'На одних и тех же событиях совпали '+one.hits+' из '+one.n+' ответов строгого правила и '+one.base+' из '+one.n+' ответов «всегда плюс». '+(negatives?'Строгое правило пропустило отрицательных решений — '+one.abstainedNegative+' из '+negatives+'.':'Отрицательных решений в этом срезе нет.'):'Строгое правило воздержалось во всех случаях.';
  const diag=rules.map(r=>'<div><b>'+names[r.rule]+'</b><p>Совпадение среди ответов — '+pct(r.agreement)+'.<br>95% интервал Уилсона — '+bounds(r.interval)+'.<br>После исключения одного ответа — '+bounds(r.loo)+'.</p><p>На тех же событиях относительно «всегда плюс» получено дополнительных совпадений — '+r.won+', потеряно — '+r.lost+'.</p></div>').join('');
  view.innerHTML='<p>'+groupNames[group]+' · '+total+' из '+data[group].length+' событий. Положительных — '+positives+', отрицательных — '+negatives+'.</p><div class="hslegend">'+labels.map((l,i)=>'<span><b style="--h:'+colors[i]+'">'+signs[i]+'</b> '+l+'</span>').join('')+'<span>Одна ячейка = одно событие. Справа — совпадения среди ответов</span></div>'+graph+'<div class="hsread">'+desc+'</div><details><summary>Насколько устойчивы доли совпадений?</summary><div class="hsdiag">'+diag+'</div><p>Верхняя дробь учитывает только ответы, нижняя — все события выбранного периода. Каждый раз убираем один ответ и пересчитываем долю совпадений. Интервал Уилсона иллюстрирует неопределённость при биномиальной модели. Целевая подборка мала, правила используют одни и те же данные, а программы в двух группах пересекаются. Обобщение на новые препараты не проверено.</p><p>Из 11 программ в исходные сравнения вошли 10 действий компаний и 6 голосований. Для одного действия дата и источник не позволили разделить сигнал и событие. Для пяти программ отсутствовали метки голосования. Фильтр срока применён после отбора событий. Пропуски в истории решений нельзя считать отрицательными исходами.</p></details>';
 }
 block.addEventListener('click',ev=>{
  const button=ev.target.closest('button');if(!button)return;
  if(button.dataset.hsDays)windowDays=+button.dataset.hsDays;
  if(button.dataset.hsGroup){group=button.dataset.hsGroup;attached?.querySelector('[data-group="'+group+'"][aria-pressed=false]')?.click();button.focus({preventScroll:true})}
  render();
 });
 const sync=()=>{const key=attached?.querySelector('[data-group][aria-pressed=true]')?.dataset.group;if(key&&key!==group){group=key;render()}};
 if(attached)attached.addEventListener('click',sync);
 sync();render();return block;
}
g.mountHindsight=mount;
if(typeof module==='object'&&module.exports)module.exports={calculate,predict,wilson,mount};
})(globalThis);
