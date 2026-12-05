(()=>{
'use strict';
const esc=value=>String(value??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
const number=(v,d=0)=>Number.isFinite(v)?v.toLocaleString('ru-RU',{maximumFractionDigits:d}):'не указано';
const url=(u,t)=>typeof u==='string'&&(/^https:\/\//.test(u)||/^#(?:atlas|catalog)(?:\/|$)/.test(u))?'<a href="'+esc(u)+'"'+(u.startsWith('https:')?' target="_blank" rel="noopener noreferrer"':'')+'>'+esc(t||u)+'</a>':esc(t);
const period=(a,b)=>[a,b].filter(Boolean).join(' — ');
const states={ok:'проверено',partial:'частично',unavailable:'нет ответа',not_published:'источник не публикует итог',not_measured:'общий счётчик на дату не проверен',no_exact_match:'точного совпадения нет',matched:'найдено совпадение',unavailable_as_of:'нет снимка на дату',ambiguous_or_complex:'требуется сверка названия',found:'найдено',not_found:'совпадений нет',completed:'завершено',limited:'охват ограничен',skipped:'пропущено',selected:'выбрано моделью',fallback:'порядок определён правилами',used:'выполнен',failed:'ошибка',not_used:'не вызывалась',empty:'пустая выдача',bounded:'достигнут лимит',bounded_empty:'в проверенной части совпадений нет',unresolved_identity:'требуется сверка названия',registry_only:'только связь с протоколом',not_needed:'не требовалась'};
const tools={quantitative_analysis:'Расчёт показателей',focused_literature:'Поиск публикаций по кандидату',registry_archive:'Проверка сохранённой версии реестра',regulatory_label:'Сверка маркировки FDA',eu_registry:'Европейский реестр',local_planner:'Выбор следующей проверки'};
const countries={US:'США',JP:'Япония',CN:'Китай',RU:'Россия',EU:'ЕС'};
const state=v=>states[v]||v||'не записано';
const field=(label,value)=>'<div><dt>'+esc(label)+'</dt><dd>'+value+'</dd></div>';
const detail=(title,body)=>'<details class="rtool"><summary>'+esc(title)+'</summary>'+body+'</details>';
function directRegistry(d){
 if(!d)return '';
 const rows=(d.records||[]).map(r=>'<p><b>'+url(r.url,r.nct)+'</b> · '+esc(r.title)+'<br><small>'+esc([r.status,r.updated,(r.site_countries||r.countries||[]).map(x=>countries[x]||x).join(' / ')].filter(Boolean).join(' · '))+'</small></p>');
 const reasons={missing:'Запись не найдена',unavailable:'Источник не ответил',newer_than_cutoff:'Версия позднее среза'};
 for(const [key,label] of Object.entries(reasons))if(d[key]?.length)rows.push('<p>'+esc(label)+' · '+esc(d[key].join(', '))+'</p>');
 for(const [nct,reason] of Object.entries(d.excluded||{}))rows.push('<p>'+url('https://clinicaltrials.gov/study/'+encodeURIComponent(nct),nct)+' · вне фильтра «'+esc(({country:'страны',period:'период',indication:'показание',phase:'фаза',event_class:'тип события'})[reason]||reason)+'».</p>');
 return rows.length?'<section class="rdirect"><h3>Прямая проверка номера NCT</h3>'+rows.join('')+'</section>':'';
}
function inventoryView(data,opts){
 const q=data.query, parts=[];
 if(opts.key)parts.push('<p>В открытом досье '+number(opts.ncts)+' протоколов NCT. Счётчики выпуска ниже охватывают все его досье.</p>');
 if(q){
  const items=[['Уникальных протоколов NCT',q.unique_trials],['Датированных событий',q.dated_events],['Досье препаратов',q.product_dossiers]];
  if(Number.isFinite(q.action_counts?.watch))items.push(['Досье с действием «Наблюдать»',q.action_counts.watch]);
  parts.push('<h4>Этот выпуск</h4><p>'+esc([period(q.start,q.end),(q.countries||[]).map(x=>countries[x]||x).join(' / '),q.indication].filter(Boolean).join(' · '))+'</p><dl class="rfig">'+items.map(([t,v])=>field(t,number(v))).join('')+'</dl>');
  if(q.coverage?.length)parts.push('<p><b>Проверено среди обновлений ClinicalTrials.gov по регионам</b></p>'+q.coverage.map(c=>'<p>'+esc(countries[c.country]||c.country)+' · '+number(c.updates_loaded)+' из '+number(c.total)+' · '+esc(state(c.status))+'</p>').join('')+'<small>'+esc(q.limits)+'</small>');
 }
 for(const [title,rows] of [['В проекте',data.local],['В каталогах первоисточников',data.sources]]){
  if(!rows?.length)continue;
  parts.push('<h4>'+title+'</h4><dl class="rsources">'+rows.map(r=>field(r.label,'<b>'+number(r.count)+' '+esc(r.unit)+'</b> · '+esc(r.scope)+'<br><small>'+[r.status==='ok'?'':esc(state(r.status)),esc((r.date_basis==='retrieved'?'проверено ':'')+(r.as_of||'')),url(r.url,'Источник'),esc(r.access),esc(r.limit)].filter(Boolean).join(' · ')+'</small>')).join('')+'</dl>');
 }
 return '<p>'+esc(data.limits)+'</p>'+parts.join('');
}
function widgets(id){
 return '<div class="rtools"><details class="rtool" data-rinventory><summary>Источники и охват поиска</summary><div data-rbody aria-live="polite"></div></details>'+
 (id?'<details class="rtool" data-rhandoff><summary>Продолжить в Deep Research</summary><div data-rbody aria-live="polite"></div></details>':'')+'</div>';
}
async function copyText(box,notice){
 try{if(navigator.clipboard&&window.isSecureContext){await navigator.clipboard.writeText(box.value);notice.textContent='Задание скопировано.';return}}catch{}
 box.focus();box.select();
 try{if(document.execCommand('copy')){notice.textContent='Задание скопировано.';return}}catch{}
 notice.textContent='Текст выделен. Нажмите Ctrl+C или выберите «Скопировать».';
}
function manual(el,h,id){
 const body=el.querySelector('[data-rbody]');
 body.innerHTML='<p>В Work откройте Deep research через меню «+» или Plugins. Вставьте задание и запустите исследование вручную.</p><p><small>Публичных ссылок · '+number(h.source_count)+'. В тексте для копирования · '+number(h.inline_sources)+'. Срез · '+esc(h.as_of||'не указан')+'.</small></p><textarea data-rprompt rows="5" readonly aria-label="Задание для Deep Research"></textarea><div class="rbuttons"><button type="button" data-rcopy>Скопировать задание</button>'+url('https://chatgpt.com/','Открыть ChatGPT ↗')+
 (h.source_count>h.inline_sources?'<button type="button" data-rdownload>Скачать задание со всеми ссылками</button>':'')+'</div><small data-rnotice role="status"></small>';
 const box=body.querySelector('[data-rprompt]');box.value=h.prompt;
 body.querySelector('[data-rcopy]').onclick=()=>copyText(box,body.querySelector('[data-rnotice]'));
 const button=body.querySelector('[data-rdownload]');if(button)button.onclick=()=>{
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([h.markdown],{type:'text/markdown;charset=utf-8'}));a.download='pharma-radar-deep-research-'+id+'.md';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1200);
 };
}
function bind(root,call,opts={}){
 for(const el of root.querySelectorAll('[data-rinventory],[data-rhandoff]')){
  if(el.dataset.rbound)continue;el.dataset.rbound='1';
  const fetchData=async()=>{
   if(!el.open||el.dataset.rstate==='loading'||el.dataset.rstate==='ready')return;
   const body=el.querySelector('[data-rbody]');el.dataset.rstate='loading';body.textContent='Открываю данные…';
   try{
    if(el.hasAttribute('data-rinventory'))body.innerHTML=inventoryView(await call('source-inventory',opts.id?{id:opts.id}:{}),opts);
    else manual(el,await call('ask/deep-research-handoff',opts.key?{id:opts.id,key:opts.key}:{id:opts.id}),opts.id);
    el.dataset.rstate='ready';
   }catch(err){
    el.dataset.rstate='';body.innerHTML='<p>'+esc(err.message)+'</p><button type="button">Попробовать ещё раз</button>';body.querySelector('button').onclick=fetchData;
   }
  };
  el.ontoggle=fetchData;
 }
}
function plan(a){
 const p=a.research_plan;if(!p)return '';
 const steps=p.steps||[],calls=p.model?.calls||[],used=calls.filter(c=>c.status==='used').length;
 const actions=steps.filter(s=>s.executed!==false).length;
 const rows=steps.map(s=>{
  const result=s.result||{};let facts=[];
  if(s.executed===false)facts.push('нового обращения к источнику не было');
  if(result.choice)facts.push('выбран инструмент «'+(tools[result.choice]||result.choice)+'»');
  if(Number.isFinite(result.new_refs))facts.push('новых ссылок '+number(result.new_refs));
  if(Number.isFinite(result.requests))facts.push('запросов '+number(result.requests));
  if(Array.isArray(result.records))facts.push('записей '+number(result.records.length));
  return '<li><b>'+esc(tools[s.tool]||s.tool)+'</b> · '+esc(state(s.status))+' · '+number(s.elapsed_ms)+' мс<br>'+esc([s.goal,s.nct,...facts].filter(Boolean).join(' · '))+(result.source_url?' · '+url(result.source_url,'Источник'):'')+'</li>';
 });
 const model=calls.length?'<p><b>'+esc(p.model.name)+'</b> · успешных вызовов '+number(used)+' из '+number(calls.length)+'.</p>'+calls.map(c=>'<small>'+esc(state(c.status))+' · '+number(c.elapsed_ms)+' мс'+(Number.isFinite(c.input_tokens)?' · вход '+number(c.input_tokens)+' ток.':'')+(Number.isFinite(c.output_tokens)?' · выход '+number(c.output_tokens)+' ток.':'')+'</small>').join(' '):'<p>На этапе углубления модель не вызывалась.</p>';
 const remaining=(p.remaining||[]).map(g=>'<li>'+esc([g.text,g.nct].filter(Boolean).join(' · '))+'</li>').join('');
 return detail('Как исследовали досье · '+String(p.mode).toUpperCase()+' · '+number(actions)+' действий','<p>'+esc(p.stop?.text)+'</p>'+(rows.length?'<ol>'+rows.join('')+'</ol>':'')+model+(remaining?'<h4>Что ещё нужно проверить</h4><ul>'+remaining+'</ul>':''));
}
function rowDepth(r){const d=r.research_depth;if(!d)return '';return '<small>'+esc(String(d.mode||'').toUpperCase())+' · '+(d.status==='skipped'?'первичный скрининг':'действий '+number(d.actions)+', обращений к источникам '+number(d.source_actions))+'</small>'}
function aggregate(h){return h?.reported?'<p>Журнал углубления · '+number(h.reported)+' досье. Полный разбор '+number(h.full)+', FAST '+number(h.fast)+' · действий '+number(h.actions)+', проверок источников '+number(h.source_actions)+', успешных вызовов модели '+number(h.model_successes)+' из '+number(h.model_calls)+'.</p>':''}
function paperDepth(p){
 const d=p?.search?.depth;if(!d)return '';
 const deep=p.deepening,stop={deadline:'достигнут лимит времени',request_limit:'достигнут лимит запросов',record_limit:'достигнут лимит записей',page_limit:'остались непросмотренные страницы',source_error:'один из источников не ответил',exhausted:'доступные страницы просмотрены'};const rows=(d.continuations||[]).map(v=>'<li>'+esc(v.provider)+' · следующая позиция '+number(v.next_offset)+' · осталось в выдаче '+number(v.remaining)+'</li>').join('');
 return detail('Глубина поиска статей','<p>Запросов для кандидата · '+number(d.requests)+' из '+number(d.max_requests)+'. Общих на группу · '+number(d.shared_requests)+'. Из кэша · '+number(d.cache_hits)+'. Прочитано страниц · '+number(d.pages)+'.</p>'+(Number.isFinite(d.remaining)?'<p>Остаток по отдельным выдачам · '+number(d.remaining)+(d.remaining_unknown?' известных записей. Для части запросов остаток неизвестен':'')+'. Одна статья может встречаться в нескольких выдачах.</p>':'')+(d.stop_reason?'<p>Остановка · '+esc(stop[d.stop_reason]||d.stop_reason)+'.</p>':'')+(deep?'<p>Дополнительная проверка · '+esc(state(deep.status))+' · новых ссылок '+number(deep.new_refs)+' · '+number(deep.elapsed_ms)+' мс.</p>':'')+(rows?'<ul>'+rows+'</ul>':''));
}
function paperObservations(p){
 const observations=p?.reported_observations||[],list=observations.length?observations:(p?.protocol_papers||[]).flatMap(r=>r.reported_observations||[]);
 if(!list.length)return '';
 return '<section class="rsourceobs"><h3>Что сообщили авторы в публикации</h3>'+list.map(v=>'<p><b>'+esc(v.label)+'</b> · '+number(v.numerator)+' из '+number(v.denominator)+' участников. '+esc(v.population)+' '+esc(v.timepoint||'')+'<br><small>'+esc(v.source_type==='conference_abstract'?'Тезисы конференции':v.source_type)+' · '+esc(v.date)+' · '+esc(v.nct)+' · '+url(v.url,v.source_locator||v.doi||'Источник')+'</small></p>').join('')+'<small>Описательные результаты для указанной группы и периода наблюдения.</small></section>';
}
function quant(a){
 const q=a.quantitative_analysis;if(!q)return '';const c=q.clinical||{},ec=q.economics||{},parts=[];
 const interval=v=>Array.isArray(v)?v.map(x=>number(x,2)).join(' … '):'не указан';
 const src=s=>s?.url?' · '+url(s.url,s.locator?'Источник · '+s.locator:'Источник'):'';
 for(const v of c.risks||[])parts.push('<p><b>Серьёзные нежелательные явления</b> · '+esc(v.arm)+' · '+number(v.affected)+' из '+number(v.at_risk)+', '+number(v.percent,2)+'% (95% ДИ '+interval(v.ci95)+'%). '+esc(v.timeframe)+src(v.source)+'</p>');
 for(const v of c.differences||[])parts.push('<p>Разность рисков · '+esc(v.candidate_arm)+' и '+esc(v.other_arm)+' · '+number(v.difference_pp,2)+' п.п. (95% ДИ '+interval(v.ci95_pp)+' п.п.). '+esc(v.timeframe)+src(v.sources?.[0])+'</p>');
 for(const v of c.design_scenarios||[])parts.push('<p><b>Точность при гипотезе нулевых событий</b> · если все '+number(v.assumed_evaluable)+' участников полностью наблюдались и событий было '+number(v.assumed_events)+', верхняя односторонняя граница 95% составила бы '+number(v.upper95_percent,1)+'%. Число событий для этого расчёта в реестре '+(v.observed_events==null?'не указано':number(v.observed_events))+'.'+src(v.source)+'</p>');
 for(const v of c.protocols||[]){
  const points=[['Сбор данных по первичной точке',v.primary_completion],['Сбор всех данных',v.study_completion]];
  const facts=points.filter(([,a])=>a?.date).map(([label,a])=>esc(label)+' · '+esc(a.date)+' ('+(a.type==='ACTUAL'?'фактически':'план спонсора')+')');
  if(v.enrollment!=null)facts.unshift((v.enrollment_type==='ACTUAL'?'Включено':'План включения')+' · '+number(v.enrollment)+' для всего протокола'+(v.scope==='mixed_indications'?' с несколькими показаниями':''));
  if(facts.length)parts.push('<p><b>'+url(v.source?.url,v.nct)+'</b> · '+facts.join(' · ')+'</p>');
 }
 for(const v of [...ec.quantities||[],...ec.scenarios||[]])parts.push('<p><b>'+esc(v.label)+'</b> · '+number(v.value,3)+' '+esc(v.unit)+' · '+esc(v.assumption||(v.assumptions||[]).join(' '))+src(v.source||v.sources?.[0])+'</p>');
 if(q.revisit?.text)parts.push('<p><b>Когда вернуться к оценке</b> · '+esc(q.revisit.text)+(q.revisit.milestone?.date?' '+esc(q.revisit.milestone.date)+' · '+esc(q.revisit.meaning):'')+'</p>');
 if(q.gaps?.length)parts.push('<ul>'+q.gaps.map(v=>'<li>'+esc(v.text||v)+'</li>').join('')+'</ul>');
 if(ec.forecast)parts.push('<p>Прогноз выручки РФ · '+(ec.forecast.revenue_rub==null?'нет проверенной оценки':number(ec.forecast.revenue_rub)+' ₽')+'. Господдержка · '+(ec.forecast.funding_rub==null?'сумма не установлена':number(ec.forecast.funding_rub)+' ₽')+'.</p>');
 return detail('Клинические расчёты и сроки пересмотра',parts.join(''));
}
function sourceEvidence(a){
 const ci=a.clinical_intelligence,ud=a.unified_decision||{},reg=a.regulatory_evidence,parts=[];
 if(!ci&&!reg&&!Object.keys(ud).length)return '';
 const valid=ci?.evidence_validation?.valid===true&&ud.clinical?.contract_valid!==false;
 if(ci){
  const calculations=Array.isArray(ci.calculations)?ci.calculations:[];
  parts.push('<h4>Клинические доказательства</h4><p>'+(valid?'Проверка происхождения и воспроизводимости пройдена.':'Привязка клинических данных требует проверки; численные результаты не используются как подтверждённое основание.')+'</p>');
  if(valid)parts.push('<p>Расчётов выполнено · '+number(calculations.filter(v=>v.status==='calculated').length)+'; расчётов с недостаточными исходными данными · '+number(calculations.filter(v=>v.status==='abstained').length)+'. Численный результат сам по себе не доказывает клиническую пользу.</p>');
  const ratios=valid?(ci.claims||[]).filter(v=>v.kind==='contrast'&&v.source?.source_type==='primary_publication'):[];
  for(const claim of ratios){
   const v=claim.value||{},s=claim.source||{};
   parts.push('<p><b>'+esc(v.measure)+' · '+esc(v.endpoint||'Исход не указан')+'</b><br>Опубликованная оценка · '+number(v.estimate,3)+' ('+number(v.ci_pct,1)+'% ДИ '+number(v.ci_low,3)+' … '+number(v.ci_high,3)+').<br>'+url(s.url,s.pmid?'PMID '+s.pmid:claim.study||'Первоисточник')+' · '+esc(s.date||'дата не установлена')+(s.locator?' · '+esc(s.locator):'')+'<br><small>Направление сравнения и клиническая значимость требуют проверки. Статья не считается независимым исследованием без отдельного сопоставления.</small></p>');
  }
  if(a.publication_evidence&&!ratios.length)parts.push('<p>Пригодная численная оценка из первичной публикации для условий этого запроса не подтверждена.</p>');
 }
 if(reg){
  parts.push('<h4>Первоначальное решение FDA</h4>');
  for(const r of reg.records||[]){
   const indication=r.original_indication||{},proofs=indication.evidence||[];
   parts.push('<p><b>'+esc(r.proper_name)+'</b>'+ (r.brand?' · '+esc(r.brand):'')+'<br>Наименование в документе FDA; отдельная проверка статуса МНН не выполнена.<br>BLA '+esc(r.bla||'не установлено')+' · '+esc(r.original_approval_date||'дата не установлена')+'</p><p>'+esc(indication.text||'Первоначальное показание не подтверждено.')+'</p>'+proofs.map(s=>'<p>'+url(s.source_url,'Оригинал решения')+(s.source_locator?' · '+esc(s.source_locator):'')+'</p>').join(''));
   if(r.index_date_conflict)parts.push('<p>Дата в каталоге расходилась с первичным документом; показана дата, подтверждённая оригиналом решения.</p>');
   if(r.associated_ncts?.length)parts.push('<p>Протоколы, упомянутые в документе: '+r.associated_ncts.map(s=>url('https://clinicaltrials.gov/study/'+encodeURIComponent(s.nct),s.nct)).join(', ')+'. Связь с документом не подтверждает величину эффекта.</p>');
  }
  if(!reg.records?.length)parts.push('<p>Первоначальное решение с подтверждёнными продуктом, датой и показанием не найдено в проверенной части источников.</p>');
  parts.push('<small>Охват каталога ограничен. Одобрение FDA не подтверждает права на территории РФ, производственную эквивалентность или доступность выпуска.</small>');
 }
 if(Object.keys(ud).length){
  parts.push('<h4>Что ограничивает решение</h4><p>Экономическая оценка · '+(Number.isFinite(ud.economics?.npv_rub)?number(ud.economics.npv_rub)+' ₽ NPV':'NPV не определена по доступным данным')+'. Прогноз успеха · '+(ud.forecast?.validated===true?'прошёл указанную в досье проверку':'не подтверждён независимой проверкой')+'. Денежная ценность дополнительной информации · '+(Number.isFinite(ud.value_of_information?.evpi_rub)?number(ud.value_of_information.evpi_rub)+' ₽':'не определена')+'.</p>');
  const tasks=ud.research_tasks||[];
  if(tasks.length)parts.push('<p><b>Следующие вопросы для исследования</b></p><ul>'+tasks.map(v=>'<li>'+esc(v.question||v.missing_input||'Требуются исходные данные')+'</li>').join('')+'</ul>');
 }
 const obligations=a.research_scope?.query?.semantic_query?.analysis?.obligations||[];
 if(obligations.length)parts.push('<details><summary>Обязательные вопросы из вашего запроса · '+number(obligations.length)+'</summary><p>Формулировки сохранены. Завершение расчёта или поиска само по себе не означает, что каждый вопрос получил доказательный ответ.</p><ul>'+obligations.map(v=>'<li>'+esc(v.text)+'</li>').join('')+'</ul></details>');
 return detail('Доказательства и ограничения решения',parts.join(''));
}
function bindDeep(root,call,{id,key}){
 const el=root.querySelector('[data-rdeepen]');if(!el)return;
 const send=async(action,revision)=>{
  if(!el.isConnected)return;
  try{
   const data=await call('ask/deepen',{id,key,action,...(revision==null?{}:{revision})});if(!el.isConnected)return;
   const pending=['queued','running'].includes(data.state),papers=data.papers||[];
   const relations={primary_candidate:'кандидат на первичную статью',secondary:'вторичный анализ',review:'обзор',protocol_associated:'связь по протоколу',candidate_context:'контекст по препарату'},pop={matched:'совпало по правилу поиска',unconfirmed:'целевая популяция не подтверждена',conflicting:'в статье другое показание',other_indication:'в статье другое показание',different:'в заголовке статьи указано другое показание'};
   const paperLine=r=>'<li>'+url(r.url,r.title||r.doi||r.pmid)+'<br><small>'+esc([r.source_label,relations[r.relationship]||r.relationship,pop[r.population_scope]||r.population_scope,(r.matched_ncts||[]).join(', '),r.limits].filter(Boolean).join(' · '))+'</small></li>';
   el.innerHTML='<h3>Продолжение поиска по кандидату</h3><p>Поиск выполняет сервер Pharma Radar. Результаты сохраняются отдельно от исходного выпуска.</p>'+
    (data.basis==='archive_restart'?'<p>В этом архиве позиция следующей страницы не записана. Дополнительный поиск начнётся заново по данным кандидата.</p>':'')+
    (pending?'<p role="status">Идёт проверка следующих страниц…</p>':'')+
    (data.message?'<p>'+esc(data.message)+'</p>':'')+(data.revision?'<p>Дополнительно просмотрено · '+number(data.additional_screened)+' · новых источников '+number(data.new_source_count??data.new_count)+' · новых PMID '+number(data.new_count)+(data.remaining==null?'':' · осталось в выдачах '+number(data.remaining)+(data.remaining_unknown?' известных записей, для части запросов остаток неизвестен':''))+'.</p>':'')+
    (data.can_continue&&!pending?'<button type="button" data-rmorepapers>Продолжить поиск статей</button>':'')+
    (papers.length?'<details><summary>Найденные публикации · '+number(papers.length)+'</summary><ul data-rnewrefs></ul><button type="button" data-rnextrefs>Показать ещё</button></details>':'');
   if(papers.length){const list=el.querySelector('[data-rnewrefs]'),next=el.querySelector('[data-rnextrefs]');let offset=0;const more=()=>{list.insertAdjacentHTML('beforeend',papers.slice(offset,offset+24).map(paperLine).join(''));offset+=24;next.hidden=offset>=papers.length};next.onclick=more;more()}
   const button=el.querySelector('[data-rmorepapers]');if(button)button.onclick=()=>{button.disabled=true;send('start',data.revision)};
   if(pending)setTimeout(()=>{if(el.isConnected&&el.closest('dialog')?.open)send('status')},1600);
  }catch(err){
   if(!el.isConnected)return;el.innerHTML='<p>Статус продолжения поиска недоступен. '+esc(err.message)+'</p><button type="button">Проверить статус ещё раз</button>';el.querySelector('button').onclick=()=>send('status');
  }
 };
 el.innerHTML='<p>Проверяю сохранённое продолжение поиска…</p>';send('status');
}
window.radarResearch={widgets,bind,bindDeep,plan,quant,sourceEvidence,paperObservations,rowDepth,aggregate,paperDepth,directRegistry};
})();
