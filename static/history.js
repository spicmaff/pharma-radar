(function(){
'use strict';
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const link=(href,body)=>/^https:\/\//i.test(href)?'<a rel="noopener noreferrer" target="_blank" href="'+esc(href)+'">'+esc(body)+' ↗</a>':esc(body);
const date=s=>String(s).split('-').reverse().join('.');
const css=`
.prhist{--lime:#dffc84;--paper:#f2f1e9;--muted:#b8c2bd;--ice:#9bbffc;--violet:#d5b3f5;color:var(--paper);background:#101414;font-size:14px;line-height:1.4;min-width:0;max-width:100%;container-type:inline-size}
.prhist *{box-sizing:border-box}
.prhist button{min-height:0;min-width:0;cursor:pointer;box-shadow:none;font:inherit;line-height:1.22;letter-spacing:normal;text-transform:none;color:inherit;white-space:normal;transition:color .12s ease,background-color .12s ease}
.prhist :is(button,a):focus-visible{outline:2px solid var(--lime);outline-offset:1px;z-index:2}
.prhist .phtools,.prhist .phopts,.prhist .phlegend{display:flex;flex-wrap:wrap;align-items:center;gap:6px}
.prhist .phtools{justify-content:space-between;gap:10px 20px}
.prhist .phopts button{padding:8px 12px;border:1px solid #485250;border-radius:6px;background:transparent;font-size:13px}
.prhist .phopts button[aria-pressed=true]{color:#101414;background:var(--lime);border-color:var(--lime);font-weight:700}
.prhist .phrules button[aria-pressed=true]{background:var(--ice);border-color:var(--ice)}
.prhist .phopts button:hover{border-color:var(--paper)}
.prhist .phcaption{font-size:13px;color:var(--muted);margin:12px 0;line-height:1.45}
.prhist .phstats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));border-block:1px solid #34403c;padding:13px 0;gap:12px;color:var(--muted);font-size:13px}
.prhist .phstats b{display:block;font-size:clamp(22px,4cqw,34px);font-weight:650;letter-spacing:-.04em;line-height:1.15;color:var(--paper);font-variant-numeric:tabular-nums}
.prhist .phstats div:first-child b{color:var(--lime)}
.prhist .phstats div:last-child b{color:var(--violet)}
.prhist .phlegend{margin:12px 0 16px;gap:6px 16px;color:var(--muted);font-size:12px}
.prhist .phlegend span:before{content:"";width:8px;height:8px;display:inline-block;background:var(--line);margin-right:6px}
.prhist .phheads,.prhist .phmap{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1.65fr) minmax(0,1fr)}
.prhist .phheads{color:var(--muted);font-size:12px;font-weight:600;letter-spacing:.05em;margin-bottom:6px}
.prhist .phheads div:last-child{grid-column:3;text-align:right}
.prhist .phmap{--row:40px;align-items:stretch;height:calc(var(--row) * var(--n));grid-template-rows:minmax(0,1fr)}
.prhist .phcol{min-width:0;display:grid;grid-auto-rows:var(--row)}
.prhist .phcol button{margin:0;padding:0 9px;border:0;border-bottom:1px solid #28312f;background:none;border-radius:0;text-align:left;display:flex;align-items:center;justify-content:space-between;gap:4px;position:relative}
.prhist .phcol button .phname{font-weight:540;min-width:0;line-height:1.16;font-size:clamp(12px,1.9cqw,15px);text-align:left;overflow-wrap:anywhere}
.prhist .phcol button small{color:var(--muted);font-size:12px;line-height:1.2;display:block;font-weight:400}
.prhist .phcol button .phsign{flex:0 0 18px;line-height:1;font-size:18px;color:var(--line);font-weight:700;text-align:center}
.prhist .phright button .phname{text-align:right}
.prhist .phcol button[aria-pressed=true],.prhist .phcol button:hover{background:#22302b;color:var(--line)}
.prhist .phmap .phflow{display:block;width:100%;height:100%;max-height:none;overflow:visible;min-width:0;min-height:0;align-self:stretch}
.prhist .phflow .phwire{fill:none;stroke:var(--line);stroke-width:6;opacity:.58;transition:opacity .15s ease,stroke-width .15s ease}
.prhist .phflow .phhit{fill:none;stroke:transparent;stroke-width:22;cursor:pointer;pointer-events:stroke}
.prhist .phflow .phactive .phwire,.prhist .phflow g:hover .phwire{opacity:1;stroke-width:10}
.prhist .phflow .phactive .phwire{stroke-dasharray:13 2;animation:phdash 3s linear infinite}
@keyframes phdash{to{stroke-dashoffset:-45}}
@media(prefers-reduced-motion:reduce){.prhist .phflow .phactive .phwire{animation:none;stroke-dasharray:none}}
.prhist .phdetail{padding:13px 16px;margin-top:16px;border-inline-start:3px solid var(--line);background:#1b2321;font-size:14px;overflow-wrap:anywhere}
.prhist .phdetail strong{font-size:17px;color:var(--line)}
.prhist .phdetail p{margin:5px 0;color:var(--paper);font-size:inherit;line-height:1.45}
.prhist .phdetail .phlinks{display:flex;flex-wrap:wrap;gap:6px 16px;margin-top:10px;font-size:13px}
.prhist .phdetail a{color:var(--ice);text-decoration:underline;text-underline-offset:3px}
@container (max-width:620px){
.prhist .phheads,.prhist .phmap{grid-template-columns:minmax(0,1.35fr) minmax(0,.72fr) minmax(0,1fr)}
.prhist .phmap{--row:46px}
.prhist .phcol button{padding:0 2px;gap:1px}
.prhist .phcol button small{font-size:10px}
.prhist .phcol button .phsign{flex-basis:14px;font-size:15px}
.prhist .phstats{gap:6px;font-size:11px}
.prhist .phopts button{font-size:12px;padding:8px 7px}
.prhist .phheads{letter-spacing:0;font-size:11px}
.prhist .phdetail{padding:12px;font-size:13px}
.prhist .phlegend{gap:5px 9px;font-size:11px}
}
`;
window.mountHistory=function(el,data){
 if(!el||!Array.isArray(data?.company)||!Array.isArray(data?.committee))throw Error('Отсутствует реестр исторических решений');
 let group='company',rule='strict',selected='',rows=[];
 const root=document.createElement('div');root.className='prhist';el.replaceChildren(root);
 const options=(key,opts)=>'<div class="phopts ph'+key+'s" role="group" aria-label="'+(key==='group'?'Тип события':'Метод сравнения')+'">'+Object.entries(opts).map(([v,label])=>'<button type="button" data-'+key+'="'+v+'" aria-pressed="'+((key==='group'?group:rule)===v)+'">'+label+'</button>').join('')+'</div>';
 const status=r=>r.p==null?'Нет ответа':r.p===r.outcome?'Совпадение':'Расхождение';
 const color=r=>r.p==null?'#d5b3f5':r.p===r.outcome?'#dffc84':'#9bbffc';
 const sign=v=>v==null?'·':v===1?'+':'−';
 const actual=r=>group==='company'?(r.outcome===1?'Продолжение':'Сворачивание'):(r.outcome===1?'За':'Против');
 const predicted=r=>r.p==null?'нет ответа':r.p===1?'плюс':'минус';
 function item(r,side){
  const lhs=side==='left',sym='<span aria-hidden="true" class="phsign">'+sign(lhs?r.p:r.outcome)+'</span>';
  const name='<span class="phname">'+esc(lhs?r.asset:(group==='company'?r.actor:actual(r)))+(lhs?'':'<small>'+esc(group==='company'?actual(r):r.votes.join(' / '))+'</small>')+'</span>';
  return '<button type="button" data-i="'+r.i+'" style="--line:'+color(r)+'" aria-label="'+esc(r.asset+' · '+predicted(r)+' → '+r.actor+' · '+actual(r)+' · '+status(r))+'">'+(lhs?name+sym:sym+name)+'</button>';
 }
 function choose(i){
  const r=rows[i];if(!r)return;selected=r.asset;
  root.querySelectorAll('.phcol button').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.i===i)));
  root.querySelectorAll('.phflow g').forEach(g=>g.classList.toggle('phactive',+g.dataset.i===i));
  const detail=root.querySelector('.phdetail');
  detail.style.setProperty('--line',color(r));
  detail.innerHTML='<strong>'+esc(r.asset)+' · '+status(r)+'</strong><p>'+esc(r.study)+'</p><p>Правило — '+predicted(r)+'. '+esc(r.actor)+' — '+actual(r).toLowerCase()+'. '+esc(r.note)+'</p>'+(r.votes?'<p>Голоса за / против / прочие — '+r.votes.join(' / ')+'.</p>':'')+'<div class="phlinks">'+link(r.source,'Данные от '+date(r.cutoff))+link(r.url,'Событие от '+date(r.date))+'<span>Интервал в днях — '+r.lag+'</span></div>';
 }
 function paint(){
  rows=data[group].map(r=>({...r,p:r.predictions[rule]})).sort((a,b)=>(b.p??0)-(a.p??0)||b.outcome-a.outcome);
  rows.forEach((r,i)=>r.i=i);
  const right=rows.slice().sort((a,b)=>b.outcome-a.outcome||a.i-b.i);
  const answered=rows.filter(r=>r.p!=null),matched=answered.filter(r=>r.p===r.outcome).length;
  const stat=(n,txt)=>'<div><b>'+n+'</b>'+txt+'</div>';
  const flows=rows.map((r,i)=>{const y=i*40+20,z=right.indexOf(r)*40+20,d='M0 '+y+' C145 '+y+' 155 '+z+' 300 '+z;return '<g data-i="'+i+'" style="--line:'+color(r)+'"><title>'+esc(r.asset+' → '+r.actor+' · '+status(r))+'</title><path class="phwire" d="'+d+'"/><path class="phhit" d="'+d+'"/></g>'}).join('');
  root.innerHTML='<style>'+css+'</style><div class="phtools">'+options('group',{company:'Компании',committee:'Комитеты FDA'})+options('rule',{strict:'Все точки',any_positive:'Хотя бы одна',always_positive:'Всегда «+»'})+'</div><p class="phcaption">'+esc(data.rules[rule])+'</p>'+
  '<div class="phstats" aria-live="polite">'+stat(matched+' / '+answered.length,'Совпало среди ответов')+stat(answered.length+' / '+rows.length,'Получено ответов')+stat(rows.length-answered.length,'Без ответа')+'</div>'+
  '<div class="phlegend">'+[['#dffc84','Совпадение'],['#9bbffc','Расхождение'],['#d5b3f5','Нет ответа']].map(([c,label])=>'<span style="--line:'+c+'">'+label+'</span>').join('')+'</div>'+
  '<div class="phheads"><div>Препарат · правило</div><div>'+(group==='company'?'Компания · шаг':'За / против / прочие')+'</div></div>'+
  '<div class="phmap" style="--n:'+rows.length+'"><div class="phcol">'+rows.map(r=>item(r,'left')).join('')+'</div><svg class="phflow" viewBox="0 0 300 '+rows.length*40+'" preserveAspectRatio="none" aria-hidden="true">'+flows+'</svg><div class="phcol phright">'+right.map(r=>item(r,'right')).join('')+'</div></div>'+
  '<div class="phdetail" aria-live="polite"></div><p class="phcaption">Выберите препарат или линию, чтобы увидеть первоисточники. Сопоставление по опубликованным результатам III фазы не измеряет точность оркестратора. В проверке архивных срезов отсутствовали досье накануне события (всего пропусков — '+Number(data.missingSnapshots)+').</p>';
  choose((rows.find(r=>r.asset===selected)||rows.find(r=>r.p!=null&&r.p!==r.outcome)||rows.find(r=>r.p==null)||rows[0])?.i);
 }
 root.addEventListener('click',e=>{
  const t=e.target.closest('[data-i],[data-group],[data-rule]');if(!t)return;
  if(t.hasAttribute('data-i')){choose(+t.dataset.i);return;}
  const k=t.hasAttribute('data-group')?'group':'rule',v=t.dataset[k];if(k==='group'){group=v;selected=''}else rule=v;
  paint();root.querySelector('[data-'+k+'="'+v+'"]').focus({preventScroll:true});
 });
 paint();return root;
};
})();
