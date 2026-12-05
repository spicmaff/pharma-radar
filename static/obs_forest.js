/* Independent, unpooled interval plots. No values derived from p or from bounds. */
(() => {
  'use strict';
  const arr = x => Array.isArray(x) ? x.filter(Boolean) : [];
  const e = x => String(x ?? '').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
  const val = x => {
    if(typeof x!=='string' && typeof x!=='number')return NaN;
    const s=String(x).trim().replace(',','.');
    return /^(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(s)?Number(s):NaN;
  };
  const fmt = n => String(n).replace('.',',');
  const valid = r => [r.x,r.lo,r.hi,r.ci].every(Number.isFinite) && r.lo>0 && r.lo<=r.x &&
    r.x<=r.hi && r.lo<r.hi && r.ci>0 && r.ci<100;
  const measures={
    'hazard ratio (hr)':'HR','stratified hazard ratio':'HR','risk ratio (rr)':'RR','odds ratio (or)':'OR','hazard ratio':'HR','cox proportional hazard':'HR','cox proportional hazards':'HR','hr':'HR',
    'relative risk':'RR','risk ratio':'RR','rr':'RR','odds ratio':'OR','or':'OR',
    'incidence rate ratio':'IRR','irr':'IRR','rate ratio':'Отношение частот'
  };
  function source(url,label){
    try{
      const u=new URL(url);
      if(u.protocol==='https:'&&!u.username&&!u.password)
        return `<a href="${e(u.href)}" target="_blank" rel="noopener noreferrer">${e(label)} ↗</a>`;
    }catch{}
    return '';
  }
  const attr = (name,x) => x ? `<div class="of-meta"><b>${e(name)}</b> ${e(x)}</div>` : '';
  // The dossier assigns a role per protocol. It does not map a product to an
  // outcome-analysis numerator, denominator or an isolated treatment effect.
  function protocolRole(a,c,nct){
    const roles=new Set([c.role,a.roles?.[nct],...arr(c.roles),c.metrics?.role]
      .flatMap(x=>String(x||'').toUpperCase().split(/\s*\/\s*/)).filter(x=>x && x!=='UNKNOWN'));
    if(roles.size>1)return 'Роли в протоколе различаются';
    const k=[...roles][0];
    if(k==='SHARED')return 'Вмешательство в нескольких группах';
    if(k==='NO_INTERVENTION'||/^(ACTIVE|PLACEBO|SHAM)_COMPARATOR$/.test(k||''))return 'Контроль в протоколе';
    if(k==='EXPERIMENTAL')return a.triage?.study===nct&&a.triage?.combined?'Комбинированная схема':'Исследуемая группа протокола';
    return 'Роль в протоколе не установлена';
  }
  function live(a){
    const rows=[], missed=[];
    for(const c of arr(a?.clinical)){
      const nct=String(c.nct||''), endpoints=arr(c.primary);
      const reason=(what,title)=>missed.push([nct||'Нет NCT',title,what]);
      if(!/^NCT\d{8}$/.test(nct)){reason('Нет проверяемого номера протокола.');continue;}
      if(!endpoints.length){reason('Нет таблиц первичных исходов.');continue;}
      for(const o of endpoints){
        const label=o.title||'Исход без названия';
        if(o.reporting!=='POSTED'){reason('Таблица результата не опубликована.',label);continue;}
        if(!o.title){reason('Нет названия первичного исхода.',label);continue;}
        const aa=arr(o.analyses);
        if(!aa.length){reason('Нет структурированного анализа.',label);continue;}
        if(o.analysis_count>aa.length)reason('В выгрузку вошла только часть анализов.',label);
        aa.forEach((z,j)=>{
          const raw=String(z.paramType||'').trim().toLowerCase().replace(/\s+/g,' ');
          const type=Object.hasOwn(measures,raw)?measures[raw]:null;
          const groups=Array.isArray(z.groupIds)?z.groupIds:[], names=groups.map(g=>o.groups?.[g]);
          const r={x:val(z.paramValue),lo:val(z.ciLowerLimit),hi:val(z.ciUpperLimit),ci:val(z.ciPctValue)};
          const why=what=>reason(what,label+' · '+(j+1));
          if(!type)return why('Не указано поддерживаемое отношение HR, RR, OR или отношение частот.');
          if(groups.length!==2 || groups.some(g=>typeof g!=='string'||!g.trim()) || groups[0]===groups[1] ||
             names.some(v=>typeof v!=='string'||!v.trim()) || names[0].trim().toLowerCase()===names[1].trim().toLowerCase())
            return why('Нельзя установить две отдельные группы сравнения.');
          if(z.ciNumSides!=='TWO_SIDED')return why('Двусторонний интервал не подтверждён.');
          if(!valid(r))return why('Нужны положительная оценка, обе согласованные границы и явный уровень ДИ.');
          const event=arr(a.inputs).filter(v=>v.nct===nct&&v.date).map(v=>v.date);
          const url='https://clinicaltrials.gov/study/'+nct+'?tab=results';
          const scoped=z.binding?.scope==='product';
          const scope=scoped?'Исследуемое вмешательство · '+z.binding.candidate_arm:protocolRole(a,c,nct);
          const cohort=arr(c.conditions).join(' · ')||'Состояние и критерии когорты требуют сверки.';
          rows.push({...r,type,section:type,name:nct,subtitle:[label,aa.length>1?'анализ '+(j+1):'',scope].filter(Boolean).join(' · '),detail:
            attr('Роль в протоколе',[a.name,scope].filter(Boolean).join(' · '))+
            attr('Сопоставление',scoped?z.binding.candidate_arm+' / '+z.binding.other_arm+' · '+z.binding.source_path:'Привязка продукта к конкретной стороне этого сравнения не подтверждена. Оценка относится к сравнению групп целиком.')+
            attr('Анализ',String(j+1)+' · '+[z.paramType,z.statisticalMethod,z.nonInferiorityType].filter(Boolean).join(' · '))+
            attr('Период измерения',o.timeframe)+attr('Группы в порядке реестра',names.join(' / '))+
            attr('Состояния по протоколу',cohort)+attr('Ограничения',arr(c.limitations).join(' '))+attr('События реестра',[...new Set(event)].join(' · '))+
            source(url,'ClinicalTrials.gov · '+nct)});
        });
      }
    }
    return render(rows,missed,false);
  }
  function archival(trials){
    const rows=[],missed=[];
    for(const t of arr(trials)){
      for(const field of ['result','os']){
        const raw=String(t[field]||'');
        const label=field==='os'?'OS':String(t.endpoint||'');
        const name=[t.id,t.name,t.nct].filter(Boolean).join(' · ')||'Строка без идентификатора';
        const skip=why=>missed.push([name,label||'Исход не указан',why]);
        if(t.id==='KI-35' && /^EMBARK/i.test(t.name)){
          skip('Два сравнения с общим контролем. Для комбинации и монотерапии в этой строке не указаны уровни ДИ.');
          continue;
        }
        if(!label || !t.source || !(t.id||t.name||t.nct)){skip('Нет подписи исхода или источника.');continue;}
        if(!t.arm||!t.control||!t.population||/контрольной группы нет/i.test(t.control)){
          skip('Нет однозначного описания популяции или обеих групп.');
          continue;
        }
        const count=(raw.match(/\bHR\b/gi)||[]).length;
        if(!count){skip('В поле нет HR.');continue;}
        if(count!==1){skip('В поле несколько HR. Нужна разметка каждой популяции и исхода.');continue;}
        const m=raw.match(/\bHR\s*=?\s*(\d+(?:[.,]\d+)?)\s*\(\s*(\d+(?:[.,]\d+)?)\s*%\s*(?:ДИ|CI)\s*:?\s*(\d+(?:[.,]\d+)?)\s*[–—−-]\s*(\d+(?:[.,]\d+)?)\s*\)/i);
        if(!m){skip('Не удалось одновременно прочитать обе границы и явно указанный уровень ДИ.');continue;}
        const r={x:val(m[1]),ci:val(m[2]),lo:val(m[3]),hi:val(m[4])};
        if(!valid(r)){skip('Несогласованные значения HR и ДИ.');continue;}
        const section=label==='OS'?'OS':label==='rPFS'?'rPFS':/^MFS\b/.test(label)?'MFS':'Другие исходы';
        const urls=[...new Set([t.url,...arr(t.urls)].filter(Boolean))];
        const overlap=/^TALAPRO-2/i.test(t.name)&&['KI-19','KI-20'].includes(t.id);
        const tax=t.id==='KI-13'&&/^TAX 327/i.test(t.name)&&field==='os'&&r.x===0.76&&/митоксантрон/i.test(t.control);
        const control=tax?t.control.split(';')[0]:t.control;
        const context=tax?'Доцетаксел каждые 3 недели и митоксантрон · обе группы получали преднизон':overlap?'Пересечение KI-19 и KI-20':t.id==='KI-05'&&/^ARASENS/i.test(t.name)?'АДТ и доцетаксел в обеих группах':t.id==='KI-16'&&/^PROfound/i.test(t.name)?'Контроль по выбору врача · энзалутамид или абиратерон':'';
        const overlapSource=overlap?attr('Пересечение','169 участников общей когорты входят также в объединённую HRR-дефицитную когорту. Численности не складывать.')+source('https://pubmed.ncbi.nlm.nih.gov/38049622/','TALAPRO-2 · PMID 38049622'):'';
        rows.push({...r,type:'HR',section,name,subtitle:[label,t.state,t.years,context].filter(Boolean).join(' · '),
          detail:overlapSource+attr('Исходное поле',raw)+attr('Популяция',t.population)+attr('Группа',t.arm)+attr('Контроль',control)+
            (tax?attr('Третья группа','Еженедельный доцетаксел в это сравнение не входит.')+source('https://pubmed.ncbi.nlm.nih.gov/15470213/','TAX 327 · PMID 15470213'):'')+
            attr('Ограничение',t.limitation)+attr('Строка реестра',t.source)+
            urls.map((u,i)=>source(u,'Ссылка из реестра '+(i+1))).join(' ')});
      }
    }
    return render(rows,missed,true);
  }
  function chart(rows,key,isCase){
    // Powers of two on a log scale, padded at both ends. Always show unity.
    let lo=-1,hi=1;
    for(const r of rows){lo=Math.min(lo,Math.floor(Math.log2(r.lo)));hi=Math.max(hi,Math.ceil(Math.log2(r.hi)));}
    const step=Math.max(1,Math.ceil((hi-lo)/5));
    const at=power=>+(12+(power-lo)/(hi-lo)*376).toFixed(3);
    const ticks=[];
    for(let i=Math.ceil(lo/step)*step;i<=hi;i+=step)ticks.push(i);
    const tickLabel=i=>Math.abs(i)<=6?fmt(2**i):'2^'+i;
    const axis=ticks.map(i=>`<path class="of-grid${i===0?' of-ref':''}" d="M${at(i)} 0V32"/>`).join('');
    const ruler=ticks.map(i=>`<text x="${at(i)}" y="16" class="${i===0?'of-unity':''}" text-anchor="${i===lo?'start':i===hi?'end':'middle'}">${tickLabel(i)}</text>`).join('');
    return `<div class="of-series"><div class="of-axis of-columns" aria-hidden="true"><div>${isCase?'Исследование':'Протокол и исход'}</div><svg viewBox="0 0 400 21" preserveAspectRatio="none">${ruler}</svg><div>Оценка · ДИ</div></div>
      ${rows.map(r=>{
        const start=at(Math.log2(r.lo)),end=at(Math.log2(r.hi)),dot=at(Math.log2(r.x));
        return `<details class="of-entry"><summary class="of-columns">
          <span class="of-label"><b>${e(r.name)}</b><span>${e(r.subtitle)}</span></span>
          <svg viewBox="0 0 400 32" preserveAspectRatio="none" aria-hidden="true" focusable="false">
            ${axis}<path class="of-error" d="M${start} 16H${end}M${start} 10V22M${end} 10V22"/>
            <path class="of-estimate" d="M${dot} 9l6 7-6 7-6-7Z"/>
          </svg>
          <span class="of-values"><b>${e(r.type)} ${fmt(r.x)}</b><span>${fmt(r.ci)}% ДИ [${fmt(r.lo)}–${fmt(r.hi)}]</span></span>
          <span aria-hidden="true" class="of-toggle">+</span>
        </summary><div class="of-info">${r.detail}</div></details>`;
      }).join('')}</div>`;
  }
  function render(rows,missed,isCase){
    const groups=new Map();
    for(const r of rows){if(!groups.has(r.section))groups.set(r.section,[]);groups.get(r.section).push(r);}
    const sections=[...groups].map(([k,rs],i)=>`<details class="of-section"${!i||!isCase?' open':''}>
      <summary>${e(k)} <span>Оценок · ${rs.length}</span></summary>${chart(rs,k,isCase)}</details>`).join('');
    return `<div class="obsf" role="region" aria-label="Оценки и доверительные интервалы">
      <div class="of-caption">${isCase?'Реестр кейса · РПЖ':'ClinicalTrials.gov · первичные исходы'}</div>
      <div class="of-head" role="heading" aria-level="3">Оценки и доверительные интервалы</div>
      ${rows.length?`<div class="of-note"><b>◆</b> Оценка　<span>━</span> Доверительный интервал　<i>┊</i> 1 — равенство на шкале отношений. Шкала логарифмическая. ${isCase?'Сравниваются целые схемы.':'Сравнения относятся к группам протокола. Эффект отдельного препарата не выделен.'} Откройте строку для проверки источника.</div>${sections}`:
        '<div class="of-empty">Нет подходящих сравнений с явным уровнем и обеими границами доверительного интервала. Отсутствие строки не означает отсутствие эффекта.</div>'}
      <div class="of-note">${isCase?'Извлечение HR из текста таблицы. Возможны пересекающиеся когорты. Ссылки из реестра требуют сверки с публикациями.':'Показаны только структурированные отношения для двух групп с двусторонним ДИ. Порядок групп в реестре не определяет референсную группу.'} Оценки не объединяются. Направление пользы и превосходство препаратов по графику не устанавливаются.</div>
      ${missed.length?`<details class="of-skipped"><summary>Ограничения извлечения · ${missed.length}</summary><div class="of-list">${missed.map(([n,k,v])=>`<div><b>${e(n)}</b> ${e(k)}<div>${e(v)}</div></div>`).join('')}</div></details>`:''}
    </div>`;
  }
  window.obsForest=live;
  window.obsCaseForest=archival;
})();
