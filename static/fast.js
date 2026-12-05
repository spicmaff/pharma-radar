(()=>{
const e=x=>String(x??'').replace(/[&<>"']/g,t=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[t]));
const expanded='4f233946044044e39d1e952fb00a1d0b';
const refs=`<details class="frefs"><summary>Как читать результаты и где ограничения</summary><p>Каждое выделенное вмешательство сверяется с протоколами. Плацебо и технические контроли учитываются отдельно. Разные названия могут относиться к одному продукту. Выборка ограничена источниками запроса.</p><p>Регистрация, опубликованные результаты, противоречия и неполные протоколы отправляются на расширенный разбор. Остальные получают короткое досье с клиникой из реестра, локальными сценариями и проверками. Для контроля около 5% этой группы по хешу имени и типа проходят углубление. Порог выбран для пилота. Он не гарантирует полноту выявления. <a href="https://pubmed.ncbi.nlm.nih.gov/33248464/" target="_blank" rel="noopener">Статистические критерии остановки ↗</a></p><p>Пропуски не заменяются нулём. Полнота не измеряет эффект. Для вывода о пользе нужны применимость, риск смещения, согласованность и точность. Формальная оценка <a href="https://pubmed.ncbi.nlm.nih.gov/21208779/" target="_blank" rel="noopener">GRADE ↗</a> не проводилась. Сходство двух режимов требует отдельной <a href="https://www.bmj.com/content/384/bmj-2023-074820" target="_blank" rel="noopener">внешней проверки ↗</a>.</p></details>`;
async function paired(el,call){
 const ids=['ed14dead986e42deba710ef375103bc3','7530b997d9aa43bbad4efa0d97693c1b'];
 const [a,b]=await Promise.all(ids.map(id=>call('decisions/status',{id})));
 if(!el.isConnected)return;
 if(a.state!=='done'||b.state!=='done'||a.hash!==b.hash||a.total!==b.total){el.textContent='Идёт сверка одинаковых исходных записей.';return}
 const index=new Map(b.rows.map(r=>[r.key,r])),rows=a.rows,changes=rows.filter(r=>r.bucket!==index.get(r.key)?.bucket),secs=s=>(Date.parse(s.updated)-Date.parse(s.started))/1000,fmt=n=>n.toFixed(1).replace('.',','),hi=['review','license','combo','early'],chosen=b.rows.filter(r=>hi.includes(r.bucket)),kept=rows.filter(r=>r.gate.deep&&hi.includes(index.get(r.key)?.bucket)),light=rows.filter(r=>!r.gate.deep);
 const routes=[['По сигналу',rows.filter(r=>r.gate.deep&&!r.gate.audit),'#dffc84'],['Контроль',rows.filter(r=>r.gate.audit),'#c1a6ff'],['Короткая проверка',light,'#7ad3c1']];
 el.innerHTML=`<div class="fbench"><small>28 НОЯБРЯ — 04 ДЕКАБРЯ 2026　/　ПОВТОР НА ОДНОЙ ВЫДАЧЕ</small><h2>Сопоставление режимов анализа</h2>
 <div class="fnums"><div><strong>${a.done}</strong>карточек в каждом режиме</div><div><strong>${changes.length}</strong>расхождений по категории</div><div><strong>${kept.length} / ${chosen.length}</strong>приоритетных в глубоком разборе</div></div>
 <div class="fbgrid"><div><h3>Глубина проверки по позициям</h3><svg viewBox="0 0 600 224" width="100%" aria-label="Потоки по глубине проверки">${routes.map(([name,arr,color],j)=>{
 let y=38+72*j,h=arr.length/a.total*136,sy=44+routes.slice(0,j).reduce((n,r)=>n+r[1].length/a.total*136,0)+h/2;
 return `<g data-path="${j}"><path d="M8 ${sy} C150 ${sy} 180 ${y} 337 ${y}" fill="none" stroke="${color}" stroke-width="${h}" opacity=".64"/><rect x="337" y="${y-22}" width="5" height="44" fill="${color}"/><text x="358" y="${y-4}" font-size="17" fill="#e7efec">${name}</text><text x="358" y="${y+19}" font-size="18" fill="${color}">${arr.length} · ${fmt(100*arr.length/a.total)}%</text></g>`}).join('')}</svg>
 <div class="fchooser">${routes.map(([name],j)=>`<button data-r="${j}">${name}</button>`).join('')}</div><p id="froute"></p></div>
 <div><h3>Время разбора</h3>${[a,b].map((s,j)=>`<a href="#atlas/ask/${ids[j]}">${j?'Полный':'FAST'} · ${fmt(secs(s))} с ↗</a><svg width="100%" viewBox="0 0 320 20"><rect width="320" height="12" fill="#2b3936"/><rect height="12" width="${320*secs(s)/Math.max(secs(a),secs(b),1)}" fill="${j?'#a5c1c7':'#dffc84'}"/></svg>`).join('')}<p>Один последовательный запуск каждого режима с кэшем, после получения выдачи. Замер зависит от сети и порядка запуска. Расход токенов не измерялся.</p></div></div>
 <details><summary>Сверка по категориям и ограничения</summary>${Object.keys(a.buckets).map(k=>`<p>${e(a.buckets[k])} · FAST ${a.counts[k]||0} / полный ${b.counts[k]||0}</p>`).join('')}${changes.map(r=>`<p>${e(r.name)} · ${e(r.title)} → ${e(index.get(r.key)?.title)}</p>`).join('')}</details>
 <p>Приоритет включает разработку, лицензию, схему и ранний сигнал. Оба режима используют одни правила и могут ошибаться одинаково. Сравнение категорий не проверяет клиническую пользу, экономику или совпадение с решениями фармкомпаний.</p></div>`;
 const select=j=>{el.querySelectorAll('[data-r]').forEach(v=>v.setAttribute('aria-pressed',String(+v.dataset.r===j)));el.querySelectorAll('[data-path]').forEach(v=>v.setAttribute('opacity',+v.dataset.path===j?'1':'.38'));let group=routes[j][1];el.querySelector('#froute').textContent=Object.entries(a.buckets).map(([k,n])=>[n,group.filter(r=>r.bucket===k).length]).filter(v=>v[1]).map(v=>v.join(' · ')).join('　')};
 el.querySelectorAll('[data-r]').forEach(v=>v.onclick=()=>select(+v.dataset.r));el.querySelectorAll('[data-path]').forEach(v=>v.onclick=()=>select(+v.dataset.path));select(0);
 const gap=document.createElement('div');el.append(gap);window.prismGap(gap,call)
}

window.mountFast=async(el,call)=>{
 let v=location.hash.split('/')[2],view=['cases','pair','bc','gn','firms','outlook'].includes(v)?v:'hiv';
 el.innerHTML=`<div class="flab"><div id="fxwork">Читаю источники…</div>${refs}</div>`;
 let target=el.querySelector('#fxwork');
 try{if(!['pair','cases'].includes(view))return await window.mountRiver(target,call,view);if(view==='pair')return await paired(target,call);let data=await call('fast/'+view,{});if(!target.isConnected)return;
 let clean=(view==='cases'?window.fastExamples:window.fastTimeline)(target,data);if(typeof clean==='function')window.addEventListener('hashchange',clean,{once:true})}catch(err){target.textContent=err.message;console.error(err)}
};
const palette={review:'#ddff85',license:'#79e1c5',combo:'#baa6ff',early:'#ffcb79',watch:'#75a6c7',hold:'#d88e78',resolve:'#667774'},cache={};
window.fastDisplay=(el,s,x,call)=>{
 const rows=s.rows||[],fast=s.speed==='fast',done=s.state==='done',id=x.id;
 if(el.dataset.render===s.state+'/'+s.done+'/'+s.fetched+'/'+s.deep)return;
 el.dataset.render=s.state+'/'+s.done+'/'+s.fetched+'/'+s.deep;
 el.innerHTML=`<section class="fp"><div class="ftop"><b>${fast?'FAST':'ПОЛНЫЙ'}　/　${s.state==='clinical'?'ПРОТОКОЛЫ':done?'ИТОГ':'КАРТОЧКИ'}</b><a href="#atlas/fast/pair">Проверка FAST ↗</a><a href="#atlas/fast/hiv">Атлас препаратов ↗</a><a href="#atlas/fast/cases">Кейсы ↗</a></div><div class="fstage">${[['Идентификация',s.total,s.total],['Протоколы',s.fetched||0,s.ncts],['Досье',s.done,s.total],['Сверка',rows.filter(r=>r.checked>0).length,s.total]].map(([n,k,m])=>`<div>${n} <strong>${k||0}</strong><progress max="${m||1}" value="${k||0}"></progress></div>`).join('')}</div><div class="fbody"></div></section>`;
 if(!done&&s.state!=='partial'){
   let trail=document.createElement('div');trail.className='ftrail';
   trail.innerHTML=(s.screened?'<span>Проверено на входе · '+Number(s.screened)+'　Углубление · '+Number(s.deep)+'　Контроль · '+Number(s.audit)+'</span>':'')+
    rows.slice(-3).reverse().map(r=>'<div><b>'+e(r.name)+'</b>　'+e(r.gate?.reason||r.title)+'　/　'+Number(r.checked)+' проверок</div>').join('');
   el.querySelector('.fstage').after(trail)
 }
 if(!rows.length)return;
 let body=el.querySelector('.fbody'),mode='bucket',replay=cache[id],pick=rows[0];
 function draw(){
 let gate=r=>fast?r.gate:replay?.gates[r.key],has=fast||!!replay;
 let group=r=>mode==='bucket'?r.bucket:mode==='depth'?(r.depth==null?4:Math.min(3,Math.floor(r.depth/25))):gate(r)?.audit?'audit':gate(r)?.deep?'deep':'light';
 let keys=mode==='bucket'?Object.keys(palette):mode==='depth'?[0,1,2,3,4]:['deep','audit','light'];
 let names=mode==='bucket'?s.buckets:mode==='depth'?['0–24','25–49','50–74','75–100','Нет оценки']:{deep:'По сигналу',audit:'Контроль',light:'Короткий разбор'};
 let colors=mode==='bucket'?palette:mode==='depth'?['#546864','#739b95','#82ccba','#ddff85','#876c78']:{deep:'#ddff85',audit:'#c3a2fe',light:'#64827e'};
 let arr=keys.flatMap(k=>rows.filter(r=>group(r)===k)),cols=Math.min(80,Math.max(16,Math.ceil(Math.sqrt(arr.length*6)))),h=Math.ceil(arr.length/cols)*10;
 let deep=rows.filter(r=>gate(r)?.deep).length,aud=rows.filter(r=>gate(r)?.audit).length;
 body.innerHTML=`<div class="fchooser">${[['bucket','Решения'],['depth','Полнота протокола'],['gate',has?'Глубина FAST':'Проверить FAST']].map(([k,t])=>`<button data-fmode="${k}" aria-pressed="${mode===k}">${t}</button>`).join('')}</div>
 <div class="fspace"><div><svg class="fmat" viewBox="0 0 ${cols*10} ${h}" role="group" aria-label="Каждая метка — одна позиция. Стрелки для выбора, Enter для досье" tabindex="0">${arr.map((r,i)=>`<rect data-fi="${i}" x="${i%cols*10+1}" y="${Math.floor(i/cols)*10+1}" width="7" height="7" rx="${mode==='bucket'&&['watch','resolve','hold'].includes(r.bucket)?3.5:1}" fill="${colors[group(r)]}"><title>${e(r.name)} · ${e(names[group(r)])}</title></rect>`).join('')}</svg>
 <div class="fleg">${keys.map(k=>[k,rows.filter(r=>group(r)===k).length]).filter(([k,n])=>n).map(([k,n])=>`<span><svg width="9" height="9"><circle cx="4" cy="4" r="4" fill="${colors[k]}"/></svg> ${e(names[k])} <b>${n}</b></span>`).join('')}</div></div><div class="fpeek"></div></div>
 <div class="fdetail">${has?`<b>${fast?'FAST · готовые карточки':'Повтор отбора по полным досье'}　${deep} / ${rows.length}</b> углублённых, включая контроль · ${aud}. Коротких · ${rows.length-deep}. ${replay?`В углубление попали ${replay.priority-replay.miss.length} из ${replay.priority} приоритетных позиций полного разбора. Это симуляция отбора на той же выборке. ${replay.miss.map(k=>`<button data-dkey="${k}">${e(rows.find(r=>r.key===k)?.name)}</button>`).join('')}`:'На коротком пути пропущены поиск статей и внешняя отраслевая проверка.'}`:'Одна метка — одно нормализованное вмешательство. Выберите метку для досье.'}${mode==='depth'?' Баллы 0–100 отражают заполненность протокола, не вероятность успеха.':''}</div>${refs}`;
 function show(r){
 pick=r;let g=gate(r);
 body.querySelector('.fmat .fsel')?.classList.remove('fsel');body.querySelector('[data-fi="'+arr.indexOf(r)+'"]')?.classList.add('fsel');
 body.querySelector('.fpeek').innerHTML=`<small>${e(r.title)}</small><b>${e(r.name)}</b><span>${e(r.phase||'Фаза не указана')} · ${r.ncts.length} NCT · ${r.depth??'—'}/100</span><span>${e(g?.reason||r.conditions[0]||'Сверить показание')}</span><button data-dkey="${r.key}">Открыть досье ↗</button>`}
 show(pick);
 let svg=body.querySelector('svg.fmat');
 svg.onpointerover=ev=>{if(ev.target.hasAttribute('data-fi'))show(arr[+ev.target.dataset.fi])};
 svg.onclick=ev=>{if(ev.target.hasAttribute('data-fi')){show(arr[+ev.target.dataset.fi]);body.querySelector('[data-dkey]').click()}};
 svg.onkeydown=ev=>{let d={ArrowRight:1,ArrowLeft:-1,ArrowUp:-cols,ArrowDown:cols}[ev.key];if(d){ev.preventDefault();show(arr[Math.max(0,Math.min(arr.length-1,arr.indexOf(pick)+d))])}if(ev.key==='Enter')body.querySelector('[data-dkey]').click()};
 body.querySelectorAll('[data-fmode]').forEach(b=>{if(b.dataset.fmode==='gate'&&!has&&!done)b.disabled=true;b.onclick=async()=>{let m=b.dataset.fmode;if(m==='gate'&&!has){b.disabled=true;b.textContent='Сверка…';try{replay=cache[id]=await call('fast/replay',{id})}catch(err){b.textContent=err.message;b.disabled=false;return}}mode=m;draw()}});
 }
 draw()
};
})();
