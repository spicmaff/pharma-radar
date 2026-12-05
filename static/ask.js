(()=>{
const glyph={
 orchestrator:['............','....#..#....','.....##.....','...######...','..##....##..','..#.#..#.#..','..#......#..','..##.##.##..','...######...','.....##.....','...######...','............'],
 search:['............','...###......','..#...#.....','.#.....#....','.#..#..#....','.#.....#....','..#...##....','...###.##...','........##..','.........##.','............','............'],
 identity:['............','..####......','..#..#......','..#..####...','..####..#...','.....#..#...','...####.#...','...#..###...','...#..#.....','...####.....','............','............'],
 cohort:['............','..##....##..','..##....##..','............','.####..####.','.#..#..#..#.','............','.....##.....','.....##.....','...######...','...#....#...','............'],
 clinical:['............','..########..','..#......#..','..#..##..#..','..#.####.#..','..#..##..#..','..#......#..','..###..###..','..#......#..','..########..','............','............'],
 competitors:['............','......#.....','.....##.....','..#####.....','.....##.....','......#.....','.....#......','.....##.....','.....#####..','.....##.....','.....#......','............'],
 market:['............','.#..........','.#.......#..','.#.......#..','.#....#..#..','.#....#..#..','.#.#..#..#..','.#.#..#..#..','.#.#..#..#..','.##########.','............','............'],
 rights:['............','....####....','...#....#...','...#....#...','...#....#...','..########..','..#......#..','..#..##..#..','..#..##..#..','..########..','............','............'],
 cmc:['............','....####....','....#..#....','....#..#....','...##..##...','...#....#...','..##....##..','..#.#..#.#..','..#..##..#..','..########..','............','............'],
 verify:['............','...######...','..#......#..','..#......#..','..#....#.#..','..#...##.#..','..##.##..#..','...###..#...','....#..#....','.....##.....','............','............'],
 economics:['............','..########..','..#......#..','..########..','..#.#.#..#..','..#......#..','..#.#.#..#..','..#......#..','..#.#.##.#..','..########..','............','............'],
 decision:['............','.....##.....','.....##.....','...######...','...#....#...','..##....##..','..#......#..','..#......#..','.###....###.','............','............','............'],
 release:['............','..######....','..#....##...','..#.....##..','..#......#..','..#..###.#..','..#......#..','..#..###.#..','..#......#..','..########..','............','............'],
 memory:['............','...######...','..#......#..','..########..','..#......#..','..########..','..#......#..','..########..','..#......#..','...######...','............','............']};
const alternate={
 search:['............','....###.....','...#...#....','..#.....#...','..#..#..#...','..#.....#...','...#...##...','....###.##..','.........##.','..........#.','............','............'],
 identity:['............','..####......','..#..#......','..#..####...','..####..#...','..#..#..#...','..####..#...','.....####...','............','...######...','............','............'],
 cohort:['............','..##....##..','..##....##..','............','.####..####.','.#..#..#..#.','..#......#..','...######...','.....##.....','...######...','...#....#...','............'],
 clinical:['............','..########..','..#......#..','..#......#..','..#...#..#..','..#.#.#..#..','..###.####..','..#..#...#..','..#......#..','..########..','............','............'],
 competitors:['............','.......#....','......##....','...#####....','......##....','.......#....','....#.......','....##......','....#####...','....##......','....#.......','............'],
 market:['............','.#..........','.#.......#..','.#....#..#..','.#....#..#..','.#....#..#..','.#.#..#..#..','.#.#..#..#..','.#.#..#..#..','.##########.','............','............'],
 rights:['............','.....####...','....#....#..','....#.......','....#.......','..########..','..#......#..','..#..##..#..','..#..##..#..','..########..','............','............'],
 cmc:['............','....####....','....#..#....','....#..#....','...##..##...','...#.#..#...','..##....##..','..#...#..#..','..#.##...#..','..########..','............','............'],
 verify:['............','...######...','..#......#..','..#......#..','..#......#..','..#...##.#..','..##..#..#..','...###..#...','....#..#....','.....##.....','............','............'],
 economics:['............','..########..','..#.##...#..','..########..','..#.#.#..#..','..#......#..','..#.#.#..#..','..#......#..','..#.###..#..','..########..','............','............'],
 decision:['............','.....##.....','.....##.....','...######...','...#....#...','..##....##..','..#.........','..#.........','.###....###.','............','............','............'],
 release:['............','..######....','..#....##...','..#.....##..','..#......#..','..#..#...#..','..#.#.#..#..','..#..#...#..','..#......#..','..########..','............','............']};

const groups=[
[['orchestrator','Оркестратор','Период, тема и ограничения поиска'],['us','США','Площадки CT.gov и запросы Drugs@FDA','search'],['jp','Япония','Площадки CT.gov и публикации UMIN-CTR','search'],['cn','Китай','Площадки CT.gov и сообщения NMPA','search'],['ru','Россия','Площадки CT.gov','search'],['eu','Евросоюз','Площадки CT.gov','search']],
[['identity','Идентификация','Группировка названий и исключение контроля'],['registry','Протоколы','Чтение карточек исследований, включая кеш','memory'],['cohort','Когорты','Показания и роли вмешательств'],['clinical','Клиника','Первичные точки, контроль и безопасность'],['batch','Групповой поиск','Пакетный поиск статей для больших выпусков','search'],['papers','Публикации','Сверка публикаций, включая сохранённые ответы','search']],
[['regulatory','Регистрация','Сводная проверка по заявкам FDA и отраслевым данным','identity'],['rights','Права','Данные Orange Book США. Права в РФ требуют экспертизы'],['cmc','Производство','Лекарственные формы и ограничения оценки площадки'],['competitors','Конкуренты','Препараты сравнения и соответствующие заявки'],['market','Рынок РФ','Поиск сведений о целевой популяции'],['economics','Экономика','Помесячный сценарный расчёт спроса и выручки']],
[['decision','Стратегии','Сопоставление маршрутов и проверка чувствительности'],['verify','Верификация','Проверка оснований, пробелов и противоречий'],['memory','Реестр','Запись карточки и связей с источниками'],['release','Выпуск досье','Контроль расчётов и подготовка заключения']]
];
const flat=groups.flat(),names=Object.fromEntries(flat.map(v=>[v[0],v[1]]));
function face(id){
 const frame=a=>a.map((s,y)=>[...s].map((v,x)=>v==='#'?'M'+x+' '+y+'h1v1h-1z':'').join('')).join('');
 return `<svg viewBox="0 0 12 12" width="26" height="26" fill="currentColor" shape-rendering="crispEdges" aria-hidden="true"><path d="${frame(glyph[id])}"/><path d="${frame(alternate[id]||glyph[id])}"/></svg>`
}
window.radarShift=(root,id,call)=>{
 let selected='',start=Date.now(),d,seen=0,mute=false,live=false,auto=true,closed=false,errors=0;
 const $=q=>root.querySelector(q),time=t=>new Date(t).toLocaleTimeString('ru-RU',{timeZone:'Europe/Moscow'}),buttons={};
 try{mute=localStorage.getItem('quiet15')==='1'}catch{}
 function show(){
  root.innerHTML=`<details class="rs15"><summary><strong>Смена <em>агентов</em></strong><span class="rsstatus"></span><span class="rsfold"></span></summary>
   <div class="rsbar"><i></i></div><div class="rsinfo"><span></span><button type="button" class="rsmute"></button></div>
   <div class="rsgrid">${groups.map((g,i)=>`<div class="rscol"><small>0${i+1}　${['Поиск','Доказательства','Профиль','Решение'][i]}</small>${g.map(([k,t,desc,ico])=>`<button type="button" data-rs="${k}" aria-pressed="false">${face(ico||k)}<span>${t}<small>—</small></span></button>`).join('')}</div>`).join('')}</div>
   <div class="rsinspect"><div><b></b><p></p><small></small></div><ol></ol></div>
   <div class="rsfoot"><span>Журнал программных модулей · время МСК · один препарат может участвовать в нескольких операциях</span><button type="button" class="rsauto">Следить за работой</button></div></details>`
  $('.rs15').open=!d.finished;$('.rs15').querySelector('summary').onclick=()=>{closed=true};
  const label=()=>{$('.rsmute').textContent=mute?'Реплики выключены':'Реплики включены';$('.rsmute').setAttribute('aria-pressed',String(!mute))};
  label();$('.rsmute').onclick=()=>{mute=!mute;label();$('.rsbubble')?.remove();try{localStorage.setItem('quiet15',mute?'1':'0')}catch{}};
  for(const b of root.querySelectorAll('[data-rs]')){buttons[b.dataset.rs]=b;b.onclick=()=>{auto=false;selected=b.dataset.rs;inspect()}}
  $('.rsauto').onclick=()=>{auto=true;inspect()}
 }
 function inspect(){
  let entries=Object.entries(d.nodes).sort((a,b)=>(b[1].last||b[1].first||0)-(a[1].last||a[1].first||0));
  if(auto)selected=(entries.find(v=>v[1].busy)||entries[0])?.[0]||'orchestrator';
  const n=d.nodes[selected]||{},now=Object.values(n.active||{}),v=flat.find(a=>a[0]===selected);
  for(const [k,b] of Object.entries(buttons))b.setAttribute('aria-pressed',String(k===selected));
  $('.rsauto').hidden=auto;$('.rsinspect b').textContent=v[1];$('.rsinspect p').textContent=v[2];
  $('.rsinspect small').textContent=n.first?'Завершено '+n.done+' · с ограничениями '+n.miss+' · пропущено '+n.skip+' · '+(n.ms/1000).toLocaleString('ru-RU',{maximumFractionDigits:2})+' с суммарно':n.skip?'Пропущено в FAST · '+n.skip:'Нет зарегистрированных операций';
  const list=$('.rsinspect ol');list.replaceChildren();
  for(const s of [...now.map(x=>'В работе　'+x),...(n.history||[]).map(x=>time(x.at)+(x.miss?'　△ ':'　')+x.name)].slice(0,4)){let li=document.createElement('li');li.textContent=s;list.append(li)}
 }
 function paint(){
  if(!$('.rs15'))show();
  const count=d.nodes.release?.done||0,active=Object.values(d.nodes).reduce((a,v)=>a+v.busy,0);
  $('.rsstatus').textContent=({done:'Завершено',error:'Прервано',partial:'Частичный выпуск',paused:'Приостановлено',pausing:'Приостанавливается',cancelled:'Отменено',cancelling:'Останавливается'})[d.state]||'В работе · '+active+' оп.';
  $('.rsinfo span').textContent=({fast:'FAST',full:'FULL',deep:'DEEP'}[d.mode]||'Режим не указан')+'　/　'+(d.total==null?'Обработка запроса':count+' / '+d.total+' досье')+'　/　'+Math.max(0,Math.round(((d.finished||Date.now()+offset)-d.started)/1000))+' с';
  $('.rsbar i').style.width=(d.total?Math.min(100,count*100/d.total):d.finished?100:0)+'%';
  for(const [k,b] of Object.entries(buttons)){
   const n=d.nodes[k],running=n?.busy&&!d.finished;
   b.className=running?'rsrun':n?.miss?'rsmiss':n?.done?'rsdone':'';
   b.querySelector('small').textContent=running?'В работе · '+n.busy:n?.miss?'Ограничения · '+n.miss:n?.done?'Готово · '+n.done:n?.skip?'Пропуск · '+n.skip:d.finished?'Не запускался':'—';
   b.hidden=!n&&['us','ru','eu','cn','jp','batch'].includes(k);
  }
  inspect();
  let sig=d.signals.at(-1);
  if(sig&&sig.at>seen){
    seen=sig.at;
    if(!mute&&live&&d.serverTime-sig.at<7500&&$('.rs15').open){
     const b=buttons[sig.node];if(b){let v=document.createElement('span');v.className='rsbubble';v.setAttribute('role','status');v.textContent=sig.text;b.append(v);setTimeout(()=>v.remove(),6400)}
    }
  }
  if(d.finished&&live&&!closed)setTimeout(()=>{if(!closed&&auto&&$('.rs15')&&!$('.rs15').contains(document.activeElement))$('.rs15').open=false},8000)
 }
 let offset=0;
 async function poll(){
  if(!root.isConnected)return;
  try{
   const x=await call('ask/relay',{id});if(!root.isConnected)return;
   if(x.state==='absent'){if(Date.now()-start<2300)setTimeout(poll,700);return}
   errors=0;offset=x.serverTime-Date.now();d=x;if(!d.finished)live=true;paint();if(d.finished&&d.state!=='paused')return;
  }catch(err){errors++;if($('.rsstatus')){$('.rsstatus').textContent='Нет обновлений · повторяю';root.querySelectorAll('.rsrun').forEach(b=>b.classList.remove('rsrun'))}if(errors>6){if($('.rsstatus'))$('.rsstatus').textContent='Связь прервана · обновите страницу';return}}
  setTimeout(poll,document.hidden?4000:d?.state==='paused'?1800:errors?2000:850)
 }
 poll()
}
})();

