/* Standalone browser entry point. Inputs remain immutable. No external requests. */
window.fastExamples = function fastExamples(el,data){
  'use strict';
  const esc=v=>String(v??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const fmt=(v,d=2)=>Number(v).toLocaleString('ru-RU',{maximumFractionDigits:d});
  const link=(url,title)=>/^https:\/\//i.test(url)?'<a href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">'+esc(title)+' ↗</a>':esc(title);
  const C=['#dffc84','#7edbcc','#ffaf8b','#c5b6ff','#84968f'];
  const a=data.card,p=data.prostate,f=p.funnel,cy=p.cycles,e=p.economics,ts=p.trials;
  const source=s=>'<small class="fxsrc">'+esc(s)+'</small>';
  const header=(caption,title,hint)=>'<div class="fxhead"><div class="fxcap">'+esc(caption)+'</div><h2>'+esc(title)+'</h2><p>'+esc(hint)+'</p></div>';
  const stat=(n,label)=>'<div class="fxstat"><b>'+esc(n)+'</b><span>'+esc(label)+'</span></div>';
  const stats=(...items)=>'<div class="fxstats">'+items.map(z=>stat(...z)).join('')+'</div>';
  const rec=(key,value,note='')=>'<div class="fxrecord"><div class="fxrow"><span>'+esc(key)+'</span><strong>'+esc(value)+'</strong></div>'+note+'</div>';
  const svg=(h,label,body)=>'<svg class="fxchart" viewBox="0 0 440 '+h+'" role="img" aria-label="'+esc(label)+'">'+body+'</svg>';
  const txt=(x,y,t,anchor='start',cls='')=>'<text x="'+x+'" y="'+y+'" text-anchor="'+anchor+'" class="'+cls+'">'+esc(t)+'</text>';
  const legend=items=>'<div class="fxkey">'+items.map((it,i)=>'<span><i style="--fxaccent:'+C[i]+'"></i>'+esc(it)+'</span>').join('')+'</div>';
  const stack=items=>'<div class="fxswatches" aria-hidden="true">'+items.map((x,i)=>'<i style="width:'+x+'%;background:'+C[i]+'"></i>').join('')+'</div>';
  const details=(title,body)=>'<details><summary>'+esc(title)+'</summary>'+body+'</details>';
  const init={pool:a.inputs.pool,share:a.inputs.share*100,price:a.inputs.price,units:a.inputs.packsPerPatient,
    tested:f.tested*100,variant:f.variant*100,eligible:f.eligible*100,uptake:f.uptake*100,cohort:f.pool,
    replace:e.share*100,extra:e.extraCost,starts:cy.starts,r2:cy.retention[1]*100,r3:cy.retention[2]*100};
  let q={...init},tab=0,selected=ts[0].id,search='',group='',checked='all';
  const range=(k,label,min,max,step,unit)=>'<label class="fxcontrol"><span class="fxrow"><span>'+esc(label)+'</span><output data-value="'+k+'">'+fmt(q[k])+' '+esc(unit)+'</output></span><input type="range" min="'+min+'" max="'+max+'" step="'+step+'" data-k="'+k+'" data-unit="'+esc(unit)+'" value="'+q[k]+'" aria-label="'+esc(label)+'"></label>';
  const reset='<button type="button" data-reset>Вернуть исходные значения</button>';
  const pages=['Ралинепаг','Отбор пациентов','Реестр · '+ts.length,'Расходы и эффект'];
  const root=document.createElement('div');root.className='fex';
  root.innerHTML='<div class="fxbar"><span class="fxcap">Материалы Изварино Фарма</span><span class="fxnote">Редактируемые учебные примеры</span></div><div class="fxnav" role="group" aria-label="Кейсы">'+pages.map((n,i)=>'<button type="button" data-page="'+i+'">'+n+'</button>').join('')+'</div><div data-body></div><div class="fxfooter">'+
    details('Пять заданий из кейса по РПЖ',data.steps.map((s,i)=>rec((i+1)+'. '+s.title,'','<p>'+esc(s.task)+'</p>'+source(s.source))).join(''))+
    details('Сверка исходных формул · '+data.checks.filter(c=>c.passed).length+' из '+data.checks.length,'<p>Здесь сохранены исходные значения. Ползунки меняют только ваш расчёт. Сверка подтверждает арифметику примеров.</p>'+data.checks.map(c=>rec(c.label,(c.passed?'✓ ':'Проверить ')+fmt(c.actual)+' '+c.unit,'<p>'+esc(c.formula)+'</p>'+source(c.source))).join(''))+
    details('Архив и источники',source(data.archive)+data.sources.map(s=>'<p>'+link(s.url,s.title)+'</p>').join('')+'<p>Ссылки перенесены из переданного комплекта. Актуальность документов требует отдельной сверки.</p>')+'</div>';
  el.replaceChildren(root);
  const $=s=>root.querySelector(s),body=$('[data-body]');
  function layout(){
    root.querySelectorAll('[data-page]').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.page===tab)));
    if(tab===0){
      body.innerHTML=header('01 / Пример карточки · '+a.indication,a.name,'Как меняются годовые продажи на пике при другой цене или доле рынка?')+
        '<div data-totals aria-live="polite"></div><div class="fxgrid"><div class="fxblock"><h3>Доля пациентов на пике</h3><div data-curve></div></div><div class="fxblock"><div class="fxcap">Условия сценария</div>'+
        range('pool','Пул на пике',0,500,1,'чел.')+range('share','Доля компании',0,100,1,'%')+range('units','На пациента в год',1,30,1,'уп.')+range('price','Цена упаковки',0,750000,5000,'₽')+reset+'</div></div>'+
        '<div class="fxpair"><div><div class="fxcap">Решение автора карточки</div><div class="fxquote">'+esc(a.decision)+'</div><p>'+esc(a.notes[0])+'</p></div><div><div class="fxcap">Каналы в исходном примере</div>'+stack(a.channels.map(c=>100*c.share))+legend(a.channels.map(c=>c.label+' '+fmt(100*c.share)+'%'))+'<p>'+esc(a.notes[1])+'</p></div></div>'+source(a.source);
    }else if(tab===1){
      const m=p.metrics, stages=m.slice(5,10);
      body.innerHTML=header('02 / Рак предстательной железы · РФ, '+p.year,'Сколько пациентов попадает в выборку?','Сначала сравните три показателя отчётности. Затем измените условия отбора в отдельном учебном примере.')+
        stats([fmt(m[0].value),'впервые взяты на учёт'],[fmt(m[1].value),'зарегистрированных опухолей'],[fmt(m[2].value),'человек на учёте в конце года'])+
        '<div class="fxblock"><h3>Стадия при регистрации опухоли</h3>'+stack(stages.map(r=>r.value))+legend(stages.map(r=>r.label+' '+fmt(r.value)+'%'))+'<p>Знаменатель — '+fmt(m[1].value)+' опухолей. Доли стадий нельзя переносить на всех пациентов на учёте.</p>'+link(m[1].url,'Отчёт за 2024 год · таблица 51')+'</div>'+
        details('Все показатели РФ и ограничения · '+m.length,m.map(r=>rec(r.label,fmt(r.value)+' '+r.unit,source(r.source))).join('')+p.notes.map(n=>'<p>'+esc(n)+'</p>').join(''))+
        '<div class="fxgrid"><div class="fxblock"><div class="fxcap">Отдельная учебная когорта</div><h3>Отбор пациентов для терапии</h3><div data-curve></div>'+source(f.source)+'</div><div class="fxblock">'+range('cohort','Исходная группа',0,50000,100,'чел.')+range('tested','Результат теста доступен',0,100,1,'%')+range('variant','Вариант среди протестированных',0,100,1,'%')+range('eligible','Соответствуют критериям',0,100,1,'%')+range('uptake','Начинают терапию',0,100,1,'%')+reset+'</div></div>';
    }else if(tab===2){
      const groups=[...new Set(ts.map(t=>t.state))];
      body.innerHTML=header('03 / Исследования и когорты','Клинические исследования и когорты',p.trial_note)+
        '<div class="fxrow"><input type="search" data-search placeholder="Название, код или схема" aria-label="Поиск по реестру"><select data-state aria-label="Состояние заболевания"><option value="">Все группы</option>'+groups.map(g=>'<option>'+esc(g)+'</option>').join('')+'</select><select data-check aria-label="Полнота данных"><option value="all">Все записи</option><option value="gaps">Есть пропуски</option><option value="full">Заполнены 5 полей</option></select></div>'+
        '<div class="fxgrid"><div><div data-heat></div><div class="fxtable" data-list></div></div><div class="fxdetail" data-entry></div></div>';
      body.insertAdjacentHTML('beforeend','<div data-forest></div>');
      $('[data-search]').value=search;$('[data-state]').value=group;$('[data-check]').value=checked;list();return;
    }else{
      body.innerHTML=header('04 / Фармакоэкономика · три независимых примера','Расходы и эффект','Количество упаковок, годовой бюджет и экономическая эффективность рассчитаны для разных учебных групп.')+
        '<div class="fxpair"><div class="fxblock"><h3>Потребность по циклам</h3><div data-cycles></div>'+range('starts','Новые старты',0,500,1,'чел.')+range('r2','Остались ко второму циклу',0,100,1,'%')+range('r3','Остались к третьему циклу',0,q.r2,1,'%')+source(cy.source)+'</div>'+
        '<div class="fxblock"><h3>Дополнительный бюджет</h3><div data-budget></div>'+range('replace','Доля замещения',0,100,1,'%')+range('extra','Доплата на человека в год',0,1000000,5000,'₽')+'<p>Группа из '+fmt(e.cohort)+' потенциальных получателей. Доплата по сравнению с исходным вариантом.</p>'+source(e.source)+'</div></div>'+reset+
        '<div class="fxhead"><div class="fxcap">Две условные стратегии · общий горизонт</div><h3>Цена дополнительного эффекта</h3></div>'+
        '<table><thead><tr><th>На человека</th><th>А</th><th>Б</th></tr></thead><tbody>'+[['cost','Затраты, ₽'],['years','Ожидаемые годы жизни'],['cer','CER, ₽ за год жизни'],['qaly','Годы с поправкой на качество, QALY']].map(([k,t])=>'<tr><td>'+t+'</td><td>'+fmt(e.A[k])+'</td><td>'+fmt(e.B[k])+'</td></tr>').join('')+'</tbody></table>'+
        rec('ICER · разница затрат ÷ разница лет жизни',fmt(e.icer)+' ₽ за дополнительный год')+rec('ICUR · разница затрат ÷ разница QALY',fmt(e.icur)+' ₽ за дополнительный QALY')+'<p>'+esc(e.label)+'</p>'+source(e.source);
    }
    draw();
  }
  function draw(){
    if(tab===0){
      const patients=q.pool*q.share/100,packs=patients*q.units,money=packs*q.price/1e6;
      $('[data-totals]').innerHTML=stats([fmt(patients),'пациентов на пике'],[fmt(packs),'упаковок за год'],[fmt(money),'млн ₽ продаж на пике']);
      let shape='';
      for(let i=0;i<100;i++){
        const x=7+(i%20)*21.5,y=5+Math.floor(i/20)*24;
        shape+='<rect x="'+x+'" y="'+y+'" rx="3" width="16" height="17" fill="'+(i<q.share?C[0]:'#344843')+'"/>';
      }
      const limit=Math.max(270,money*1.08),xx=v=>8+v/limit*424, now=xx(money);
      shape+=txt(7,153,q.share+'% · '+fmt(patients)+' из '+fmt(q.pool),'start','fxnum');
      shape+='<path d="M8 210 H432" stroke="#45605b" stroke-width="3"/><path d="M8 210 H'+now+'" stroke="'+C[1]+'" stroke-width="4"/>';
      a.range_mln.forEach((v,i)=>{shape+='<path d="M'+xx(v)+' 200v20" stroke="'+C[3]+'" stroke-width="2"/>';if(limit<580)shape+=txt(xx(v),240,v,'middle');});
      shape+='<circle cx="'+now+'" cy="210" r="7" fill="'+C[0]+'"/>'+txt(Math.max(8,Math.min(431,now)),187,fmt(money)+' млн ₽',now<110?'start':now>330?'end':'middle','fxnum');
      $('[data-curve]').innerHTML=svg(249,'Доля компании '+q.share+' процентов. Продажи '+fmt(money)+' млн рублей',shape)+legend(['1 квадрат = 1% пула','Пересчёт продаж','', 'Ориентиры карточки'].map(x=>x||'').slice(0,2))+
        '<div class="fxnote">Отметки исходной карточки · '+a.range_mln.join(' / ')+' млн ₽</div><div class="fxnote">'+fmt(patients)+' чел. × '+q.units+' уп. × '+fmt(q.price)+' ₽</div><p>'+esc(a.notes[2])+'</p>';
    }else if(tab===1){
      const values=[q.cohort];[q.tested,q.variant,q.eligible,q.uptake].forEach(x=>values.push(values.at(-1)*x/100));
      const labels=['Исходная группа','Есть результат','Выявлен вариант','После отбора','Ожидаемые старты'];
      const w=values.map(v=>q.cohort?420*v/q.cohort:0);
      let b='';
      values.forEach((v,i)=>{
        const y=20+i*61;
        b+=txt(8,y,labels[i])+txt(430,y,fmt(v),'end','fxnum');
        b+='<rect x="8" y="'+(y+9)+'" width="420" height="13" rx="2" fill="#31453f"/><rect x="8" y="'+(y+9)+'" width="'+w[i]+'" height="13" rx="2" fill="'+C[[1,1,3,2,0][i]]+'"/>';
        if(i<4)b+='<path d="M8 '+(y+22)+'h'+w[i]+'l'+(w[i+1]-w[i])+' 14H8Z" fill="'+C[i]+'" opacity=".17"/>';
      });
      $('[data-curve]').innerHTML=svg(299,'Отбор, ожидание '+fmt(values[4])+' старта',b)+'<b class="fxbig">≈ '+fmt(Math.round(values[4]))+'</b><p>ожидаемых стартов. Каждая доля применяется к предыдущему шагу. Данные общей статистики РФ в расчёт не входят.</p>';
    }else if(tab===3){
      const vals=[q.starts,q.starts*q.r2/100,q.starts*q.r3/100],volume=vals.reduce((x,y)=>x+y,0)*cy.packsPerCycle;
      const chart=svg(146,'Объём трёх циклов',vals.map((v,i)=>{
        const h=q.starts?84*v/q.starts:0,x=10+145*i;
        return '<rect fill="'+C[i]+'" x="'+x+'" y="'+(112-h)+'" width="123" height="'+h+'" rx="3"/>'+txt(x+61,102-h,fmt(v),'middle')+txt(x+61,137,'Цикл '+(i+1),'middle');
      }).join(''));
      $('[data-cycles]').innerHTML='<b class="fxbig">'+fmt(volume)+' уп.</b><div class="fxnote">По одной упаковке на цикл. Доли от исходной группы.</div>'+chart;
      const n=e.cohort*q.replace/100;
      $('[data-budget]').innerHTML='<b class="fxbig">'+fmt(n*q.extra/1e6)+' млн ₽</b><div class="fxnote">'+fmt(n)+' человек × '+fmt(q.extra)+' ₽</div>'+svg(146,'Замещение '+q.replace+' процентов',Array.from({length:100},(_,i)=>'<rect width="17" height="19" rx="3" x="'+(4+i%20*21.8)+'" y="'+(12+Math.floor(i/20)*25)+'" fill="'+(i<q.replace?C[3]:'#344843')+'"/>').join(''));
    }
  }
  const filled=x=>String(x).startsWith('AVAILABLE');
  function list(){
    const filtered=ts.filter(t=>{
      const full=Object.values(t.statuses).every(filled);
      return (!group||t.state===group)&&(checked==='all'||(checked==='full')===full)&&[t.name,t.nct,t.arm,t.control,t.id,t.state,t.population].join(' ').toLowerCase().includes(search.trim().toLowerCase());
    });
    $('[data-forest]').innerHTML=filtered.length?window.obsCaseForest(filtered):'';
    if(!filtered.some(t=>t.id===selected))selected=filtered[0]?.id;
    $('[data-heat]').innerHTML='<p>Выбрано '+filtered.length+' из '+ts.length+' строк. Светлые ячейки показывают извлечённые данные.</p>'+Object.entries({pfs:'PFS¹',os:'OS',orr:'ORR',pr:'PR',safety:'Безоп.'}).map(([k,label])=>{
      const cells=filtered.map((r,i)=>'<rect x="'+i*11+'" width="9" height="10" rx="1" fill="'+(filled(r.statuses[k])?C[1]:'#3e514d')+'"><title>'+esc(r.name)+' · '+(filled(r.statuses[k])?'есть данные':'не извлечено или нет оценки')+'</title></rect>').join('');
      return '<div class="fxheat"><span>'+label+'</span><svg viewBox="0 0 385 10" preserveAspectRatio="none" aria-hidden="true">'+cells+'</svg><span>'+filtered.filter(t=>filled(t.statuses[k])).length+'/'+filtered.length+'</span></div>';
    }).join('')+'<div class="fxnote">¹ Поле прогрессирования по реестру. Тип точки различается между работами. Незаполненное поле не говорит об отсутствии эффекта.</div>';
    $('[data-list]').innerHTML=filtered.length?'<table><thead><tr><th style="width:46%">Исследование</th><th style="width:35%">Группа</th><th>Чел.</th></tr></thead><tbody>'+filtered.map(t=>'<tr class="'+(t.id===selected?'fxsel':'')+'"><td><button type="button" data-trial="'+esc(t.id)+'" aria-pressed="'+(t.id===selected)+'">'+esc(t.name)+'</button></td><td>'+esc(t.state)+'</td><td>'+fmt(t.n)+'</td></tr>').join('')+'</tbody></table>':'<p>Совпадений нет. Измените запрос или сбросьте фильтры.</p>';
    entry();
  }
  function entry(){
    const t=ts.find(z=>z.id===selected);
    $('[data-entry]').innerHTML=!t?'':('<div class="fxcap">'+esc(t.id)+' · Фаза '+esc(t.phase)+' · '+esc(t.years)+'</div><h3>'+esc(t.name)+'</h3>'+
      [['Популяция · '+fmt(t.n)+' чел.',t.population],['Исследуемая группа',t.arm],['Контроль',t.control],[t.endpoint,t.result],['Общая выживаемость',t.os],['Ограничение',t.limitation]].map(([l,x])=>'<b>'+esc(l)+'</b><p>'+esc(x)+'</p>').join('')+
      source(t.source)+'<div class="fxkey">'+t.urls.map((url,i)=>link(url,'Источник '+(i+1))).join(' ')+(t.nct?link('https://clinicaltrials.gov/study/'+t.nct,t.nct):'')+'</div>');
  }
  root.addEventListener('click',ev=>{
    const b=ev.target.closest('button');if(!b||!root.contains(b))return;
    if(b.hasAttribute('data-page')){tab=+b.dataset.page;layout()}
    else if(b.hasAttribute('data-reset')){q={...init};layout();$('[data-reset]')?.focus({preventScroll:true})}
    else if(b.hasAttribute('data-trial')){
      selected=b.dataset.trial;
      root.querySelectorAll('[data-trial]').forEach(t=>{const on=t.dataset.trial===selected;t.setAttribute('aria-pressed',String(on));t.closest('tr').classList.toggle('fxsel',on)});
      entry();
      if(root.clientWidth<830)$('[data-entry]').scrollIntoView({block:'start'});
    }
  });
  root.addEventListener('input',ev=>{
    const n=ev.target;
    if(n.hasAttribute('data-search')){search=n.value;list();return}
    if(!n.dataset.k)return;
    const k=n.dataset.k;q[k]=Number(n.value);
    $('[data-value="'+k+'"]').textContent=fmt(q[k])+' '+n.dataset.unit;
    if(k==='r2'){
      const r=$('[data-k="r3"]');r.max=q.r2;q.r3=Math.min(q.r3,q.r2);r.value=q.r3;$('[data-value="r3"]').textContent=fmt(q.r3)+' %';
    }
    draw();
  });
  root.addEventListener('change',ev=>{
    if(ev.target.hasAttribute('data-state')){group=ev.target.value;list()}
    if(ev.target.hasAttribute('data-check')){checked=ev.target.value;list()}
  });
  layout();
};
