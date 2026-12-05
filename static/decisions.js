(()=>{
'use strict';
const e=v=>String(v??'—').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
const num=v=>v==null?'—':Number(v).toLocaleString('ru-RU',{maximumFractionDigits:1}),money=v=>v==null?'нет данных':num(v)+' ₽',pc=v=>v==null?'—':num(v)+'%';
const src=a=>/^https:\/\//.test(a.url)?`<a href="${e(a.url)}" rel="noopener noreferrer" target="_blank">${e(a.title||a.label||a.url)} ↗</a>`:'';
const roles={ACTIVE_COMPARATOR:'Активный контроль',SHARED:'Несколько групп',EXPERIMENTAL:'Исследуемая группа',OTHER:'Другая роль',UNKNOWN:'Роль не установлена',unknown:'Роль не установлена'},kind={molecule:'Молекула',antibody:'Вероятное антитело',cell:'Клеточный продукт',unknown:'Тип требует уточнения'};
const whys={review:'Оценить клинические данные',license:'Проверить права на лицензию',combo:'Разобрать комбинацию',early:'Проверить ранний сигнал',watch:'Наблюдать',hold:'Приостановить разбор',resolve:'Уточнить данные о кандидате'};
const criterionStates={documented:'Факт подтверждён',context:'Есть сведения для проверки',missing:'Нет необходимых данных',legacy_score:'Балл прежнего расчёта',scored:'Оценено по шкале'};
const paperRelations={primary_candidate:'Возможный первичный отчёт',secondary:'Вторичный анализ',review:'Обзор',protocol_associated:'Связь по протоколу',candidate_context:'Контекст кандидата'};
const paperStage={registry:'По номерам протоколов',product_condition:'По препарату и показанию',protocol_fulltext:'Сверка номера протокола в полном тексте'};
function protocolPaper(p){
 const type={preprint:'Препринт',conference_abstract:'Тезисы конференции',journal_article:'Журнальная статья'}[p.source_type]||p.source_label;
 const ref=p.pmid?'PMID '+p.pmid:p.doi?'DOI '+p.doi:'';
 const meta=[type,p.date,(p.matched_ncts||[]).join(', '),ref,typeof p.locator==='string'?p.locator:''].filter(Boolean);
 return '<p>'+src({...p,title:p.title||p.label||ref||'Источник'})+(meta.length?'<br><small>'+meta.map(e).join(' · ')+'</small>':'')+'</p>';
}
function criterionSources(t,v){
 const observations=v.observations||[];
 const refs=(t.source_ids||[]).map(id=>{
  if(/^https:\/\//.test(id))return src({url:id,title:'Источник'});
  const o=observations.find(r=>r.id===id);
  if(!o?.source?.url)return '';
  return src({url:o.source.url,title:(o.study||'Источник')+' · '+(o.source.locator||'запись')});
 }).filter(Boolean);
 return refs.length?'<div class="drefs">'+refs.join(' · ')+'</div>':'';
}
function regulatoryUpdates(a){
 const actions=a.metric_coverage?.regulatory_actions||[];
 if(!actions.length)return '';
 return '<h3>Датированные решения FDA</h3><p>Показание и состав схемы в США сверяются отдельно для каждой записи.</p>'+
 actions.map(v=>'<section><b>'+e(v.date)+' · '+e((v.regimen||[]).join(' + '))+'</b><p>'+e(v.population)+'</p><small>'+e(v.application)+' · '+src({url:v.source?.url,title:v.source?.locator||'Решение FDA'})+'</small></section>').join('');
}
function criteriaDetails(v){
 if(!v?.criteria?.length)return '';
 return '<details class="dcriteria"><summary>Почему у критериев есть или отсутствует балл · '+num(v.criteria_total)+'</summary>'+v.criteria.map(t=>
   '<div><b>'+e(t.label)+'</b><small>'+e(criterionStates[t.state]||t.state)+(t.score!=null?' · '+num(t.score)+' / 100':'')+'</small><p>'+e(t.reason)+'</p>'+criterionSources(t,v)+'</div>'
 ).join('')+'</details>';
}
function paperSearch(p){
 const h=p.search;
 if(!h)return '<p class="dnote">'+(p.status==='skipped'?'В этом выпуске этап поиска статей пропущен.':'В журнале этой версии отсутствуют число просмотренных записей и границы поиска по этапам.')+'</p>';
 const shared=h.scope==='batch';
 const stages=(h.stages||[]).map(t=>'<li>'+e(paperStage[t.stage]||t.stage)+(t.strategy==='uncovered_titles'?' · повтор по названиям':'')+(t.provider?' · '+e(t.provider):'')+' · '+e(paperStatus[t.status]||t.status)+(t.screened==null?'':' · просмотрено '+num(t.screened))+(t.total_hits==null?'':' из '+num(t.total_hits))+'</li>');
 const limits=h.limits||{};
 const coverage={complete:'выдача проверена в рамках запроса',bounded:'достигнут лимит выдачи',partial_source:'часть источников не ответила',partial_response:'получена часть записей',budget:'исчерпан бюджет поиска',unresolved_identity:'название для поиска требует уточнения'}[h.coverage];
 return '<div class="dnote"><p><b>'+e(h.mode==='fast'?'Быстрый поиск':'Полный поиск')+'</b>'+
 (h.cutoff?' · срез публикаций по '+e(h.cutoff):'')+' · '+(coverage||((h.complete?'запланированные этапы завершены в пределах лимитов':'охват неполный')+(h.truncated?' · выдача ограничена':'')))+'</p>'+
 '<p>'+e(shared?'На всю группу':'По кандидату')+' · запросов '+num(h.requests)+', просмотрено записей '+num(h.screened)+'. Для кандидата отобрано '+num(h.matched)+', отклонено '+num(h.rejected)+'.</p>'+
 (h.candidate_ncts==null?'':'<p>Проверено номеров протоколов · '+num(h.candidate_ncts_queried)+' из '+num(h.candidate_ncts)+'.</p>')+
 '<p>Лимиты · запросов '+num(limits.max_requests)+', записей '+num(limits.max_records)+', время '+num(limits.deadline_s)+' с.</p>'+
 (stages.length?'<ul>'+stages.join('')+'</ul>':'')+((h.errors||[]).length?'<p>Этапов с ошибкой · '+num(h.errors.length)+'.</p>':'')+'</div>';
}
const paperStatus={not_applicable:'этап не применим',partial_source:'часть источников недоступна',partial_response:'получена часть записей',bounded_empty:'совпадений в просмотренной части нет',unresolved_identity:'название не подтверждено',ok:'завершено',complete:'завершено',partial:'частично',truncated:'выдача ограничена',unavailable:'источник недоступен',error:'ошибка',skipped:'пропущено',empty:'совпадений нет',budget:'достигнут лимит'};
const trialStatus={RECRUITING:'объявлен набор (RECRUITING)',NOT_YET_RECRUITING:'набор ещё не начат (NOT_YET_RECRUITING)',ACTIVE_NOT_RECRUITING:'продолжается без набора (ACTIVE_NOT_RECRUITING)',COMPLETED:'завершено (COMPLETED)',SUSPENDED:'приостановлено (SUSPENDED)',TERMINATED:'остановлено (TERMINATED)',WITHDRAWN:'отозвано (WITHDRAWN)'};
function protocolPanel(checks){
 return Object.entries(checks||{}).filter(([,v])=>v?.status==='needs_verification').map(([nct,v])=>{
  const marks=(v.markers||[]).map(m=>m.text).filter(Boolean);
  return '<aside class="dprotocol"><strong>Проверить подлинность и статус протокола</strong><p><b>'+e(nct)+'</b> · статус в реестре '+e(trialStatus[v.registry_status]||v.registry_status||'не указан')+
   (v.record_version?'. Версия записи от '+e(v.record_version):'')+'.</p><p>'+e(v.message||'До подтверждения источника доступна только регистрационная запись.')+'</p>'+
   (marks.length?'<p>Формулировка источника · '+marks.map(t=>'«'+e(t)+'»').join(', ')+'.</p>':'')+
   '<p><b>Следующий шаг.</b> '+e(v.next_step||'Запросить у исследовательского центра или спонсора датированное подтверждение проведения исследования и набора по этому NCT.')+'</p>'+
   (v.condition?'<p><b>Условие пересмотра.</b> '+e(v.condition)+'</p>':'')+
   '<p>'+src({url:v.source_url,title:'ClinicalTrials.gov · статус набора и описание исследования'})+'</p></aside>';
 }).join('');
}
function issuanceSummary(c,done){
 if(!c)return '';
 const labels=[['event_rows','Строк выдачи по типам продукта'],['unique_events','Уникальных событий'],['search_protocols','Исследований в выдаче (NCT)'],['dossier_protocols','Исследований в готовых досье (NCT)']];
 const available=labels.filter(([k])=>Number.isInteger(c[k]));
 if(!available.length)return '';
 const note=done&&available.length<labels.length?' Часть счётчиков отсутствует в сохранённых данных.':'';
 return '<p class="dissue-counts">'+available.map(([k,label])=>label+' · <b data-count="'+k+'">'+num(c[k])+'</b>').join('. ')+'.</p><small>Одно событие может попасть в несколько строк, если в нём представлены разные типы продуктов.'+note+'</small>';
}
function scopeDetails(a){
 const f=a.research_scope;
 if(!f)return '<details class="dscope"><summary>Что передавалось между модулями</summary><p>Этот выпуск сохранил записи и источники в досье. Отдельный журнал переданного показания, когорты и ограничений в архиве отсутствует.</p></details>';
 const q=f.query||{},m=f.candidate||{},unknowns=f.unknowns||[];
 return '<details class="dscope"><summary>Что передавалось между модулями</summary><p>'+e(q.question)+'</p>'+
 '<p><b>'+e(m.name||a.name)+'</b> · '+e(q.indication||q.filter_text||'без фильтра по показанию')+' · '+e(q.start)+' — '+e(q.end)+' · '+e((q.countries||[]).join(' / '))+' · '+({fast:'FAST',full:'FULL',deep:'DEEP'}[q.mode]||'режим не указан')+'</p>'+
 (q.terms?.length?'<p>Термины поиска · '+q.terms.map(e).join(' / ')+'</p>':'')+
 '<p>Протоколы · '+e((f.ncts||[]).join(', ')||'нет')+'. Исходных записей · '+num(f.sources?.length||0)+'. Исключено по области запроса · '+num(f.excluded?.length||0)+'.</p>'+
 (Object.keys(f.study_conditions||{}).length?'<details><summary>Показания в исходных протоколах</summary>'+Object.entries(f.study_conditions).map(([k,cs])=>'<p>'+e(k)+' · '+e(cs.join(' / ')||'не указано')+'</p>').join('')+'</details>':'')+
 (unknowns.length?'<p><b>Что осталось неизвестным</b></p>'+unknowns.map(v=>'<p>'+e(v.nct||'')+' '+e(v.text||v)+'</p>').join(''):'')+
 (f.sources?.length?'<details><summary>Источники и версии записей</summary>'+f.sources.map(v=>'<p>'+src({url:v.url,title:v.source||v.nct||'Источник'})+' · '+e(v.event_id||v.source_record_id||v.nct)+' · '+e(v.date)+' <small>'+e(v.source_version||'версия не указана')+'</small></p>').join('')+'</details>':'')+'</details>';
}
function metricCopy(v,known){
 if(!v)return 'В архиве сохранено баллов · '+num(known)+' из 12';
 const legacy=v.legacy_score_count||0;
 return 'Критерии с обоснованным баллом · '+num(v.scored_count-legacy)+' из '+num(v.criteria_total)+(legacy?' · архивных баллов '+num(legacy):'');
}
const unresolvedPapers={skipped:'Поиск статей пропущен',unavailable:'Источники статей не ответили',invalid:'Запрос статей требует уточнения',unresolved_identity:'Название для поиска статей не подтверждено',bounded_empty:'В просмотренной части выдачи совпадений нет',partial:'Поиск статей частично выполнен',registry_only:'Статьи связаны только с протоколом'};
function paperCount(status,total){
 const note=unresolvedPapers[status];
 return note?(note+(total?' · в досье '+num(total):'')):'Публикаций · '+num(total);
}
function rowFacts(r,v){
 let papers=paperCount(r.literature_status,r.papers);
 if(v&&!unresolvedPapers[r.literature_status]&&v.focus)papers+=' · по опорному NCT '+num(v.focus_papers);
 if(r.literature_limited&&r.literature_status!=='bounded_empty')papers+=' · охват ограничен';
 const observed=v?.scope_available?'Сравнений с интервалом · '+num(v.candidate_contrasts)+' · групп безопасности · '+num(v.candidate_safety_groups):'Привязка наблюдений — в досье';
 return '<small>Полнота протокола · '+num(r.depth)+' / 100</small>'+(r.depth==null?'':gauge(r.depth))+'<small>'+observed+'</small><small>'+papers+'</small><small class="dscore">'+metricCopy(v,r.known)+'</small>'+window.radarResearch.rowDepth(r);
}
const observedNumber=value=>value==null?'—':Number(value).toLocaleString('ru-RU',{useGrouping:false,maximumSignificantDigits:15});
function observedDetails(v){
 if(!v)return '';
 const rows=(v.observations||[]).filter(o=>['contrast','safety_counts'].includes(o.kind)).map(o=>{
  const c=o.value||{},group={candidate:'Группа препарата',regimen:'Схема лечения',comparator:'Группа сравнения'}[o.scope]||'Группа';
  const fact=o.kind==='safety_counts'?'серьёзные нежелательные явления у '+num(c.affected)+' из '+num(c.at_risk)+' участников ('+pc(c.percent)+')':(c.endpoint||'Исход')+' · '+(c.measure||'оценка')+' '+observedNumber(c.estimate)+' ('+observedNumber(c.ci_pct)+'% ДИ '+observedNumber(c.ci_low)+' … '+observedNumber(c.ci_high)+')';
  return '<p><b>'+e(group)+'</b> · '+e(fact)+'<br><small>'+e(c.arm||[c.candidate_arm,c.other_arm].filter(Boolean).join(' / '))+' · '+src({url:o.source?.url,title:'Таблица исследования'})+'</small></p>';
 });
 if(!rows.length&&v.registry_contrasts==null&&v.registry_safety_groups==null)return '';
 return '<details class="dobserved"><summary>Числа из опорного исследования · '+e(v.focus)+'</summary>'+rows.join('')+
 (v.registry_contrasts!=null||v.registry_safety_groups!=null?'<p>Во всех группах таблиц реестра · сравнений '+num(v.registry_contrasts)+', групп безопасности '+num(v.registry_safety_groups)+'.</p>':'')+'</details>';
}
function coveragePanel(a,c){
 const m=c?.metrics||{},v=a.metric_coverage,t=a.triage;
 const outcome=m.primary_planned==null?'':('<small>Первичных точек с данными · '+num(m.primary_reported)+' из '+num(m.primary_planned)+'</small>');
 const papers=v?'<p>'+e(paperCount(a.papers?.status,v.papers_total))+(v.focus&&!unresolvedPapers[a.papers?.status]?', с номером '+e(v.focus)+' · <b>'+num(v.focus_papers)+'</b>':'')+'.</p>':'';
 let facts=v?.scope_available?'<b>'+num(v.candidate_contrasts)+'</b><small>Сравнения с доверительным интервалом для группы препарата. Групп с числителем и знаменателем серьёзных нежелательных явлений · '+num(v.candidate_safety_groups)+'.</small>':'<b>Связь не проверена</b><small>В выпуске отсутствует подтверждённая привязка показателей к опорному протоколу.</small>';
 const legacy=v?.legacy_score_count||0;
 return '<div class="dmeters dinsights"><div class="dm"><span>Полнота протокола</span><b>'+num(t.depth)+' / 100</b>'+(t.depth==null?'':gauge(t.depth))+outcome+'</div>'+
 '<div class="dm"><span>Наблюдения по препарату</span>'+facts+'</div><div class="dm"><span>Критерии с обоснованным баллом</span><b>'+(v?num(v.scored_count-legacy)+' из '+num(v.criteria_total):'Нет разбора')+'</b><small>'+(v?'По '+num(v.documented_criteria)+' направлениям есть подтверждённые факты.':'В этой версии нет сопоставления критериев со шкалами.')+(legacy?' В архиве сохранено прежних баллов · '+num(legacy)+'.':'')+'</small></div></div>'+
 '<p class="dnote">Полнота показывает, какие поля есть в протоколе. Для балла стратегии нужны проверенные данные по этому показанию и правило перевода в шкалу 0–100.</p>'+papers+observedDetails(v)+criteriaDetails(v);
}

const panels={brief:'Заключение',clinic:'Клинические данные',papers:'Публикации',market:'Рынок и права',routes:'Стратегии и контроль'};
function feeds14(feeds){
 return (feeds||[]).map(v=>`<details><summary>${e(v.source)} · ${v.status==='unavailable'?'нет охвата':v.records.length+' сообщений · частичный охват'}</summary>
 <p>${v.country==='JP'?'Публикации японского реестра UMIN-CTR. До 100 последних записей, включая наблюдательные исследования. Страна проведения и лекарственное вмешательство требуют сверки. Доступные даты '+e(v.oldest_date)+' — '+e(v.newest_date)+'. Крайний день может быть неполным.':v.notes.map(e).join(' ')}</p>
 <small>Запрос к источнику · ${e(v.retrieved)} · ${src({url:v.source_url,title:'Источник'})}</small>
 <div style="max-height:350px;overflow:auto;overflow-wrap:anywhere">${v.records.map(t=>`<p><small>${e(t.date)} · ${e(t.id)}</small><br>${src(t)} ${e(t.condition||'')}</p>`).join('')}</div></details>`).join('')
}
window.feeds14=feeds14;
function controls14(a){
 let r=a.cross14;if(!r)return '';
 return `<details class="r12" id="xreview"><summary>Повторная проверка · ${r.metrics.conflicts} противоречий · ${r.metrics.gaps} пробелов</summary>
 <p>${e(r.summary)} Проверка по правилам охватывает опорное исследование и данные досье. Наличие интервала не устанавливает преимущество.</p>
 ${r.findings.length?'<button data-critic14>Выбрать первый вопрос с помощью локальной модели</button><p id="xanswer" role="status"></p>':''}
 ${r.findings.map(f=>`<section><small>${e(f.domain)} · ${e(({conflict:'расхождение',gap:'пробел',caution:'оговорка'})[f.severity])} ${e(f.nct)}</small><p>${e(f.text)}</p><b>${e(f.action)}</b></section>`).join('')}</details>`
}
function regret14(p){
 const vals=p.metrics,rows=p.scenarios,ks=Object.keys(vals).filter(k=>vals[k]==null);
 if(!ks.length||rows.length<2)return '';
 const bars=rows.map(a=>{
  const rivals=rows.map(b=>({title:b.title,gap:Object.keys(vals).reduce((s,k)=>{let d=b.weights[k]-a.weights[k];return s+(vals[k]==null?Math.max(0,d):d*vals[k]/100)},0)})).sort((a,b)=>b.gap-a.gap)
  return {name:a.title,...rivals[0]}
 }).sort((a,b)=>a.gap-b.gap)
 return `<details class="r12" id="loss14"><summary>Цена ошибки выбора · ${num(bars[0].gap)} балла в худшем случае</summary><p>Для каждого маршрута показан максимальный проигрыш конкуренту при одинаковых значениях неизвестных критериев от 0 до 100. Меньше — устойчивее. Баллы условные. Права, безопасность и доступность проверяются отдельно.</p>${bars.map(b=>`<details><summary>${e(b.name)} · ${num(b.gap)}</summary>При неблагоприятных допущениях выше может оказаться «${e(b.title)}».</details><div style="background:#294039;height:5px;margin:5px 0 12px"><div style="height:100%;background:#acded4;width:${Math.min(100,b.gap)}%"></div></div>`).join('')}<small>Максимум по альтернативам суммы разностей весов, умноженных на оценки / 100. Для пропусков учтена только положительная разность весов. Измените оценки ниже и повторите расчёт.</small></details>`
}

function flow12(a,k){
 const w=a.review12;if(!w)return '';
 const cl=w.tasks.find(t=>t.id==='clinical').result;
 const details=(title,rows)=>rows.length?`<details><summary>${e(title)} · ${rows.length}</summary>${rows.map(t=>'<p>'+e(t)+'</p>').join('')}</details>`:'';
 if(k==='clinic')return `<div class="r12"><b>Сопоставимость исходов</b><p>${e(cl.summary)}</p>${details('Сравнения',cl.contrasts.map(v=>v.nct+' · '+v.outcome+' · '+v.text))}${details('Серьёзные нежелательные явления',cl.safety.map(v=>v.nct+' · '+v.text))}${details('Ограничения',cl.issues)}</div>`;
 if(k==='market')return `<div class="r12"><b>Проверка помесячного расчёта</b><p>Пересчитано сценариев　${w.economy.checked} / ${w.economy.total} · расхождений　${w.economy.errors.length}. Арифметика не подтверждает величину спроса.</p><a href="#atlas/fast/firms">Извещения о закупках РФ ↗</a></div>`;
 if(!['brief','routes'].includes(k))return '';
 const changes=w.tasks.filter(v=>!v.reused);
 return `<section class="r12"><small>${w.scenario?'УСЛОВНЫЙ ПЕРЕСЧЁТ':'ПЛАН ПРОВЕРКИ'}　/　${w.tasks.length} ЭТАПОВ</small><h3>Следующее действие</h3><p>${e(w.action)}</p>
 ${w.scenario?`<b>Пересчитано　${changes.length} / ${w.tasks.length}</b><p>${changes.map(t=>e(t.label)).join(' · ')}</p><p>${e(w.change)}</p>`:''}
 <div class="r12steps">${w.tasks.map((t,i)=>`<button type="button" data-task12="${i}" title="${e(t.label)}" class="${t.reused?'r12old':''}">${String(i+1).padStart(2,'0')}</button>`).join('')}</div>
 <div id="rtask12" aria-live="polite">Выберите этап для просмотра входов и результата.</div>
 ${details('Открытые вопросы',w.issues)}<details><summary>Журнал вычислений</summary><p>Проверка по правилам · без вызовов языковой модели. Цветом отмечены вычисленные шаги, серым — повторно использованные. Выполнение шага не гарантирует достоверность его входов.</p><small>${e(w.at)} · ${e(w.code.slice(0,12))}</small>${w.tasks.map((t,i)=>`<p>${i+1} · ${e(t.label)} · ${t.input_hash.slice(0,8)} → ${t.result_hash.slice(0,8)}</p>`).join('')}</details></section>`
}

function evidenceSummary(a){
 const data=a.evidence;
 if(!data)return '<aside>Архивная версия. Исходные выводы по препарату требуют повторной привязки к группам исследования.</aside>';
 const rows=data.claims.map(c=>{
  const v=c.value;
  let label;
  if(c.kind==='contrast'){
   const interval=v.interval_valid?' ('+v.ci_pct+'% ДИ '+v.ci_low+' … '+v.ci_high+')':'';
   const arms=(v.groups||[]).map(g=>g.label+' ('+g.members.join(', ')+')').join(' / ')||v.candidate_arm+' / '+v.other_arm;
   label=(c.scope==='regimen'?'Схема':'Кандидат')+' · '+v.endpoint+' · '+arms+' · '+(v.measure||'тип оценки не указан')+' '+(v.estimate??'—')+interval;
  }else if(c.kind==='safety_counts'){
   label=({regimen:'Схема',candidate:'Кандидат',comparator:'Группа сравнения'}[c.scope]||'Группа')+' · '+v.arm+' · серьёзные нежелательные явления у '+v.affected+' из '+v.at_risk+' участников'+(v.timeframe?' · '+v.timeframe:'');
  }else{
   label='Альтернатива в РФ · '+v.name+' · '+v.applies_if;
  }
  const descriptions=(v.groups||[]).map(g=>{
   const d=[g.description,g.result_description].find(d=>d?.status==='observed');
   return d?'<details><summary>'+e(g.label)+' · описание группы</summary><p>'+e(d.text)+'</p><small>'+e(d.source_path)+(d.truncated?' · фрагмент':'')+'</small></details>':'';
  }).join('');
  return '<p>'+e(c.study)+' · '+e(label)+'</p><small>'+src({url:c.source.url,title:c.source.locator})+' · '+e(c.source.date)+'</small>'+descriptions;
 });
 const cohorts=data.studies.filter(s=>s.cohort?.criteria).map(s=>'<details><summary>Когорта · '+e(s.nct)+'</summary><p>'+e(s.cohort.criteria)+'</p></details>');
 return cohorts.join('')+
  (rows.length?'<details><summary>Факты с привязкой к источнику · '+rows.length+'</summary>'+rows.join('')+'</details>':'');
}
function combined(a,k){
 const extra={market:['industry','Регистрация, патенты и производство'],routes:['checks','Проверки и происхождение данных']}[k];
 if(k==='brief')return view(a,k)+evidenceSummary(a)+controls14(a)+flow12(a,k);
 return (k==='clinic'&&a.evidence?window.obsForest(a):'')+view(a,k)+flow12(a,k)+(extra?`<details class="obsfold"><summary>${extra[1]}</summary>${view(a,extra[0])}</details>`:'')
}
const gauge=v=>`<progress max="100" value="${v||0}"></progress>`;
function download(name,body,mime){let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([body],{type:mime}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)}
const block=(title,v)=>`<section><h3>${e(title)}</h3><p>${e(v.text)}</p><aside>Контроль · ${e(v.review)}</aside><div class="drefs">${(v.sources||[]).map(src).join(' · ')}</div></section>`;
function econ(a){
 let x=a.economics;
 if(!x.scenarios)return block('Экономика',x);
 const fields={eligible:'Эпизоды в РФ / год',access:'Доступ · 0–1',share:'Доля · 0–1',launch:'Месяц запуска',duration:'Месяцев',packsPerMonth:'Единиц в месяц',price:'Чистая цена ₽',unitCost:'Себестоимость ₽',upfront:'Вложения ₽',fixed:'Затраты ₽/мес.',payerPrice:'Цена закупки ₽',publicShare:'Доля бюджета · 0–1'};
 const cases=(x.indication_cases||[]).map(c=>{
  const y=c.scenario, total=y.annual, notice=c.price_context;
  return `<section><h3>Российская практика · ${e(c.trial_id)}</h3><p>${e(c.cohort)}</p>
  ${c.ru_alternatives.map(t=>`<p><b>${e(t.name)}</b> · ${e(t.applies_if)}</p>`).join('')}
  <p>Подтверждённая выручка по показанию · ${money(c.forecast.revenue_rub)}. Региональный доступ и оплата требуют проверки.</p>
  <details><summary>Помесячный сценарий · ${e(y.year)} · ${num(total.packs)} экв. уп. · ${money(total.revenue_rub)}</summary>
  <p>${e(c.product.label)}. Число подходящих пациенток, доступ, доля, месяц запуска, длительность и цена задаются в базовой форме ниже. Расход упаковок для этого показания рассчитывается по дозировке и длине месяца.</p>
  <div class="dscroll"><table><thead><tr><th>Месяц</th><th>Начали</th><th>Продолжают</th><th>Таблетки</th><th>Экв. уп.</th><th>Условная выручка</th></tr></thead><tbody>
  ${y.monthly.map(m=>`<tr><td>${e(m.month_end)}</td><td>${num(m.starts)}</td><td>${num(m.continuing)}</td><td>${num(m.tablets)}</td><td>${num(m.packs)}</td><td>${money(m.revenue_rub)}</td></tr>`).join('')}
  </tbody></table></div><p>${e(y.assumptions.join(' '))}</p></details>
  ${notice?`<p>${src({title:'Извещение '+notice.number,url:notice.url})} · ${e(notice.date)} · ${money(notice.rub_per_unit)} за таблетку, НМЦК лота ${money(notice.lot_ceiling_rub)}. ${e(notice.attribution)} Исходный документ ЕИС требует сверки.</p>`:''}
  <details><summary>Документы РФ и протокол на ${e(c.as_of)}</summary>${c.sources.map(s=>`<p>${src(s)} · ${e(s.date)} · ${e(s.locator)}</p>`).join('')}</details></section>`
 }).join('');
 return `${cases}<h3>Потребность в России</h3>${x.context.map(c=>`<p>${src({title:c.label,url:c.url})} · ${num(c.value)} ${e(c.unit)} · ${c.year}</p><small>${e(c.note)}</small>`).join('')||'<p>Нет подтверждённого размера целевой когорты в России. Число участников исследования не используется как оценка спроса.</p>'}
 <h3>Первый год · условный расчёт</h3><aside>Исходные значения — демонстрационные допущения. Суммы нельзя считать прогнозом продаж. Пустые значения не заменяются нулём.</aside>
 <div class="dscroll"><table><thead><tr><th>Спрос</th><th>Когорта</th><th>Доступ</th><th>Получат продукт</th><th>Единицы</th><th>Выручка</th><th>Плательщик</th><th>Окупаемость</th></tr></thead><tbody>${x.scenarios.map(s=>`<tr><td>${e(s.label)}</td><td>${num(s.tam)}</td><td>${num(s.sam)}</td><td>${num(s.som)}</td><td>${num(s.packs)}</td><td>${money(s.revenue)}</td><td>${money(s.budget)}</td><td>${s.payback_months==null?(s.payback_status==='outside_horizon'?'за горизонтом':'нет данных'):num(s.payback_months)+' мес.'}</td></tr>`).join('')}</tbody></table></div>
 <form id="decon"><h3>Изменить базовый сценарий</h3><div class="dinputs">${Object.entries(fields).map(([k,t])=>`<label>${t}<input name="${k}" type="number" min="0" step="any" value="${e(x.scenarios[1][k]??'')}" placeholder="Не задано"></label>`).join('')}</div><button class="dprimary">Пересчитать</button> <small>Изменения в этой карточке до её закрытия</small></form>
 <details><summary>Чувствительность выручки и формулы</summary>${x.scenarios[1].sensitivity.map(t=>`<div class="dline"><span>${e(t.label)}</span><b>${money(t.delta)}</b></div>`).join('')}<p>${e(x.assumptions.join(' '))}</p></details>
 <h3>Государственное финансирование</h3><p>Право на оплату не подтверждено. В базовом расчёте нет гарантированных поступлений.</p><div class="drefs">${x.sources.map(src).join(' · ')}</div>${x.funding.checks.map(t=>'<p>○ '+e(t)+'</p>').join('')}<aside>${e(x.review)}</aside>`
}
function routes(a){
 let p=a.policy;
 return `<small>${e(p.method)} · ${a.policy_view?'Пересчёт по архивным данным':'Расчёт по данным досье'}</small><h3>${e(p.text)}</h3><p>${e(p.scope)} ${e(p.formula)}</p><aside>${e(p.review)} ${e(p.stress)}</aside>
 ${p.scenarios.map(s=>`<details><summary><span>${e(s.title)}</span><b>${num(s.score)} / 100 · покрытие ${pc(s.coverage)}</b></summary><p>${s.admission?.missing.length?'Для этого маршрута нужно проверить: '+e(s.admission.missing.map(k=>p.evidence_gates[k].next_test).join(' ')):''}</p><p>Границы при пропусках · ${num(s.low)} – ${num(s.high)}. Лидер в ${s.sensitivity.wins} из ${s.sensitivity.n} проверок весов.</p>${Object.entries(s.weights).sort((a,b)=>b[1]-a[1]).map(([k,v])=>`<div class="dweight"><span>${e(p.labels[k])}</span>${gauge(v*3)}<b>${pc(v)}</b><small>балл ${num(p.metrics[k])}</small></div>`).join('')}</details>`).join('')}
 ${regret14(p)}<form id="dwhat"><h3>Чувствительность к дополнительным данным</h3><p>Условные оценки от 0 до 100. Больше означает благоприятнее. Изменения не записываются в доказательства.</p><div class="dinputs">${Object.entries(p.labels).map(([k,t])=>`<label>${e(t)}<input name="${k}" type="number" min="0" max="100" step="any" placeholder="Неизвестно" value="${e(p.metrics[k]??'')}"></label>`).join('')}</div><button class="dprimary">Проверить гипотезу</button></form>`
}
function inputRecord(record){
 const mirrors=record.mirror_sources||[];
 if(!mirrors.length)return `<p>${src({title:record.nct||record.name,url:record.url})} · ${e(record.date)} · ${e(record.title)}</p>`;
 const product=record.product_identity||{}, identity=[product.inn,product.form].filter(Boolean).join(' · ');
 return `<h3>Публикации регулятора об одном решении</h3><p>${e(identity)}</p>
 ${mirrors.map(s=>`<p>${src({url:s.url,title:s.raw_name||s.source})} · опубликовано ${e(s.date)} · ${e(s.source_record_id)}</p>`).join('')}
 <p>Дата решения · ${e(record.effective_date||'не установлена')}</p>`;
}
function registryObservationBlock(c){
 const o=c.registry_observations;
 if(!o)return '';
 const rows=(o.display_rows||[]).map(r=>{
  const path=r.source_path, base=o.source_url;
  const link=path&&base?src({url:base+(path.startsWith('resultsSection.')?'?tab=results':''),title:path}):'';
  return `<p>${e(r.text)}${link?`<br><small>${link}</small>`:''}</p>`;
 }).join('');
 return `<details><summary>Опубликованные группы и даты реестра</summary><p>${e(o.scope_note)}</p>${o.availability_note?`<p>${e(o.availability_note)}</p>`:''}${rows}</details>`;
}
function paperLine(v){
 return '<section>'+src(v)+'<p>'+[v.journal,v.date,v.design].filter(Boolean).map(e).join(' · ')+'</p>'+
 '<small>'+e(paperRelations[v.relationship]||v.evidence||v.limits||'Связь с препаратом требует проверки')+
 (v.matched_ncts?.length?' · '+v.matched_ncts.map(e).join(', '):'')+'</small>'+
 (v.outcome_signal==='explicit_negative'?'<p>В тексте отмечен возможный отрицательный результат. Требуется сверка с первичным исходом.</p>':'')+'</section>';
}
function paperPage(p,kind,offset){
 const list=p[kind]||[],size=Math.max(1,Math.min(24,p.search?.limits?.ui_page_size||24)),end=offset+size;
 return list.slice(offset,end).map(kind==='protocol_papers'?protocolPaper:paperLine).join('')+(end<list.length?'<button type="button" data-more-refs="'+kind+'" data-offset="'+end+'">Показать ещё · '+num(Math.min(size,list.length-end))+' из '+num(list.length-end)+'</button>':'');
}
function view(a,k){
 if(k==='clinic')return `${window.radarResearch.sourceEvidence(a)}<aside>${e(a.triage.confidence)}</aside><button type="button" data-dtab="papers">Публикации по препарату →</button>${a.clinical.map(c=>c.protocol_integrity?.status==='needs_verification'?protocolPanel({[c.nct]:c.protocol_integrity}):block(c.nct+' · '+(roles[c.role]||c.role),c)+registryObservationBlock(c)+`<p>${e(c.conditions.join(' · '))}</p>${(c.limitations||[]).map(t=>`<small>${e(t)}</small>`).join('')}<details><summary>Исходы и показатели безопасности</summary><pre>${e(JSON.stringify({metrics:c.metrics,primary:c.primary,safety:c.safety},null,2))}</pre></details>`).join('')||'<p>Нет сопоставленного клинического протокола.</p>'}`;
 if(k==='papers'){
  const p=a.papers;
  const full=['full','deep'].includes(a.research_scope?.query?.mode||a.research_plan?.mode)||(!(a.research_scope?.query?.mode||a.research_plan?.mode)&&!a.gate);
  return block('Поиск публикаций · '+(p.provider||'библиография'),{...p,sources:[]})+paperSearch(p)+window.radarResearch.paperDepth(p)+window.radarResearch.paperObservations(p)+(full?'<section class="rcontinue" data-rdeepen></section>':'')+paperPage(p,'papers',0)+
   (p.protocol_papers?.length?'<details><summary>Только по номеру протокола · '+num(p.protocol_papers.length)+'</summary><p>Прямая связь этих статей с препаратом не подтверждена.</p>'+paperPage(p,'protocol_papers',0)+'</details>':'');
 }
 if(k==='industry')return regulatoryUpdates(a)+(a.industry?.eu_regulatory?block('Европейский реестр лекарств',a.industry.eu_regulatory):'')+Object.entries({regulatory:a.metric_coverage?.regulatory_actions?.length?'Регистрация в исходном выпуске':'Регистрация',rights:'Патенты и права',competition:'Альтернативы',production:'Производство'}).map(([key,t])=>block(t,a.industry[key])).join('');
 if(k==='market')return econ(a);
 if(k==='routes')return routes(a);
 if(k==='checks')return `<p>Проверки выполняют программные модули. Отдельное мнение специалиста не получено.</p>${a.checks.map(v=>`<section><b class="${v.passed?'dyes':'dno'}">${v.passed?'✓':'○'} ${e(v.stage)}</b> · ${e(v.text)}</section>`).join('')}<details><summary>Граф происхождения · ${a.trace.nodes.length} узлов</summary><pre>${e(JSON.stringify(a.trace,null,2))}</pre></details><button data-djson>Все входы и метрики · JSON</button>`;
 let t=a.triage,c=a.clinical.find(v=>v.nct===t.study),ec=a.economics;
 const guide=a.action_guide||{},checks=protocolPanel(a.research_scope?.protocol_checks);
 const lead=t.action_code==='verify_protocol_status'&&checks?'':`<div class="dlead"><strong>${e(guide.label||t.title)}</strong><p><b>Основание.</b> ${e(guide.reason||t.why)}</p><p><b>Следующий шаг.</b> ${e(a.unified_decision?.recommendation?.text||guide.next||t.change_if||'Сверить основание в первоисточнике.')}</p>${t.change_if&&t.change_if!==guide.next?'<p><b>Условие пересмотра.</b> '+e(t.change_if)+'</p>':''}</div>`;
 return `${lead}${checks}
 ${coveragePanel(a,c)}${window.radarResearch.paperObservations(a.papers)}${window.radarResearch.sourceEvidence(a)}${window.radarResearch.quant(a)}${window.radarResearch.plan(a)}${scopeDetails(a)}
 <p>${e(t.confidence)}</p>${a.gate?'<small>'+e((a.gate.audit?'Контрольная выборка':a.gate.deep?'Углублённая проверка':'Короткая проверка')+' · '+a.gate.reason)+'</small>':''}
 ${window.prismBrief(a)}${window.fastCase(a)}
 ${c&&c.protocol_integrity?.status!=='needs_verification'?block('Клиническое основание',c):''}
 <h3>Экономика и потребность · РФ</h3><p>${ec.context?.map(v=>e(v.label)+' · '+num(v.value)+' '+e(v.unit)+' ('+e(v.year)+')').join(' / ')||'Для выбранного показания нет проверенной оценки целевой когорты.'}</p>
 <p>${e(ec.text)}</p><button data-dtab="market">Экономическая оценка и финансирование →</button>
 <h3>Права и производство</h3><p>${e(a.industry.rights.text)} ${e(a.industry.production.text)}</p><aside>${e(a.policy.text)} ${e(a.policy.review)} Решение о запуске не принято.</aside>
 <details><summary>Исходные записи и формулировка выпуска</summary><p><b>${e(t.title)}</b> · ${e(t.why)}</p><p>${e(a.aliases.join(' · '))}</p>${a.inputs.map(inputRecord).join('')}</details>`
}
window.mountDecisions=(host,x,call)=>{
 const id=x.id,api=(op,b={})=>call('decisions/'+op,{id,...b}),$=s=>host.querySelector(s);
 let state,graphSource,graphView,active,activeExecution,base,choice='all',page=0,serial=0,focusTab='brief',pollTimer=null,polling=false;
 const standalone=!host.closest('.ask');
 function schedule(delay=0){if(!host.isConnected||pollTimer!==null)return;pollTimer=setTimeout(()=>{pollTimer=null;poll()},delay)}
 const archiveMetrics=new Map(),pendingMetrics=new Set();let metricsTimer;
 host.innerHTML=`<div class="dd"><div class="dline"><a href="#atlas/ask">← Новый поиск</a><div><button data-dreport disabled>Скачать все досье ↓</button> <button id="qjson">Реестр JSON</button></div></div>
 <div class="dtag">События · ${e(x.params?.start||'дата не задана')} — ${e(x.params?.end||'дата не задана')} · ${e(x.params?.countries?.join(' / ')||'страны не заданы')} · ${e(window.radarProductScope?.(x)||'все типы')} · ${e(x.params?.text||'без фильтра по теме')}</div>
 <h1>Результаты отбора препаратов</h1>${typeof x.summary === "string" && x.summary.trim() ? '<section class="dsavedanswer" aria-label="Ответ на запрос"><h2>Ответ на запрос</h2><p>'+e(x.summary)+'</p></section>' : ''}${standalone?'<div id="djob"></div>'+(window.radarSemanticDetails?.(x.semantic_query)||''):''}<details><summary>Ваш запрос и границы поиска</summary><p>${e(x.question)}</p>${(x.notes||[]).map(v=>'<p>'+e(v)+'</p>').join('')}<a href="#atlas/quality/${id}">Исходные события и охват →</a></details>
 ${window.radarResearch.directRegistry(x.direct_registry)}${window.radarRunDetails?.(x)||''}${window.radarResearch.widgets(id)}<div id="dxlink"></div><div id="dstatus" role="status">Запускаю проверку всех вмешательств…</div><div id="x14"></div><details id="national14"><summary>Япония и Китай · национальные источники</summary><p>Исходные сообщения за период приведены ниже. В очередь попадают идентифицированные продукты, которые соответствуют фильтрам запроса. Дата публикации может отличаться от даты решения.</p><div id="feed14"></div></details><div id="prgo"></div><details id="dac"><summary>Аудит входных данных и устойчивости стратегий</summary><button data-runcheck>Проверить все досье</button><div id="daudit" aria-live="polite"></div> <details class="r12"><summary>Сопоставление с решениями экспертов</summary><p>Для независимой проверки нужны прогнозы, зафиксированные до решения эксперта. Подходящие пары пока не загружены. Используйте обезличенный JSON без персональных данных. Файл передаётся серверу для расчёта.</p>
 <p>Массив записей с полями id, cutoff, evidence_at, predicted_at, decision_at, system, human, source, decision_source, prediction_ref. Даты в ISO, ссылки на источники и прогноз обязательны. Для воздержания system = null. Для бинарных исходов доступно поле probability.</p>
 <input type="file" id="bench12file" accept=".json" aria-label="Обезличенные пары решений"><button data-bench12>Проверить пары</button><div id="bench12out" aria-live="polite"></div></details>
</details><div id="fastviz"></div><div id="derr" role="alert"></div><div id="dbuckets"></div>
 <button id="xfilter" hidden></button><div id="ddesc" aria-live="polite"></div><div class="dline"><input type="search" id="dfind" placeholder="Название, показание или NCT" aria-label="Фильтр препаратов"><span id="dcount"></span></div><div id="drows"></div>
 <div id="dmore"></div><details><summary>Как читать выводы и шкалы</summary><p>Единица учёта — нормализованное название в категории. Коды, дозировки и разные формы одного вещества могут оставаться отдельными позициями. Комбинации разбираются с учётом роли и доступных связей.</p><p>Полнота протокола · запланированная первичная точка 15, рандомизация 15, контроль 10, числовой исход 20, сравнение 25, знаменатели безопасности 15. Показатель не оценивает знак эффекта. Для нескольких протоколов показана наиболее полная экспериментальная запись.</p><p>Ранний сигнал требует фазы I или II, численного исхода, данных о безопасности, публикации с номером протокола и отсутствия точного совпадения в срезе FDA. Недооценённость рынком не доказана. Поиск литературы ограничен выборкой. Полноценный систематический обзор и перенос свойств по химической структуре не выполнялись.</p></details>
 <dialog id="dcard"><div id="dinner"></div></dialog></div>`;
 window.radarResearch.bind(host,call,{id});
 host.addEventListener('radar-job-change',event=>{x.jobs=event.detail;if(state)display();schedule(150)});
 if(standalone)window.radarJobControls?.($('#djob'),id,call,j=>host.dispatchEvent(new CustomEvent('radar-job-change',{detail:j})));
 const dlg=$('#dcard');
 const linkedKey=location.hash.split('/')[3]||'';let linkedOpened=false;
 dlg.addEventListener('close',()=>{if(linkedKey&&location.hash==='#atlas/ask/'+id+'/'+linkedKey)history.replaceState(null,'','#atlas/ask/'+id)});
 let keys14=null;
 const pane=$('#x14'),feed=$('#feed14');
 if(x.national14?.length)feed.innerHTML=feeds14(x.national14);
 else if(x.params?.countries?.some(k=>['JP','CN'].includes(k)))feed.innerHTML='<button type="button" data-fetch14>Сверить период с UMIN-CTR и NMPA</button>';
 else $('#national14').hidden=true;
 async function cross(){
   if(pane.dataset.sent)return;pane.dataset.sent='1';
   pane.textContent='Сверяю источники и ограничения досье…';
   try{
    const m=await api('cross'),n=Object.keys(m.cases).length;
    let ds=Object.keys(m.domains).sort((a,b)=>Number(/Парная|Публикация/.test(b))-Number(/Парная|Публикация/.test(a)));
    pane.innerHTML=`<details class="r12"><summary>Проверка обоснованности · ${n} из ${m.total} · с противоречиями ${m.counts.conflict||0}</summary>
    <p>Выберите строку, чтобы оставить соответствующие досье. Бирюзовые полосы показывают наличие данных, остальные — пробелы или расхождения. Одна позиция может входить в несколько групп.</p>
    <button type="button" data-xidx="-1">Сбросить фильтр</button>
    ${ds.map((d,j)=>`<button type="button" aria-pressed="false" data-xidx="${j}" style="display:block;width:100%;text-align:left;margin:6px 0;white-space:normal">${e(d)}　${m.domains[d]} / ${n}<span style="display:block;margin-top:5px;height:4px;width:${100*m.domains[d]/Math.max(1,n)}%;background:${/Парная|Публикация/.test(d)?'#8bdfd0':'#eab189'}"></span></button>`).join('')}
    <small>Проверка по правилам. Пропуски включают отложенные этапы FAST. Без повторной проверки · ${m.total-n}.</small></details>`
    pane.onclick=ev=>{let b=ev.target.closest('[data-xidx]');if(!b)return;let k=+b.dataset.xidx;keys14=k<0?null:new Set(m.groups[ds[k]]);pane.querySelectorAll('button').forEach(v=>v.setAttribute('aria-pressed',String(v===b)));page=0;list();$('#xfilter').textContent=k<0?'':'Фильтр проверки · '+ds[k]+' · сбросить';$('#xfilter').hidden=k<0};
    $('#xfilter').onclick=()=>pane.querySelector('[data-xidx="-1"]').click()
   }catch(err){pane.textContent='Не удалось проверить досье. '+err.message}
 }

 function list(){
  if(!state)return;
  let term=$('#dfind').value.trim().toLowerCase(),arr=state.rows.filter(r=>(!keys14||keys14.has(r.key))&&(choice==='all'||choice===r.bucket)&&(!term||[r.name,...r.ncts,...r.conditions].join(' ').toLowerCase().includes(term)));
  $('#dcount').textContent=arr.length+' / '+state.total;
  const visible=arr.slice(0,(page+1)*28);
  $('#drows').innerHTML=visible.map(r=>`<button class="drow" data-dkey="${e(r.key)}"><div><b>${e(r.name)}</b><small>${e(kind[r.kind]||r.kind)} · ${e(r.phase||'фаза не указана')} · ${r.ncts.length} NCT</small><small>${e(r.conditions.length?'Показания в реестре · '+r.conditions.slice(0,2).join(' / '):'Показание в реестре не указано')}</small></div><div><strong class="dk-${e(r.bucket)}">${e(r.action_guide?.label||r.title)}</strong>${r.protocol_verification_ncts?.length?'<small class="dprotocol-label">Требует проверки протокол · '+e(r.protocol_verification_ncts.join(', '))+'</small>':''}<span>${e(r.action_guide?.reason||r.why)}</span>${r.action_guide?.next?'<span class="dnext"><b>Следующий шаг.</b> '+e(r.action_guide.next)+'</span>':''}</div><div data-rowfacts>${rowFacts(r,r.metric_coverage||archiveMetrics.get(r.key))}</div><i aria-hidden="true">→</i></button>`).join('')||'<p>Пока нет позиций в этой группе.</p>';
  clearTimeout(metricsTimer);
  if(choice!=='all'||term||keys14){
   const keys=visible.filter(r=>!r.metric_coverage&&!archiveMetrics.has(r.key)&&!pendingMetrics.has(r.key)).slice(-28).map(r=>r.key);
   if(keys.length)metricsTimer=setTimeout(async()=>{
    keys.forEach(k=>pendingMetrics.add(k));
    try{
     const reply=await api('row_metrics',{keys});
     if(!host.isConnected)return;
     for(const [key,value] of Object.entries(reply.rows||{})){
      archiveMetrics.set(key,value);
      const row=visible.find(r=>r.key===key),cell=host.querySelector('[data-dkey="'+key+'"] [data-rowfacts]');
      if(row&&cell)cell.innerHTML=rowFacts(row,value);
     }
    }catch{ /* The archived row and its full dossier remain usable. */ }
    finally{keys.forEach(k=>pendingMetrics.delete(k))}
   },180);
  }
  $('#dmore').innerHTML=arr.length>(page+1)*28?'<button data-next>Показать ещё ↓</button>':''
 }
 function display(){
  let s=state,done=['done','partial'].includes(s.state),c=s.counts||{},jobState=x.jobs?.state||s.state;
  const stopped={paused:'Обработка приостановлена. Продолжение доступно в управлении заданием.',pausing:'Приостанавливаю после текущей операции; результаты сохраняются.',cancelled:'Задание отменено. Сохранённые карточки доступны.',cancelling:'Останавливаю после текущей операции; результаты сохраняются.',failed:'Обработка не завершена. Сохранённые карточки доступны; автоматическое продолжение недоступно.'}[jobState];
  $('#dstatus').innerHTML=`<b>${s.done} из ${s.total} карточек</b>. ${stopped|| (s.state==='partial'?'Часть досье не удалось обработать. Доступны сохранённые карточки.':done?'Обработка завершена. Требуется экспертиза.':s.state==='clinical'?'Читаю протоколы · '+(s.fetched||0)+' / '+s.ncts:'Сверяю публикации и сценарии…')} ${done||stopped?'':gauge(100*s.done/(s.total||1))}${s.failures?.length?'Сбоев · '+s.failures.length:''}`;
  $('#dstatus').insertAdjacentHTML('beforeend',issuanceSummary(s.issuance_counts,done));
  $('#dstatus').insertAdjacentHTML('beforeend',window.radarResearch.aggregate(s.source_health?.research_depth));
  const integrity=s.source_health?.protocol_verification;
  if(integrity?.protocols>0)$('#dstatus').insertAdjacentHTML('beforeend','<p class="dprotocol-label">Подлинность протоколов требует проверки · '+num(integrity.protocols)+'. Связанных досье · '+num(integrity.candidates)+'.</p>');
  if(s.source_health?.literature){
   const h=s.source_health.literature,c=h.counts||{},reg=s.source_health.registry;
   const note=['Поиск статей · досье с записями о статусе '+num(h.reported),'без ответа '+num(c.unavailable||0),'пропущен '+num(c.skipped||0)];
   if(h.coverage_reported)note.push('ограниченный охват '+num(h.limited)+' из '+num(h.coverage_reported)+' с журналом поиска');
   if(reg?.failed)note.push('не удалось прочесть протоколов '+num(reg.failed));
   $('#dstatus').insertAdjacentHTML('beforeend','<p>'+note.map(e).join(' · ')+'</p>');
  }
  if(done&&s.review_queue){
   const queue=s.review_queue;
   $('#dstatus').insertAdjacentHTML('beforeend','<p>Основание для экспертного разбора · '+e(queue.eligible)+' из '+e(s.done)+'</p>'+queue.selected.map(r=>'<button type="button" data-dkey="'+e(r.key)+'">'+e(r.name)+'</button>').join(' '));
  }
  const gaps=Array.isArray(x.coverage)?x.coverage.filter(t=>t.truncated||t.status==='partial'||t.failed?.length):[];
  if(gaps.length)$('#dstatus').insertAdjacentHTML('beforeend',`<p style="color:#ffc493">Охват источников неполный. Загруженные обновления по площадкам ClinicalTrials.gov　${gaps.map(v=>e(v.country)+' '+e(v.updates_loaded??'—')+' / '+e(v.total??'—')).join(' · ')}. Группы поиска могут пересекаться. <a href="#atlas/quality/${id}">Проверить ограничения</a></p>`);
  $('#prgo').innerHTML=done?`<a href="#atlas/prism/${id}">Сравнить позиции по протоколам и доказательствам ↗</a>`:'';
  $('#dac').hidden=!done; if(done){window.obsRemember(id);cross()}
  if(graphSource!==s){
   const names=Object.fromEntries(Object.entries(s.action_groups||{}).map(([k,g])=>[k,g.label]));
   graphView={...s,buckets:{...s.buckets,...names},rows:s.rows.map(r=>({...r,title:r.action_guide?.label||r.title,conditions:[r.action_guide?.reason||r.why||r.conditions[0]]}))};
   graphSource=s;
  }
  window.fastDisplay($('#fastviz'),graphView,x,call);
  $('[data-dreport]').disabled=!done;
  const groupInfo=s.action_groups||Object.fromEntries(Object.entries(whys).map(([k,label])=>[k,{label}]));
  $('#dbuckets').innerHTML=Object.entries({all:{label:'Все'},...groupInfo}).map(([k,g])=>`<button data-bucket="${e(k)}" aria-pressed="${k===choice}"><strong class="dk-${e(k)}">${k==='all'?s.done:c[k]||0}</strong>${e(g.label)}</button>`).join('');
  const chosen=groupInfo[choice];
  $('#ddesc').innerHTML=chosen?`<b>${e(chosen.label)}</b><p>${e(chosen.description||'Откройте досье, чтобы сверить основание и условие пересмотра.')}</p>`:'<p>Выберите действие, чтобы отфильтровать очередь. В досье указаны основание отбора и данные, при которых решение можно пересмотреть.</p>';
  if(s.expanded)$('#dxlink').innerHTML=`<a href="#atlas/ask/${e(s.expanded)}">Открыть пересчёт с Россией и ЕС‑27 →</a>`;
  list()
 }
 function render(k){
  focusTab=k;
  $('#dinner').innerHTML=`<div class="dline"><span class="dtag">${e(kind[active.modality]||active.modality)}${active.triage.study?' · '+e(active.triage.study):''}</span><button data-dclose aria-label="Закрыть">Закрыть ×</button></div><h2>${e(active.name)}</h2><div class="dline"><button type="button" data-dresultszip title="Сохранённые результаты, ограничения и точные доступные источники в одном ZIP">Скачать результаты и источники ↓</button></div>${k==='brief'?'<div data-dossier-information aria-live="polite"></div>':''}${window.radarExecution?.render(activeExecution,{scenario:Boolean(active.user12)})||''}<div class="dtabs">${Object.entries(panels).map(([key,t])=>`<button data-dtab="${key}" aria-pressed="${key===k}">${t}</button>`).join('')}</div><div id="dview">${combined(active,k)}</div>${window.radarResearch.widgets(id)}<div role="alert" id="dmsg"></div>`;
  if(k==='brief')window.radarDossierInformation?.mount($('#dinner [data-dossier-information]'),call,{id,key:active.key,trace:active.research_trace?.hash,run:active.run_hash,version:active.version});
  window.radarResearch.bind($('#dinner'),call,{id,key:active.key,ncts:active.ncts?.length??Object.keys(active.research_scope?.study_conditions||{}).length});
  if(k==='papers')window.radarResearch.bindDeep($('#dinner'),call,{id,key:active.key});
  dlg.scrollTop=0
 }
 async function open(key){
  const s=++serial;
  const panel=$('#dinner');
  active=null;base=null;activeExecution=null;
  panel.innerHTML='<button data-dclose>Закрыть ×</button><p role="status">Открываю сохранённое досье и проверяю связь с источниками…</p>';
  if(!dlg.open)dlg.showModal();
  const result=await call('prism/card',{id,key});
  if(s!==serial||!panel.isConnected)return;
  if(result.archived){
   window.radarDossierInformation.showArchive(panel,result.archived,id,key);
   const close=document.createElement('button');
   close.dataset.dclose='';close.textContent='Закрыть ×';panel.prepend(close);
   return;
  }
  const a=result.card;
  a.prism=result.review;activeExecution=result.execution_summary;
  a.action_guide=a.action_guide||state?.rows?.find(r=>r.key===key)?.action_guide;
  active=a;base=JSON.parse(JSON.stringify(a));render('brief')
 }
 function error(err){let box=dlg.open?$('#dmsg')||$('#dinner'):$('#derr');if(box)box.textContent=err.message}
 host.onclick=async ev=>{
  let b=ev.target.closest('button');if(!b)return;let t=b.dataset;
  try{
   if(t.moreRefs&&['papers','protocol_papers'].includes(t.moreRefs)&&active){b.insertAdjacentHTML('beforebegin',paperPage(active.papers,t.moreRefs,Number(t.offset)));b.remove();return}
 if(t.fetch14!=null){
  b.disabled=true;b.textContent='Проверяю публикации…';
  try{feed.innerHTML=feeds14((await api('sources')).feeds)}catch(err){b.disabled=false;b.textContent='Повторить сверку';throw err}return
 }
 if(t.critic14!=null){
  const out=$('#xanswer');b.disabled=true;out.textContent='Локальная модель сопоставляет замечания…';
  try{let r=await api('critic',{key:active.key});out.textContent=r.status==='selected'?'Приоритет проверки по мнению модели · '+r.finding.domain+'. '+r.finding.action+' Выбор из '+r.options+' вопросов. Решение не изменено.':'Модель не выбрала вопрос. Используйте список проверки.'}finally{b.disabled=false}return
 }
 if(t.task12!=null){
   const w=active.review12,v=w.tasks[+t.task12];
   $('#rtask12').innerHTML='<b>'+e(v.label)+'</b><p>Зависимости · '+e(v.parents.map(id=>w.tasks.find(x=>x.id===id).label).join(', ')||'исходная запись')+'</p><pre>'+e(JSON.stringify(v.result,null,2))+'</pre>';return
 }
 if(t.bench12!=null){
   const result=$('#bench12out');try{
    const file=$('#bench12file').files[0];if(!file||file.size>180000)throw Error('Выберите JSON до 180 КБ');
    const y=await call('review12/bench',{rows:JSON.parse(await file.text())});
    result.innerHTML='<h3>'+(y.agreement==null?'Нет сопоставимых ответов':pc(100*y.agreement)+' совпадений')+'</h3><p>Пригодных пар · '+y.eligible+' / '+y.total+' · ответов '+y.scored+' · воздержаний '+y.abstained+'</p><pre>'+e(JSON.stringify(y,null,2))+'</pre>'
   }catch(err){result.textContent=err.message}return
 }
 if(t.runcheck!=null){
   const box=$('#daudit');b.disabled=true;box.textContent='Сверка графов и входов модели…';
   try{
    const r=await api('audit'),c=r.counts;
    box.innerHTML=`<h3>Данные для сравнения стратегий</h3><p>Проверено досье　${c.checked} / ${r.total} · без заполненных критериев　${c.empty} · расхождения или ошибки чтения　${r.failed.length}.</p>
    <p><b>Устойчивый лидер　${c.robust}</b>　/　лидер по известным критериям　${c.leader}　/　профилей　${c.profiles}.</p>
    <p>Выполнено шагов проверки　${c.tasks}. Досье с парной оценкой и интервалом　${c.contrasts} · со знаменателями безопасности　${c.safety} · со статьёй по выбранному протоколу　${c.linked}. Пересчитано сценариев выручки　${c.cash} · расхождений　${c.cash_errors}.</p><div class="dauditgrid">${r.criteria.map(k=>`<div><span>${e(k.label)}</span> <b>${k.count} / ${c.checked}</b>${gauge(100*k.count/(c.checked||1))}</div>`).join('')}</div>
    <p>Столбцы показывают сохранённые численные оценки по критериям, включая ноль. Число публикаций и заполненность протокола выводятся отдельно. Обоснование и статус каждой шкалы находятся в карточке препарата.</p>
    <p>Условных экономических примеров　${c.illustrative}. Разрешений на реализацию　${c.allowed}. Категорию разбора задают правила скрининга до расчёта весов. Лидер по заполненным критериям может меняться при заполнении пропусков.</p>
    <small>${e(r.method)} · Пересчёт весов изменил ${c.modified} досье относительно сохранённых версий. Сверка контрольных сумм проверяет целостность записей. Содержание первоисточников требует экспертизы.</small>`;
   }catch(err){box.textContent=err.message}finally{b.disabled=false}
   return
 }
   if(t.dclose!=null){serial++;dlg.close()}
   if(t.bucket){choice=t.bucket;page=0;display()}
   if(t.next!=null){page++;list()}
   if(t.dkey)await open(t.dkey);
   if(t.dtab)render(t.dtab);
   if(t.dresultszip!=null&&base){
    const savedId=id,savedKey=base.key,original=b.textContent;
    $('#dmsg').textContent='';
    b.disabled=true;b.textContent='Собираю сохранённое досье…';
    try{
     const pack=await call('results-dossier/archive',{id:savedId,key:savedKey});
     if(pack.schema!=='result-dossier-archive-delivery/1'||pack.encoding!=='base64'||pack.mime!=='application/zip'||typeof pack.content!=='string')throw new Error('Сервер вернул неизвестный формат досье.');
     const bytes=Uint8Array.from(atob(pack.content),c=>c.charCodeAt(0));
     if(bytes.byteLength!==pack.bytes)throw new Error('Размер полученного комплекта не совпадает с паспортом.');
     download(pack.filename,bytes,pack.mime);
    }finally{b.disabled=false;b.textContent=original}
    return;
   }
   if(t.djson!=null)download('Radar-'+base.key+'.json',JSON.stringify(base,null,2),'application/json');
   if(t.dreport!=null){b.disabled=true;b.textContent='Собираю досье…';try{let y=await api('export');download('Portfolio-'+id+'.html',y.html,'text/html;charset=utf-8')}finally{b.disabled=false;b.textContent='Скачать все досье ↓'}}
  }catch(err){error(err)}
 };
 host.onsubmit=async ev=>{
  ev.preventDefault();let f=ev.target,values=Object.fromEntries([...new FormData(f)].filter(([k,v])=>v!=='').map(([k,v])=>[k,Number(v)])),a=active;
  try{
   if(f.id==='dwhat'||f.id==='decon'){
    const next={...(a.user12||{})};
    if(f.id==='decon')next.inputs={BASE:values};else next.values=values;
    const y=await api('whatif12',{key:a.key,...next});
    if(a!==active||!f.isConnected)return;
    a.user12=next;a.review12=y.work;
    if(y.economics)a.economics=y.economics;
    if(y.policy){a.policy=y.policy;a.policy.text='Пользовательская гипотеза · '+a.policy.text}
    const name=id=>a.policy.scenarios.find(x=>x.id===id)?.title||'нет единственного лидера';
    a.review12.change='Лидер по заполненным критериям · '+name(y.base_leader)+' → '+name(y.work.leader)+'. Денежные допущения отдельно от оценок MCDA. Категория исходного скрининга сохранена.';
    a.prism.priority=y.work.tasks.find(v=>v.id==='sensitivity').result;
   }
   if(a===active&&f.isConnected)render(focusTab)
  }catch(err){error(err)}
 };
 $('#dfind').oninput=()=>{page=0;list()};
 async function poll(){
  if(!host.isConnected||polling)return;polling=true;
  try{let y=await api('status');if(!host.isConnected)return;
   if(state?.updated!==y.updated||!state||state.state!==y.state){state={...y,rows:y.rows||[],counts:y.counts||{},done:y.done||0,total:y.total||0,buckets:y.buckets||{}};display()}
   if(!linkedOpened&&/^[a-f0-9]{18}$/.test(linkedKey)){
    if(y.rows?.some(r=>r.key===linkedKey)){linkedOpened=true;await open(linkedKey)}
    else if(['done','partial'].includes(y.state)){linkedOpened=true;error(Error('В этом выпуске карточка по ссылке не найдена. Открыта полная выборка.'))}
   }
   if(y.state==='error')throw Error('Расчёт прерван. Сохранённые карточки доступны.');
   if(!['done','partial','paused','cancelled'].includes(y.state)&&!['paused','cancelled','failed'].includes(x.jobs?.state))schedule(2400)
  }catch(err){error(err)}
  finally{polling=false}
 }
 poll()
};
})();