;(()=>{
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const demoCases=[
 {slug:'bladder-cell',question:'Найди только клеточные терапевтические продукты для лечения рака мочевого пузыря в США, Японии и Китае с 04.12.2023 по 04.12.2026.',issue:'ce899fc037914e21a975a558dff583e0',speed:'full',pages:true,
  subject:'Рак мочевого пузыря · клеточная терапия',title:'Какой записи о наборе нужна независимая проверка?',fact:'3 досье',evidence:'В одном протоколе заявлен набор. Его описание называет исследование примером. В досье видны запись и способ её проверить.',action:'Открыть выпуск с тремя досье'},
 {slug:'olaparib-safety',question:'Найди молекулы и клеточные продукты за последний год для терапии РМЖ',issue:'7842222464d6415fa5db33d1916e0e90',key:'9952dd9ddafc399a11',speed:'full',pages:true,
  subject:'Рак молочной железы · олапариб',title:'Что известно о безопасности олапариба в OlympiA?',fact:'1 из 6 статей',evidence:'Одна из шести публикаций привязана к NCT02032823. В группе олапариба серьёзные нежелательные явления отмечены у 79 из 911 участников.',action:'Открыть досье олапариба'},
 {slug:'capivasertib-rights',question:'Почему молекула Capivasertib перспективна для «Изварино Фарма»? Покажи клинические доказательства, конкурентов, патентные ограничения и коммерческий потенциал в России.',issue:'c36bb31823234504addf8ce3f70b2a6c',speed:'fast',pages:false,
  subject:'Российский рынок · капивасертиб',title:'Чего не хватает для оценки лицензии в России?',fact:'7 разделов досье',evidence:'Сохранённый разбор связывает данные CAPItello‑291, запись о регистрации в РФ и патентные сведения США. Для российских прав нужна отдельная проверка.',action:'Открыть разбор лицензирования'}
];
window.radarDemoCases=demoCases;

const samples=[
 ['Поиск сигналов','Найди перспективные лекарственные молекулы и клеточные продукты, по которым появились новые клинические или регистрационные данные в США, Японии и Китае за последний месяц. Определи, какие из них стоит рассмотреть для разработки, лицензирования или производства в России.'],
 ['Разбор препарата','Почему молекула A перспективна для «Изварино Фарма»? Покажи клинические доказательства, конкурентов, патентные ограничения и коммерческий потенциал в России.'],
 ['Сравнение досье','Сравни леканемаб и донанемаб. Какие данные по конкурентам и патентным ограничениям нужно уточнить перед лицензированием в России?']];
const evt={trial_first:'Новое исследование',trial_update:'Обновление',trial_results:'Опубликованы результаты',regulatory:'Регистрация'};
const cc={RU:'Россия',EU:'ЕС-27',JP:'Япония',US:'США',CN:'Китай'};

const sourceStates={ok:'загрузка завершена',complete:'загрузка завершена',partial:'частичный охват',no_live_adapter:'прямой поиск не подключён',unavailable:'источник недоступен',error:'ошибка источника',skipped:'поиск пропущен',empty:'совпадений нет'};
const productKinds={molecule:'лекарственные молекулы',cell:'клеточные продукты',antibody:'антитела'};
function productScope(x){
 const explicit={small_molecule:'только малые молекулы',antibody:'только антитела'}[x.query_spec?.product_scope];
 return explicit||(x.params?.kinds||[]).map(k=>productKinds[k]||k).join(', ');
}
window.radarProductScope=productScope;
function runDetails(x){
 const runtime=x.runtime||{},m=runtime.model||{},label=m.label||x.model||'локальная модель';
 const state=m.state||'unknown_legacy';
 const modelNote={used:'Участвовала локальная '+label+'.',failed:'Вызов локальной '+label+' завершился ошибкой.',unavailable:'Локальная '+label+' была недоступна.',not_used:'Запрос обработан без вызова языковой модели.',pending:'Участие модели будет известно по окончании разбора.',unknown_legacy:(x.model?'В архиве указана '+x.model+'. ':'')+'Полный журнал вызовов модели для этого архива отсутствует.'}[state]||'Участие модели не установлено.';
 const calls=(m.calls||[]).map(c=>{
  const stage={query_term:'выделение темы',dossier_sections:'выбор разделов досье'}[c.stage]||c.stage;
  return [stage,{used:'получен ответ',success:'получен ответ',ok:'получен ответ',failed:'ошибка',unavailable:'модель недоступна',empty:'пустой ответ'}[c.status]||c.status,c.elapsed_ms==null?'':(c.elapsed_ms/1000).toLocaleString('ru-RU',{maximumFractionDigits:2})+' с',c.input_tokens==null?'':'вход '+c.input_tokens+' ток.',c.output_tokens==null?'':'выход '+c.output_tokens+' ток.'].filter(Boolean).map(esc).join(' · ');
 });
 const sources=(x.source_coverage||[]).map(v=>{
  const name=v.source==='local_snapshots'?'Локальные снимки':v.source||'Другие регуляторные события';
  const region=(v.countries||(v.country?[v.country]:[])).map(k=>cc[k]||k).join(' / ');
  return '<li><span>'+esc(name)+(region?' · '+esc(region):'')+'</span><small>'+esc(sourceStates[v.status]||v.status||'состояние не указано')+(v.loaded==null?'':' · загружено '+esc(v.loaded))+'</small></li>';
 });
 const regions=(x.params?.countries||[]).map(k=>cc[k]||k).join(', ');
 const period=[x.params?.start,x.params?.end].filter(Boolean).join(' — ');
 const kinds=productScope(x);
 const newer=/^[a-f0-9]{32}$/.test(x.corrected_run_id||'')&&x.corrected_run_id!==x.id?'<p><a class="qcorrected" href="#atlas/ask/'+x.corrected_run_id+'">Открыть более свежий выпуск по тому же вопросу →</a></p>':'';
 const repeated=/^[a-f0-9]{32}$/.test(x.replay_of||'')?'<p><a href="#atlas/ask/'+x.replay_of+'">Открыть исходный запрос →</a></p>':'';
 return '<div class="qrun"><p><b>Как выполнен запрос</b> · Модули Python. '+esc(modelNote)+'</p>'+newer+'<details><summary>Параметры, модель и источники</summary>'+
 (x.params?'<p>'+[x.params.text,kinds,regions,period?'события '+period:''].filter(Boolean).map(esc).join(' · ')+'</p>':'')+
 '<p>Поиск в реестрах, разбор протоколов и распределение по действиям выполняют программные модули. В этом приложении нет обращения к ChatGPT через Work.</p>'+
 (calls.length?'<p>'+esc([m.backend,m.loaded_model].filter(Boolean).join(' · ')||'Локальный запуск')+' · '+calls.join(' / ')+'</p>':'')+
 (sources.length?'<ul class="qsources">'+sources.join('')+'</ul><small>Загружено записей до отбора по кандидату. Исследование может входить в несколько выборок.</small>':'<p>В этом выпуске нет отдельных записей об охвате источников.</p>')+
 repeated+'</details></div>'+publicationHolds(x)+companyDetails(x);
}
window.radarRunDetails=runDetails;


function companyDetails(x){
 const c=x?.company_context;if(!c||c.schema!=='company-research-context/1')return '';
 const states={prepared:'подготовленная справка',stale_profile:'требуется обновление',waiting_for_interpretation:'ожидает уточнения запроса',profile_newer_than_query:'новее исторического среза',unavailable:'справка недоступна'};
 const safe=['clinical_evidence','identity_equivalence','commercial_input','legal_rights','manufacturing_readiness','changes_query_constraints','changes_decision'].every(k=>c.authority?.[k]===false);
 const show=safe&&['prepared','stale_profile'].includes(c.status);
 const areas=show&&Array.isArray(c.matched_areas)?c.matched_areas.slice(0,6):[];
 const sources=show&&Array.isArray(c.sources)?c.sources:[];
 const local=show&&Array.isArray(c.local_sources?.results)?c.local_sources.results.slice(0,4):[];
 const sourceLink=s=>typeof s.url==='string'&&/^https:\/\//.test(s.url)?'<a target="_blank" rel="noopener noreferrer" href="'+esc(s.url)+'">'+esc(s.title||s.source_id||'Источник')+'</a>':esc(s.title||s.source_id||'Источник');
 return '<details class="qrun qcompanyprofile"><summary>Профиль исследования · '+esc(c.company||'Изварино Фарма')+' · '+esc(safe?(states[c.status]||'требуется проверка'):'требуется проверка')+'</summary>'+
 (c.reviewed_on?'<p>Срез публичных материалов: '+esc(c.reviewed_on)+'.</p>':'')+
 '<p>Приоритеты предложены для организации исследований. Сведения о портфеле и планах компании не подтверждают клиническую эффективность, права на продукт или готовность производства.</p>'+
 (c.status==='profile_newer_than_query'?'<p>Факты из более нового профиля не используются в этом историческом запросе.</p>':'')+
 (c.status==='stale_profile'?'<p>Справка сохранила дату исходной проверки. Текущий статус источников требует обновления.</p>':'')+
 areas.map(a=>'<p><b>'+esc(a.title||a.id)+'</b> · '+esc({marketed_portfolio:'представлено в публичном портфеле',announced_rd:'заявленное направление исследований',reported_operations:'описанные производственные работы',analyst_hypothesis:'аналитическая гипотеза'}[a.status]||'статус требует проверки')+'</p>'+
   '<p>'+esc(a.rationale||'')+'</p>'+
   (Array.isArray(a.research_questions)?a.research_questions.map(q=>'<p>'+esc(q)+'</p>').join(''):'')).join('')+
 (show&&!areas.length?'<p>Прямое тематическое совпадение с подготовленным профилем не установлено. Медицинский поиск продолжает следовать исходному вопросу.</p>':'')+
 (sources.length?'<details><summary>Источники профиля · '+esc(sources.length)+'</summary>'+sources.map(s=>'<p>'+sourceLink(s)+(s.published_on?' · '+esc(s.published_on):' · дата публикации не установлена')+'</p>').join('')+'</details>':'')+
 (local.length?'<details><summary>Найдено в подготовленных документах · '+esc(local.length)+'</summary>'+local.map(s=>'<p>'+sourceLink(s)+' · '+esc(Number.isInteger(s.page)?'стр. '+s.page:(s.section||'Фрагмент')+(s.locator?.excerpt_start==null?'':' · символы '+s.locator.excerpt_start+'–'+s.locator.excerpt_end))+'</p><blockquote>'+esc(s.text||'')+'</blockquote>').join('')+'</details>':'')+
 (Array.isArray(c.remaining_area_ids)&&c.remaining_area_ids.length?'<p>Другие тематические совпадения сохранены в JSON запроса: '+esc(c.remaining_area_ids.length)+'.</p>':'')+'</details>';
}
window.radarCompanyDetails=companyDetails;

function publicationHeldRows(x){
 const rows=x?.publication_evidence?.held;
 return Array.isArray(rows)?rows.filter(r=>r&&typeof r==='object'&&!Array.isArray(r)):[];
}
function publicationHolds(x){
 const rows=publicationHeldRows(x);if(!rows.length)return '';
 const reason={
  primary_uncorrected_trial_not_established:'Первичное клиническое исследование без неразрешённых уведомлений не подтверждено.',
  publication_date_unknown:'Дата первичной публикации не подтверждена.',
  publication_date_outside_or_ambiguous:'Публикация не подтверждена в выбранном временном срезе.',
  molecular_publication_adapter_not_cell_identity:'Для клеточного продукта нужна отдельная проверка идентичности и производственного процесса.',
  one_exact_named_molecule_and_indication_required:'Не подтверждена однозначная связь продукта с заболеванием.',
  complete_named_molecule_not_explicit_in_primary_title:'Название выбранного продукта не подтверждено в заголовке первичной публикации.',
  indication_not_explicit:'Нужное заболевание не подтверждено в первичной публикации.',
  explicit_scope_not_verified:'Популяция, схема лечения или другие обязательные условия запроса не подтверждены.',
  abstract_missing_or_oversize:'Доступного текста недостаточно для проверки результата.',
  article_missing:'Первичная запись не получена.',
  requested_article_not_returned:'Источник не вернул запрошенную первичную запись.',
  duplicate_source_identity:'Повторная запись не добавляет независимого доказательства.',
  publication_acquisition_network_disabled:'Получение первичного текста в этом запуске было отключено.',
  unrequested_or_invalid_pmid:'Идентификатор первичной записи не прошёл проверку.'
 };
 const noticeNames={ErratumIn:'Исправление',ErratumFor:'Исправление',RetractionIn:'Уведомление об отзыве',RetractionOf:'Отозванная публикация',ExpressionOfConcernIn:'Замечание редакции',ExpressionOfConcernFor:'Связанное замечание редакции'};
 const pubLink=(v,label='PMID')=>{const id=String(v??'');return /^[1-9]\d{0,8}$/.test(id)?'<a target="_blank" rel="noopener noreferrer" href="https://pubmed.ncbi.nlm.nih.gov/'+id+'/">'+esc(label+' '+id)+'</a>':esc(label+(id?' '+id:''))};
 const items=rows.slice(0,8).map(row=>{
  const notices=Array.isArray(row.blocking_related_notices)?row.blocking_related_notices.filter(v=>v&&typeof v==='object'&&!Array.isArray(v)):[];
  return '<li><p><b>'+pubLink(row.pmid,'PMID')+'</b> · '+esc(reason[row.reason]||'Получение или проверка первичного текста не завершены.')+'</p>'+
   (notices.length?'<p>Нужно проверить связанное уведомление и версию первичного текста на выбранную дату.</p><ul>'+notices.slice(0,8).map(n=>'<li>'+pubLink(n.pmid,noticeNames[n.reference_type]||'Связанное уведомление')+(n.source_ref?' · '+esc(n.source_ref):'')+'</li>').join('')+'</ul>'+(notices.length>8?'<p>Ещё уведомлений в полной записи: '+esc(notices.length-8)+'.</p>':''):'')+'</li>';
 });
 return '<details class="qrun qpublicationholds"><summary>Публикации, ожидающие проверки · '+esc(rows.length)+' записей</summary>'+
  '<p>Результаты этих записей не допущены к научным выводам. Это не доказывает отсутствие эффекта лечения.</p><ul>'+items.join('')+'</ul>'+
  (rows.length>8?'<p>Ещё записей в полном JSON выпуска: '+esc(rows.length-8)+'.</p>':'')+
  '<p>Следующий шаг — проверить первичный текст, его дату и условия отбора. Исходные ограничения запроса сохранены.</p></details>';
}
window.radarPublicationHolds=publicationHolds;

function emptyActions(x){
 if(x.state!=='done'||!Array.isArray(x.items)||x.items.length||x.profiles?.length||x.clarify)return '';
 const kinds=x.params?.kinds||[];
 const limited=kinds.length===1&&kinds[0]==='cell'&&/(?:в том числе|включая)\s+клеточ/i.test(x.question);
 const corrected=/^[a-f0-9]{32}$/.test(x.corrected_run_id||'')&&x.corrected_run_id!==x.id;
 return '<section class="qempty"><h3>По этому запросу в выпуск не попало ни одного кандидата</h3>'+
 '<p>'+(publicationHeldRows(x).length?'Публикации найдены; их результаты ожидают проверки по причинам ниже. Повторный запуск сохранится отдельным выпуском.':
 (limited?'Вопрос включал клеточные продукты, а в сохранённом поиске остался только этот тип. ':'')+'Сверьте период, типы продуктов и состояние реестров ниже. Повторный поиск сохранится отдельным выпуском. Чтобы расширить период, добавьте к вопросу «за последний год».')+'</p>'+
 '<div class="qempty-actions">'+(corrected?'<a class="qcorrected" href="#atlas/ask/'+x.corrected_run_id+'">Открыть повторный выпуск →</a>':'')+
 '<button type="button" data-replay>Повторить исходный вопрос</button></div><div class="qreplaystatus" role="status"></div></section>';
}

window.radarEmptyActions=emptyActions;

function link(s){return s.url&&/^https:\/\//.test(s.url)?'<a target="_blank" rel="noopener noreferrer" href="'+esc(s.url)+'">'+esc(s.label||s.source)+' ↗</a>':esc(s.label||s.source)}
function dossier(a){return '<section class="qprofile"><div class="qrow"><h2>'+esc(a.name)+'</h2><a href="#asset/'+encodeURIComponent(a.id)+'">Открыть досье →</a></div><div class="qgrid">'+a.sections.map(s=>'<article><h3>'+esc(s.title)+'</h3>'+esc(s.body)+'<div class="qrefs">'+a.sources.filter(z=>s.source_ids.includes(z.id)).map(link).join(' · ')+'</div></article>').join('')+'</div></section>'}
function results(x){
 const items=x.items||[], filters=[['all','Все'],['cell','Клеточные'],['molecule','Молекулы'],['trial_results','Результаты'],['regulatory','Регистрация'],['trial_update','Обновления']];
 return (x.coverage?'<div class="qcap">Охват ClinicalTrials.gov · прочитано исследований с результатами / найдено в реестре</div><div class="qcov">'+x.coverage.map(c=>'<div>'+cc[c.country]+' <b>'+esc(c.results_loaded??'—')+' / '+esc(c.results_total??'—')+'</b><progress max="'+(c.results_total||1)+'" value="'+(c.results_loaded||0)+'"></progress><small>'+esc(c.loaded)+' карточек всех типов'+(c.status==='ok'?'':' · '+esc(sourceStates[c.status]||c.status||'охват неизвестен'))+'</small></div>').join('')+'</div>':'')+
 (x.notes?.length?'<details class="qnotes"><summary>Условия отбора и ограничения исходного выпуска</summary>'+x.notes.map(n=>'<p>'+esc(n)+'</p>').join('')+'</details>':'')+
 (items.length?'<div class="qrow"><h2>Записи для экспертизы</h2><small>Одна запись может включать несколько препаратов</small></div><div class="qchips">'+filters.map(([k,l])=>'<button data-filter="'+k+'" aria-pressed="'+(k==='all')+'">'+l+' '+items.filter(i=>k==='all'||k===i.kind||k===i.event).length+'</button>').join('')+'</div><div class="qlist">'+items.map((i,n)=>'<article data-kind="'+esc(i.kind)+'" data-type="'+esc(i.event)+'"><div class="qno">'+String(n+1).padStart(2,'0')+'</div><div><div class="qcap">'+esc([evt[i.event]||i.event,i.date,i.countries.join(' / '),i.kind==='cell'?'Клеточный продукт':'Молекула',i.phase].filter(Boolean).join(' · '))+'</div><h3>'+esc(i.name)+'</h3>'+esc(i.reason)+'<div class="qroute">'+esc(i.route)+'</div><details><summary>'+esc(i.nct||'Заявка FDA')+' · подробнее</summary>'+esc(i.title)+'</details></div><div class="qrefs">'+link(i)+'<button data-more="'+n+'">Разобрать →</button>'+(i.asset_id?'<a href="#asset/'+encodeURIComponent(i.asset_id)+'">Досье →</a>':'')+'</div></article>').join('')+'</div>':'')
}
const semanticKinds={disease:'Заболевание / клинический контекст',product:'Препарат / продукт',mechanism:'Механизм действия',pharmacological_class:'Фармакологический класс',target:'Мишень',modality:'Тип продукта',trial:'Исследование',country:'Страна поиска',market_country:'Целевой рынок',phase:'Фаза',period:'Период',date:'Дата',date_range:'Период',event_class:'Тип события',population:'Популяция',population_or_design:'Популяция / дизайн исследования',endpoint:'Исход',comparator:'Группа сравнения'};
const phaseNames={PHASE1:'I',PHASE2:'II',PHASE3:'III',PHASE4:'IV',EARLY_PHASE1:'ранняя I',NA:'не применимо'};
const modalityNames={cell:'клеточный продукт',car_t:'CAR-T',car_nk:'CAR-NK',til:'TIL',antibody:'антитело',bispecific_antibody:'биспецифическое антитело',adc:'ADC',molecule:'молекула',small_molecule:'малая молекула',gene:'генная терапия'};
function semanticValue(value,kind){
 if(Array.isArray(value))return value.map(v=>semanticValue(v,kind)).join(' / ');
 if(value&&typeof value==='object')return Object.entries(value).map(([k,v])=>({start:'с',end:'по',since:'с',until:'по'}[k]||k)+' '+semanticValue(v,kind)).join(' · ');
 return ({country:cc,market_country:cc,phase:phaseNames,modality:modalityNames,event_class:{clinical:'клинические данные',regulatory:'регистрация'}}[kind]||{})[value]||String(value??'не указано');
}
function semanticDetails(compiled){
 if(!compiled)return '';
 const rows=compiled.constraints||[],r=compiled.retrieval||{},unresolved=compiled.unresolved||compiled.unresolved_constraints||[],ready=compiled.status==='admitted';
 const enforcement={native:'фильтр источника',post_filter:'проверка после получения',source_review:'проверка по источнику',requires_review:'требует дополнительной проверки',identity_review:'проверка идентичности',exact_identifier:'точный идентификатор'};
 const reason={unmapped_constraint_or_term:'Формулировка пока не сопоставлена с проверенным понятием',hard_filter_has_no_verified_source_adapter:'Для этого ограничения нет проверенного способа отбора',contradictory_include_exclude:'Условия включения и исключения противоречат друг другу',multiple_indications_require_separate_cohorts:'Для разных заболеваний нужны отдельные когорты',missing_specific_medical_subject:'Укажите заболевание, продукт или механизм действия',global_window_over_one_year:'Для широкого поиска нужно сузить период',class_window_requires_narrowing:'Для поиска по классу нужно сузить период',no_included_search_country:'Не осталось включённых стран поиска'};
 const scope=[r.start&&r.end?'Период '+r.start+' — '+r.end:'',r.date_field?'Период применяется к: '+({last_update:'обновлению записи',result_posted:'публикации результатов',first_posted:'первой регистрации исследования',approval_date:'регуляторному решению'}[r.date_field]||r.date_field):'',r.countries?.length?'Страны поиска · '+r.countries.map(v=>cc[v]||v).join(' / '):'',r.market_countries?.length?'Целевой рынок · '+r.market_countries.map(v=>cc[v]||v).join(' / '):'',r.phases?.length?'Фазы · '+r.phases.map(v=>phaseNames[v]||v).join(' / '):''].filter(Boolean);
 return '<details id="qinterpretation" class="qrun"'+(!ready?' open':'')+'><summary><b>Как понят запрос</b> · '+(ready?'условия сохранены':'нужно уточнение')+' · '+rows.length+' условий</summary>'+
 '<p>'+esc(compiled.question||'')+'</p>'+scope.map(v=>'<p>'+esc(v)+'</p>').join('')+
 (rows.length?'<div style="overflow-wrap:anywhere">'+rows.map(c=>'<p><b>'+esc(semanticKinds[c.kind]||c.kind)+' · '+(c.polarity==='exclude'?'исключить':'включить')+'</b><br>'+esc(semanticValue(c.value,c.kind))+(c.match==='combined'?' · сочетание фаз':'')+(c.source?.text?'<br><small>В вопросе: «'+esc(c.source.text)+'»</small>':'')+(c.enforcement?'<br><small>'+esc(enforcement[c.enforcement]||'Условие сохранено для проверки')+'</small>':'')+'</p>').join('')+'</div>':'<p>Отдельные условия ещё не выделены.</p>')+
 (unresolved.length?'<section role="status"><b>Что требуется уточнить</b>'+unresolved.map(v=>'<p>«'+esc(v.text||v.source?.text||'Условие')+'» · '+esc(reason[v.reason]||'Нужна дополнительная проверка этого ограничения')+'.</p>').join('')+'<p>Дополните вопрос ниже. Неуточнённые условия не снимаются автоматически.</p></section>':'')+
 (compiled.clarification?.length?compiled.clarification.map(v=>'<p>'+esc(v)+'</p>').join(''):'')+
 '<details><summary>Полная запись условий</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere;max-width:100%">'+esc(JSON.stringify({constraints:rows,scope:r,unresolved,warnings:compiled.warnings||[]},null,2))+'</pre></details></details>';
}
window.radarSemanticDetails=semanticDetails;
window.radarJobControls=(root,id,call,onChange)=>{
 if(!root)return;
 root.innerHTML='<section class="qrun" aria-label="Выполнение исследования"><div style="display:flex;flex-wrap:wrap;align-items:center;gap:.5rem"><span id="qjobstatus" role="status">Проверяю состояние задания…</span><button type="button" id="qpause" hidden>Пауза</button><button type="button" id="qresume" hidden>Продолжить</button><button type="button" id="qcancel" hidden>Отменить</button></div><small id="qjobmessage"></small><details id="qjobdetails"><summary>Состояние этапов</summary><div></div></details></section>';
 const $=q=>root.querySelector(q),labels={queued:'В очереди',running:'Выполняется',pausing:'Приостанавливается',paused:'Приостановлено',cancelling:'Останавливается',cancelled:'Отменено',done:'Завершено',failed:'Не завершено',unknown:'Фоновых заданий нет'},stageNames={query:'Поиск',dossiers:'Досье'};
 let latest,signature='',busy=false,timer=null,reading=false;
 function paint(j){
  latest=j;const state=j.state||'unknown',rows=j.jobs||[],active=['queued','running'].includes(state),stopping=['pausing','cancelling'].includes(state),paused=state==='paused';
  const lanes=[...new Set(rows.map(v=>v.lane==='bulk'?'массовая':v.lane==='interactive'?'интерактивная':'очередь не указана'))];
  $('#qjobstatus').textContent=(labels[state]||'Состояние уточняется')+(lanes.length?' · '+lanes.join(' / ')+' очередь':'');
  $('#qpause').hidden=!active;$('#qresume').hidden=!paused||j.cancel_requested;$('#qcancel').hidden=!(active||paused||state==='pausing');
  root.querySelectorAll('button').forEach(button=>button.disabled=busy||stopping);
  $('#qjobmessage').textContent=({cancelling:'Остановка после текущей операции. Уже полученные данные сохраняются.',pausing:'Ожидаю завершения текущей операции; прогресс будет сохранён.',paused:'Можно продолжить с сохранённым запросом и результатами.',cancelled:'Сохранённые результаты доступны. Отменённое задание не возобновляется; новый поиск запускается отдельно.',failed:'Автоматическое продолжение недоступно. Сохранённые результаты доступны; причина указана в этапах.',unknown:'Для архивного выпуска может отсутствовать журнал очереди.'})[state]||'';
  $('#qjobdetails').hidden=!rows.length;
  $('#qjobdetails div').innerHTML=rows.map(row=>'<p><b>'+esc(stageNames[row.stage]||row.stage)+'</b> · '+esc(labels[row.status]||row.status)+(row.progress?.stage?' · '+esc(stageNames[row.progress.stage]||{retrieval:'получение источников',registry:'протоколы',orchestra:'исследовательская проверка',memory:'сохранение результатов',profiles:'досье'}[row.progress.stage]||'обработка'):'')+(row.progress?.pages!=null?' · страниц '+esc(row.progress.pages):'')+(row.error?'<br><small>'+esc(row.error)+'</small>':'')+'</p>').join('');
  const next=JSON.stringify([state,rows.map(row=>[row.stage,row.status]),j.cancel_requested,j.pause_requested]);
  if(next!==signature){signature=next;onChange?.(j)}
 }
 function schedule(delay){if(timer!==null)clearTimeout(timer);if(root.isConnected)timer=setTimeout(()=>{timer=null;poll()},delay)}
 async function poll(){
  if(!root.isConnected||reading)return;reading=true;
  try{const j=await call('ask/jobs',{id});if(root.isConnected)paint(j)}
  catch(err){if(root.isConnected)$('#qjobmessage').textContent='Не удалось обновить состояние: '+err.message}
  finally{reading=false;if(root.isConnected)schedule(['done','cancelled','failed','unknown'].includes(latest?.state)?10000:1800)}
 }
 root.onclick=async event=>{
  const button=event.target.closest('button'),action={qcancel:'cancel',qpause:'pause',qresume:'resume'}[button?.id];
  if(!action||busy)return;busy=true;if(latest)paint(latest);$('#qjobmessage').textContent={cancel:'Передаю запрос на отмену…',pause:'Передаю запрос на паузу…',resume:'Продолжаю сохранённое задание…'}[action];
  try{const j=await call('ask/'+action,{id});if(root.isConnected)paint(j)}
  catch(err){if(root.isConnected)$('#qjobmessage').textContent=/execution lease|atomic operation|acknowledges pause/i.test(err.message)?'Текущая операция ещё завершается. Дождитесь состояния «Приостановлено» и повторите продолжение.':err.message}
  finally{busy=false;if(root.isConnected){root.querySelectorAll('button').forEach(b=>b.disabled=false);schedule(300)}}
 };
 poll();return {refresh:()=>schedule(0)};
};

window.mountAsk=(el,assets,call,scene)=>{
 const mountHash=location.hash;let speedDirty=false,laneDirty=false;
 const [, ,target,detail]=location.hash.split('/'),id=/^[a-f0-9]{32}$/.test(target||'')?target:'',preset=target==='example'?demoCases.find(v=>v.slug===detail):null,$=s=>el.querySelector(s);
 el.innerHTML='<div class="ask '+(id?'qhas':'')+'"><div class="qsky"><svg aria-hidden="true" viewBox="0 0 820 455">'+scene()+'</svg><div><div class="qcap">Изварино Фарма &nbsp; / &nbsp; Поиск и анализ</div><h1>Поиск <span>препаратов</span></h1><p>Поиск клинических исследований и регистрационных событий по препарату, показанию, региону и периоду.</p></div></div><div id="relay15"></div><div id="qjob"></div><div id="qinterpretationhost"></div><div id="qout" aria-live="polite"></div><form id="qform"><textarea id="qtext" rows="3" maxlength="3000" required aria-label="Ваш вопрос" placeholder="'+(id?'Уточните параметры поиска…':'Например, какие клеточные продукты изучают в Японии?')+'"></textarea><div class="fspeed" style="flex-wrap:wrap"><label><input type="radio" name="speed" value="fast" checked> FAST</label><label><input type="radio" name="speed" value="full"> FULL</label><label><input type="radio" name="speed" value="deep"> DEEP</label><span id="fsnote">Все позиции · углубление по сигналам и контрольной выборке</span></div><label class="rp12"><input type="checkbox" id="pages12"> Расширенный поиск CT.gov · до 128 страниц на группу, до 120 с на загрузку. Для ранних фаз действуют отдельные лимиты.</label><label class="rp12">Очередь <select id="qlane" aria-label="Очередь исследования"><option value="interactive">Интерактивная</option><option value="bulk">Массовая</option></select></label><div id="qavailability" class="execution-availability" aria-label="Доступность перед запуском"></div><div class="qrow"><small>'+(id?'<a href="#atlas/ask">+ Новый поиск</a>':'Ctrl + Enter &nbsp; · &nbsp; до 3 000 знаков')+'</small><button id="qgo">Начать анализ ↗</button></div></form><div id="qerror" role="alert"></div>'+(id?'':'<p><a href="/static/issue13.html">Выпуск 04.12 · пять решений и расчёт РФ ↗</a></p><div class="qcards">'+samples.map(([k,s],i)=>'<button data-sample="'+i+'"><span class="qcap">0'+(i+1)+' / '+k+' ↗</span>'+esc(s.split(/[.?]/)[0])+(i===1?'?':'.')+'</button>').join('')+'</div><p class="qhint">Поиск и проверку источников выполняют модули Python. В журнале запроса видно, привлекалась ли локальная языковая модель. Не вводите данные пациентов.</p>')+'<div id="qbody"></div></div>';
 const mountForm=$('#qform');const alive=()=>el.isConnected&&mountForm.isConnected&&el.contains(mountForm)&&location.hash===mountHash;
 if(id)window.radarShift($('#relay15'),id,call);
 else{
  $('#qbody').insertAdjacentHTML('beforebegin',window.radarResearch.widgets()+'<details class="rtool" id="qhistory"><summary>История запросов</summary><div id="qhistorybody" aria-live="polite"></div></details>');window.radarResearch.bind(el,call);
  let historyOffset=0,historyBusy=false;
  const loadHistory=async()=>{
   if(historyBusy||!alive())return;historyBusy=true;const body=$('#qhistorybody');body.textContent='Читаю сохранённые запросы…';
   try{
    const h=await call('ask/history',{offset:historyOffset,limit:20});if(!alive())return;
    const validId=v=>/^[0-9a-f]{32}$/.test(v||'');
    body.innerHTML=(h.items||[]).map(v=>'<p><a href="#atlas/ask/'+esc(v.id)+'">'+esc(v.question)+'</a><br><small>'+esc([v.created?new Date(v.created).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'}):'',v.speed?.toUpperCase(),v.lane==='bulk'?'массовая':v.lane==='interactive'?'интерактивная':'очередь не указана'].filter(Boolean).join(' · '))+'</small>'+(validId(v.parent)?'<br><a href="#atlas/ask/'+v.parent+'">Предыдущий вопрос</a>':'')+(validId(v.replay_of)?'<br><a href="#atlas/ask/'+v.replay_of+'">Исходный выпуск</a>':'')+'</p>').join('')||'<p>Сохранённых запросов пока нет.</p>';
    if(h.window_limited)body.insertAdjacentHTML('beforeend','<p>Постраничный просмотр истории ограничен. Более ранние запросы доступны по исходным ссылкам.</p>');
    if(h.unavailable?.length)body.insertAdjacentHTML('beforeend','<p>Некоторые старые записи доступны только по прямой ссылке; исходные данные сохранены.</p>');
    if(historyOffset)body.insertAdjacentHTML('beforeend','<button type="button" data-qhistory="prev">Новее</button> ');
    if(h.has_more)body.insertAdjacentHTML('beforeend','<button type="button" data-qhistory="next">Ранее</button>');
    body.querySelectorAll('[data-qhistory]').forEach(b=>b.onclick=()=>{historyOffset=Math.max(0,historyOffset+(b.dataset.qhistory==='next'?20:-20));loadHistory()});
   }catch(error){if(alive())body.textContent='История недоступна. '+error.message}
   finally{historyBusy=false}
  };
  $('#qhistory').ontoggle=()=>{if($('#qhistory').open)loadHistory()};
 }
 let current,queryTimer=null,queryPolling=false,dossiersMounted=false,lastPaint='',semanticHash='';
 function scheduleQuery(delay=0){if(dossiersMounted||!alive()||queryTimer!==null)return;queryTimer=setTimeout(()=>{queryTimer=null;poll()},delay)}
 if(id)window.radarJobControls($('#qjob'),id,call,j=>{if(!alive())return;if(current)current.jobs=j;$('#qout')?.dispatchEvent(new CustomEvent('radar-job-change',{detail:j}));if(['queued','running'].includes(j.state))scheduleQuery(100)});
 const availability=window.radarExecution?.mountAvailability($('#qavailability'),call,()=>el.querySelector('[name=speed]:checked')?.value||'fast');
 function reflectSpeed(){const value=el.querySelector('[name=speed]:checked')?.value||'fast';$('#fsnote').textContent=({fast:'Все позиции · углубление по сигналам и контрольной выборке',full:'Поиск статей по протоколам, препарату и показанию. Лимиты и охват видны в досье.',deep:'Углубление по найденным связям, проверка пробелов и сохранение прогресса. Лимиты видны в досье.'}[value]);availability?.refresh()}
 el.querySelectorAll('[name=speed]').forEach(v=>v.onchange=()=>{speedDirty=true;reflectSpeed()});$('#qlane').onchange=()=>{laneDirty=true};const box=$('#qtext'),go=$('#qgo');
 function fill(q){box.value=q;box.focus();box.scrollIntoView({block:'center'})}
 $('#qform').onsubmit=async e=>{e.preventDefault();if(!alive()||el.closest('[inert]')||!box.value.trim()||go.disabled)return;go.disabled=true;try{let y=await call('ask/submit',{question:box.value,pages_full:$('#pages12').checked,speed:el.querySelector('[name=speed]:checked').value,lane:$('#qlane').value,parent:id||null});if(alive())location.hash='atlas/ask/'+y.id}catch(e){if(alive()){$('#qerror').textContent=e.message;go.disabled=false}}};
 box.onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();$('#qform').requestSubmit()}};
 el.onclick=async e=>{
  if(!alive())return;
  let b=e.target.closest('button');if(!b)return;let d=b.dataset;
  if(d.replay!=null&&current){
   if(b.disabled)return;
   b.disabled=true;const status=el.querySelector('.qreplaystatus');status.textContent='Создаю новый выпуск…';
   try{const y=await call('ask/submit',{question:current.question,replay_of:current.id,pages_full:current.pages_full===true,speed:current.speed||'fast',lane:current.lane||'interactive'});if(alive())location.hash='atlas/ask/'+y.id}
   catch(err){b.disabled=false;status.textContent=err.message}return
  }
  if(d.sample!=null)fill(samples[d.sample][1]);
  if(d.name)fill(current.question.replace(/молекула\s+[AaАа]\b/i,'молекула '+d.name).replace(/молекула\s+[Аа](?=\s|\?|$)/i,'молекула '+d.name));
  if(d.more!=null){let i=current.items[+d.more];fill('Что известно о '+i.name+' '+(i.nct||'')+'? Проверь клинические данные, конкурентов, патенты и перспективы в России.')}
  if(d.filter){el.querySelectorAll('[data-filter]').forEach(z=>z.setAttribute('aria-pressed',String(z===b)));el.querySelectorAll('[data-type]').forEach(z=>z.hidden=!(d.filter==='all'||[z.dataset.kind,z.dataset.type].includes(d.filter)))}
  if(b.id==='qjson'){let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(current,null,2)],{type:'application/json'}));a.download='radar-'+id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
 };
 async function poll(){
  if(!alive()||queryPolling||dossiersMounted)return;queryPolling=true;
  try{
   let x=await call('ask/read',{id});if(!alive())return;
   const first=!current;current=x;
   if(first){const radio=el.querySelector('[name=speed][value="'+(x.speed||'fast')+'"]');if(!speedDirty&&radio){radio.checked=true;reflectSpeed()}if(!laneDirty&&$('#qlane'))$('#qlane').value=x.lane||'interactive'}
   const hash=x.semantic_query?.interpretation_hash||JSON.stringify(x.semantic_query||null);
   if(hash!==semanticHash){const expanded=$('#qinterpretation')?.open;semanticHash=hash;$('#qinterpretationhost').innerHTML=semanticDetails(x.semantic_query);if(expanded&&$('#qinterpretation'))$('#qinterpretation').open=true}
   const signature=JSON.stringify([x.state,x.runtime?.model?.state,hash,x.summary]);
   if(first||lastPaint!==signature){
    lastPaint=signature;
    if(x.state==='done'&&x.items?.length){
     $('#qbody').innerHTML=x.profiles?.length?'<details class="rtool"><summary>Справка из каталога · '+esc(x.profiles.length)+'</summary>'+x.profiles.map(dossier).join('')+'</details>':'';
     dossiersMounted=true;if(queryTimer!==null){clearTimeout(queryTimer);queryTimer=null}window.mountDecisions($('#qout'),x,call);return
    }
    let p=x.params,wait={start:'Разбираю вопрос',queued:'Ожидаю запуска',search:'Проверяю реестры',analysis:'Сопоставляю данные'}[x.state]||(x.state==='paused'&&['queued','running'].includes(x.jobs?.state)?'Возобновляю сохранённый запрос':'');
    $('#qout').innerHTML='<div class="qrow"><a href="'+(x.parent?'#atlas/ask/'+x.parent:'#atlas/ask')+'">← '+(x.parent?'К предыдущему вопросу':'К поиску')+'</a><button id="qjson">Скачать JSON</button></div><h2>'+esc(x.question)+'</h2>'+(p?'<div class="qcap">'+esc([p.start+' — '+p.end,(p.countries||[]).map(k=>cc[k]||k).join(' / '),p.text].filter(Boolean).join(' · '))+'</div>':'')+'<p>'+esc(x.summary)+'</p>'+(wait?'<div class="qwait">'+wait+'…</div>':'')+((x.clarify_kind==='asset'||(x.clarify&&/(?:молекул[ауы]|препарат[а]?)\s+[AaАаХхXx](?:\s|[?.!,]|$)/i.test(x.question)))?'<div class="qchips">'+['Capivasertib','Lecanemab','Donanemab'].map(k=>'<button data-name="'+k+'">'+k+'</button>').join('')+'</div>':'')+(x.analysis?'<div class="qanswer"><div class="qcap">'+(x.routes?'Маршруты для проверки в России':'Разделы досье по запросу')+'</div>'+esc(x.analysis)+'</div>':'');
    if(!wait){$('#qout').insertAdjacentHTML('beforeend',(x.profile_registry?.summary?'<p>'+esc(x.profile_registry.summary)+'</p>':'')+window.radarResearch.directRegistry(x.direct_registry)+emptyActions(x)+runDetails(x)+window.radarResearch.widgets(id));window.radarResearch.bind($('#qout'),call,{id})}
    if(x.items?.length&&!wait)$('#qout').insertAdjacentHTML('beforeend','<a class="vqjump" href="#atlas/quality/'+id+'">Сравнить все записи · '+x.items.length+' →</a>');if(!$('#qbody').childElementCount||x.profiles)$('#qbody').innerHTML=(x.profiles||[]).map(dossier).join('')+results(x);
    if(!wait&&x.national14?.length)$('#qout').insertAdjacentHTML('beforeend','<h3>Сообщения по периоду без тематического фильтра</h3>'+window.feeds14(x.national14));
    if(!wait)return
   }
   scheduleQuery(1100)
  }catch(e){if(alive())$('#qerror').textContent=e.message}
  finally{queryPolling=false}
 }
 if(target==='review'){
  call('quality/examples',{}).then(report=>{
   if(!alive()||box.value)return;
   const item=report.cases.find(c=>c.id===detail);
   if(!item){$('#qerror').textContent='Такого примера нет в сохранённом сравнении.';return}
   const short={
    economic_e01_trodelvy_vials_75kg_4c:'Сколько флаконов Trodelvy потребуется пациенту весом 75 кг на четыре цикла лечения?',
    clinical_select_population:'Какие результаты показал семаглутид в исследовании SELECT? Насколько он снижает риск сердечно-сосудистых осложнений?'
   };
   box.value=short[item.id]||item.question;
   box.focus({preventScroll:true});box.scrollIntoView({block:'center'});
  }).catch(error=>{if(alive())$('#qerror').textContent=error.message});
 }
 if(preset){
  box.value=preset.question;
  el.querySelector('[name=speed][value="'+preset.speed+'"]').click();$('#pages12').checked=preset.pages;
  box.focus({preventScroll:true});requestAnimationFrame(()=>box.scrollIntoView({block:'center'}));
 }
 if(id)poll();
};
})();
