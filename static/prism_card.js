/* Native selection. An edge is drawn only when it exists in the saved trace. */
(() => {
  'use strict';
  let serial = 0;
  const esc = x => String(x ?? '').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
  const list = x => Array.isArray(x) ? x.filter(v=>v!=null) : [];
  const clean = x => [...new Set(list(x).filter(Boolean))];
  const num = x => Number.isFinite(x) ? x.toLocaleString('ru-RU',{maximumFractionDigits:2}) : '—';
  const date = x => x ? esc(x) : 'дата не указана';
  const roles = {EXPERIMENTAL:'Исследуемое вмешательство',ACTIVE_COMPARATOR:'Активный контроль',PLACEBO_COMPARATOR:'Плацебо',SHAM_COMPARATOR:'Имитация вмешательства',NO_INTERVENTION:'Без вмешательства',SHARED:'В нескольких группах',OTHER:'Другая роль'};
  const role = x => String(x||'').split(' / ').map(k=>roles[k]||'Роль не установлена').join(' · ');
  const events = {trial_first:'Первая запись',trial_results:'Публикация результатов',trial_update:'Обновление записи',regulatory:'Регуляторное событие'};
  const ids = [['identity','registry','regulatory'],['clinical'],['papers'],['competition','economics'],['rights','production'],['economics'],['review','strategy','decision']];
  const stages = [['Идентификация','Регистры','Идентичность заявки'],['Клиника','Интерпретация эффекта'],['Литература','Статья и выбранный протокол'],['Рынок РФ','Конкуренты'],['Права','Производство'],['Финансирование','Экономика'],['Стратегия']];
  const names = ['Реестр','Клиника','Статьи','Рынок РФ','Права и выпуск','Экономика','Стратегия'];
  const triggers = [
    'Изменилось название, состав или форма продукта → сверить соответствие записей и роль в каждой группе.',
    'Опубликованы результаты или изменился статус исследования → перечитать исходы и безопасность этого протокола, затем проверить приоритет.',
    'Вышла статья или исправление → сверить номер протокола, популяцию и исход. Повторная публикация одной выборки не добавляет независимого исследования.',
    'Изменились критерии доступа, диагностика или стандарт терапии → проверить размер целевой группы и долю назначений. Затем пересчитать спрос.',
    'Получены условия лицензии, уточнены территория прав или возможности площадки → заново проверить допустимые варианты выпуска и затраты.',
    'Изменились цены, закупки, доля оплаты или срок запуска → пересчитать объём, выручку и расходы плательщика.',
    'Появилось подтверждение по пропущенному критерию или изменилось ограничение → пересчитать сценарии и передать решение эксперту.'
  ];
  function link(v, text) {
    const label=esc(text||v?.title||v?.label||v?.url||'Источник не указан');
    try {
      const u=new URL(v?.url);
      if(u.protocol==='https:' && !u.username && !u.password)
        return `<a href="${esc(u.href)}" target="_blank" rel="noopener noreferrer">${label} ↗</a>`;
    } catch {}
    return label;
  }
  const line = (k,v) => `<div class="prc-line"><div>${esc(k)}</div><div>${v}</div></div>`;
  const note = v => v ? `<div class="prc-prose">${esc(v)}</div>` : '';
  const gap = v => `<div class="prc-gap">${esc(v)}</div>`;
  const record = (heading,body) => `<div class="prc-rec"><div class="prc-sub">${heading}</div>${body}</div>`;
  const refs = v => list(v?.sources).map(x=>`<div class="prc-ref">${link(x)}${x.date?' · '+date(x.date):''}</div>`).join('');
  const moduleBlock = (label,v) => record(esc(label),v?.text ? note(v.text)+note(v.review)+(v.metrics?.snapshot?line('Дата файла',date(v.metrics.snapshot)):'')+refs(v) : gap('Сведения отсутствуют.'));
  function graph(trace) {
    const edges=list(trace?.edges);
    if(!edges.length)return '<div class="prc-nograph">Связи не сохранены</div>';
    const edge=(a,b)=>edges.some(e=>e[0]===a&&e[1]===b);
    const y=i=>26+i*52;
    let paths='';
    for(let i=0;i<6;i++){
      const connected=ids[i].some(k=>edge(k,'review'));
      if(connected) paths+=`<path class="prc-wire prc-w${i}" d="M6 ${y(i)} C50 ${y(i)} 52 174 96 174"/>`;
      paths+=`<circle class="prc-dot prc-w${i}" cx="6" cy="${y(i)}" r="3.7"/>`;
    }
    return `<svg class="prc-graph" viewBox="0 0 118 364" preserveAspectRatio="none" aria-hidden="true" focusable="false">
      <path class="prc-orbits" d="M92 144A30 30 0 1 0 92 204M92 155A19 19 0 1 0 92 193M92 136V211M55 174H116"/>
      ${paths}
      ${edge('review','strategy')?'<path class="prc-wire prc-w6" d="M96 174C96 253 86 316 46 338"/>':''}
      ${edge('strategy','decision')?'<path class="prc-wire prc-w6" d="M46 338H6m7-5-7 5 7 5"/>':''}
      <path class="prc-hub" d="M96 166l8 8-8 8-8-8Z"/><circle class="prc-dot prc-w6" cx="46" cy="338" r="4"/>
    </svg>`;
  }
  window.prismCard = a => {
    if(!a || typeof a!=='object')return '';
    const id='prc-'+(++serial), input=list(a.inputs), cl=list(a.clinical), papers=list(a.papers?.papers), ec=a.economics||{}, ind=a.industry||{}, t=a.triage||{}, policy=a.policy||{};
    const checks=list(a.checks), nodes=list(a.trace?.nodes);
    const matched=checks.map(q=>{const i=stages.findIndex(g=>g.includes(q.stage));return i<0?6:i});
    const ncts=clean([...list(a.ncts),...cl.map(c=>c.nct),...input.map(x=>x.nct)]);
    const alias=clean(a.aliases).filter(s=>s!==a.name);
    const ctx=list(ec.context), scenarios=list(ec.scenarios);
    const hypothesis=String(policy.text||'').startsWith('Пользовательская гипотеза') || Object.keys(policy.metrics||{}).some(k=>Object.hasOwn(a.metrics||{},k)&&policy.metrics[k]!==a.metrics[k]);
    const linked=papers.filter(p=>list(p.matched_ncts).some(n=>ncts.includes(n)));
    const sourceDates=n=>clean(input.filter(x=>x.nct===n).map(x=>x.date));
    const grouped = names.map((_,i)=>checks.filter((q,j)=>matched[j]===i));
    const status=i=>grouped[i].length ? grouped[i].every(q=>q.passed===true)?'ok':'open' : 'none';
    const details=[];
    details.push(line('Вмешательство',esc(a.name||'Не указано'))+
      line('Варианты названия',esc(alias.join(' · ')||'Другие названия не указаны'))+
      note('Совпадение названий требует сверки формы, состава и показания.')+
      (input.map(v=>record(link(v,v.nct||v.source||v.name),line(events[v.event]||'Событие',date(v.date))+
        note(v.title)+note([v.source,list(v.countries).join(' / ')].filter(Boolean).join(' · ')))).join('')||gap('Нет исходных событий.'))+
      moduleBlock('Регистрация',ind.regulatory));
    details.push((ncts.map(n=>{
      const related=cl.filter(c=>c.nct===n), dates=sourceDates(n);
      const header=esc(n)+(t.study===n?' · основание вывода':'');
      return record(header,line('События реестра',dates.length?dates.map(date).join(' · '):date(null))+
        (related.map(c=>line('Роль',esc(role(c.role||a.roles?.[n])))+
        line('Показания в записи',esc(clean(c.conditions).join(' · ')||'Не указаны'))+
        line('Фаза и набор',esc(c.phase||'Фаза не указана')+' · '+num(c.enrollment??c.metrics?.enrollment))+
        line('Сравнение',esc(clean(c.comparators).join(' · ')||'Не установлено'))+
        line('Первичные точки',num(c.metrics?.primary_numeric)+' с числами · '+num(c.metrics?.primary_planned)+' по протоколу')+
        note(c.text)+note(c.review)+list(c.limitations).map(gap).join('')+refs(c)).join('')||gap('Клиническая запись не прочитана. Роль и показания требуют сверки.')));
    }).join('')||gap('Протокол не сопоставлен.'))+
      note('Каждая запись относится к своей группе пациентов. Эффект комбинации нельзя приписать одному компоненту.'));
    details.push(note(a.papers?.review)+(papers.map(p=>{
      const tied=list(p.matched_ncts).filter(n=>ncts.includes(n));
      return record(link(p),line(p.journal||a.papers?.provider||'Публикация',date(p.date))+
        (tied.length?line('Совпадение NCT',esc(tied.join(' · '))):gap('Прямая связь с этими протоколами не установлена.'))+note(p.design)+note(p.limits));
    }).join('')||gap('В доступной выборке статей нет. Это не исключает других публикаций.')));
    details.push((ctx.map(v=>record(link(v,v.label),line('Год наблюдения',date(v.year))+line('Общий показатель',num(v.value)+' '+esc(v.unit))+note(v.note))).join('')||gap('Нет проверенной оценки численности по показанию.'))+
      (ec.quality?.verified_market===true?'':gap('Размер целевой группы в России не подтверждён.'))+
      moduleBlock('Возможные альтернативы',ind.competition));
    details.push(moduleBlock('Патенты и территория',ind.rights)+moduleBlock('Готовность площадки',ind.production));
    details.push(note(ec.text)+(ec.illustrative||ec.status==='illustrative'?gap('Учебные допущения. Фактические продажи не установлены.'):'')+
      (scenarios.map(s=>line(s.label||'Сценарий',Number.isFinite(s.revenue)?num(s.revenue)+' ₽ за первый год':'Выручка неизвестна')).join('')||gap('Нет рассчитанных сценариев.'))+
      list(ec.flags).map(gap).join('')+note(ec.review)+refs(ec));
    details.push(record(esc(t.title||'Вывод не установлен'),note(t.why)+note(t.confidence))+
      (t.study?line('Основание',esc(t.study)):'')+note(policy.text)+note(policy.review)+note(policy.implementation?.reason)+
      (hypothesis?gap('Оценки изменены пользователем. Исходные доказательства остаются прежними.'):'')+
      note('Итоговое действие утверждает эксперт.'));
    const indicators=['События · '+input.length,'Протоколы · '+ncts.length,'Связь с NCT · '+linked.length,
      ec.quality?.verified_market===true?'Рынок проверен':'Когорта не проверена',
      ind.rights?.metrics?.rf_fto===true?'Права проверены':'Права РФ не проверены',
      ec.illustrative?'Учебный расчёт':'Сценарии · '+scenarios.length,t.title||'Нет вывода'];
    const selected=cl.length?1:0;
    const choices=names.map((n,i)=>`<div class="prc-choice prc-${status(i)}">
      <input type="radio" name="${id}" id="${id}-n${i}" aria-controls="${id}-p${i}" value="${i}" ${i===selected?'checked':''}>
      <label for="${id}-n${i}"><span class="prc-index">0${i+1}</span><span class="prc-names"><b>${n}</b><span>${esc(indicators[i])}</span></span>
      <span class="prc-mark" aria-label="${({ok:'Проверки пройдены',open:'Есть открытая проверка',none:'Проверок нет'})[status(i)]}">${({ok:'✓',open:'○',none:'–'})[status(i)]}</span></label></div>`).join('');
    const panels=names.map((n,i)=>{
      const hashes=nodes.filter(v=>ids[i].includes(v.id)&&v.hash);
      return `<div class="prc-panel prc-panel${i}" id="${id}-p${i}" role="region" aria-label="${n}" tabindex="0">
        <div class="prc-heading">0${i+1} / ${n}</div>
        <div class="prc-trigger"><b>Когда пересмотреть</b>${esc(triggers[i])}</div>
        ${grouped[i].map(q=>`<div class="prc-check prc-${q.passed===true?'ok':'open'}"><b>${q.passed===true?'✓':'○'} ${esc(q.stage)}</b> · ${esc(q.text)}</div>`).join('')||gap('Статус проверки отсутствует.')}
        ${details[i]}
        ${hashes.length?`<details class="prc-hash"><summary>Отпечатки исходных данных</summary>${hashes.map(h=>line(h.id,esc(h.hash))).join('')}</details>`:''}
      </div>`;
    }).join('');
    return `<div class="prc" role="region" aria-label="Граф доказательств">
      <div class="prc-top"><div class="prc-title" role="heading" aria-level="3">Граф доказательств</div><div class="prc-key">✓ Проверка пройдена　○ Требует сверки　– Нет проверки</div></div>
      <div class="prc-layout"><div class="prc-nav" role="radiogroup" aria-label="Выберите раздел графа">
        <div>${choices}</div>${graph(a.trace)}
      </div><div class="prc-reading">${panels}</div></div>
      <div class="prc-foot">Линии показывают связи из исходного досье. Ромб обозначает программную проверку. Один источник может участвовать в нескольких разделах. Условия пересмотра служат подсказками для эксперта.</div>
    </div>`;
  };
})();
