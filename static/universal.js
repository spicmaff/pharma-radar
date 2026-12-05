'use strict';
const $=id=>document.getElementById(id);
const fmt=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2}),n=v=>v==null?'—':typeof v==='number'?fmt.format(v):String(v);
const esc=v=>String(v??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const kinds={molecule:'Молекулярный',cell:'Клеточный',unknown:'Не определен',antibody:'Антитело',adc:'ADC'};
const eventNames={first_posted:'Первое размещение',updated:'Обновление',results_posted:'Результаты',decision:'Решение ЕС',nol_decision:'No-objection letter (Канада)',national_clinical_records:'Национальный реестр'};
const sourceNames={ctgov:'ClinicalTrials.gov',ctgov_full:'ClinicalTrials.gov',ctis:'CTIS · ЕС',jrct:'jRCT · Япония',umin:'UMIN-CTR · Япония',cde:'CDE · Китай',chictr:'ChiCTR · Китай',pmda_drugs:'PMDA · отчеты о лекарствах',nmpa_public_notices:'NMPA · публичные сообщения',ctgov_asia_context:'CT.gov · связи с Азией',fda:'Drugs@FDA',orange:'Orange Book',ema:'EMA · лекарства',ema_variations:'EMA · изменения',fda_cber:'FDA CBER',pmda:'PMDA · отчеты',rxnorm:'RxNorm · prescribable',hgnc:'HGNC',chembl_structures:'ChEMBL · структуры',canada:'Health Canada',grls:'ГРЛС · КИ РФ',grls_drugs:'ГРЛС · регистрации',grls_prices:'ГРЛС · предельные цены',ca_protocol:'Health Canada · протоколы',ca_drugproduct:'Health Canada · препараты',ca_condition:'Health Canada · заболевания',ca_population:'Health Canada · популяции',ca_sponsor:'Health Canada · спонсоры',isrctn:'ISRCTN',cris:'CRIS',anzctr:'ANZCTR',ctri:'CTRI',rebec:'ReBEC',drks:'DRKS'};
const states={observed:'Наблюдение',derived:'Расчет',context:'Контекст',unknown:'Неизвестно',captured:'Снимок получен',partial:'Частично',partial_metadata_selection:'Частичная выборка',complete_metadata_selection:'Метаданные проверены',complete_snapshot_selection:'Выборка снимка проверена',partial_snapshot_selection:'Неполная проекция',unavailable:'Недоступно',unavailable_date_field:'Нет такого датированного поля',indexed:'Индекс проверен',exact_name_context:'Контекст совпадения имени',not_captured:'Нет снимка',model_output_not_admitted:'Ответ модели не прошел схему',hypothesis_tasks:'Гипотезы прошли схему',operator_assumption_only:'Условный расчет',calculated:'Рассчитано',rejected:'Отклонено',not_applicable:'Неприменимо',disabled:'Отключено',authorization_or_export_required:'Нужен разрешенный экспорт',authorized_export_imported:'Разрешенный файл импортирован',reference_context_only:'Контекст CT.gov',CTgov_context_only:'Контекст CT.gov',scope_unverified:'Предикаты не подтверждены',source_observations_recovered:'Первичные данные извлечены',attempted_no_admissible_source:'Проверено, допустимый источник не найден',not_selected_for_network:'Не отобрано для сетевой проверки',source_parsed:'Источник разобран'};
const colors={observed:'#63d9b6',derived:'#78b9ed',context:'#d5b37a',unknown:'#536b7d',first_posted:'#65d9b6',updated:'#547f9b',results_posted:'#f0b970'};
let plan=null,report=null,rid=null,cid=null,coffset=0,loffset=0,eschema=null,selectedSubject=null,activeJob=null;
const html=(id,x)=>$(id).innerHTML=x;
const text=(id,x)=>$(id).textContent=x;
function url(u){try{let x=new URL(u);return /^https?:$/.test(x.protocol)?x.href:null}catch{return null}}
function link(u,t){let v=url(u);return v?'<a target="_blank" rel="noopener noreferrer" href="'+esc(v)+'">'+esc(t||u)+' ↗</a>':esc(t||u)}
function badge(s){let cl=['observed','derived','captured','indexed','complete_metadata_selection','complete_snapshot_selection','calculated','hypothesis_tasks'].includes(s)?'ok':/partial|unknown|context|date_field|not_admitted|assumption/.test(s||'')?'warn':/unavailable|rejected/.test(s||'')?'bad':'info';return '<span class="badge '+cl+'">'+esc(states[s]||s||'—')+'</span>'}
function empty(s){return '<div class="empty">'+esc(s)+'</div>'}
function pre(x){return '<pre>'+esc(JSON.stringify(x,null,2))+'</pre>'}
function details(label,x){return '<details><summary>'+esc(label)+'</summary>'+pre(x)+'</details>'}
function kv(k,v){return '<div class="kv"><span>'+esc(k)+'</span><strong>'+esc(n(v))+'</strong></div>'}
function table(headers,rows){return rows.length?'<div class="table-wrap"><table><thead><tr>'+headers.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>':empty('Нет записей в выбранной области.')}
function bars(data,labels={},c='#5ce0bc'){const a=Object.entries(data||{}),m=Math.max(1,...a.map(x=>+x[1]||0));return a.length?a.map(([k,v])=>'<div class="bar"><span>'+esc(labels[k]||k)+'</span><div class="track"><i style="width:'+Math.min(100,Math.max(0,+v/m*100))+'%;background:'+(colors[k]||c)+'"></i></div><b>'+esc(n(v))+'</b></div>').join(''):empty('Недостаточно данных.')}
function kpis(a){return a.map(([l,v,s])=>'<div class="kpi"><span>'+esc(l)+'</span><b>'+esc(n(v))+'</b><span>'+esc(s)+'</span></div>').join('')}
function timeline(data){
 const rows=Object.entries(data||{});if(!rows.length)return empty('Нет датированных событий.');
 // Aggregate to years for long histories, preserve complete month table in JSON.
 let a=rows;
 if(a.length>18){const by={};for(const [m,v] of a){let y=m.slice(0,4);by[y]??={};for(const [k,n] of Object.entries(v))by[y][k]=(by[y][k]||0)+n}a=Object.entries(by)}
 const mx=Math.max(1,...a.map(([,v])=>Object.values(v).reduce((s,x)=>s+x,0)));
 return '<div class="chart">'+a.map(([m,v])=>{let total=Object.values(v).reduce((s,x)=>s+x,0);return '<div class="chart-col" title="'+esc(m+' '+JSON.stringify(v))+'"><strong>'+esc(n(total))+'</strong><div class="stack" style="height:'+Math.max(1,total/mx*81)+'%">'+['first_posted','updated','results_posted'].map(k=>'<i style="display:block;height:'+(100*(v[k]||0)/Math.max(1,total))+'%;background:'+colors[k]+'"></i>').join('')+'</div><small>'+esc(m)+'</small></div>'}).join('')+'</div><div class="legend">'+['first_posted','updated','results_posted'].map(k=>'<span><i class="swatch" style="background:'+colors[k]+'"></i>'+esc(eventNames[k])+'</span>').join('')+'</div>'
}
function err(e){let s=e?.message||String(e);$('error').hidden=false;text('error',s)}
function clearError(){$('error').hidden=true;text('error','')}
function safe(fn){return async ev=>{if(ev)ev.preventDefault();clearError();try{await fn(ev)}catch(e){err(e)}}}
async function req(op,b={},binary=false){
 const r=await fetch('/api/universal/'+op,{method:'POST',headers:{'Content-Type':'application/json','X-Radar-UI':'1'},body:JSON.stringify(b)});
 if(!r.ok){let m='Ошибка '+r.status;try{m=(await r.json()).error||m}catch{}throw Error(m)}
 return binary?r.blob():r.json()
}
async function tab(t){for(const x of ['research','sources','molecule','economics'])$('tab-'+x).hidden=x!==t;document.querySelectorAll('[data-tab]').forEach(x=>x.classList.toggle('active',x.dataset.tab===t));if(t==='sources')await warehouse();if(t==='economics'&&!eschema)await economicForm()}
async function warehouse(){
 const w=await req('warehouse'),i=w.clinical_index||{},r=w.sources.find(x=>x.source==='ctis')||{},ind=w.identity||{};
 html('hero-stats',[['ClinicalTrials.gov',i.rows],['CTIS · ЕС',r.rows],['ГРЛС + цены',w.grls_index?.rows],['ChEMBL · структуры',w.structure_index?.rows]].map(([l,v])=>'<div class="hero-stat"><b>'+esc(n(v))+'</b><span>'+esc(l)+'</span></div>').join(''));
 html('warehouse','<div class="kpis">'+kpis([['CT.gov',i.rows,'Индекс текущего снимка'],['CTIS',r.rows,'Публичные метаданные'],['Связи с JP/CN',w.asia_links?.links,'Явные ID из CT.gov · не национальные записи'],['Связи RxNorm',w.rx_brand_index?.rows,'Однозначный бренд → вещество'],['Health Canada',w.sources.find(x=>x.source==='canada')?.rows,'Снимок публичного API'],['ГРЛС + цены',w.grls_index?.rows,'Датированные строки'],['ChEMBL',w.structure_index?.rows,'Структурный индекс'],['Свободно, ГиБ',Math.floor(w.disk_free_bytes/1073741824),'Резерв '+Math.round(w.reserve_bytes/1073741824)+' ГиБ'],['Ошибки CT.gov',i.invalid,'Валидация при индексации'],['Сверка CT.gov',i.count_equal?'Да':'—','С независимым API']])+'</div><div class="notice">Снимки имеют собственные версии и ограничения. Получение файла не означает полноту национального реестра или право на произвольное переиспользование. Для исторических срезов нужны исторические версии.</div><div class="source-grid">'+w.sources.map(x=>'<article class="source-card"><h3>'+esc(sourceNames[x.source]||x.source)+'</h3>'+badge(x.status)+kv('Строк / файлов',x.rows??x.members)+kv('Дата получения',x.captured_at?.slice(0,10))+kv('Размер, МБ',x.bytes!=null?Math.round(x.bytes/1e6*100)/100:null)+(x.expected_rows?kv('Объем официального поиска',x.expected_rows):'')+'<p class="small muted">'+esc(x.scope||x.reason||x.error||'Исходный снимок сохранен.')+'</p>'+(x.sha256?'<details><summary>SHA-256</summary><p class="hash">'+esc(x.sha256)+'</p></details>':'')+'<p>'+link(x.url,'Источник')+(x.terms?' · '+link(x.terms,'Условия'):'')+'</p></article>').join('')+'</div>');
}
async function examples(){
 const a=await req('examples');
 html('examples',a.length?a.map(x=>'<button class="example" data-load="'+esc(x.id)+'"><span class="overline">СОХРАНЕННОЕ ДОСЬЕ</span><b>'+esc(x.label)+'</b><span>'+esc(n(x.summary.raw_protocols))+' NCT · '+esc(n(x.summary.candidate_label_groups))+' групп · '+esc(x.created_at.slice(0,10))+'</span><span class="arrow">Открыть исследование →</span></button>').join(''):empty('Готовых исследований пока нет.'));
}
async function parse(){
 plan=await req('parse',{question:$('question').value});$('plan').hidden=false;
 const p=plan;
 html('plan','<h3>План исследования '+badge(p.status)+'</h3>'+kv('Объект',p.condition||p.products.join(', ')||p.identifiers.join(', ')||p.classes.join(', '))+kv('Период',p.start+' — '+p.end)+kv('Дата среза',p.as_of)+kv('Реестры',p.registries.join(' · '))+kv('Модальности',p.modalities.map(x=>kinds[x]||x).join(' · '))+kv('События',p.events.map(x=>eventNames[x]||x).join(', '))+kv('Фазы',p.phases.join(', ')||'Все')+(p.issues.length?'<div class="notice warn">Нужен специализированный маршрут. Ограничения не удалены: '+esc(p.issues.map(x=>x.text?x.text+': '+x.reason:x.reason).join('; '))+'</div>':'<button id="submit-plan" class="primary">Запустить исследование</button>')+details('Семантический контракт и преобразования',{rewrites:p.rewrite_receipts,issues:p.issues,hash:p.plan_sha256,obligations:p.obligations}));
}
async function submit(){
 if(!plan||plan.status!=='admitted')throw Error('Сначала проверьте запрос');
 if(plan.question!==$('question').value)throw Error('Запрос изменился. Проверьте план повторно.');
 const x=await req('submit',{question:plan.question,plan_sha256:plan.plan_sha256,network:$('network').checked,neural:$('neural').checked});activeJob=x.id;sessionStorage.setItem('ur-job',x.id);$('progress').hidden=false;await poll(x.id)
}
async function poll(id){
 if(activeJob&&activeJob!==id)return;activeJob=id;
 const p=await req('status',{id});$('progress').hidden=false;
 html('progress','<div class="progress-line">'+(['running','queued'].includes(p.status)?'<span class="spinner"></span>':'')+'<b>'+esc(p.stage)+'</b> '+badge(p.status)+'</div><p>'+esc(p.detail)+'</p><p class="muted small">'+esc(n(p.seconds))+' с · '+esc(id)+'</p>');
 if(p.status==='complete'){activeJob=null;sessionStorage.removeItem('ur-job');await examples();await load(id)}
 else if(['running','queued'].includes(p.status)){setTimeout(()=>poll(id).catch(err),1800)}
 else{activeJob=null;sessionStorage.removeItem('ur-job')}
}
function mini(g){return '<article class="candidate"><div>'+badge(g.kind==='unknown'?'unknown':g.canonical_id?'observed':'context')+'</div><h4>'+esc(g.name)+'</h4><p>'+esc(kinds[g.kind]||g.kind)+' · '+esc(g.phases.join(' / ')||'Фаза не установлена')+'</p><div class="mini-kpi">'+esc(n(g.signals.trials))+' <span class="small muted">протоколов</span></div><p>'+esc(g.action)+'</p><button data-card="'+esc(g.id)+'">Досье →</button></article>'}
async function load(id){
 const v=await req('view',{id});rid=id;report=v;coffset=0;loffset=0;$('report').hidden=false;
 const s=v.summary,p=v.scope;
 text('report-title',p.condition||p.products.join(', ')||p.identifiers.join(', ')||p.classes.join(', ')||'Исследование');
 text('report-scope',p.start+' — '+p.end+' · срез '+p.as_of+' · '+p.registries.join(' / ')+' · '+n(v.execution.seconds)+' с');
 html('report-status','<b>'+esc(v.validation.valid?'Проверки внутренней согласованности пройдены':'Проверки не пройдены')+'</b><br>'+esc(v.status==='partial_evidence'?'Покрытие или доказательства частичны. Подтвержденного коммерческого рейтинга нет.':'Выборка текущего снимка выполнена; коммерческие доказательства остаются частичными.')+' Группы названий не равны числу новых уникальных лекарств.');
 $('report-status').className='notice'+(v.status==='partial_evidence'?' warn':'');
 html('kpis',kpis([['Протоколы CT.gov',s.raw_protocols,'Проецировано из '+n(v.selection.selected)],['События CT.gov',s.raw_events,'Датированные поля'],['Продуктовые группы',s.candidate_label_groups,'Не число уникальных лекарств'],['Идентифицировано',s.identity_verified_groups,'Каноническая метка'],['Национальные метаданные',v.national_count,'Без объединения с CT.gov'],['Научные расчеты',s.recovered_calculations,'Проверяемые входы']]));
 html('timeline',timeline(s.event_timeline));html('phases',bars(s.phases));html('modalities','<h4>Модальности</h4>'+bars(s.modalities,kinds));
 html('evidence',bars(s.metric_evidence_status,states));
 html('summary','<p>Найдено '+esc(n(s.candidate_protocols))+' протоколов с подходящими экспериментальными вмешательствами. '+esc(n(s.candidate_ci_groups))+' групп имеют связанные сравнительные интервалы уровня продукта. '+esc(n(s.shortlist))+' групп направлено на углубленную проверку.</p><div class="notice warn">Приоритет — готовность к научной проверке, не рекомендация к покупке или лицензированию.</div>'+kv('FDA точная метка',s.fda_exact_match_groups)+kv('Структуры с совпавшим InChIKey',s.validated_structures)+kv('Обогащенные досье',s.deep_candidates)+kv('Метки регистрации РФ',s.russian_registration_context_groups)+kv('Предельные цены РФ',s.russian_price_context_groups)+kv('Верифицированный рынок РФ',s.market_verified_groups)+kv('Модельные гипотезы',states[v.neural_recovery?.status]||v.neural_recovery?.status)+details('Модельный журнал',v.neural_recovery));
 showActivity(v.activity_forecast);
 showAsia(v.asia_context);
 showSelection(v);
 html('coverage',table(['Источник','Событие','Статус','Найдено','Обработано','Ограничения'],v.source_coverage.map(c=>[link(c.source_url,sourceNames[c.source]||c.source),esc(eventNames[c.event]||c.event),badge(c.status),esc(n(c.found)),esc(n(c.processed)),esc((c.reasons||[]).map(x=>typeof x==='string'?x:JSON.stringify(x)).join(' '))])));
 html('limits',v.limits.map(x=>'<p class="small muted">'+esc(x)+'</p>').join(''));
 html('shortlist',v.shortlist.map(id=>v.rows.find(g=>g.id===id)).filter(Boolean).map(mini).join('')||empty('Нет подтвержденных групп для углубления в этой выборке.'));
 $('filter').value='';candidateRows();await ledger();$('report').scrollIntoView({block:'start'}); 
}
function showSelection(v){
 const el=$('selection-controls'),s=v.selection||{},offset=s.offset||0,done=offset+(s.projected||0);el.hidden=!(s.selected>0);
 if(el.hidden)return;
 html('selection-controls','<h3>Обработка полной выборки</h3>'+kv('Всего отобрано NCT',s.selected)+kv('Эта часть',n(offset+1)+'–'+n(done))+'<div class="track"><i style="width:'+Math.min(100,done/s.selected*100)+'%"></i></div><p class="small muted">Срез и все выбранные идентификаторы сохранены. Отчеты по частям не складываются как уникальные препараты; следующие части используют тот же снимок.</p><div class="row"><button id="all-selection">Весь список NCT</button>'+(done<s.selected?'<button id="continue-selection" class="primary">Обработать следующую часть →</button>':'')+'</div>');
}
function showAsia(a){
 const panel=$('asia-panel');panel.hidden=!a||!a.status||a.status==='not_requested';
 if(panel.hidden)return;
 const counts=a.counts||{};
 html('asia-context','<p class="notice warn">'+esc(a.limit||'Сопоставление национальных ссылок недоступно для этого среза.')+'</p>'+badge(a.status)+
  '<div class="kpis">'+kpis([['Связанные NCT',counts.ctgov_context_protocols,'Площадки или явный ID'],['С явным национальным ID',counts.explicit_native_id_protocols,'ID из поля протокола'],['Показано в журнале',a.projected,'Не смешивается с национальными записями']])+'</div>'+
  table(['Признак','Число NCT'],Object.entries(a.by_source||{}).map(([k,v])=>[esc(sourceNames[k]||({site_JP:'Площадка в Японии',site_CN:'Площадка в Китае'}[k])||k),esc(n(v))]))+
  '<p class="small muted">Категории могут пересекаться. Национальный идентификатор не означает, что исходная запись реестра проверена. Открыть конкретный протокол можно отдельным запросом NCT.</p>');
}
function showActivity(a){
 const panel=$('activity-panel');panel.hidden=!a||a.status==='unavailable';
 if(panel.hidden)return;
 const m=a.diagnostics||{},g=m.gamma_poisson||{},naive=m.naive||{};
 html('activity','<p class="notice '+(a.status==='diagnostic_gate_failed'?'warn':'')+'">'+esc(a.status==='diagnostic_gate_failed'?'Прогноз не допущен: диагностические критерии не пройдены.':'Условный прогноз числа новых записей CT.gov, не прогноз успеха или продаж.')+'</p>'+kv('Полных месяцев',a.history.length)+kv('Ретроспективных проверок',a.rolling_folds)+kv('WAPE модели',g.wape==null?null:Math.round(g.wape*1000)/10+'%')+kv('WAPE наивной модели',naive.wape==null?null:Math.round(naive.wape*1000)/10+'%')+kv('Покрытие 90%-го интервала',g.interval_coverage==null?null:Math.round(g.interval_coverage*1000)/10+'%')+kv('Сверхдисперсия',a.overdispersion)+bars(Object.fromEntries(a.history.map(x=>[x.month,x.value])))+(a.forecast.length?table(['Месяц','Ожидаемое число','90%-й условный интервал'],a.forecast.map(x=>[esc(x.month),esc(n(x.mean)),esc(x.interval?.join(' – '))])):'')+'<p class="muted small">'+esc(a.limit)+'</p>'+details('Диагностика, ограничения и квитанция',a));
}
function candidateRows(){
 if(!report)return;const f=$('filter').value.trim().toLowerCase();const a=report.rows.filter(g=>[g.name,g.canonical_id,...g.targets].join(' ').toLowerCase().includes(f));const size=25;coffset=Math.max(0,Math.min(coffset,Math.floor(Math.max(0,a.length-1)/size)*size));
 html('candidates',table(['Продукт / идентичность','Тип','Фаза','NCT','CI','Расчеты','Доказательства',''],a.slice(coffset,coffset+size).map(g=>['<b>'+esc(g.name)+'</b><span class="small muted">'+esc(g.canonical_id||'Не установлена')+'</span>',esc(kinds[g.kind]||g.kind),esc(g.phases.join(' / ')),esc(n(g.signals.trials)),esc(n(g.signals.candidate_ci)),esc(n(g.calc_count)),esc(n((g.coverage.observed||0)+(g.coverage.derived||0)))+' / 12 наблюд. или расч.', '<button data-card="'+esc(g.id)+'">Досье</button>'])));
 html('pager','<span>'+n(a.length)+' групп · '+n(coffset+(a.length?1:0))+'–'+n(Math.min(a.length,coffset+size))+'</span><div class="row"><button id="cp-prev" '+(coffset===0?'disabled':'')+'>Назад</button><button id="cp-next" '+(coffset+size>=a.length?'disabled':'')+'>Далее</button></div>')
}
async function ledger(){
 if(!rid)return;const kind=$('ledger-kind').value,v=await req('ledger',{id:rid,kind,offset:loffset,limit:25});loffset=v.offset;
 html('ledger',kind==='asia'?table(['Протокол CT.gov','Исследование / вмешательства','Площадки JP/CN','Явные ссылки на ID'],v.rows.map(x=>[link(x.url,x.id)+'<br><button data-study="'+esc(x.id)+'">Запрос NCT</button>',esc(x.title)+'<p class="small muted">'+esc((x.products||[]).join(', '))+'</p>',esc((x.site_regions||[]).join(', ')||'—'),(x.native_references||[]).map(r=>link(r.registry_home,r.native_id)+'<span class="small muted"> '+esc(sourceNames[r.native_source]||r.native_source)+'</span>').join('<br>')+details('Снимок и события',x)])):table(['Идентификатор / запись','Описание','Статус / дата','Происхождение'],v.rows.map(x=>[link(x.url,x.nct||x.id||x.name||x.candidate_id||'—'),esc(x.title||x.product||x.name||x.type||x.reason||x.stage||'—'),esc(x.scope_status||x.status||x.reason||x.date||x.updated||'—'),details('Запись',x)])));
 html('ledger-pager','<span>'+n(v.total)+' записей · '+n(v.offset+(v.total?1:0))+'–'+n(Math.min(v.total,v.offset+25))+'</span><div class="row"><button id="lp-prev" '+(v.offset===0?'disabled':'')+'>Назад</button><button id="lp-next" '+(v.offset+25>=v.total?'disabled':'')+'>Далее</button></div>')
}
function forest(g){
 let a=g.clinical.flatMap(c=>(c.effects||[]).map(x=>({...x,nct:c.nct}))).filter(x=>/hazard|cox/i.test(x.type||'')&&x.low>0&&x.high>0&&x.estimate>0).slice(0,30);
 if(!a.length)return empty('Нет связанных HR с интервалами. Отсутствие результата не является отрицательным исходом.');
 let min=Math.min(.5,...a.map(x=>x.low)),max=Math.max(2,...a.map(x=>x.high)),pos=v=>100*(Math.log(v)-Math.log(min))/(Math.log(max)-Math.log(min));
 return '<p class="small muted">Отдельные исходы, HR=1 — пунктир. Логарифмическая шкала; не метаанализ и не сравнение между исследованиями.</p>'+a.map(x=>'<div class="ci-row"><div>'+link('https://clinicaltrials.gov/study/'+x.nct,x.nct)+'<br>'+esc(x.endpoint)+'<br><span class="muted">'+esc(x.scope==='regimen'?'Схема':'Продукт')+'</span></div><div class="ci-axis" title="'+esc(x.low+'–'+x.high)+'"><i class="ref" style="left:'+pos(1)+'%"></i><i class="range" style="left:'+pos(x.low)+'%;width:'+(pos(x.high)-pos(x.low))+'%"></i><i class="point" style="left:'+pos(x.estimate)+'%"></i></div><div><b>'+esc(n(x.estimate))+'</b> ['+esc(n(x.low))+'; '+esc(n(x.high))+']<br><span class="muted">'+esc(n(x.ci_level))+'% CI</span></div></div>').join('')
}
function proof(r){return (r.evidence||[]).slice(0,4).map(s=>link(s.url||s.source_url,s.nct||s.title||s.id||'Источник')).join(' · ')}
function grlsView(r){
 if(!r||!r.drugs)return '<p class="small muted">В этой версии досье нет снимка ГРЛС.</p>';
 return '<h4>Официальный ГРЛС · '+esc(r.snapshot_date)+'</h4>'+kv('Регистрационные строки',r.drugs.count)+kv('Ценовые строки',r.prices.count)+'<p class="notice warn">'+esc(r.limit)+'</p>'+table(['РУ','МНН / торговое имя','Статус'],r.drugs.rows.map(x=>[link(x.url,x.reg),esc(x.inn)+'<br>'+esc(x.brand),esc(x.sheet)]))+table(['РУ / МНН','Упаковка','Предельная цена без НДС, ₽','Статус'],r.prices.rows.map(x=>[link(x.url,x.reg)+'<br>'+esc(x.inn),esc(x.package),esc(x.ceiling_rub_ex_vat),esc(x.sheet)]))+details('Строки, версия, хеш и поисковые синонимы',r);
}
function decisionView(g){
 const r=g.decision_review;if(!r)return '';
 const b=r.utility_ranges,check=r.strict_checklist;
 return '<div class="panel"><h3>Экспертная проверка · 12 критериев</h3><div class="notice">'+esc(r.priority)+'</div>'+kv('Критерии с некоторым контекстом',r.covered_criteria+' / 12')+
 (check?kv('Строгие входы, подтвержденные в проверенных утверждениях',check.documented_inputs+' / '+check.required_inputs)+kv('Проверено утверждений',check.claims_checked)+details('Подробный чек-лист',check):'<p class="small muted">Базовый скрининг; детальный чек-лист рассчитан для приоритетных групп.</p>')+
 '<h4>Приоритеты восполнения</h4>'+table(['Критерий','Доказательства','Макс. вклад неопределенности в балл','Следующая проверка'],r.review_tasks.map(x=>[esc(x.label),badge(x.status),esc(n(x.utility_uncertainty_max_points)),esc(x.review_next)]))+
 '<p class="small muted">'+esc(r.limit)+'</p>'+ (g.gap_cycle?details('Второй проход инструментов',g.gap_cycle):'')+
 '<h4>Условная калибровка предпочтений</h4><p class="notice warn">Все неизвестные полезности остаются [0,100]. Введите интервалы предпочтений или задайте границы линейной шкалы для конкретного наблюдения. Это анализ допущений, не валидированный медицинский или инвестиционный рейтинг.</p>'+
 '<details><summary>Интервалы по всем 12 критериям</summary><div class="form-grid">'+g.metrics_v1.rows.map(x=>'<div><label>'+esc(x.label)+'</label><div class="row"><input type="number" min="0" max="100" step="any" data-low="'+esc(x.key)+'" placeholder="0"><input type="number" min="0" max="100" step="any" data-high="'+esc(x.key)+'" placeholder="100"></div></div>').join('')+'</div></details>'+
 ['clinical','safety'].map(k=>{const obs=(r.measurements||[]).filter(x=>x.metric===k);return obs.length?'<details><summary>'+esc(g.metrics_v1.rows.find(x=>x.key===k).label)+' · расчет по наблюдению</summary><label>Источник и измерение</label><select data-measure="'+k+'"><option value="">Не использовать</option>'+obs.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.nct+' · '+x.endpoint+' · '+x.unit+' '+n(x.value)+' ['+n(x.interval[0])+'; '+n(x.interval[1])+']')+'</option>').join('')+'</select><label>Значение измерения для 0 баллов</label><input type="number" step="any" data-bad="'+k+'"><label>Значение измерения для 100 баллов</label><input type="number" step="any" data-good="'+k+'"><p class="small muted">Подтвердите направление эффекта и клиническую применимость. Интервал исхода преобразуется в условный диапазон полезности, не в вероятность успеха.</p></details>':''}).join('')+
 '<label class="check"><input type="checkbox" id="interval-accept"> Я подтверждаю шкалы, направление и допущения для условного сравнения.</label><button id="interval-run">Рассчитать интервалы стратегий</button><div id="interval-result">'+routeIntervals(b)+'</div></div>';
}
function routeIntervals(b){
 return '<p class="small muted">'+esc(b.limit)+'</p>'+table(['Маршрут','Диапазон','Худший парный разрыв'],b.routes.map(x=>[esc(x.title),'<div class="track"><i style="margin-left:'+Math.min(100,Math.max(0,x.low))+'%;width:'+Math.min(100,Math.max(0,x.high-x.low))+'%;background:#78b9ed"></i></div>'+esc(n(x.low)+' – '+n(x.high)),esc(n(x.worst_pairwise_gap))]))+kv('Условно устойчивый маршрут',b.robust_conditional_leader||'Нет')+(b.calibrations?.length?details('Источники и функции ценности',b.calibrations):'');
}
function commercialRecoveryView(c){
 if(!c)return '';
 return '<h4>Проверенные материалы и условный расход</h4><p class="small muted">Цена потолка, НМЦК и выручка производителя не взаимозаменяемы.</p>'+
 kv('Позиции для расчета по потолку цены',c.price_benchmarks?.length)+
 table(['РУ / форма','Потолок без НДС','100 единиц','1 000 единиц'],(c.price_benchmarks||[]).slice(0,12).map(x=>[link(x.url,x.reg)+'<br>'+esc(x.package),esc(n(Number(x.ceiling_rub_ex_vat))),esc(n(Number(x.scenarios[0].ceiling_equivalent_rub_ex_vat))),esc(n(Number(x.scenarios[1].ceiling_equivalent_rub_ex_vat)))]))+
 table(['Извещение','Количество / цена','НМЦК'],(c.procurement_leads||[]).map(x=>[link(x.url,x.number)+' · '+esc(x.form),esc(n(x.quantity)+' '+x.unit+' × '+n(x.price)),esc(n(x.amount))]))+
 details('Дозирование, сохраненные материалы, все строки и ограничения',c);
}
function foreignView(c){
 if(!c)return '';
 return '<h4>Япония · PMDA / США · Orange Book</h4><p class="small muted">'+esc(c.limit)+'</p>'+kv('Строки PMDA',c.pmda_count)+kv('Патентные записи Orange Book',c.orange_patent_count)+kv('Записи эксклюзивности',c.orange_exclusivity_count)+
 table(['PMDA · продукт','Дата (месяц)','Документы'],(c.pmda_review_rows||[]).map(x=>[esc(x.brand)+'<br>'+esc(x.inn),esc(x.event_text),(x.documents||[]).map(d=>link(d.url,d.language.toUpperCase()+' · отчет')).join(' · ')]))+
 table(['Заявка / позиция','Патент US','Заявленная дата окончания','Признак исключения'],(c.orange_patents||[]).slice(0,12).map(x=>[link(x.url,x.application+' / '+x.product_no),esc(x.patent_number),esc(x.listed_expiry),esc(x.delist_flag)]))+details('Все отобранные строки и ограничения',c);
}
function publicationView(p){
 if(!p||!p.status)return '';
 return '<h4>Восстановление из первичных публикаций</h4>'+badge(p.status)+kv('Допущено публикаций',p.accepted_articles)+kv('Расчеты из публикаций',p.calculations)+'<p class="small muted">'+esc(p.limit||'Проверка ограничена выбранными источниками.')+'</p>'+
 (p.contracts||[]).map(x=>'<div class="kv"><span>'+esc(x.nct)+'</span><strong>'+x.pmids.map(id=>link('https://pubmed.ncbi.nlm.nih.gov/'+id+'/',id)).join(' · ')+'</strong></div>'+details('Воспроизводимые исходы и расчеты',x.contract)).join('')+details('Попытки и причины недопуска',p.attempts||[]);
}
function chemView(c){
 if(!c||!c.records?.length)return empty('Структурная идентичность не подтверждена: '+(states[c?.status]||c?.status||'нет данных'));
 return c.records.map(x=>'<div class="kv"><span>ChEMBL</span><strong>'+link(x.source_url,x.chembl_id)+'</strong></div>'+kv('Метка',x.name)+kv('InChIKey',x.inchi_key)+kv('SMILES',x.smiles)).join('')+(c.descriptors?molView(c.descriptors):'')+kv('Ключ совпадает с расчетом',c.structure_key_agreement===true?'Да':c.structure_key_agreement===false?'Нет':'—')+details('Квитанция источника',c.source)+(c.local_structure_match?details('Локальная структура ChEMBL',c.local_structure_match):'')
}
function molView(v){
 const r=v.result;if(!r)return '<p>'+badge(v.status)+' '+esc(v.reason||'')+'</p>';
 function molecule(m){if(!m)return '';let out='';if(m.png_base64&&/^[A-Za-z0-9+/=]+$/.test(m.png_base64))out+='<img class="mol-image" alt="Рассчитанная двумерная структура" src="data:image/png;base64,'+m.png_base64+'">';for(const k of ['formula','molecular_weight','logp','tpsa','hbd','hba','inchi_key','canonical_smiles','fragments','formal_charge'])out+=kv(k,m[k]);return out}
 return badge(v.status)+(r.tanimoto!=null?'<div class="notice"><b>Tanimoto '+esc(n(r.tanimoto))+'</b> · '+esc(r.fingerprint)+'</div>':'')+(r.molecule?molecule(r.molecule):'')+(r.other?'<h4>Структура B</h4>'+molecule(r.other):'')+(r.conformers?table(['Конформер','Энергия','RMSD, Å','Код сходимости'],r.conformers.map(c=>[esc(n(c.id)),esc(n(c.energy)),esc(n(c.rmsd_to_lowest_energy_angstrom)),esc(n(c.convergence_code))])):'')+(r.alignment?kv('Доля идентичных позиций',r.identity_fraction)+kv('Длина выравнивания',r.alignment_length)+'<pre>'+esc(r.alignment)+'</pre>':'')+(r.mcs?kv('Общих атомов MCS',r.mcs.atoms)+kv('Ограничение времени MCS',r.mcs.canceled?'Да':'Нет'):'')+'<p class="small muted">'+esc((r.warnings||[]).join(' '))+'</p>'+details('Воспроизводимая квитанция',Object.fromEntries(Object.entries(v).filter(([k])=>k!=='result')))
}
async function card(id){
 if(!rid)return;cid=id;const g=await req('card',{id:rid,card:id}),m=g.metrics_v1,p=m.strategic_policy;
 text('dossier-title',g.name);selectedSubject={id:rid,card:id,name:g.name,condition:report.scope.condition,kind:g.kind};
 html('dossier-body','<div class="row">'+badge(g.canonical_id?'observed':'unknown')+'<span class="muted">'+esc(g.canonical_id||'Каноническая идентичность не установлена')+' · '+esc(kinds[g.kind]||g.kind)+'</span><button id="scenario-from-card" class="primary">Экономический сценарий →</button></div><div class="notice"><b>Рекомендация к проверке</b><p>'+esc(m.action)+'</p></div><div class="grid-two"><div class="panel"><h3>Клинический профиль</h3>'+kv('Протоколы',g.signals.trials)+kv('Результаты',g.signals.published_registry)+kv('Сравнительный CI продукта',g.signals.candidate_ci)+kv('Безопасность',g.signals.safety)+kv('Фаза',g.phases.join(' / '))+kv('Проверено расчетов',g.recovery.calculations.filter(x=>x.status==='calculated').length)+'</div><div class="panel"><h3>Идентификация и источник</h3>'+kv('Группы синонимов',g.aliases.join(', '))+kv('Точные метки FDA/EMA',g.regulatory_context.matched_records)+kv('Регистрационные метки РФ',g.russian_registry_context?.drugs?.count??null)+details('Доказательства идентификации',g.identity_evidence)+details('Регуляторный контекст',g.regulatory_context)+'</div></div><div class="panel"><span class="overline">12 / 12</span><h3>Матрица доказательств</h3><div class="metric-grid">'+m.rows.map(r=>'<article class="metric"><h4>'+esc(r.label)+'</h4>'+badge(r.status)+'<p>'+esc(r.next_action)+'</p><p>'+proof(r)+'</p>'+details('Основания',{observation:r.observation,evidence:r.evidence,attempts:r.attempts,required:r.required})+'</article>').join('')+'</div></div><div class="panel"><h3>Восстановление численных данных</h3>'+forest(g)+table(['NCT / метод','Исход','Область','Результат / источник'],g.recovery.calculations.map(c=>[link('https://clinicaltrials.gov/study/'+c.nct,c.nct)+'<br>'+esc(c.task),esc(c.endpoint||c.input.measure||c.input.term||c.kind),esc(c.scope),badge(c.status)+details('Вход и результат',{input:c.input,result:c.result,source:c.source,receipt:c.receipt_sha256})]))+details('Ограничения и пропуски',g.recovery.gaps)+publicationView(g.publication_recovery)+'</div>'+decisionView(g)+'<div class="panel"><h3>8 стратегий · исходные веса</h3><p class="small muted">'+esc(m.limit)+'</p>'+table(['Маршрут','Оценка','Диапазон','Покрытие'],p.scenarios.map(x=>[esc(x.title),esc(n(x.score)),esc(n(x.low)+' — '+n(x.high)),esc(n(x.coverage)+'%')]))+'<details><summary>Ввести собственные условные оценки 0–100</summary><p class="small muted">Только исследовательское сравнение предпочтений. Не подтвержденные характеристики и не одобрение.</p><div class="form-grid">'+m.rows.map(r=>'<label>'+esc(r.label)+'<input type="number" min="0" max="100" step="any" data-score="'+esc(r.key)+'" placeholder="Неизвестно"></label>').join('')+'</div><label class="check"><input type="checkbox" id="score-accept"> Я ввожу допущения, не измеренные данные.</label><button id="score-run">Пересчитать стратегии</button><div id="score-result"></div></details></div><div class="panel"><h3>Молекулярная идентичность и структура</h3>'+chemView(g.molecular_context)+'</div><div class="panel"><h3>Рынок, доступ, производство</h3>'+kv('Целевая популяция РФ',g.market.market.eligible_patients)+kv('Цена курса',g.market.market.net_course_price_rub)+kv('Выручка',g.market.market.revenue_rub)+kv('FTO',g.market.rights.rf_fto)+'<p class="small muted">Данные других стран, розничные цены и общая заболеваемость не заменяют эти входы.</p>'+details('Контекст и задачи',g.market)+grlsView(g.russian_registry_context)+commercialRecoveryView(g.commercial_recovery)+foreignView(g.international_regulatory_context)+'</div><div class="panel"><h3>Протоколы и публикации</h3>'+table(['Исследование','Фаза / статус','Набор','Спонсор'],g.protocols.map(x=>[link(x.url,x.nct)+'<br>'+esc(x.title),esc(x.phase)+'<br>'+esc(x.status),esc(n(x.enrollment?.count)),esc(x.sponsor)]))+details('Связанные публикации',g.publications)+details('Поиск и отраслевые источники',g.enrichment||{})+details('Модельные гипотезы',g.neural_recovery||{})+details('Протоколы и первичные наблюдения',g.protocols)+'</div>');
 $('dossier').showModal()
}
async function economicForm(){
 eschema=await req('economics_schema');html('econ-fields',Object.entries(eschema.fields).map(([k,v])=>'<label>'+esc(v.label)+'<input type="number" min="'+v.min+'" max="'+v.max+'" step="any" data-econ="'+esc(k)+'" placeholder="Неизвестно"></label>').join(''));
 html('econ-route',eschema.routes.map(x=>'<option value="'+esc(x.key)+'">'+esc(x.label)+'</option>').join(''));html('econ-premises',eschema.premises.map(x=>'<p class="small muted">'+esc(x)+'</p>').join(''))
}
async function economy(){
 const values={};document.querySelectorAll('[data-econ]').forEach(el=>values[el.dataset.econ]=el.value===''?null:Number(el.value));const body={values,route:$('econ-route').value,start_month:$('econ-start').value,name:$('econ-name').value,condition:$('econ-condition').value,kind:$('econ-kind').value,accepted_premises:$('econ-accept').checked};
 if(selectedSubject&&selectedSubject.name===body.name){body.id=selectedSubject.id;body.card=selectedSubject.card}
 const v=await req('economics',body);
 html('econ-result','<h3>Сценарные результаты</h3>'+badge(v.status)+'<div class="notice warn">'+esc(v.recommendation)+'</div>'+table(['Сценарий','Выручка, ₽','NPV, ₽','Статус'],v.scenarios.map(x=>[esc(x.name),esc(n(x.result.finance.revenue_rub)),esc(n(x.result.finance.npv_rub)),badge(x.result.status)]))+v.scenarios.map(x=>'<h4>'+esc(x.name)+'</h4>'+bars(Object.fromEntries(x.result.annual.map(y=>[String(y.year),y.revenue_rub]).filter(([,v])=>v!=null)))+details('Денежные потоки и входы',x.result)).join('')+details('Условия расчета',v.premises)+thresholdView(v.thresholds))
}
function thresholdView(t){
 if(!t||t.status!=='conditional_break_even')return t?'<p class="small muted">Порог NPV: '+esc(t.status)+'</p>':'';
 const pts=t.price_curve.filter(x=>Number.isFinite(x.npv_rub)&&Number.isFinite(x.net_price_rub)),mx=Math.max(1,...pts.map(x=>x.net_price_rub)),lo=Math.min(0,...pts.map(x=>x.npv_rub)),hi=Math.max(0,...pts.map(x=>x.npv_rub)),px=x=>50+350*x/mx,py=y=>15+125*(hi-y)/Math.max(1,hi-lo);
 const svg=pts.length>1?'<svg role="img" aria-label="График условной зависимости NPV от чистой цены" viewBox="0 0 430 165" style="width:100%;max-width:560px;height:auto"><line x1="50" y1="'+py(0)+'" x2="400" y2="'+py(0)+'" stroke="#718a9f" stroke-dasharray="4 3"/><polyline fill="none" stroke="#5ce0bc" stroke-width="2.5" points="'+pts.map(x=>px(x.net_price_rub)+','+py(x.npv_rub)).join(' ')+'"/><circle cx="'+px(t.minimum_price_rub)+'" cy="'+py(t.npv_at_threshold)+'" r="4" fill="#e5b66e"/><text x="8" y="'+py(0)+'" font-size="9" fill="#a1b4c3">NPV 0</text><text x="50" y="156" font-size="10" fill="#a1b4c3">0 ₽</text><text x="400" y="156" text-anchor="end" font-size="10" fill="#a1b4c3">'+esc(n(mx))+' ₽</text></svg>':'';
 return '<h4>Цена безубыточности NPV при заданном сценарии</h4>'+svg+kv('Порог чистой цены, ₽',t.minimum_price_rub)+'<p class="small muted">'+esc(t.limit)+'</p>'+table(['Чистая цена за единицу, ₽','NPV, ₽'],t.price_curve.map(x=>[esc(n(x.net_price_rub)),esc(n(x.npv_rub))]));
}
async function molecular(){
 let op=$('mol-op').value,a=$('mol-a').value,b=$('mol-b').value;
 let request=op==='lookup_structure'?{op,value:a}:op==='sequence'?{op,sequence:a,other_sequence:b}:op==='compare'?{op,smiles:a,other_smiles:b}:{op,smiles:a};
 html('mol-result','<h3>Вычисление</h3><span class="spinner"></span>');
 let v=await req('molecular',{request});html('mol-result','<h3>Результат расчета</h3>'+(op==='lookup_structure'?badge(v.status)+table(['ChEMBL ID','InChIKey','SMILES'],v.records.map(x=>[link('https://www.ebi.ac.uk/chembl/explore/compound/'+x.chembl_id,x.chembl_id),esc(x.inchi_key),esc(x.smiles)]))+(v.calculation?molView(v.calculation):'')+details('Снимок и источник',Object.fromEntries(Object.entries(v).filter(([k])=>k!=='calculation'))):molView(v)))
}
async function download(format){const blob=await req('export',{id:rid,format},true);const href=URL.createObjectURL(blob),a=document.createElement('a');a.href=href;a.download=rid+'.'+format;a.click();setTimeout(()=>URL.revokeObjectURL(href),3000)}
document.addEventListener('click',ev=>{if(!ev.target.closest('button'))return;return safe(async ev=>{
 const b=ev.target.closest('button');if(!b)return;
 if(b.dataset.tab)return tab(b.dataset.tab);
 if(b.dataset.load)return load(b.dataset.load);
 if(b.dataset.card)return card(b.dataset.card);
 if(b.dataset.study&&/^NCT[0-9]{8}$/.test(b.dataset.study)){$('question').value='Досье по клиническому исследованию '+b.dataset.study;await parse();$('question').scrollIntoView({block:'center'});return;}
 switch(b.id){
 case 'parse':return parse();case 'submit-plan':return submit();case 'refresh':return examples();
 case 'csv':return download('csv');case 'json':return download('json');case 'print':return window.print();
 case 'cp-prev':coffset-=25;return candidateRows();case 'cp-next':coffset+=25;return candidateRows();
 case 'all-selection':$('ledger-kind').value='selection';loffset=0;await ledger();$('ledger').scrollIntoView({block:'start'});return;
 case 'continue-selection':{const v=await req('continue_selection',{id:rid,network:$('network').checked,neural:$('neural').checked});activeJob=v.id;sessionStorage.setItem('ur-job',v.id);await poll(v.id);return}
 case 'interval-run':{
  const bounds={},curves={};
  document.querySelectorAll('[data-low]').forEach(x=>{const k=x.dataset.low,y=document.querySelector('[data-high="'+k+'"]');if(x.value!==''||y.value!=='')bounds[k]=[x.value===''?0:Number(x.value),y.value===''?100:Number(y.value)]});
  document.querySelectorAll('[data-measure]').forEach(x=>{if(!x.value)return;const k=x.dataset.measure,a=document.querySelector('[data-bad="'+k+'"]'),b=document.querySelector('[data-good="'+k+'"]');if(a.value===''||b.value==='')throw Error('Введите обе границы функции ценности');curves[k]={measurement_id:x.value,bad:Number(a.value),good:Number(b.value),orientation_confirmed:$('interval-accept').checked}});
  const v=await req('interval_strategy',{id:rid,card:cid,bounds,curves,accepted_assumptions:$('interval-accept').checked});html('interval-result',routeIntervals(v));return;
 }
 case 'asia-ledger':$('ledger-kind').value='asia';loffset=0;await ledger();$('ledger').scrollIntoView({block:'start'});return;
 case 'lp-prev':loffset=Math.max(0,loffset-25);return ledger();case 'lp-next':loffset+=25;return ledger();
 case 'dossier-close':return $('dossier').close();case 'mol-run':return molecular();case 'econ-run':return economy();
 case 'scenario-from-card':$('dossier').close();await tab('economics');$('econ-name').value=selectedSubject.name;$('econ-condition').value=selectedSubject.condition;$('econ-kind').value=selectedSubject.kind==='unknown'?'molecule':selectedSubject.kind;return;
 case 'score-run':{let metrics={};document.querySelectorAll('[data-score]').forEach(x=>metrics[x.dataset.score]=x.value===''?null:Number(x.value));const v=await req('strategy',{id:rid,card:cid,metrics,accepted_assumptions:$('score-accept').checked});html('score-result','<p>'+badge(v.status)+'</p>'+table(['Сценарий','Условная оценка','Диапазон','Покрытие'],v.result.scenarios.map(x=>[esc(x.title),esc(n(x.score)),esc(n(x.low)+' — '+n(x.high)),esc(n(x.coverage)+'%')])));return}
 }
})(ev)});
$('filter').addEventListener('input',()=>{coffset=0;candidateRows()});
$('ledger-kind').addEventListener('change',safe(async()=>{loffset=0;await ledger()}));
$('question').addEventListener('input',()=>{plan=null;$('plan').hidden=true});
$('mol-op').addEventListener('change',()=>{$('mol-b').disabled=['describe','conformers','lookup_structure'].includes($('mol-op').value)});
(async()=>{await warehouse();await examples();const id=sessionStorage.getItem('ur-job');if(id)await poll(id)})().catch(err);
