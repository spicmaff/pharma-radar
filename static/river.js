(()=>{
const esc=x=>String(x??'').replace(/[&<>"']/g,t=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[t])),fmt=(x,n=1)=>Number(x).toLocaleString('ru-RU',{maximumFractionDigits:n}),url=(u,t)=>/^https?:\/\//.test(u)?`<a target="_blank" rel="noopener noreferrer" href="${esc(u)}">${esc(t)} ↗</a>`:'';
const palette=['#dffc84','#a4bfff','#dfa8ff','#ffae87','#62e1ca','#ffcffa','#ffe099','#64c6f5','#d5c1a4','#bcecd2','#ff8c9f','#a8aaf7'];
const names={hiv:'ВИЧ',bc:'РМЖ',gn:'Грамотрицательные инфекции',firms:'Фармкомпании',outlook:'Ниши · 2031'};
const unique=a=>[...new Set(a)],types={approval:'Регистрация',extension:'Расширение',trial:'Исследование',stop:'Приостановка',withdrawal:'Отзыв'};
const iso=d=>String(d).split('-').reverse().join('.');
const iz='https://www.izvarino-pharma.ru/public/projects';
window.mountRiver=async(el,call,tab)=>{
 el.innerHTML=`<div class="rv"><nav ${['firms','outlook'].includes(tab)?'hidden':''}>${Object.entries(names).slice(0,3).map(([k,n])=>`<a href="#atlas/fast/${k}" aria-current="${tab===k}">${n}</a>`).join('')}</nav><div class="rvmain">Читаю источники…</div></div>`;
 let root=el.querySelector('.rvmain');
 try{let data=await call('river/'+(['firms','outlook'].includes(tab)?'market':tab),{});if(!root.isConnected)return;
 if(tab==='firms')return firms(root,data);
 if(tab==='outlook')return outlook(root,data);
 historyView(root,data,tab)
 }catch(err){root.textContent=err.message;console.error(err)}
};
function historyView(root,data,tab){
 const all=data.events.map((r,i)=>({...r,i,year:+String(r.date).slice(0,4)})).sort((a,b)=>String(a.date).localeCompare(String(b.date))),groups=unique(all.map(r=>r.group)),color=r=>palette[groups.indexOf(r.group)%palette.length];
 const $=s=>root.querySelector(s);
 let wanted=decodeURIComponent(location.hash.split('/')[3]||'');
 let year=2026,group='',selected=null,pinned=all.filter(r=>r.asset===wanted).at(-1)||null,timer=null,rows=[],start=Math.min(1970,all[0].year);
 root.innerHTML=`<div class="rvhead"><div><small>АТЛАС ПРЕПАРАТОВ　/　${start} — 2026</small><h2>${({hiv:'Препараты для лечения и профилактики ВИЧ',bc:'Рак молочной железы',gn:'Грамотрицательные инфекции'})[tab]}</h2></div><div class="rvstat"></div></div>
 <div class="rvtools"><button class="rvplay">▶ Пуск</button><input type="range" min="${start}" max="2026" value="2026" aria-label="Год среза"><strong>2026</strong><input type="search" placeholder="Найти препарат" aria-label="Найти препарат"><button data-reset>Сброс</button></div>
 <div class="rvexamples"></div><div class="rvframe"><div class="rvplot"></div><div class="rvread"></div></div><div class="rvlegend">Выберите линию или название. ↗ — есть отдельное досье из недельного среза. Линия ведёт от события к классу. Петли слева связывают события одного продукта. Нажмите на линию для разбора или на класс для фильтра.</div>
 <details class="rvscope"><summary>Что вошло в подборку и почему нет команды «запускать»</summary><p>${esc(data.scope)}</p>${(data.limitations||[]).map(t=>'<p>'+esc(t)+'</p>').join('')}<p>Отобранные публичные события. Единица учёта — название продукта в подборке. Комбинации и отдельные формы могут учитываться раздельно. Число событий не показывает долю рынка. Для записи с точностью до года позиция условно взята в середине года. 2026 год ограничен 4 декабря.</p><p>Маршруты ниже — сегодняшние вопросы к эксперту. Архивных прогнозов нет. Зарубежное одобрение не устанавливает российские права, клиническое преимущество, себестоимость или доступную когорту. Для собственной разработки нужны обоснованное отличие и проверка этих условий.</p></details>
 <details class="rvindex"><summary>Все события и источники</summary><div></div></details>`;
 const svg=$('.rvplot'),info=$('.rvread');
 function show(r,preview=false){
  if(!r){info.innerHTML='<h3>Нет событий в срезе</h3><p>Измените год или фильтр. Отсутствие записи в подборке не исключает существование препарата.</p>';return}
  selected=r;
  let same=rows.filter(o=>o.asset===r.asset),stop=['stop','withdrawal'].includes(r.type);
  for(let g of svg.querySelectorAll('[data-line]')){let o=all.find(z=>z.i===+g.dataset.line);g.classList.toggle('rvfocus',o.asset===r.asset);g.classList.toggle('rvdim',!!(preview||pinned)&&o.asset!==r.asset)}
  let match=year===2026?data.links?.[r.asset]:null;
  let route=stop?'Отложить до разбора причины':r.type==='trial'?'Проверить исходы исследования':r.type==='extension'?'Разобрать новое показание':tab==='hiv'?(r.group==='Комбинации'?'Проверить лицензию на комбинацию':'Оценить улучшенную форму и дженерик'):tab==='bc'?(['ADC','HER2-антитела'].includes(r.group)?'Сравнить лицензию и партнёрство':'Оценить разработку для подгруппы'):'Проверить закупочную нишу';
  let hypothesis=tab==='hiv'?'Сопоставить форму с антиретровирусным портфелем. Для собственной разработки нужен подтверждённый пробел в доступности или удобстве.':tab==='bc'?'Уточнить подтип, линию терапии и альтернативы. Для биопрепарата отдельно проверить партнёрство и права.':'Подтвердить потребность стационаров и закупочный объём по показанию. Отдельно проверить ограничения применения и поставок.';
  info.innerHTML=`<small>${esc(types[r.type]||r.type)}　/　${iso(r.date)}</small><h3>${esc(r.asset)}</h3><span class="rvtag">${esc(r.group)}</span><h4>${esc(r.title)}</h4><p>${esc(r.note)}</p>${url(r.url,r.source)}
   ${same.length>1?`<div class="rvlinks">${same.map(o=>`<button data-event="${o.i}" aria-pressed="${o===r}">${iso(o.date)}</button>`).join('')}</div>`:''}
   ${match?`<div class="rvrule"><small>ДОСЬЕ　/　28.11 — 04.12.2026</small><h4>${esc(match.title)}</h4><p>${esc(match.name)} · ${esc(match.nct)} · ${esc(match.role)}. ${esc(match.reason||'Опорный протокол досье относится к другой группе.')} ${match.alias?'Совпало вещество. Форму и показание необходимо сверить.':''}</p><a href="#atlas/prism/${data.run}/${match.key}">Проверить досье и роли ↗</a></div>`:''}
   <div class="rvrule"><small>СЦЕНАРИЙ ЭКСПЕРТИЗЫ</small><h4>${route}</h4><p>${stop?'Проверить территорию и причину решения. Пауза одного исследования не закрывает все программы.':hypothesis}</p><a href="#atlas/fast/outlook">Проверить нишу до 2031 ↗</a></div>
   <details><summary>Условия начала разработки</summary><p>Здесь проверено событие. Нужны ещё сравнительные результаты по нужной группе, доступность прав в РФ, подтверждённый рынок и затраты. Варианты для экспертизы — собственная разработка, лицензия, воспроизведение после проверки прав или партнёрство.</p></details>`
 }
 function draw(){
  let term=$('input[type=search]').value.trim().toLowerCase();
  rows=all.filter(r=>r.year<=year&&(!group||r.group===group)&&(!term||[r.asset,r.group,r.title,r.note].join(' ').toLowerCase().includes(term)));
  $('.rvstat').innerHTML=`<b>${unique(rows.map(r=>r.asset)).length}</b> названий　<b>${rows.length}</b> событий`;
  $('.rvtools strong').textContent=year;
  const examples=tab==='hiv'?['Retrovir','Invirase','Sunlenca','Yeztugo','Bixlenvo']:tab==='bc'?['Trastuzumab Deruxtecan','Pembrolizumab','Capecitabine','Trastuzumab']:unique(rows.filter(o=>o.type==='extension').map(o=>o.asset)).slice(0,5);
  $('.rvexamples').innerHTML=examples.map(name=>rows.filter(o=>o.asset.toLowerCase()===name.toLowerCase()).at(-1)).filter(Boolean).map(v=>`<button data-event="${v.i}">${esc(v.asset)} ${year===2026&&data.links?.[v.asset]?'↗':''}</button>`).join('');
  let gs=groups.filter(g=>rows.some(r=>r.group===g)),H=Math.max(505,gs.length*52+58),X=182,R=598,Y=32,span=H-64;
  let pos=t=>Y+(t-start)/(2027-start)*span;
  let y=r=>pos(r.year+(String(r.date).length===4?.5:(+r.date.slice(5,7)-1+Number(r.date.slice(8,10))/31)/12));
  const ticks=Array.from({length:2027-start},(_,k)=>start+k);
  let s=`<svg viewBox="0 0 845 ${H}" role="group" aria-label="События по годам и классам"><text x="10" y="14" class="rvmicro">ГОД</text><text x="${X+12}" y="14" class="rvmicro">СОБЫТИЯ</text><text x="${R+16}" y="14" class="rvmicro">КЛАССЫ　/　СОБЫТИЯ</text>`;
  for(let t of ticks){
    let p=pos(t);if(t%5===0&&t<2025||t===2026||t===start)s+=`<text x="10" y="${p+4}" class="rvyear">${t}</text><path stroke="#293a36" stroke-dasharray="2 5" d="M52 ${p}H595"/>`;
    s+=`<path stroke="#7b9189" d="M${X-(t%5?4:11)} ${p}H${X}"/>`
  }
  s+=`<path d="M${X} ${Y}V${H-25}" stroke="#688178"/><path stroke="#ddff80" stroke-width="2" d="M${X} ${Y}V${pos(year+1)}"/>`;
  const byAsset=new Map(),endpoints=new Map();
  gs.forEach((g,j)=>{
   const a=rows.filter(r=>r.group===g),yy=Y+span*(j+.5)/gs.length,col=color(a[0]),height=Math.min(span/gs.length*.76,Math.max(9,a.length*3.2));
   a.forEach((r,i)=>endpoints.set(r.i,yy+height*((i+.5)/a.length-.5)));
   let label=g.length>24?g.slice(0,23)+'…':g;
   s+=`<g class="rvclass" data-group="${groups.indexOf(g)}" tabindex="0" role="button" aria-label="${esc(g)}"><title>${esc(g)}</title><rect x="594" y="${yy-20}" width="250" height="40" fill="transparent"/><rect x="${R}" y="${yy-height/2}" height="${height}" width="5" rx="2" fill="${col}"/><text fill="${col}" x="615" y="${yy+4}" font-size="13">${esc(label)}</text><text fill="#eef4ea" text-anchor="end" x="832" y="${yy+4}">${a.length}</text></g>`
  });
  for(let r of rows){
    let p=y(r),q=endpoints.get(r.i),prev=byAsset.get(r.asset),col=color(r),bend=60+((r.i*41)%125);
    byAsset.set(r.asset,r);
    let path=`M${X} ${p} C${X+bend} ${p} ${R-bend} ${q} ${R} ${q}`;
    let loop=prev?`M${X} ${y(prev)} C${X-66-Math.min(100,Math.abs(p-y(prev))*1.5)} ${y(prev)-12} ${X-66-Math.min(100,Math.abs(p-y(prev))*1.5)} ${p+12} ${X} ${p}`:'';
    s+=`<g data-line="${r.i}" role="button" tabindex="0" aria-label="${esc(r.asset)} · ${iso(r.date)}" stroke="${col}" fill="none"><title>${esc(r.asset)} · ${iso(r.date)}</title><path class="rvthread" d="${path} ${loop}"/><path stroke="transparent" stroke-width="7" d="${path} ${loop}"/><circle cx="${X}" cy="${p}" r="2.8" fill="${col}"/></g>`
  }
  svg.innerHTML=s+'</svg>'+(group?`<button data-all>× ${esc(group)}</button>`:'');
  $('.rvindex div').innerHTML=rows.slice().reverse().map(r=>`<div><button data-event="${r.i}">${iso(r.date)}　${esc(r.asset)} · ${esc(r.title)}</button>${url(r.url,r.source)}</div>`).join('');
  if(!rows.includes(pinned))pinned=null;
  show(pinned||rows.at(-1))
 }
 const motion=window.matchMedia('(prefers-reduced-motion: reduce)');
 function onMotionChange(event){if(event.matches)pause()}
 function pause(){
  clearInterval(timer);
  timer=null;
  motion.removeEventListener('change',onMotionChange);
  $('.rvplay').textContent='▶ Пуск'
 }
 const range=$('input[type=range]');
 range.oninput=()=>{pause();year=+range.value;pinned=null;draw()};
 $('input[type=search]').oninput=()=>{pause();pinned=null;draw()};
 $('.rvplay').onclick=()=>{
  if(timer||motion.matches)return pause();
  if(year>=2026){year=start;group='';pinned=null;range.value=year;draw()}
  $('.rvplay').textContent='Ⅱ Пауза';
  motion.addEventListener('change',onMotionChange);
  timer=setInterval(()=>{
   if(!root.isConnected||motion.matches||year>=2026)return pause();
   range.value=++year;
   draw()
  },460)
 };
 svg.onpointerover=ev=>{let g=ev.target.closest('[data-line]');if(g&&!pinned){let r=rows.find(r=>r.i===+g.dataset.line);if(r&&r!==selected)show(r,true)}};
 svg.onpointerleave=()=>{if(!pinned&&selected)show(selected)};
 svg.onkeydown=ev=>{if(['Enter',' '].includes(ev.key)){ev.preventDefault();ev.target.dispatchEvent(new MouseEvent('click',{bubbles:true}))}};
 root.onclick=ev=>{
  let b=ev.target.closest('[data-group],[data-line],[data-event],[data-all],[data-reset]');if(!b)return;pause();
  if(b.hasAttribute('data-line')||b.hasAttribute('data-event')){
    let r=rows.find(v=>v.i===+(b.dataset.line??b.dataset.event));if(!r)return;pinned=pinned===r?null:r;show(r);if(b.closest('.rvindex')||innerWidth<760)info.scrollIntoView({block:'nearest'});return
  }
  if(b.hasAttribute('data-reset')){range.value=year=2026;$('input[type=search]').value=''}
  group=b.hasAttribute('data-group')&&groups[+b.dataset.group]!==group?groups[+b.dataset.group]:'';pinned=null;draw()
 };
 draw()
}

function firms(root,d){
 const $=x=>root.querySelector(x),segs=['Рынок лекарств','Госпитальные закупки','Льготное обеспечение'],prior=[['Биокад','Озон Фармацевтика','Фармстандарт','Биннофарм Групп','Промомед Рус'],['Биокад','Фармасинтез','Р-Фарм','Нацимбио','Фармстандарт'],['Герофарм','Биокад','Фармасинтез','Генериум','Фармстандарт']];
 let j=0,sc=1,focus='Биокад',yr=9,share=false,target=10;
 const money=x=>fmt(x/1000,2),pct=x=>fmt(x,2)+'%',short=n=>n==='Озон Фармацевтика'?'Озон Фармац.':n==='Johnson & Johnson'?'J & J':n;
 root.innerHTML=`<div class="mx"><small>ЭКОНОМИЧЕСКИЙ АГЕНТ　 /　 РОССИЯ　 ·　 2022 — 2031</small><h2>Объём и доли рынка лекарств</h2>
 <div class="rvswitch">${segs.map((v,i)=>`<button data-mj="${i}">${v}</button>`).join('')}</div>
 <div class="mxbrief" aria-live="polite"></div>
 <div class="mxinsight"></div><div class="mxbar"><select aria-label="Производитель" id="mxfirm"></select><div class="rvswitch"><button data-mu="0">млрд ₽</button><button data-mu="1">Доля, %</button></div><select aria-label="Сценарий" id="mxsc"><option>Замедление</option><option selected>Базовый сценарий</option><option>Ускорение</option><option>Без роста с 2025 г.</option></select></div>
 <div class="mxplot"></div><div class="mxbar"><label>Год　<b id="mxyear"></b></label><input type="range" aria-label="Год анализа" min="0" max="9" value="9" id="mxy"><span id="mxread"></span></div>
 <p class="mxnote">Ширина ленты по вертикали соответствует выбранной величине. Пять компаний для сравнения, доли рассчитаны от всего сегмента. Пробел означает отсутствие строки в топ-20. Нажмите на ленту для разбора.</p>
 <div class="mxiz"><small>ИЗВАРИНО ФАРМА　 /　 ОБРАТНЫЙ РАСЧЁТ</small><h3>Какой объём нужен для целевой доли?</h3><div class="mxbar"><b id="mxt"></b><input aria-label="Целевая доля в сотых процента" type="range" id="mxgoal" min="1" max="100" value="10"><strong id="mxres"></strong></div><p id="mxwhy"></p><p>В топ-20 за 2025 год отдельных строк «Изварино Фарма» и «Петровакс Фарм» нет. Цель задаёт аналитик. Для оценки достижимости нужны продажи по МНН, доля выигранных закупок и доступные объёмы поставок.</p>
 <details><summary>Сигнал для проверки · такролимус</summary><p>В льготном обеспечении доля локализованных препаратов такролимуса в рублях увеличилась с 5,3% до 71,2% за 2024–2025 годы. DSM называет «Лироктас» продуктом переключения. Это показатель всех локализованных препаратов МНН. Для оценки доли «Изварино» необходимо выделить контракты по бренду и форме выпуска. ${url(d.economy[0].refs[3].split('#')[0]+'#page=67','DSM · таблица 15')}</p></details></div>
 <details class="mxproc" id="tenders12"><summary>Закупки РФ · три извещения с проверкой цены</summary><p>Предел закупки по извещению. Можно проверить, как изменится сумма лота при снижении цены. Это условный сценарий, без оценки вероятности победы.</p><div class="mxbar"><label>Снижение цены　<b id="cut12">0%</b></label><input type="range" id="disc12" min="0" max="50" value="0" aria-label="Снижение цены в процентах"></div>${d.procurement.map((r,i)=>`<article><h3>${esc(r.name)}</h3><small>${esc(r.date)} · ${esc(r.kind)}</small><p>${esc(r.summary)}</p><strong id="lot12${i}">${fmt(r.amount,2)} ₽</strong>　${url(r.url,'Карточка извещения')}　${url(r.eis_url,'ЕИС')}</article>`).join('')}</details>
 <details class="mxmethod"><summary>Проверка прогноза и допущения</summary><div id="mxback"></div></details>
 <details class="mxdata"><summary>Исходные данные · DSM Group · 240 строк за четыре года</summary><div id="mxraw"></div></details>
 <details class="mxproof"><summary>Продуктовые стратегии · ${d.companies.reduce((s,c)=>s+c.evidence.length,0)} сообщений и карточек с источниками</summary><div id="mxold"></div></details></div>`;
 legacyFirms($('#mxold'),d);
 $('#disc12').oninput=ev=>{const v=+ev.target.value;$('#cut12').textContent=v+'%';d.procurement.forEach((r,i)=>$('#lot12'+i).textContent=fmt(Math.round(r.price*(100-v))*r.quantity/100,2)+' ₽')};
 function draw(){
 const m=d.economy[j],base=m.obs[3],cv=m.cv[1],err=m.trend?cv.trend:cv.fixed;
 const method=m.trend?'trend':'fixed',bound=(c,k)=>pct(c.lower[k])+'–'+pct(c.upper[k]), verdict=cv.vs_last[method];
 const data=m.obs.concat(sc===3?Array(6).fill(base):m.paths[sc]),names=Object.keys(base.v),list=prior[j].includes(focus)?prior[j]:[focus,...prior[j].slice(0,4)];
 const val=(a,n)=>a.v[n]==null?null:share?100*a.v[n]/a.total:a.v[n]/1000;
 const z=data[yr],v=z.v[focus],change=v==null?null:(v/base.v[focus]-1)*100;
 root.querySelectorAll('[data-mj]').forEach(b=>b.setAttribute('aria-pressed',+b.dataset.mj===j));
 root.querySelectorAll('[data-mu]').forEach(b=>b.setAttribute('aria-pressed',+b.dataset.mu===+share));
 $('#mxfirm').innerHTML=names.map(n=>`<option ${n===focus?'selected':''}>${esc(n)}</option>`).join('');
 const future=yr>3,when=2022+yr;
 $('#mxyear').textContent=when;
 $('#mxread').textContent=v==null?'Вне топ-20':money(v)+' млрд ₽　·　'+pct(100*v/z.total);
 $('.mxbrief').innerHTML=`<div><small>${future?'СЦЕНАРИЙ':'ДАННЫЕ DSM'}　 /　 ${when}　 ·　 ${esc(focus)}</small><h3>${v==null?'Нет строки в рейтинге':money(v)+' млрд ₽　·　'+pct(100*v/z.total)}</h3>
 ${v==null?'Объём неизвестен.':yr===3?'Продажи в ценах соответствующего сегмента.':(change>=0?'+':'')+pct(change)+' к 2025 г.　'+(future&&sc!==3?'Сценарный диапазон '+money(m.paths[0][yr-4].v[focus])+'–'+money(m.paths[2][yr-4].v[focus])+' млрд ₽.':'')}</div>
 <div><small>ПРОВЕРКА　 /　 2025　 ·　 ИСХОДНЫЕ 20 КОМПАНИЙ</small><h3 style="color:${verdict==='worse'?palette[3]:palette[4]}">WAPE ${bound(cv,method)}</h3>${verdict==='worse'?'Перенос прошлого года точнее.':verdict==='better'?'Ошибка ниже, чем при переносе прошлого года.':'Различие не установлено.'} Перенос продаж　${bound(cv,'last')}. За пределами рейтинга　${cv.dropped}. ${verdict==='worse'?'Использовать только для стресс-теста.':''}</div>`;
 const keep=base.v[focus]*z.total/base.total, gap=v==null?null:v-keep;
 $('.mxinsight').textContent=future&&sc!==3?('Для сохранения доли 2025 года '+esc(focus)+' потребуется '+money(keep)+' млрд ₽. '+(Math.abs(gap)<.01?'Сценарий предполагает неизменную долю.':gap<0?'До этого уровня не хватает '+money(-gap)+' млрд ₽.':'Превышение порога в сценарии — '+money(gap)+' млрд ₽.')):future?'Сравнительный ориентир фиксирует объёмы компаний и рынка на уровне 2025 года.':'В этом году отражены данные опубликованного рейтинга.';
 const x=i=>177+i*80,unit=share?'%':'млрд ₽',max=Math.max(...data.map(a=>list.reduce((s,n)=>s+(val(a,n)||0),0))),scale=214/max;
 const positions=data.map(a=>{let y=174-scale*list.reduce((s,n)=>s+(val(a,n)||0),0)/2-40;return list.map(n=>{let h=scale*(val(a,n)||0);let b=[y,y+h];y+=h+20;return b})});
 let svg='<svg viewBox="0 0 1080 354" role="group" aria-label="Динамика продаж по производителям"><rect x="417" y="0" width="485" height="332" fill="#9dbfff" opacity=".045"/><g font-size="12" fill="#adc1bc" font-family="monospace"><text x="8" y="16">DSM　/　'+unit+'</text><text x="177" y="16">НАБЛЮДЕНИЯ</text><text x="436" y="16">СЦЕНАРИЙ →</text><text x="1066" y="16" text-anchor="end">2031　/　'+unit+'</text>';
 data.forEach((a,i)=>{svg+=`<path d="M${x(i)} 22V329" stroke="${yr===i?'#efffb9':'#32433f'}" stroke-dasharray="${i===3?'5 3':'2 4'}"/><text x="${x(i)}" y="347" text-anchor="middle" fill="${i===yr?'#defb85':'#b4c3bf'}">${2022+i}</text>`});svg+='</g>';
 list.forEach((n,k)=>{
 const col=palette[k],sel=n===focus;
 let mid=i=>positions[i][k].reduce((a,b)=>a+b)/2;
 svg+=`<g data-mn="${esc(n)}" tabindex="0" role="button" aria-label="${esc(n)}" fill="${col}" opacity="${sel?1:.7}"><text x="7" y="${mid(0)+5}" font-size="14" textLength="${short(n).length>17?156:Math.min(156,short(n).length*8.1)}">${esc(short(n))}</text><text x="1066" y="${mid(9)+5}" font-size="16" text-anchor="end">${fmt(val(data[9],n),2)}</text>`;
 data.forEach((a,i)=>{
 if(!a.v[n])return;
 let [t,b]=positions[i][k],X=x(i);
 if(i<9&&data[i+1].v[n]){
 let [u,w]=positions[i+1][k],C=X+40;
 svg+=`<path opacity="${i<3?.94:.52}" d="M${X} ${t}C${C} ${t} ${C} ${u} ${X+80} ${u}V${w}C${C} ${w} ${C} ${b} ${X} ${b}Z"><title>${esc(n)} · ${2022+i} → ${2023+i} · ${fmt(val(a,n),2)} → ${fmt(val(data[i+1],n),2)} ${unit}</title></path>`;
 }
 svg+=`<rect x="${X-1.5}" y="${t}" width="3" height="${b-t}"><title>${esc(n)} · ${2022+i} · ${money(a.v[n])} млрд ₽</title></rect>`;
 if(i===yr)svg+=`<circle cx="${X}" cy="${mid(i)}" r="${sel?5:3}" stroke="#101816" stroke-width="2"/>`;
 });svg+='</g>'});
 $('.mxplot').innerHTML=svg+'</svg>';
 $('#mxt').textContent=pct(target/100);$('#mxres').textContent=money(z.total*target/10000)+' млрд ₽ · '+when;
 $('#mxwhy').textContent='Оценка объёма сегмента — '+money(z.total)+' млрд ₽. Каждая дополнительная 0,01 п. п. соответствует '+fmt(z.total/10000,1)+' млн ₽ продаж. '+(future&&sc!==3?'При выбранной цели диапазон составляет '+money(m.paths[0][yr-4].total*target/10000)+'–'+money(m.paths[2][yr-4].total*target/10000)+' млрд ₽.':'')+' Это объём рынка в ценах сегмента до расчёта маржи.';
 $('#mxback').innerHTML=`<p>Модель выбрана по меньшей верхней границе WAPE за 2024 год. В 2025 году проверен однолетний прогноз для 20 компаний предыдущего рейтинга. У выбывших объём ограничен нулём и продажами на 20-м месте. Диапазоны ошибок предполагают сопоставимую группировку компаний. Это границы возможных значений, без вероятностной интерпретации. Новые участники исключены. На горизонте до 2031 года точность не установлена.</p>
 ${m.cv.map(c=>`<p>${c.year} · За пределами топ-20 — ${esc(c.dropped_names.join(', ')||'нет')}. Порог — ${fmt(c.cutoff)} млн ₽. WAPE модели по исходным 20 — ${bound(c,method)}. Перенос — ${bound(c,'last')}.</p><p>Только пересечение · ${c.n} компаний　/　WAPE по объёму продаж　·　изменение долей ${pct(c.trend)}　·　постоянные доли ${pct(c.fixed)}　·　перенос объёмов ${pct(c.last)}</p>`).join('')}
 <p>Выбранный вариант — ${m.trend?'затухающее изменение долей':'постоянные доли'}. Рост рынка задан медианой годовых логарифмических изменений за доступные годы с затуханием ×0,8 ежегодно. Для тренда долей берём 35% медианы логарифмических изменений непрерывного ряда с ограничением исходного темпа ±0,20 и тем же затуханием. При одной точке начальный тренд равен нулю. Доли нормируются вместе с остатком рынка. Состав компаний зафиксирован на 2025 год.</p>
 <p>Сценарии меняют годовой логарифмический темп рынка на ±0,03. Границы условные, без вероятностной интерпретации. Шок одинаков для всех компаний и не меняет доли. Объёмы номинальные. Патенты, новые регистрации, цены и тендеры по отдельным препаратам не моделируются.</p>`;
 $('#mxraw').innerHTML=`<p>Выбрано 80 строк · ${segs[j]}. Годовые топ-20 производителей. Госпитальные закупки и льготное обеспечение входят в рынок лекарств. Складывать три ряда нельзя. Группировка компаний соответствует ежегодным выпускам и может меняться.</p>
 <p>Для знаменателя берём середину пересечения интервалов, совместимых с суммами и округлением опубликованных долей до 0,1 п. п. Поэтому рассчитанные доли могут отличаться от опубликованных на сотые пункта.</p>
 ${m.raw.map((rs,i)=>`<details><summary>${2022+i}　·　${money(m.obs[i].lo)}–${money(m.obs[i].hi)} млрд ₽</summary>${url(m.refs[i],'DSM Group · рейтинг производителей')}<table><thead><tr><th>Производитель</th><th>млн ₽</th><th>Доля</th></tr></thead><tbody>${rs.map(r=>`<tr><td>${esc(r[0])}</td><td>${fmt(r[1])}</td><td>${pct(r[2])}</td></tr>`).join('')}</tbody></table></details>`).join('')}`;
 }
 root.addEventListener('click',ev=>{let b=ev.target.closest('[data-mj],[data-mn],[data-mu]');if(!b)return;if(b.dataset.mj!=null){j=+b.dataset.mj;focus=prior[j][0]}else if(b.dataset.mn)focus=b.dataset.mn;else share=!!+b.dataset.mu;draw()});
 root.addEventListener('keydown',ev=>{if(ev.target.hasAttribute('data-mn')&&['Enter',' '].includes(ev.key)){ev.preventDefault();focus=ev.target.dataset.mn;draw();$('.mxplot [data-mn="'+focus+'"]').focus()}});
 $('#mxfirm').onchange=e=>{focus=e.target.value;draw()};$('#mxsc').onchange=e=>{sc=e.target.selectedIndex;draw()};$('#mxy').oninput=e=>{yr=+e.target.value;draw()};$('#mxgoal').oninput=e=>{target=+e.target.value;draw()};draw()
}

function legacyFirms(root,d){
 const cs=d.companies,rows=cs.flatMap((c,j)=>c.evidence.map(v=>({...v,j}))),seg=unique(rows.map(v=>v.segment)),routes=unique(rows.map(v=>v.route));
 root.innerHTML=`<small>ПРОДУКТОВАЯ ПОЛИТИКА　/　РОССИЯ</small><h2>Источники по продуктовым стратегиям</h2><p>Каждая линия ведёт к карточке источника ниже. Несколько нитей могут относиться к одному проекту. Это выборка сообщений, без оценки долей продаж или частоты выбора стратегии.</p><div class="rvswitch"></div><div class="rvnet"></div><div class="rvfacts"></div>`;
 const $=s=>root.querySelector(s);
 function render(focus=0,selected=-1){
 let c=cs[focus];
 $('.rvswitch').innerHTML=cs.map((v,i)=>`<button data-c="${i}" aria-pressed="${focus===i}">${esc(v.name)}</button>`).join('')+`<button data-c="-1" aria-pressed="${focus===-1}">Все</button>`;
 const y=(i,n)=>55+330*(i+.5)/n;
 let html=`<svg viewBox="0 0 1080 415"><g class="rvmicro"><text x="12" y="22">КОМПАНИЯ</text><text x="538" text-anchor="middle" y="22">НАПРАВЛЕНИЕ</text><text x="900" y="22">МАРШРУТ</text></g>`;
 const active=r=>selected>=0?rows[selected]===r:focus<0||focus===r.j;
 let off=(r,list)=>6*(list.indexOf(r)-(list.length-1)/2);
 for(let r of [...rows].sort((a,b)=>+active(a)-+active(b))){
  let a=y(r.j,cs.length)+off(r,rows.filter(v=>v.j===r.j)),b=y(seg.indexOf(r.segment),seg.length)+off(r,rows.filter(v=>v.segment===r.segment)),z=y(routes.indexOf(r.route),routes.length)+off(r,rows.filter(v=>v.route===r.route)),col=palette[seg.indexOf(r.segment)];
  let path=`M180 ${a} C310 ${a} 306 ${b} 447 ${b} M625 ${b} C768 ${b} 760 ${z} 883 ${z}`;
  html+=`<g data-r="${rows.indexOf(r)}" tabindex="0" role="button" aria-label="${esc(cs[r.j].name+' · '+r.segment+' · '+r.route)}"><title>${esc(r.note)}</title><path d="${path}" stroke="${col}" stroke-width="4.5" opacity="${active(r)?.84:.14}" fill="none"/><path d="${path}" stroke="transparent" fill="none" stroke-width="10"/></g>`
 }
 for(let [i,v] of cs.entries())html+=`<text x="12" data-c="${i}" fill="${focus===i?'#dffc84':'#edece6'}" y="${y(i,cs.length)+5}">${esc(v.name)}</text>`;
 seg.forEach((v,i)=>html+=`<text x="536" text-anchor="middle" y="${y(i,seg.length)+5}" fill="${palette[i]}">${esc(v)}</text>`);
 routes.forEach((v,i)=>html+=`<text x="900" y="${y(i,routes.length)+5}" fill="#e3ede8">${esc(v)}</text>`);
 $('.rvnet').innerHTML=html+'</svg>';
 $('.rvfacts').innerHTML=`<h3>${c?esc(c.name):'Все наблюдения'}</h3>${c?`<p>${esc(c.summary)} ${esc(c.limits)}</p>`:''}${rows.filter(active).map(r=>`<article><small>${esc(cs[r.j].name)}　/　${esc(r.date)} · ${esc(r.segment)} → ${esc(r.route)}</small><p>${esc(r.note)}</p>${url(r.url,r.source)}</article>`).join('')}<p><a href="#atlas/fast/outlook">Оценить приоритеты «Изварино» ↗</a></p>`
 }
 root.onclick=ev=>{let b=ev.target.closest('[data-c],[data-r]');if(!b)return;if(b.dataset.c!=null)render(+b.dataset.c);else render(rows[+b.dataset.r].j,+b.dataset.r)};
 root.onkeydown=ev=>{if(ev.key==='Enter'&&ev.target.hasAttribute('data-r'))render(rows[+ev.target.dataset.r].j,+ev.target.dataset.r)};
 render()
}
function outlook(root,d){
 let series=d.series.filter(s=>s.available),focus=0,wt=55,year=2031,sc='value',pressure=series.map(()=>0);
 const $=s=>root.querySelector(s);
 const fit=series.map(s=>{let z=d.companies[0].evidence.filter(v=>v.segment===s.segment);return z.some(v=>v.route==='Разработка')?100:z.some(v=>v.route==='Производство')?75:z.length?50:null});
 const steps={'ВИЧ':'Сопоставить антиретровирусную линейку с закупками. Сначала проверить незакрытые потребности и конкуренцию по цене. Возможны разработка улучшенной формы или дженерик после проверки прав.','РМЖ':'Выделить подтип и линию терапии. Сравнить партнёрство и лицензию с разработкой. Для биопрепаратов отдельно подтвердить площадку и права.','Эндокринология':'Уточнить целевую группу, доступные формы и ценовую конкуренцию. Наличие эндокринологического портфеля не подтверждает готовность выпускать инсулин.','Антибиотики':'Нужно выделить стационарный спрос и показания именно для грамотрицательных инфекций. Общее потребление не разрешает такой вывод.'};
 function value(s,y,k){return s.fit.find(v=>v.year===y)[k]}
 function score(s,j,y){
 let growth=value(s,y,sc)/value(s,2026,sc)-1,trend=Math.min(100,Math.max(0,50+200*growth)),core=(100-wt)*trend/100-pressure[j];
 return {j,s,growth,trend,low:Math.max(0,core+wt*(fit[j]??0)/100),high:Math.max(0,core+wt*(fit[j]??100)/100)}
 }
 root.innerHTML=`<small>ИЗВАРИНО ФАРМА　/　СЦЕНАРНАЯ МОДЕЛЬ РФ</small><h2>Приоритеты исследований до 2031 года</h2><p>Четыре ряда с разными единицами. Сравниваем темпы изменения внутри каждого направления. Балл определяет очередь экспертизы. Он не измеряет прибыль или вероятность успеха.</p>
 <div class="rvtools rvmodes"><button data-sc="low">Нижняя граница</button><button data-sc="value">Ансамбль</button><button data-sc="high">Верхняя граница</button></div>
 <div class="rvweights"><label>Горизонт　<b>2031</b><input aria-label="Горизонт" type="range" min="2026" max="2031" value="2031"></label><label>Вес соответствия портфелю　<b>55%</b><input aria-label="Вес портфеля" type="range" min="0" max="100" value="55"></label></div>
 <div class="rvrank"></div><p>Кольцо — модельная база 2026 года, точка — выбранный год. Отрезок вместо точки означает, что соответствие портфелю неизвестно. Нажмите строку для разбора.</p>
 <div class="rvanalysis"></div><details class="rvmethod"><summary>Формулы, проверка на прошлом и допущения</summary>
 <p>Доступны наблюдения до 2023 или 2024 года. Даже база 2026 рассчитана. Внутри ряда сравниваются последнее значение, устойчивый логарифмический тренд Тейла — Сена с затуханием 0,85 и постоянный темп между концами периода. Окно — до 9 последних наблюдений. Границы — минимум и максимум трёх моделей, без вероятностной интерпретации.</p>
 <p>Начиная с четырёх наблюдений, на каждом срезе учитывается только прошлое. После трёх годовых ошибок вес модели пропорционален 1 / (0,02 + средняя абсолютная относительная ошибка), с 25% равномерного смешивания. До этого применяется последнее значение. Для каждого горизонта WAPE = 100 × сумма абсолютных ошибок / сумма фактов. Если пятилетнего теста нет или результат хуже простого переноса, прогноз используйте только как стресс-сценарий.</p>
 <p>Балл = вес профиля × соответствие + остаточный вес × динамика − ручной штраф конкуренции, с нижней границей 0. Разработка в сегменте — 100, производство — 75, карточка в портфеле — 50, без сведений — интервал 0–100. Динамика начинается с 50, за каждый процент изменения с 2026 года прибавляется 2 пункта в диапазоне 0–100. Это редактируемый сценарий с условной шкалой. В нём нет фактических долей рынка, цен, патентов или данных о марже.</p>
 <p>${url('https://otexts.com/fpptr/tscv.html','Проверка на временных срезах')}　${url('https://pubmed.ncbi.nlm.nih.gov/27021745/','ISPOR · многокритериальный анализ')}　${url('https://pubmed.ncbi.nlm.nih.gov/17888098/','ISPOR · влияние на бюджет')}</p></details>`;
 function draw(){
 root.querySelectorAll('[data-sc]').forEach(v=>v.setAttribute('aria-pressed',String(v.dataset.sc===sc)));
 const ranks=series.map((s,i)=>score(s,i,year)).sort((a,b)=>b.low-a.low);
 $('.rvrank').innerHTML=ranks.map(r=>{
  let base=score(r.s,r.j,2026),c=palette[r.j];
  return `<button data-s="${r.j}" aria-pressed="${focus===r.j}"><span>${esc(r.s.segment)}<small>${fit[r.j]===null?'Профиль не определён':'Профиль · '+fit[r.j]+' / 100'}</small></span><svg viewBox="0 0 440 32"><path stroke="#34463e" d="M10 16H430"/><path stroke="${c}" stroke-width="3" d="M${10+base.low*4.2} 16H${10+r.low*4.2}"/><circle cx="${10+base.low*4.2}" cy="16" r="6" stroke="${c}" fill="#111916"/><path stroke="${c}" stroke-width="9" opacity=".45" d="M${10+r.low*4.2} 16H${10+r.high*4.2}"/><circle cx="${10+r.low*4.2}" cy="16" r="4" fill="${c}"/></svg><b>${fmt(base.low)}${base.high!==base.low?'–'+fmt(base.high):''} → ${fmt(r.low)}${r.high!==r.low?'–'+fmt(r.high):''}</b></button>`
 }).join('');
 let s=series[focus],r=score(s,focus,year),lo=s.points[0].year,last=s.points.at(-1),ymax=Math.max(...s.points.map(v=>v.value),...s.fit.map(v=>v.high))*1.08,ymin=.88*Math.min(...s.points.map(v=>v.value),...s.fit.map(v=>v.low)),X=t=>15+650*(t-lo)/(2031-lo),Y=v=>200-175*(v-ymin)/(ymax-ymin),pts=(a,k)=>a.map(o=>X(o.year)+','+Y(o[k])).join(' '),v=value(s,year,sc);
 let cv=b=>b.n?`${b.n} срезов · ${fmt(b.model,2)}% против ${fmt(b.base,2)}%`:'нет подходящих срезов';
 let warning=!s.cv5.n?'Нет независимых пятилетних срезов внутри ряда.':s.cv5.model>=s.cv5.base?'На пятилетних срезах преимущества перед переносом последнего значения нет.':'Срезов мало для подтверждения устойчивого преимущества.';
 $('.rvanalysis').innerHTML=`<div><small>${esc(s.metric)}</small><h3>${fmt(v,v>100?0:2)} ${esc(s.unit)} · ${year}</h3>
 <svg viewBox="0 0 690 238" class="rvchart"><rect x="${X(last.year)}" y="10" width="${665-X(last.year)}" height="194" fill="#22302c"/><polygon points="${pts(s.fit,'high')} ${pts([...s.fit].reverse(),'low')}" fill="#b7a0ff" opacity=".22"/><polyline points="${pts(s.points,'value')}" fill="none" stroke="#a9c6fc" stroke-width="3"/><polyline points="${pts(s.fit,sc)}" fill="none" stroke="#dcfc84" stroke-width="3" stroke-dasharray="6 4"/>
 ${s.points.map(p=>`<circle cx="${X(p.year)}" cy="${Y(p.value)}" r="4" fill="#a9c6fc"><title>${p.year} · ${fmt(p.value,2)}</title></circle>`).join('')}
 <circle cx="${X(year)}" cy="${Y(v)}" r="6" fill="#dcfc84"/>${[lo,last.year,2031].map(t=>`<text x="${X(t)}" y="225" text-anchor="${t===lo?'start':t===2031?'end':'middle'}" fill="#b8c9c3">${t}</text>`).join('')}</svg>
 <p>Голубой — наблюдения. Пунктир — сценарий. Полоса — разброс моделей. Изменение с 2026 года · ${fmt(100*r.growth)}%.</p>
 <details><summary>Исходные значения и веса</summary><p>${s.points.map(p=>p.year+' · '+fmt(p.value,2)).join('　')}</p><p>Перенос / затухание / темп · ${s.weights.map(v=>fmt(v*100)+'%').join(' / ')}</p></details>
 ${url(last.url,last.source)}</div>
 <div><h4>${esc(s.segment)} · что проверить</h4><p>${esc(steps[s.segment])}</p><label>Штраф за конкуренцию · <output>${pressure[focus]}</output> п.<input aria-label="Сценарный штраф" type="range" min="0" max="50" value="${pressure[focus]}"></label>
 <p>Ошибка WAPE · ансамбль против переноса<br>Год · ${cv(s.cv1)}<br>Пять лет · ${cv(s.cv5)}</p><strong>${warning}</strong><p>${esc(s.limits)}</p><a href="#atlas/fast/firms">Проверить основание профиля ↗</a></div>`;
 $('.rvanalysis input').onchange=ev=>{pressure[focus]=+ev.target.value;draw()};$('.rvanalysis input').oninput=ev=>$('.rvanalysis output').value=ev.target.value
 }
 let [a,b]=root.querySelectorAll('.rvweights input');a.oninput=()=>{year=+a.value;a.parentNode.querySelector('b').textContent=year;draw()};b.oninput=()=>{wt=+b.value;b.parentNode.querySelector('b').textContent=wt+'%';draw()};
 root.onclick=ev=>{let btn=ev.target.closest('button');if(!btn)return;if(btn.dataset.s!=null)focus=+btn.dataset.s;if(btn.dataset.sc)sc=btn.dataset.sc;draw()};draw()
}
})();
