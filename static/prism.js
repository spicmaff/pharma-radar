(()=>{
'use strict';
const e=x=>String(x??'').replace(/[&<>"']/g,t=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[t]));
const full='7530b997d9aa43bbad4efa0d97693c1b',fast='ed14dead986e42deba710ef375103bc3',labels=['Численный исход','Сравнение','Данные безопасности','Статья с NCT','Возможные конкуренты','Права в РФ','Площадка','Рынок РФ','Финансирование'];
const link=(i,t)=>`<a href="#atlas/prism/${i}">${t} ↗</a>`;
const yes=v=>v===true||Number(v)>0;
const num=v=>v==null?'—':typeof v==='boolean'?(v?'да':'нет'):e(v);
const cardLabel=r=>r.indication.slice(0,2).join(' · ')||'Показание не определено';
const rounded=n=>Number(n).toLocaleString('ru-RU',{maximumFractionDigits:2});
function swing(v,r){
 if(!v.example||!v.swing)return '';
 const m=v.example;
 return `<div class="pswing"><label>Условный балл · ${e(v.label)}<input type="range" min="0" max="100" value="0" data-left="${e(v.left)}" data-right="${e(v.right)}" data-min="${m.gap_start}" data-max="${m.gap_end}"></label><output>0 / 100 · впереди ${e(v.right)} на ${rounded(-m.gap_start)} п.</output><p>Порядок меняется около ${rounded(-100*m.gap_start/v.swing)} из 100. Это условный пример для пары, не прогноз. Другие пропуски зафиксированы на следующих баллах.</p><small>${Object.entries(m.fixed).map(([k,z])=>e(r.labels?.[k]||k)+' '+rounded(z)).join(' · ')}</small></div>`
}
document.addEventListener('input',ev=>{
 let t=ev.target;if(!t.matches('.pswing input'))return;
 let d=t.dataset,delta=+d.min+(d.max-d.min)*t.value/100;
 t.closest('.pswing').querySelector('output').textContent=t.value+' / 100 · '+(Math.abs(delta)<1e-6?'равенство':'впереди '+(delta>0?d.left:d.right)+' на '+rounded(Math.abs(delta))+' п.')
});

function next(r){
 let p=r.priority;
 return `<section class="prnext"><small>СЛЕДУЮЩАЯ ПРОВЕРКА · ИСХОДНЫЙ СРЕЗ　/　${e(r.study||'КАРТОЧКА')}</small><h3>${e(p.summary)}</h3>${p.checks.slice(0,4).map((v,i)=>`<details ${i?'':'open'}><summary>${e(v.label)} <b>${v.swing==null?'сначала':rounded(v.swing)+' п.'}</b></summary><p>${e(v.reason)} ${v.left?e(v.left)+' ↔ '+e(v.right):''}</p>${swing(v,r)}</details>`).join('')}${p.joint?`<p>Совместный разброс · ${e(p.joint.labels.join(' + '))} · ${rounded(p.joint.swing)} п.</p>`:''}<p>${e(p.caveat)}</p></section>`
}
function contexts(r){
 return `<section class="prctx"><small>ПРЕПАРАТ × ПРОТОКОЛ　/　${r.protocols}</small><h3>Основания по протоколам</h3><p>Отдельная проверка роли и данных по каждому NCT. Перечень заболеваний не определяет точную когорту. ★ — опорный протокол исходного досье.</p>${r.contexts.map(v=>`<details ${v.reference?'open':''}><summary>${v.reference?'★ ':''}${e(v.nct)} · ${e(v.indications.join(' / '))}　<b>${e(r.tasks_map[v.task])}</b></summary><p>${e(v.role)} · ${e(v.phase)} · ${e(v.status)}<br>Численные первичные точки · ${num(v.numerical)} из ${num(v.planned)}　Сравнения · ${num(v.contrasts)}　Безопасность представлена · ${num(v.safety)}　Статьи с NCT · ${num(v.linked)}</p><a href="https://clinicaltrials.gov/study/${encodeURIComponent(v.nct)}" target="_blank" rel="noopener">Первичная запись ↗</a></details>`).join('')||'Связанный NCT отсутствует. Сверьте регистрационную запись.'}</section>`
}
window.prismBrief=(a)=>a.prism?`<div class="pr">${next(a.prism)}${contexts(a.prism)}${window.prismCard(a)}</div>`:'';
const matrix=(call,id)=>call('prism/matrix',{id});
function paired(a,b){
 const by=new Map(b.rows.map(r=>[r.key,r]));
 const rows=a.rows.filter(r=>by.has(r.key));
 if(rows.length!==a.total||rows.length!==b.total)return 'Снимки несопоставимы';
 return `<section class="prgap"><small>ПРОВЕРКА ПО КАЖДОЙ ПОЗИЦИИ · ${rows.length}</small><h3>Полнота данных по режимам анализа</h3><p>Полосы показывают число карточек с данными. FAST · сиреневый, полный · салатовый. Справа указано, где сведения были только в полном разборе.</p>${[0,1,2,3,4].map(j=>{
 const f=rows.filter(r=>yes(r.values[j])).length,t=rows.filter(r=>yes(by.get(r.key).values[j])).length,lost=rows.filter(r=>!yes(r.values[j])&&yes(by.get(r.key).values[j]));
 return `<details><summary><span>${labels[j]}　${f} / ${t}</span><svg viewBox="0 0 400 20"><path stroke="#bd9bfa" stroke-width="6" d="M0 5H${400*f/rows.length}"/><path stroke="#dffc84" stroke-width="6" d="M0 15H${400*t/rows.length}"/></svg><b>${lost.length}</b></summary><p>${lost.length?lost.slice(0,20).map(r=>e(r.name)).join(' · ')+(lost.length>20?' …':''):'Нет дополнительных позиций по этому признаку.'}</p></details>`}).join('')}<p>Связь с NCT указывает на упоминание опорного исследования. Кандидаты в конкуренты требуют сверки показания. Пропуск поиска не означает отсутствие данных.</p>${link(full,'Сопоставить досье')}</section>`
}
window.prismGap=async(el,call)=>{
 try{const [a,b]=await Promise.all([matrix(call,fast),matrix(call,full)]);if(el.isConnected)el.innerHTML=paired(a,b)}catch(err){el.textContent=err.message}
};
function cohort(el){
 el.innerHTML=`<section class="pco"><small>УСЛОВНЫЙ ПРИМЕР　/　1 000 ПАЦИЕНТОВ</small><h2>Границы численности целевой когорты</h2><p>150 с маркером, 350 без маркера. Для 500 статус неизвестен. Сдвиньте ползунки, чтобы увидеть, как обследование сужает границы.</p><div class="pcols"><div><svg viewBox="0 0 500 200" role="img" aria-label="Тысяча пациентов"></svg><p>● Выявлен　 <span>● Не выявлен</span>　 ○ Нет теста</p></div><div><strong></strong><label>Дополнительно обследовано <output></output><input type="range" min="0" max="500" step="1" value="0"></label><label>Из них с маркером <output></output><input type="range" min="0" max="0" value="0"></label><p class="pcresult"></p></div></div></section>`;
 let [t,n]=el.querySelectorAll('input'),[ot,on]=el.querySelectorAll('output');
 function draw(){
 n.max=t.value;n.value=String(Math.min(+t.value,+n.value));ot.value=t.value;on.value=n.value;let lo=150+(+n.value),hi=lo+500-Number(t.value);
 el.querySelector('strong').textContent=lo===hi?lo:lo+'–'+hi;
 el.querySelector('svg').innerHTML=Array.from({length:1000},(_,i)=>`<circle cx="${5+i%50*10}" cy="${5+Math.floor(i/50)*10}" r="3.3" stroke="${i<lo?'#dffc84':i<lo+1000-hi?'#92bbfa':'#586866'}" fill="${i<lo?'#dffc84':i<lo+1000-hi?'#92bbfa':'none'}"/>`).join('');
 el.querySelector('.pcresult').textContent='Возможное число пациентов с маркером. Осталось без теста · '+(hi-lo)+'. Границы предполагают верную классификацию обследованных и не требуют случайного отбора.'
 }
 t.oninput=n.oninput=draw;draw()
}
function validation(el,d){
 el.innerHTML=`<div class="prvalid"><small>ПРОВЕРКА УТВЕРЖДЕНИЙ ПОСТЕРА</small><h2>Источники и проверка показателей</h2>${d.studies.map(v=>`<section><h3>${e(v.title)}</h3><p>${e(v.scope)}</p>${v.metrics.map(m=>`<div>${e(m.name)} <b>${e(m.value)} ${e(m.unit)}</b></div>`).join('')}<p>${e(v.limitations.join(' '))}</p><small>${e(v.source)}</small></section>`).join('')}<p><a href="https://pubmed.ncbi.nlm.nih.gov/32540231/" target="_blank" rel="noopener">Методы оценки ценности выборочной информации ↗</a>　<a href="https://clinicaltrials.gov/policy/protocol-definitions" target="_blank" rel="noopener">Определения ClinicalTrials.gov ↗</a></p></div>`
}

function board(el,d,call){
 const rows=d.rows,one=k=>rows.find(r=>r.key===k),picked=new Set(rows.slice(0,3).map(r=>r.key));let selected=rows.find(r=>r.key===location.hash.split('/')[3])||rows[0],page=1,serial=0;
 const mixed=rows.filter(r=>r.roles.length>1).length;
 const $=s=>el.querySelector(s);
 el.innerHTML=`<div class="pbar"><small>${d.speed==='fast'?'FAST':'ПОЛНЫЙ'}　/　${e(d.params?.start)} — ${e(d.params?.end)}</small><a href="#atlas/ask/${d.id}">Все досье и экспорт ↗</a></div><h2>Сравнительное досье</h2>
 <div class="pkpi">${[[rows.length,'позиций из '+d.total],[rows.reduce((a,r)=>a+r.protocols,0),'связей с протоколами'],[mixed,'с разными ролями'],[rows.filter(r=>r.groups>1).length,'с разными наборами диагнозов']].map(([v,n])=>`<div><b>${v}</b>${n}</div>`).join('')}</div>
 <details><summary>Охват и границы вывода</summary><p>${d.records} записей · ${d.ncts} NCT · исключено технических контролей и пустых названий ${d.excluded} · ошибок чтения протоколов ${d.errors??'—'} · недоступных карточек ${d.total-rows.length}. Единица учёта — название вмешательства и тип. Формы и синонимы могут повторяться. Разные диагнозы по протоколам ещё не доказывают различие когорт.</p>${d.notes.map(n=>`<p>${e(n)}</p>`).join('')}</details>
 <section class="pcompare"><div class="pbar"><h3>Сравнение досье</h3><button data-clear>Очистить выбор</button></div><div id="pset"></div><p>Первые четыре строки относятся к опорному протоколу. Счётчики отражают наличие данных, а не пользу. ○ — подтверждения нет, прочерк — данных нет или шаг отложен. Применимость конкурентов требует проверки.</p></section>
 <div class="pbar"><input type="search" placeholder="Название или NCT" aria-label="Найти позицию"><select aria-label="Фильтр разбора"><option value="">Все позиции</option><option value="mixed">Разные роли</option><option value="groups">Разные диагнозы</option>${Object.entries(d.tasks_map).map(([k,n])=>`<option value="${k}">${e(n)}</option>`).join('')}</select><span id="pcount"></span></div>
 <div class="pgrid"><div><div id="plist"></div><button data-more>Ещё 20 ↓</button></div><div id="pdetail"></div></div>`;
 function toggle(k){if(picked.has(k))picked.delete(k);else if(picked.size<5)picked.add(k);compare();list()}
 function compare(){
 let sel=[...picked].map(one);
 $('#pset').innerHTML=sel.length?`<div class="ptable"><table><thead><tr><th>До 5 позиций</th>${sel.map(r=>`<th><button data-pick="${r.key}" aria-label="Убрать ${e(r.name)}">×</button><button data-open="${r.key}">${e(r.name)}</button></th>`).join('')}</tr></thead><tbody>${['Действие','Протокол',...labels].map((n,j)=>`<tr><th>${n}</th>${sel.map(r=>{let v=r.values[j-2];return `<td>${j===0?e(r.title):j===1?e(r.study||'—'):yes(v)?`<b>● ${num(v)}</b>`:v==null?'—':'○'}</td>`}).join('')}</tr>`).join('')}</tbody></table></div>`:'Выберите до пяти позиций кнопкой «+» в списке ниже.'
 }
 function list(){
 let q=$('input').value.toLowerCase().trim(),f=$('select').value,arr=rows.filter(r=>(!q||[r.name,r.study,...r.indication,...(r.ncts||[])].join(' ').toLowerCase().includes(q))&&(!f||(f==='mixed'?r.roles.length>1:f==='groups'?r.groups>1:r.tasks[f])));
 $('#pcount').textContent=arr.length+' / '+rows.length;
 $('#plist').innerHTML=arr.slice(0,20*page).map(r=>`<div class="prow"><button data-pick="${r.key}" aria-label="Сравнить ${e(r.name)}" aria-pressed="${picked.has(r.key)}" ${!picked.has(r.key)&&picked.size>=5?'disabled':''}>${picked.has(r.key)?'✓':'+'}</button><button data-open="${r.key}" aria-pressed="${r===selected}"><b>${e(r.name)}</b><span>${e(r.title)} · ${r.protocols} NCT</span><svg width="124" height="10" aria-label="${r.known} из 9 признаков">${r.values.map((v,i)=>`<rect x="${i*14}" width="10" height="9" rx="2" fill="${yes(v)?i<4?'#c8a0fc':'#dcfa83':'#354840'}"><title>${labels[i]} · ${num(v)}</title></rect>`).join('')}</svg></button></div>`).join('')||'Совпадений нет';
 $('[data-more]').hidden=arr.length<=page*20;
 }
 async function open(k,scroll=false,deepen=false){
 let n=++serial;selected=one(k);list();let dest=$('#pdetail');dest.textContent='Сверяю позиции…';
 try{const result=await call(deepen?'prism/deepen':'prism/card',{id:d.id,key:k});if(n!==serial||!dest.isConnected)return;
 if(result.archived){window.radarDossierInformation.showArchive(dest,result.archived,d.id,k);return}
 let {card:a,review:r,mode,execution_summary}=result;
 dest.innerHTML=`${deepen?'<p class="padded">'+(mode==='paired'?'Поднято полное досье из парного прогона.':'Выполнен отдельный разбор одной позиции. Проверьте доступность источников.')+' Исходная таблица FAST сохранена.</p><button data-open="'+k+'">Вернуться к FAST</button>':r.gate?.deep===false?'<button data-deepen="'+k+'">Углубить только эту позицию ↗</button><br>':''}<small>${e(r.title)}</small><h3>${e(r.name)}</h3><p>${e(r.why)}</p>${window.radarExecution?.render(execution_summary)||''}${contexts(r)}${next(r)}${window.prismCard(a)}${window.fastCase(a)}`;
 if(scroll)dest.scrollIntoView({block:'start'})
 }catch(err){dest.textContent=err.message}
 }
 el.onclick=ev=>{let btn=ev.target.closest('button');if(!btn)return;let t=btn.dataset;if(t.deepen)open(t.deepen,true,true);if(t.pick)toggle(t.pick);if(t.open)open(t.open,true);if(t.clear!=null){picked.clear();list();compare()}if(t.more!=null){page++;list()}};
 $('input').oninput=$('select').onchange=()=>{page=1;list()};compare();list();if(selected){if(location.hash.split('/')[3]){picked.clear();picked.add(selected.key);compare();list()}open(selected.key,!!location.hash.split('/')[3])}
}
window.mountPrism=async(el,call)=>{
 let key=location.hash.split('/')[2]||full,id=/^[a-f0-9]{32}$/.test(key)?key:full;
 el.innerHTML=`<div class="pr plab"><div id="pwork">Загрузка реестра…</div></div>`;
 let target=el.querySelector('#pwork');
 try{if(key==='deal')window.prismEconomy(target);else if(key==='cohort')cohort(target);else if(key==='proof')validation(target,await call('prism/validation',{}));else board(target,await matrix(call,id),call)}
 catch(err){target.textContent=err.message;console.error(err)}
};
})();
