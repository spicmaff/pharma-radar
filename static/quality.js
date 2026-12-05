(()=>{
'use strict';
const e=v=>String(v??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const n=v=>v==null?'—':Number(v).toLocaleString('ru-RU',{maximumFractionDigits:1}),pct=v=>v==null?'—':n(v*100)+'%',link=(url,title)=>/^https:\/\//.test(url)?`<a href="${e(url)}" target="_blank" rel="noopener noreferrer">${e(title)} ↗</a>`:e(title);
const countries={RU:'Россия',EU:'ЕС-27',JP:'Япония',CN:'Китай',US:'США'},types={antibody:'Вероятное антитело',molecule:'Молекула',cell:'Клеточный продукт',mixed:'Смешанный',unknown:'Тип не определён'},events={trial_first:'Первое размещение',trial_update:'Обновление',trial_results:'Публикация результатов',regulatory:'Решение FDA'};
const names=['Идентификация','Клиника','Регистрация','Права','Производство','Рынок РФ','Конкуренты','Экономика'],verdict={request_expert:'На экспертизу',shortlist_for_review:'К обсуждению',defer_route:'Отложить',defer_pending_expert:'Проверить замечания',defer_route_under_scenario:'Отложить в сценарии'};
function download(file,data,type='application/json'){let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([data],{type}));a.download=file;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)}
function stat(value,title,sub){return `<article><span>${e(title)}</span><strong>${e(value)}</strong><small>${e(sub)}</small></article>`}
function bar(k,m,cl=''){return `<progress class="${cl}" max="${m||1}" value="${k||0}"></progress>`}
function history(d){
 let h=d.history,b=h.baseline;
 return `<div class="vstats">${stat(h.matched+' из '+h.scored,'Совпадения с компаниями','95% интервал Уилсона · '+h.ci95.map(pct).join(' – '))}${stat(h.scored+' из '+h.eligible,'Случаи с ответом',h.abstained+' без ответа · исключено '+h.excluded)}${stat(b.matched+' из '+b.n,'Если всегда продолжать','Те же случаи с ответом')}</div>
 <div class="vflex"><h2>Сигнал и последующее действие</h2><span>● совпало　<span class="vbad">◆ расходится</span>　<span class="vblue">○ нет ответа</span></span></div>
 <p>${e(h.rule)} На графике указаны даты первоначальной разметки журнала. Откройте строку, чтобы сверить источники.</p>
 <div class="vtime">${h.rows.map((r,i)=>`<details><summary><b>${e(r.asset)}</b><span>${e(r.actor)}</span><svg viewBox="0 0 360 20" preserveAspectRatio="none" aria-hidden="true"><path d="M0 10H360" stroke="#344340"/><path d="M0 10H${Math.round(Math.log1p(r.lag_days)/Math.log1p(h.lag.max_days)*350)}" stroke="${r.matched==null?'#9bbffc':r.matched?'#dffc84':'#ff9879'}" stroke-width="4"/></svg><span>${r.lag_days} дн.</span><b class="${r.matched==null?'vblue':r.matched?'vgood':'vbad'}">${r.matched==null?'○':r.matched?'●':'◆'}</b></summary><div>${link(r.source,r.cutoff+' · результат')} → ${link(r.url,r.date+' · компания')}<p>${e(r.note)} Правило — ${r.prediction==null?'без ответа':r.prediction===1?'продолжить':'свернуть'}. Действие — ${r.outcome===1?'продолжение':'сворачивание'}.</p></div></details>`).join('')}</div>
 <p>Дни от публичного результата до сообщения компании, логарифмическая шкала. Медиана ${n(h.lag.median_days)} дня. Внутреннее решение могло быть принято раньше.</p>
 <div class="vnote">Совпало ${h.matched} из ${h.eligible} допустимых случаев с учётом пропусков. Расхождение — ${e(h.examples.errors.join(', '))}. Преимущество перед ориентиром не доказано (парный тест, p = ${String(b.exact_p_two_sided??'—').replace('.',',')}). Это ретроспектива правила III фазы. Точность всей системы и способность опережать рынок пока не установлены.</div>
 <h2>Полнота сведений в досье</h2><div class="vfields">${d.inventory.map(f=>`<div>${e(f.label)}<b>${f.count} / ${d.rows.length}</b>${bar(f.count,d.rows.length,'ice')}</div>`).join('')}</div>
 <p>Наличие поля в архивном срезе. Независимая проверка решений людьми — ${d.panel.paired} пар из ${d.panel.total} в сохранённой панели. ${d.panel.paired?'':'Согласие с экспертами вычислить нельзя.'}</p>`
}
function game(g){
 return `<h2>Устойчивость решения к действиям конкурента</h2><p>Учебный стресс-тест · замените баллы своей оценки. Ноль соответствует отказу в исходном примере. Отрицательные значения означают потери.</p>
 <form id="vgame"><div class="vscroll"><table><thead><tr><th>Маршрут</th>${g.responses.map(s=>'<th>'+e(s)+'</th>').join('')}<th>Худший исход</th><th>Макс. упущенная выгода</th></tr></thead><tbody>${g.rows.map((r,i)=>`<tr><th>${e(r.strategy)}</th>${g.payoffs[i].map((v,j)=>`<td><input type="number" aria-label="${e(r.strategy+' '+g.responses[j])}" value="${v}" step="any" required></td>`).join('')}<td>${n(r.worst)}</td><td>${bar(r.max_regret,Math.max(...g.rows.map(x=>x.max_regret)),'ice')} ${n(r.max_regret)}</td></tr>`).join('')}</tbody></table></div>
 <button class="vprimary">Пересчитать</button> <button type="button" data-reset>Сбросить</button></form>
 <div class="vstats">${stat(g.minimax.join(', '),'Минимум упущенной выгоды','Потеря относительно лучшего ответа ≤ '+n(g.best_regret))}${stat(g.maximin.join(', '),'Лучший из худших исходов','Нижняя граница · '+n(g.guaranteed))}${stat(g.changes+' / '+g.sensitivity.length,'Смена лидера','При изменении одного балла на ±'+g.delta)}</div>
 <h2>Равновесие в игре с нулевой суммой</h2><p>${e(g.assumption)}</p>${g.equilibrium.player.map((v,i)=>`<div class="vweight">${e(g.strategies[i])} ${bar(v,1)} <b>${pct(v)}</b></div>`).join('')}<p>Значение игры · ${n(g.equilibrium.value)} балла. Модель не обучалась на поведении конкурентов и не утверждает маршрут конкретного лекарства.</p>`
}
function launch(){
 const end=new Date(new Date().toLocaleString('en-US',{timeZone:'Europe/Moscow'}));let iso=d=>[d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
 return `<form id="vperiod"><div><h2>Первые сигналы · фазы I и II</h2><p>США, Япония и Китай · площадки ClinicalTrials.gov. Приоритет для чтения, без прогноза успеха.</p></div><label>С <input aria-label="Начало" type="date" id="vfrom" required value="${iso(new Date(+end-29*86400000))}"></label><label>По <input aria-label="Конец" type="date" id="vto" max="${iso(end)}" required value="${iso(end)}"></label><button class="vprimary">Собрать выпуск ↗</button></form>`
}
function coverage(x){
 return `<a class="vqjump" href="#atlas/ask/${x.id}">Решения и досье каждого продукта →</a><h2>${e(x.params?.start)} — ${e(x.params?.end)}</h2>
 <div class="vstats">${stat(x.items.length,'Записи в выпуске','Пара исследование / тип или заявка')}${stat(new Set(x.items.map(a=>a.nct).filter(Boolean)).size,'Различных NCT','Включая исследования нескольких продуктов')}${stat(x.items.filter(a=>a.event==='trial_results').length,'Записи с результатами','Знак эффекта не оценён')}</div>
 <div class="vfields">${(x.coverage||[]).map(c=>`<div><h3>${countries[c.country]}</h3>Результаты <b>${n(c.results_loaded)} / ${n(c.results_total)}</b>${bar(c.results_loaded,c.results_total)}Обновления <b>${n(c.updates_loaded)} / ${n(c.total)}</b>${bar(c.updates_loaded,c.total,'ice')}</div>`).join('')}</div>
 ${x.peer_counts?`<div class="vnote">Для ${x.peer_counts.with_peers} записей есть другие исследования с общим названием показания, фазой и предполагаемым типом продукта. Исключены совпадающие спонсоры и названия вмешательств, события с более поздней датой. Эти связи не доказывают структурное сходство или одинаковый эффект.</div>`:''}
 <p>Числитель — загруженные записи до отбора, знаменатель — найденные. Страны пересекаются. Тип не распознан у ${n(x.unknown_count)} записей из сетевой выборки. Данные национальных реестров Японии и Китая неполны.</p>
 <details><summary>Ограничения и контрольная сумма выпуска</summary>${(x.notes||[]).map(t=>'<p>'+e(t)+'</p>').join('')}<code>${e(x.watch_hash||x.id)}</code></details>`
}
function rowname(a){return a.products?.length?a.products.join(' / '):a.name}
function table(rows,arch){
 return `<div class="vscroll"><table><thead><tr><th>Продукт или исследование</th><th>Фаза · дата</th><th>${arch?'Источники · факты':'Тип · страны'}</th><th>${arch?'Готовность по 8 разделам':'Событие'}</th><th>Следующий шаг</th></tr></thead><tbody>${rows.map(({a,i})=>`<tr><td><button data-row="${i}">${e(rowname(a))}</button><small>${e(a.nct||a.source)} · ${e(a.status||'—')}</small></td><td>${e(a.phase||'—')}<small>${e(a.date)}</small></td><td>${arch?n(a.sources)+' · '+n(a.facts):e(types[a.modality||a.kind]||a.kind)+' · '+e(a.countries.join(', '))}</td><td>${arch?`<div class="vmarks">${a.routes[0].states.map((s,k)=>`<i title="${names[k]} · ${e(s)}" class="s${e(s)}"></i>`).join('')}</div>`:e(events[a.event]||a.event)}</td><td>${arch?e(verdict[a.routes[0].decision]):e(a.route||a.reason)}</td></tr>`).join('')}</tbody></table></div>`
}
function peers(a,buttons=true){
 if(!a.comparators)return '';
 let z=a.size_reference;
 return `<h3>Сопоставимые исследования · ${a.comparators.length}</h3><p>${e(a.sponsor)} · ${e(a.conditions?.join(' / '))} · Число участников — ${n(a.enrollment)} (${a.basis==='ACTUAL'?'факт':a.basis==='ESTIMATED'?'план':'нет сведений'}).</p>
 ${a.comparators.map(c=>`<div class="vroute">${link('https://clinicaltrials.gov/study/'+c.nct,c.nct)} · ${e(c.name)} · ${e(c.shared.join(', '))} ${buttons?`<button data-paper="${e(c.nct)}">Статьи по этой записи</button>`:''}</div>`).join('')}
 <p>${z?`По ${z.n} другим протоколам с фактической численностью медиана — ${n(z.median)}, диапазон — ${n(z.low)}–${n(z.high)}. Это описание выборки, без оценки эффекта.`:'Менее пяти протоколов с фактической численностью. Диапазон не рассчитывается.'}</p>`
}
function detail(a,i,arch,d){
 const u=a.nct?'https://clinicaltrials.gov/study/'+a.nct:a.url;
 return `<div class="vflex"><div class="qcap">${e(types[a.modality||a.kind])} · ${e(a.phase||'—')} · ${e(a.date)}</div><button data-close>Закрыть ×</button></div><h2>${e(rowname(a))}</h2><p>${e(a.title||a.name)} · ${link(u,a.nct||a.source)}</p>
 ${arch?`<p>${e(a.conditions?.join(' · '))} · ${e(a.countries?.join(' / '))}</p><a href="#asset/${encodeURIComponent(a.id)}">Полное досье →</a>
 <h3>Проверка маршрутов в России</h3>${a.routes.map((r,k)=>`<div class="vroute"><b>${e(d.labels[r.route])}</b><span>${e(verdict[r.decision])}</span><button data-graph="${k}">Граф и метрики →</button></div>`).join('')}<div id="vgraph"></div>`:`<p>${e(a.reason)} ${e(a.route)}</p>${peers(a)}${a.asset_id?`<a href="#asset/${encodeURIComponent(a.asset_id)}">Архивное досье →</a>`:'<p>Нет привязанного архивного досье. Права, производство и применимость для РФ остаются открытыми вопросами.</p>'}`}
 ${a.nct?`<button data-paper="${e(a.nct)}">Найти статьи по NCT ↗</button><div id="vpub"></div>`:''}
 ${arch?`<h3>Контекст других исследований</h3><p>Совпадают указанное заболевание и предполагаемый тип вмешательства. Различие названий не доказывает различие действующих веществ. Свойства препаратов между исследованиями не переносятся.</p>${a.peers.map(z=>`<div class="vroute">${e(z.name)} · ${z.same_phase?'та же фаза':'другая фаза'} ${link('https://clinicaltrials.gov/study/'+z.nct,z.nct)} <button data-paper="${e(z.nct)}">Статьи</button></div>`).join('')||'Нет подходящей пары.'}${a.reference?.interval?`<p>Среди сопоставимых записей с той же фазой у ${a.reference.k} из ${a.reference.n} есть дата результатов. Интервал Уилсона ${a.reference.interval.map(pct).join(' – ')}. Это частота публикации в выборке.</p>`:'<p>Недостаточно независимых наблюдений для интервальной оценки.</p>'}`:''}`
}
function graph(y){
 const g=y.graph,ms=Object.entries(g.metrics);
 return `<div class="vnote">${g.nodes.length} узлов · ${g.edges.length} связей · ${g.flags.length} замечаний · ${g.faults.length} разрывов доказательств. Наличие связи не означает подтверждение вывода.</div><div class="vflow"><b>Источники<br>${y.sources.length}</b><svg viewBox="0 0 500 208" preserveAspectRatio="none">${ms.map(([k,z],i)=>`<path d="M0 104C90 104 100 ${13+i*26} 200 ${13+i*26}H300C400 ${13+i*26} 410 104 500 104" fill="none" stroke="${z.values.state==='supported'?'#dffc84':'#82a4b6'}" opacity=".68" stroke-width="${Math.min(9,1+z.values.evidence_ids.length)}"/>`).join('')} </svg><div>${ms.map(([k,z],i)=>`<div class="${z.values.state==='supported'?'vgood':''}">${names[i]} · ${z.values.evidence_ids.length}</div>`).join('')}</div><b>Проверка<br>${ms.length} разделов</b></div><p>Толщина линии зависит от числа ссылок на доказательства. Тонкая линия с нулём — раздел проверен без подтверждения.</p>
 ${ms.map(([k,z],i)=>`<details><summary>${names[i]} · ${e(z.values.state)} · ${e(z.values.question)}</summary><pre>${e(JSON.stringify(z.values,null,2))}</pre></details>`).join('')}<button data-savegraph>Скачать граф с метриками</button>`
}
const qualityTabs=[['head','Оркестр и ChatGPT'],['companies','Решения фармкомпаний'],['archive','Сравнить досье'],['early','Ранние сигналы'],['game','Стресс-тест стратегий']];
const counts=(a,b)=>a==null||b==null?'Нет оценки':`${n(a)} из ${n(b)}`;
function seconds(value){
 if(!Number.isFinite(value))return 'Нет замера';
 if(value>0&&value<.001)return n(value*1e6)+' мкс';
 if(value>0&&value<1)return n(value*1000)+' мс';
 return n(value)+' с';
}
function qualityStatus(value){
 const labels={complete:'Завершено',completed:'Завершено',partial:'Есть часть результатов',pending:'Ожидается результат',missing:'Нет результата',invalid:'Запись не прошла проверку',unavailable:'Замер недоступен',blocked:'Запуск недоступен',not_run:'Запуск отсутствует',ok:'Завершено'};
 return labels[value]||value||'Ожидается результат';
}
function tokenMethod(kind){
 const labels={provider_usage:'Счётчик модели',measured_usage:'Счётчик локальной модели',no_llm_calls:'Без вызовов модели',not_exposed:'Нет счётчика модели',model_usage:'Счётчик модели',no_model:'Запуск без обращения к модели',no_model_calls:'Запуск без обращения к модели',estimate:'Оценка',estimated:'Оценка',unavailable:'Нет счётчика модели',visible_text:'Токенизация видимого текста',local_tokenizer:'Токенизатор локальной модели'};
 return labels[kind]||kind||'Нет счётчика модели';
}
function compareMetric(value,note,tinyNote,tinyValue){
 const regular=tinyValue?`<span class="vwide">${e(value)}</span><span class="vtiny">${e(tinyValue)}</span>`:e(value);
 const context=tinyNote?`<span class="vwide">${e(note)}</span><span class="vtiny">${e(tinyNote)}</span>`:e(note);
 return `<b>${regular}</b>${note?`<small>${context}</small>`:''}`;
}
function tokenMetric(t={}){
 const visible=t.visible_input!=null&&t.visible_output!=null;
 const view=visible?`${n(t.visible_input)} вход / ${n(t.visible_output)} выход`:'';
 const encoding=t.encoding?' · '+t.encoding:'';
 const kind=tokenMethod(t.kind);
 const model=t.model_total!=null?`${n(t.model_total)} · ${kind}`:'Нет счётчика модели';
 let result;
 if(visible){
  const shortModel=t.model_total!=null?`модель ${n(t.model_total)}`:'счётчик н/д';
  result=compareMetric(view,'Видимый текст'+encoding+' · '+model,'Видимый вход/выход'+encoding+' · '+shortModel,`${n(t.visible_input)} / ${n(t.visible_output)}`);
 }else if(t.model_total!=null)result=compareMetric(n(t.model_total),kind);
 else result=compareMetric('Нет счётчика модели','Видимый текст пока не подсчитан');
 if(t.compact_visible_output!=null)result+=`<small>Компактный JSON · ${e(n(t.compact_visible_output))} на выходе</small>`;
 return result;
}
function compareTable(systems,showForm=false){
 const rows=[
  ['Время на задание',s=>{const t=s.timing||{};return compareMetric(seconds(t.median_s),[t.n!=null?`Медиана по ${n(t.n)} замерам`:'',timeTotal(t)].filter(Boolean).join(' · '),t.n!=null?`Медиана · ${n(t.n)} зам.`:'')}],
  ['Токены',s=>tokenMetric(s.tokens)],
  ['Качество ответа',s=>{const q=s.quality||{},strict=q.strict_correct??q.initial_correct,grade=q.correct!=null&&q.total>0;return compareMetric(counts(q.correct,q.total),grade?`Факт и источник · ${pct(q.correct/q.total)}${showForm&&strict!=null?' · форма эталона '+counts(strict,q.total):''}`:'Проверки на общих заданиях',grade?'Факт и источник':'')}],
  ['Покрытие заданий',s=>compareMetric(counts(s.tasks_completed,s.tasks_total),qualityStatus(s.status))]
 ];
 return `<div class="vcompare"><table><caption class="vblind">Сравнение по одинаковым заданиям</caption><thead><tr><th scope="col">Показатель</th>${systems.map(s=>`<th scope="col">${e(s.label)}</th>`).join('')}</tr></thead><tbody>${rows.map(([label,render])=>`<tr><th scope="row">${e(label)}</th>${systems.map(s=>`<td>${render(s)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function proofLinks(sources){
 return (sources||[]).map(s=>`<li>${link(s.url,s.title||s.url)}</li>`).join('');
}
function noteList(items){
 return (items||[]).length?`<ul class="vqlist">${items.map(t=>`<li>${e(t)}</li>`).join('')}</ul>`:'';
}
function systemDetails(s){
 const q=s.quality||{},t=s.tokens||{},axes=q.by_axis||[];
 const data=[['Содержательный зачёт',counts(q.correct,q.total)],['Совпадение с формой эталона',counts(q.strict_correct??q.initial_correct,q.total)],['Исходное правило разбора путей',counts(q.initial_correct,q.total)],['Верные значения',counts(q.value_correct,q.total)],['Верные ссылки на поля источника',counts(q.source_correct,q.total)],['Буквальное совпадение',counts(q.literal_correct,q.total)],['Подтверждённое отсутствие',q.confirmed_absence],['Необоснованное воздержание',q.explicit_unjustified_abstention],['Пропущенные поля',q.missing],['Время замера',timeTotal(s.timing||{})||null],['Границы замера времени',s.timing?.scope],['Способ учёта токенов',tokenMethod(t.kind)],['Токены модели · вход / выход',t.model_input!=null&&t.model_output!=null?`${n(t.model_input)} / ${n(t.model_output)}`:'Нет счётчика модели'],['Видимый текст',t.visible_input!=null&&t.visible_output!=null?`${n(t.visible_input)} / ${n(t.visible_output)} · ${t.encoding||'кодировка не указана'}`:'Счёт отсутствует'],['Границы учёта токенов',t.scope]];
 return `<section class="vanswer"><h4>${e(s.label)}</h4><p>${e([qualityStatus(s.status),s.profile].filter(Boolean).join(' · '))}</p>${keyValues(data)}${axes.length?`<h4>По критериям качества</h4>${keyValues(axes.map(a=>[a.label,counts(a.correct,a.total)]))}`:''}</section>`;
}
function timeTotal(t){
 if(t.total_s==null)return '';
 const labels={batch_elapsed:'весь пакет',sum_request_intervals:'сумма интервалов',incomplete:'неполный замер'};
 return `${seconds(t.total_s)} · ${labels[t.total_kind]||'всего'}`;
}
function checkValue(value){
 if(value===undefined)return 'Значение отсутствует в протоколе';
 if(value===null)return 'Пустое значение';
 if(typeof value==='boolean')return value?'Да':'Нет';
 return typeof value==='string'?value:JSON.stringify(value);
}
function answerCheck(c){
 const status=c.passed===true?'Пройдено':c.passed===false?'Ошибка':'Без оценки';
 const color=c.passed===true?'vgood':c.passed===false?'vbad':'vblue';
 const reason=c.missing?'Ответ на это поле отсутствует':c.confirmed_absence?'Отсутствие значения подтверждено эталоном':c.explicit_unjustified_abstention?'Необоснованное воздержание':'';
 const fields=[['Получено',checkValue(c.actual_value)],['Эталон',checkValue(c.expected_value)],['Источник ответа',checkValue(c.actual_source)],['Допустимые поля источника',(c.accepted_sources||[]).join(' / ')||null],['Значение верно',checkValue(c.value_ok)],['Источник верен',checkValue(c.source_ok)]];
 return `<details class="vcase vcriterion"><summary><span class="${color}">${status}</span> ${e(c.label)}</summary><div class="vcasebody">${keyValues(fields)}${reason?`<p>${e(reason)}</p>`:''}</div></details>`;
}
function answerCard(a,label){
 const checks=a.checks||[];
 return `<section class="vanswer"><h4>${e(label)}</h4><p>${e(counts(a.correct,a.total))} проверок · ${e(seconds(a.seconds))}${a.timed_repeat?' · отдельный повтор':''}</p>${a.timing_note?`<p>${e(a.timing_note)}${a.primary_seconds_interval?.length===2?' Первый ответ: '+e(a.primary_seconds_interval.map(seconds).join(' — '))+'.':''}</p>`:''}${a.strict_correct!=null||a.initial_correct!=null?`<p>Совпадение с формой эталона · ${e(counts(a.strict_correct??a.initial_correct,a.total))}.</p>`:''}${checks.map(answerCheck).join('')}${a.display!=null?`<details class="vcase"><summary>Полный ответ</summary><div class="vcasebody"><pre>${e(typeof a.display==='string'?a.display:JSON.stringify(a.display,null,2))}</pre>${a.captured_at?`<small>Получен ${e(a.captured_at)}</small>`:''}</div></details>`:'<p>Ответ отсутствует.</p>'}</section>`;
}
function taskPair(p,systems){
 const sides=['radar','chatgpt'];
 const answers=p.answers||[];
 const count=sides.filter(id=>answers.some(a=>a.system===id&&a.display!=null&&a.display!=='')).length;
 const sources=[...(p.sources||[])];
 if(p.source_url&&!sources.some(s=>s.url===p.source_url))sources.unshift({url:p.source_url,title:p.source_url});
 return `<details class="vcase"><summary><b>${e(p.title||p.id)}</b><span>${n(count)} из 2 ответов</span></summary><div class="vcasebody"><details class="vcase"><summary>Задание и фрагмент протокола</summary><div class="vcasebody"><pre>${e(p.prompt||'Текст задания отсутствует.')}</pre>${p.prompt_sha256?`<small>SHA-256 · ${e(p.prompt_sha256)}</small>`:''}</div></details>${sources.length?`<h4>Источники задания</h4><ul class="vqlist">${proofLinks(sources)}</ul>`:''}<div class="vanswergrid">${sides.map(id=>{const label=systems.find(s=>s.id===id)?.label||id;const a=answers.find(ans=>ans.system===id);return a?answerCard(a,label):`<section class="vanswer"><h4>${e(label)}</h4><p>Ответ отсутствует.</p></section>`}).join('')}</div></div></details>`;
}
function pairCount(pairs){
 return pairs.filter(p=>p.paired===true||(p.paired==null&&['radar','chatgpt'].every(id=>(p.answers||[]).some(a=>a.system===id&&a.display!=null&&a.display!=='')))).length;
}
function iterationView(iteration){
 if(!iteration)return '';
 const groups=(iteration.groups||[]).filter(g=>['retest','holdout'].includes(g.id)&&pairCount(g.pairs||[])>0);
 if(!groups.length)return '';
 const active=groups.find(g=>g.id==='holdout')?.id||groups[0].id;
 const name=g=>g.id==='holdout'?'Новые контрольные задания':'Повтор исходных заданий';
 const buttons=groups.map(g=>{
  const sides=['radar','chatgpt'].map(id=>(g.results||[]).find(s=>s.id===id)||{id});
  return `<button type="button" data-igroup="${e(g.id)}" aria-pressed="${g.id===active}" aria-controls="vi-${e(g.id)}"><strong><span class="vwide">${e(name(g))}</span><span class="vtiny">${g.id==='holdout'?'Контроль':'Повтор'}</span> · ${n(pairCount(g.pairs))}</strong><span class="vwide">${sides.map(s=>`${s.id==='radar'?'Radar':'ChatGPT'} ${e(counts(s.quality?.correct,s.quality?.total))}`).join(' · ')}</span><span class="vtiny">${sides.map(s=>`${s.id==='radar'?'Radar':'ChatGPT'} ${n(s.quality?.correct)}/${n(s.quality?.total)}`).join(' · ')}</span></button>`;
 }).join('');
 const panels=groups.map(g=>{
  const systems=g.results||[],sides=['radar','chatgpt'].map(id=>systems.find(s=>s.id===id)).filter(Boolean);
  return `<article data-iteration="${e(g.id)}" id="vi-${e(g.id)}" ${g.id===active?'':'hidden'} aria-label="${e(name(g))}">${compareTable(sides)}<details class="vcase"><summary>Условия, источники и ответы · ${e(name(g))}</summary><div class="vcasebody">${noteList([iteration.description,g.description,g.protocol,g.pair_definition].filter(Boolean))}<div class="vanswergrid">${sides.map(systemDetails).join('')}</div>${g.pairs.map(p=>taskPair(p,systems)).join('')}${noteList(g.takeaways)}${noteList(g.limits)}${g.sources?.length?`<ul class="vqlist">${proofLinks(g.sources)}</ul>`:''}</div></details></article>`;
 }).join('');
 return `<section class="viteration"><div class="vflex"><h2><span class="vwide">Сравнение выпуска v5.4</span><span class="vtiny">Выпуск v5.4</span></h2><button class="vtextbutton" type="button" data-qbaseline aria-label="К исходному сравнению"><span class="vlinklong">К исходному сравнению ↓</span><span class="vlinkshort">Исходный ↓</span></button></div><p class="vmeasurekind">Один фрагмент ClinicalTrials.gov на пару.</p><div class="vigroups" role="group" aria-label="Выбор набора заданий">${buttons}</div>${panels}${iteration.limits?.length?`<details class="vcase"><summary>Границы проверки обновления</summary><div class="vcasebody">${noteList(iteration.limits)}</div></details>`:''}</section>`;
}
function searchAudit(available){
 const archived=(id,label)=>available.includes(id)?`<a href="#atlas/ask/${id}">${e(label)} →</a>`:'';

 return `<section class="vcompany" aria-labelledby="audit-heading"><button data-mode="head">← Оркестр и ChatGPT</button><h2 id="audit-heading">Аудит поиска и досье</h2>
 <p>Проверка 4 декабря 2026 года охватывает исходный вопрос о раке мочевого пузыря, контрольные запросы по РМЖ и меланоме, передачу сведений между этапами и двенадцать критериев портфельного решения.</p>
 <div class="vstats">${stat('0 из 6 787','Исходный поиск','Совпадения среди загруженных региональных записей. Одно исследование могло встретиться в нескольких странах.')}${stat('1 249 из 1 249','Архив по РМЖ','Досье с незаполненными числовыми шкалами решений.')}${stat('79 из 1 249','Данные по опорному протоколу','Карточки хотя бы с одним прямо документированным критерием по правилам аудита.')}</div>
 <h3>Как воспроизвести поиск</h3><p>В исходном запросе фраза «в том числе клеточные» включила фильтр «только клеточные». Реестр загружался по странам, после чего система искала одну английскую формулировку. Новый поиск отправляет распознанное показание в ClinicalTrials.gov до ограничения страниц, затем проверяет локализацию, цель исследования и запрошенный тип продукта. Контрольные примеры различают опухоли мочевого пузыря и верхних мочевых путей, а также малые молекулы и антитела. В NCT07492628 клеточный продукт записан под кодом EB-DT-NK-UC101. Реестр указывает фазу I и статус набора, но авторы называют протокол примером. Фактическое проведение требует независимого подтверждения. В опубликованном систематическом обзоре авторы по этой же причине исключили запись из числа программ. Отдельных результатов для рака мочевого пузыря в этой записи нет. Для сравнения, в более длинном окне есть другой протокол клеточной терапии, NCT05768347, с описанием у Национального института рака США. В тезисах группы Moffitt для этого номера сообщается о девяти участниках, завершивших терапию.</p>
 <p>${archived('c03cd37e1fea4fa4a810d99d7ee48c20','Запрос о мочевом пузыре и его повтор')} ${link('https://clinicaltrials.gov/study/NCT07492628','Запись NCT07492628')} · ${link('https://doi.org/10.3389/fimmu.2026.1941701','Проверка записи в систематическом обзоре')} · ${link('https://www.cancer.gov/research/participate/clinical-trials-search/v?id=NCI-2023-02379','NCI · NCT05768347')} · ${link('https://jitc.bmj.com/content/13/Suppl_3/A1559.full.pdf','Тезисы Moffitt · JITC')}</p>
 <h3>Что получает каждый этап</h3><p>В досье передаются вопрос, показание, страны, даты, тип продукта и номера исходных протоколов. Для вывода о конкретной когорте проверяется, к какой группе относятся результаты. Поиск статей использует номера исследований, названия продукта и показание. Он сохраняет источник, дату среза и ограничения выдачи. Публикации по более широкой популяции требуют отдельной проверки подгруппы.</p>
 <p>В контрольном примере EV-302 сравнивал комбинацию энфортумаба ведотина и пембролизумаба с химиотерапией у пациентов с распространённой уротелиальной карциномой. В разборе KEYNOTE-361 сохранён отрицательный результат по заранее заданному критерию. Для проверки открываются публикации и связанные исследования.</p>
 <p>${link('https://pubmed.ncbi.nlm.nih.gov/38446675/','EV-302')}  ${link('https://pubmed.ncbi.nlm.nih.gov/34051178/','KEYNOTE-361')}  ${link('https://meshb.nlm.nih.gov/record/ui?ui=D001749','Словарь MeSH')}  ${link('https://doi.org/10.1186/s13643-020-01542-z','Описание поиска по PRISMA-S')}</p>
 <h3>Что означают числа на карточке</h3><p>Индекс протокола учитывает наличие первичной конечной точки, рандомизации, сравнения, численных результатов, сравнительного анализа и описания безопасности. В архиве у олапариба он равен 100/100, у имлунестранта — 90/100. Из шести и семи показанных публикаций с опорным исследованием прямо связаны соответственно одна и три. Эффект, доверительный интервал и число серьёзных нежелательных явлений сохраняются со своими группами и единицами.</p>
 <p>Для двенадцати портфельных критериев требуется обоснованный перевод в общую шкалу. В этом выпуске он отсутствовал по всем 1 249 позициям. Досье теперь показывает, какие критерии подкреплены источниками, где есть только контекст и каких данных не хватает. Восемь стратегий и проверочные действия эксперта доступны внутри карточки.</p>
 <p>${archived('7842222464d6415fa5db33d1916e0e90','Проверить олапариб и имлунестрант в архивном выпуске')}</p>
 <h3>На чём работает сервис</h3><p>На локальном сервере модули Python запрашивают источники, сопоставляют группы и рассчитывают правила отбора. Локальная Qwen3-4B через node-llama-cpp может уточнить текст запроса или порядок разделов. Для новых запросов записываются этап, исход вызова, длительность и измеренные токены. Для старых запросов журнал работы модели отсутствует. Веб-ChatGPT участвовал в отдельном сравнительном эксперименте.</p>
 <p>Сравнение с веб-ChatGPT охватывает шесть заданий с заранее заданными записями ClinicalTrials.gov. В версии v5.5 ответы на них воспроизвелись дословно. На четырёх исходных заданиях обе стороны получили 19/20, на двух контрольных — 10/10 у Radar и 9/10 у веб-ChatGPT. Сопоставление с действиями компаний ретроспективно. Для открытого поиска и решений о вложениях отдельная сравнительная точность пока не установлена.</p>
 <p><button data-mode="head">Сравнение с ChatGPT</button> <button data-mode="companies">Решения фармкомпаний</button></p></section>`;
}

function reviewedComparison(report, item) {
 const criteriaLabels = {full:'Выполнено',partial:'Частично',unconfirmed:'Не подтверждено'};
 const categories = [...new Set(report.cases.map(c => c.category))];
 const options = categories.map(category => `<optgroup label="${e(category)}">${report.cases
  .filter(c => c.category === category)
  .map(c => `<option value="${e(c.id)}"${c.id===item.id?' selected':''}>${e(c.title)}</option>`).join('')}</optgroup>`).join('');
 const score = item.score;
 const date = new Date(report.reviewed_at).toLocaleDateString('ru-RU',{timeZone:'Europe/Moscow'});
 const sources = item.sources.map(s => link(s.url,s.label)).join(' ');
 const details = item.criteria.map(c => `<li><b class="qrmark ${e(c.status)}">${e(criteriaLabels[c.status])}</b><div>${e(c.criterion)}<p>${e(c.reason)}</p></div></li>`).join('');
 const dossier = item.archive_available ? `<a href="#atlas/ask/${e(item.query_id)}">Открыть сохранённый выпуск →</a>` : '';
 return `<section class="qreview" aria-labelledby="quality-question">
 <div class="qrtoolbar"><label for="quality-case">Вопрос для сравнения<select id="quality-case">${options}</select></label><span>Сохранённые ответы · ${e(date)} · ${e(report.mode)}</span></div>
 <h2 id="quality-question">${e(item.title)}</h2><p class="qrtakeaway">${e(item.takeaway)}</p>
 <div class="qrlaunch"><a class="qredit" data-quality-edit href="#atlas/ask/review/${e(item.id)}">Открыть вопрос в поиске →</a></div>
 <div class="qranswers"><article data-quality-answer="radar"><h3>Ответ PHARMA RADAR</h3><p>${e(item.answer)}</p></article>
 <article data-quality-answer="reference"><h3>Независимый ответ ChatGPT</h3><p>${e(item.reference)}</p></article></div>
 <div class="qrsources"><b>Первоисточники</b>${sources}</div>
 <div class="qractions">${dossier}</div>
 <details class="qrmore"><summary>Исходный вопрос исследования</summary><p>${e(item.question)}</p></details>
 <details class="qrmore"><summary>Проверка ответа и досье по критериям</summary>
 <p>Выполнено полностью — ${score.full}, частично — ${score.partial}, без подтверждения — ${score.unconfirmed}.</p><ul>${details}</ul></details>
 <footer>Проверка на ${report.cases.length} известных вопросах. Ответы PHARMA RADAR взяты из сборки <code>${e(report.revision.slice(0,8))}</code>. Независимые ответы подготовлены до изучения результатов системы.
 <div><a href="#atlas/quality/benchmarks">Архив сравнений v5.4 →</a> <a href="#atlas/quality/audit">Аудит поиска и досье →</a></div></footer></section>`;
}

function headComparison(d){
 const h=d.head_to_head;
 if(!h)return '<p class="vnote">Для этого среза ещё нет результатов сравнения оркестра и ChatGPT.</p>';
 const systems=h.results||[],pairs=h.pairs||[];
 const sides=[['radar','Оркестр'],['chatgpt','ChatGPT']].map(([id,label])=>systems.find(s=>s.id===id)||{id,label});
 const local=systems.find(s=>s.id==='local');
 const paired=pairCount(pairs);
 return `<section class="vcomparison">${iterationView(h.iteration)}<h2 id="vbaseline" tabindex="-1">Исходное сравнение</h2>${compareTable(sides,true)}<p class="vpaircount"><b>${e(counts(paired,pairs.length))} заданий с двумя ответами.</b> ${paired?'': 'Для оценки преимущества требуются ответы обеих сторон.'} ${e(h.as_of?'Срез '+h.as_of+'.':'')}</p>
 <details class="vcase"><summary><b>Условия исходного сравнения и критерии качества</b></summary><div class="vcasebody">${h.protocol?`<p>${e(h.protocol)}</p>`:''}${h.pair_definition?`<p>${e(h.pair_definition)}</p>`:''}<div class="vanswergrid">${sides.map(systemDetails).join('')}</div>${noteList(h.takeaways)}${noteList(h.limits)}${h.sources?.length?`<h4>Источники методики</h4><ul class="vqlist">${proofLinks(h.sources)}</ul>`:''}</div></details>
 <h3>Задания и ответы исходного сравнения</h3>${pairs.length?pairs.map(p=>taskPair(p,systems)).join(''):'<p>Парные задания для этого среза отсутствуют.</p>'}
 ${local?`<details class="vcase vlocal"><summary><b>Локальная модель · ${e(local.label)}</b><span>${e(counts(local.tasks_completed,local.tasks_total))} заданий</span></summary><div class="vcasebody">${compareTable([local],true)}${systemDetails(local)}${pairs.map(p=>{const a=(p.answers||[]).find(ans=>ans.system==='local');return a?`<details class="vcase"><summary>${e(p.title||p.id)}</summary><div class="vcasebody">${answerCard(a,local.label)}</div></details>`:''}).join('')}</div></details>`:''}</section>`;
}
function caseType(value){
 const labels={supplement_submission:'Подача дополнения к заявке',program_discontinuation:'Прекращение программы',nda_submission:'Подача регистрационной заявки',co_development_commercialization_agreement:'Соглашение о совместной разработке и коммерциализации',definitive_acquisition_agreement:'Соглашение о приобретении компании',voluntary_withdrawal_request:'Запрос добровольного отзыва',withdrawal_process_started:'Начало процедуры отзыва'};
 return labels[value]||value;
}
function caseEconomics(x){
 if(!x)return '';
 const fields=[['Объект сделки',x.scope],['При подписании',x.upfront_usd],['При продолжении',x.continuation_if_not_opt_out_usd],['Предельные выплаты по продажам',x.commercial_milestones_cap_usd],['Предельная общая сумма',x.headline_potential_cap_usd],['Денежное возмещение за акцию',x.cash_per_share_usd],['Цена акционерного капитала',x.equity_value_usd],['За вычетом оценённых денежных средств',x.value_net_estimated_cash_usd]];
 return `<h4>Экономические условия</h4>${keyValues(fields.filter(([,v])=>v!=null).map(([k,v])=>[k,typeof v==='number'?`${n(v)} ${x.currency||'USD'}`:v]))}${x.detail?`<p>${e(x.detail)}</p>`:''}`;
}
function companyJournal(c){
 const j=c.source_journal||{},check=c.controls?.deep_case_validation||{},count=c.controls?.leakage?.counts||{};
 return `<details class="vcase"><summary><b>Проверка дат, намерений и источников журнала</b></summary><div class="vcasebody">${keyValues([['Журнал',j.name],['Зафиксированное до среза намерение совершить тот же шаг',count.explicit],['Объявлен более широкий план',count.broader],['Намерение зависело от условия',count.conditional],['Исторические случаи в подробных досье',check.historical_examples],['Досье за пределами выборки',check.outside_sample],['Добавлено к историческому знаменателю',check.scoring_contribution],['Проверка подробных досье',check.valid==null?null:check.valid?'Пройдена':'Есть расхождения']])}${j.scope?`<p>${e(j.scope)}</p>`:''}</div></details>`;
}
function companyDeep(cases){
 if(!cases.length)return '';
 return `<h3>Подробные досье по действиям компаний</h3>${cases.map(c=>`<details class="vcase vdeep"><summary><b>${e(c.asset)}</b> · ${e(c.company)} <span>${e(classification(c.classification))}</span></summary><div class="vcasebody">
 ${keyValues([['Показание',c.indication],['Территория',c.territory],['Дата отсечки',c.cutoff],['Предшествующий сигнал',c.prior_signal],['Публичное действие',c.public_action],['Дата действия',c.action_date],['Основание датировки',c.basis_of_action_date],['Публичное сообщение',c.public_report_date],['Дата в исходной разметке',c.baseline_label_date],['Тип действия',caseType(c.action_type)],['Вывод модели',c.model_view],['Разбор расхождения или совпадения',c.interpretation]])}
 ${caseEconomics(c.economics)}${c.timeline?.length?`<details class="vcase"><summary>Хронология случая</summary><div class="vcasebody">${keyValues(c.timeline.map(s=>[s.date,s.event]))}</div></details>`:''}
 ${c.sources?.length?`<h4>Источники досье</h4><ul class="vqlist">${c.sources.map(s=>`<li>${link(s.url,s.title||s.url)} ${e(s.date||'')}</li>`).join('')}</ul>`:''}<p>Исторический знаменатель рассчитан отдельно по журналу решений.</p></div></details>`).join('')}`;
}
function keyValues(rows){
 return `<dl class="vkeys">${rows.map(([key,value])=>`<div><dt>${e(key)}</dt><dd>${e(value??'Нет данных')}</dd></div>`).join('')}</dl>`;
}
function direction(value){
 if(value===1||value==='continue')return 'Продолжить';
 if(value===-1||value==='stop')return 'Свернуть';
 return 'Без ответа';
}
function classification(value){
 const labels={match:'Совпадение',matched:'Совпадение',mismatch:'Ошибка',mismatched:'Ошибка',error:'Ошибка',abstained:'Воздержание',abstain:'Воздержание',excluded:'Исключён',not_eligible:'Исключён',not_scored:'Без оценки',unscored:'Вне оценки'};
 return labels[value]||value||'Без оценки';
}
function ciText(interval){
 return interval?.length===2&&interval.every(Number.isFinite)?interval.map(pct).join(' — '):'Мало данных';
}
function methodStats(m){
 if(!m)return '<p>Оценка отсутствует.</p>';
 return keyValues([['Допустимые случаи',counts(m.eligible,m.total)],['Покрытие',counts(m.scored,m.eligible)+(m.coverage!=null?' · '+pct(m.coverage):'')],['Совпадения',counts(m.matched,m.scored)+(m.agreement!=null?' · '+pct(m.agreement):'')],['95% интервал согласия',ciText(m.ci95)],['Расхождения',m.mismatched],['Воздержания',m.abstained]])+(m.matrix?`<details class="vcase"><summary>По направлению действия</summary><div class="vcasebody">${['continue','stop'].map(k=>`<h4>Компания · ${e(direction(k))}</h4>${keyValues([['Ответ «продолжить»',m.matrix[k]?.continue],['Ответ «свернуть»',m.matrix[k]?.stop],['Воздержание',m.matrix[k]?.abstain]])}`).join('')}</div></details>`:'');
}
function pairedStats(p){
 if(!p)return '';
 return keyValues([['Случаи с двумя ответами',p.scored],['Совпало только правило',p.wins],['Совпал только ориентир',p.losses],['Одинаковый результат',p.ties],['Разность долей',p.delta==null?'Без оценки':pct(p.delta)],['95% интервал разности',ciText(p.ci95)],['Парный точный тест, p',p.exact_p_two_sided==null?'Без оценки':String(p.exact_p_two_sided).replace('.',',')]]);
}
function companyRow(r){
 const strict=r.strict||{},replay=r.policy_replay||{},u=r.urls||{},pre=r.preannouncement||{};
 const cls=classification(strict.classification),color=cls==='Ошибка'?'vbad':cls==='Совпадение'?'vgood':'vblue';
 const endpoints=(r.endpoints||[]).map(v=>v===1?'достигнута':v===0?'не достигнута':'без оценки').join(' / ');
 const links=[['Публичный сигнал',u.signal],['Документ о действии',u.action],['Подтверждение даты объявления',u.public_confirmation]].filter(x=>x[1]);
 return `<details class="vcase vcompanyrow" data-outcome="${e(strict.classification||'unscored')}"><summary><b>${e(r.asset)}</b> · ${e(r.company)} <span class="${color}">${e(cls)}</span></summary><div class="vcasebody"><h4>Сигнал → публичное действие</h4>
 ${keyValues([['Изучаемая точка',r.endpoint],['Результаты по порядку точек',endpoints||null],['Сигнал доступен',r.evidence_date],['Отсечка расчёта',r.cutoff],['Действие компании',r.public_action||direction(r.outcome)],['Дата действия',r.action_date||r.action_date_range?.join(' — ')||'Не установлена'],['Публичное подтверждение',r.action_public_date],['Дата в источнике разметки',r.journal_date],['Дата внутреннего решения',r.internal_decision_date||'Неизвестна'],['Тип действия',r.action_type],['Территория',r.territory?.split(' / ').map(t=>countries[t]||({CA:'Канада'})[t]||t).join(' / ')],['Показание',r.indication]])}
 ${links.length?`<ul class="vqlist">${links.map(([title,url])=>`<li>${link(url,title)}</li>`).join('')}</ul>`:''}
 <div class="vanswergrid"><section class="vanswer"><h4>Правило по публичному сигналу</h4>${keyValues([['Решение',direction(strict.prediction)],['Результат',cls],['Ориентир','Всегда продолжать']])}</section>
 <section class="vanswer"><h4>Повторный расчёт политики</h4>${keyValues([['Решение',direction(replay.prediction)],['Результат',classification(replay.classification)],['Основание',replay.reason],['Архив до события',replay.as_of_archive_admitted==null?null:replay.as_of_archive_admitted?'Допущен':'Отсутствует']])}</section></div>
 ${r.exclusion?.length?`<p>Причина исключения из оценки · ${e(r.exclusion.map(code=>({label_not_later:'действие опубликовано не позднее сигнала',source_overlap:'документы сигнала и действия совпадают'})[code]||code).join(', '))}</p>`:''}${pre.note?`<p>Предыдущее объявление · ${e(pre.note)} ${pre.url?link(pre.url,pre.date||'Источник'):''}</p>`:''}</div></details>`;
}
function companyControls(c){
 const sections=[['По типу действия',c.by_action_type],['По компании',c.by_company],['Проверки чувствительности',c.sensitivity]];
 return sections.filter(([,rows])=>rows?.length).map(([title,rows])=>`<details class="vcase"><summary><b>${e(title)}</b></summary><div class="vcasebody">${rows.map(r=>`<section class="vsubgroup"><h4>${e(r.name||r.title||r.id)}</h4>${keyValues([['Правило · совпало',counts(r.strict?.matched,r.strict?.scored)],['Ориентир · совпало',counts(r.baseline?.matched,r.baseline?.scored)],['Правило · без ответа',r.strict?.abstained]])}</section>`).join('')}</div></details>`).join('');
}
function companyComparison(d){
 const c=d.company_comparison;
 const old='<button type="button" class="vhistorylink" data-mode="history">История решений →</button>';
 if(!c)return '<p class="vnote">Для этого среза подробный расчёт по компаниям отсутствует.</p>'+old;
 const summary=c.summary||{},methods=summary.methods||summary,strict=methods.strict_reconstruction||{},baseline=methods.always_continue_same_cases||{},p=summary.paired||{},rows=c.rows||[];
 const archived=summary.archived_pre_event_predictions;
 return `<section class="vcompany"><h2>Публичные сигналы и решения фармкомпаний</h2><div class="vstats">${stat(counts(strict.matched,strict.scored),'Совпадения с действиями','Реконструкция по публичным данным')}${stat(counts(strict.scored,strict.eligible),'Случаи с ответом',`Расхождения: ${n(strict.mismatched)} · воздержания: ${n(strict.abstained)}`)}${stat(counts(baseline.matched,baseline.scored),'Если всегда продолжать','На тех же случаях с ответом')}</div>${old}
 ${typeof archived==='number'?`<p>Архивных прогнозов, записанных до объявления, — ${e(n(archived))}.</p>`:''}
 <details class="vcase"><summary><b>Методы, знаменатели и парное сравнение</b></summary><div class="vcasebody"><div class="vcompanygrid">${[['Строгая реконструкция',strict],['Всегда продолжать · те же случаи',baseline],['Всегда продолжать · все допустимые',methods.always_continue_all],['Повторный расчёт политики',methods.policy_replay]].map(([label,m])=>`<section class="vcompanycard"><h4>${e(label)}</h4>${methodStats(m)}</section>`).join('')}</div><h4>Правило и ориентир на одних случаях</h4>${pairedStats(p)}</div></details>
 <div class="vflex"><h3>Случаи · ${n(rows.length)}</h3><label>Результат правила <select id="vcompanyfilter"><option value="">Все</option><option value="match">Совпадение</option><option value="mismatch">Ошибка</option><option value="abstain">Воздержание</option><option value="unscored">Вне оценки</option></select></label></div>${rows.map(companyRow).join('')}${companyControls(c.controls||{})}${companyJournal(c)}${companyDeep(c.deep_cases||[])}${c.limitations?.length?`<details class="vcase"><summary><b>Ограничения исторического сравнения</b></summary><div class="vcasebody">${noteList(c.limitations)}</div></details>`:''}</section>`;
}
window.mountQuality=async(el,call)=>{
 let d,x,sel,mode,rows,selected,Y,display=[],version=0;
 const target=location.hash.split('/')[2]||'', id=/^[a-f0-9]{32}$/i.test(target)?target:'', $=s=>el.querySelector(s);
 el.innerHTML='<div class="vq"><div class="vqhead"><h1>Качество решений</h1><nav id="vnav" aria-label="Разделы проверки качества"></nav></div><div id="verr" role="alert"></div><div id="vp" tabindex="-1">Проверяю источники и маршруты…</div></div>';
 const panel=$('#vp'),error=t=>{if($('#verr'))$('#verr').textContent=t};
 function grid(){
  let term=$('#vsearch').value.toLowerCase(),filter=$('#vfilter').value;
  display=rows.map((a,i)=>({a,i})).filter(({a})=>(!term||[a.name,a.nct,a.title,...(a.products||[]),...(a.conditions||[])].join(' ').toLowerCase().includes(term))&&(!filter||a.kind===filter||a.modality===filter||a.event===filter||filter==='peers'&&(a.peers?.length||a.comparators?.length)||filter==='stop'&&['TERMINATED','WITHDRAWN','SUSPENDED'].includes(a.status)));
  $('#vcount').textContent=display.length+' / '+rows.length;$('#vtable').innerHTML=table(display,mode==='archive')
 }
 let boardLoading;
 async function show(m,slug){
  mode=m;const requested=++version;error('');
  $('#vnav').innerHTML=qualityTabs.map(([k,t])=>`<button aria-pressed="${m===k||(m==='history'&&k==='companies')||(['audit','benchmarks'].includes(m)&&k==='head')}" aria-controls="vp" data-mode="${k}">${t}</button>`).join('');
  if(m==='head'||m==='audit'){
   panel.textContent='Открываю сохранённые ответы…';
   const report=await call('quality/examples',{});
   if(requested!==version||!el.isConnected||!panel.isConnected)return;
   if(m==='audit'){panel.innerHTML=searchAudit(report.available_audits||[]);return}
   const fallback=report.cases.find(c=>c.id==='economic_e01_trodelvy_vials_75kg_4c')||report.cases[0];
   const item=slug?report.cases.find(c=>c.id===slug):fallback;
   if(!item){panel.innerHTML='<p>Такого вопроса в сравнении нет.</p><a href="#atlas/quality">Открыть список вопросов</a>';return}
   function displayCase(selected){
    panel.innerHTML=reviewedComparison(report,selected);
    const picker=$('#quality-case');
    picker.onchange=()=>{
     const next=report.cases.find(c=>c.id===picker.value);
     if(!next)return;
     window.history.pushState(null,'','#atlas/quality/'+next.id);
     displayCase(next);
     $('#quality-case').focus({preventScroll:true});
    };
   }
   displayCase(item);
   return
  }
  if(!d){
   panel.textContent='Открываю сохранённые данные…';
   try{d=await (boardLoading||=call('quality/board',{}))}catch(err){boardLoading=null;throw err}
   if(requested!==version||!el.isConnected)return
  }
  if(m==='benchmarks'){panel.innerHTML='<a href="#atlas/quality">← Оркестр и ChatGPT</a><p class="vmeasurekind">Архив завершённых парных проверок · выпуск v5.4</p>'+headComparison(d);return}
  if(m==='companies'){
   panel.innerHTML=companyComparison(d);const filter=$('#vcompanyfilter');
   if(filter)filter.onchange=()=>panel.querySelectorAll('.vcompanyrow').forEach(row=>{row.hidden=!!filter.value&&row.dataset.outcome!==filter.value});
   return
  }
  if(m==='history'){panel.innerHTML='<button data-mode="companies">← Решения фармкомпаний</button>'+history(d);return}
  if(m==='game'){panel.innerHTML=game(d.game);return}
  let arch=m==='archive';rows=arch?d.rows:x?.items||[];
  let review=d.rows.flatMap(a=>a.routes);
  panel.innerHTML=(arch?`<div class="vstats">${stat(d.rows.length,'Локальные досье','Единица сравнения — карточка исследования')}${stat(review.length,'Проверок маршрутов','4 маршрута × '+d.rows.length+' досье')}${stat(review.filter(r=>r.decision==='request_expert').length,'Нужна экспертиза','Без дополнительных сценарных допущений')}</div><p>В таблице показана лицензия с импортом. Откройте строку для всех четырёх вариантов. Зелёная ячейка — есть подтверждение для этого контекста, серая — вопрос открыт. Источники считаются по уникальным хешам. Факты — допущенные записи и проверенные наблюдения.</p>`:launch()+(x?coverage(x):'<p>Каждый запуск сохраняет датированный выпуск для последующей проверки. Успешность раннего отбора можно оценить после появления исходов, включая неудачи.</p>'))+
  (rows.length?`<div class="vtools"><input id="vsearch" type="search" placeholder="Название, NCT или показание" aria-label="Поиск по досье"><select id="vfilter" aria-label="Отбор"><option value="">Все записи</option>${Object.entries({...types,...(arch?{}:events),peers:'Есть сравнения',stop:'Остановка'}).map(([k,t])=>`<option value="${k}">${t}</option>`).join('')}</select><b id="vcount"></b><button data-save>JSON</button><button data-report>Скачать досье ↓</button></div><section id="vdetail" hidden></section><div id="vtable"></div>`:'');
  if(rows.length){$('#vsearch').oninput=grid;$('#vfilter').onchange=grid;grid()}
 }
 function report(){
  const arch=mode==='archive';
  let doc=`<!doctype html><html lang="ru"><meta charset="utf-8"><title>Pharma Radar · сравнительное досье</title><style>body{font:15px/1.5 Arial;color:#17363d;max-width:1240px;margin:4% auto;padding:15px}article,tr{break-inside:avoid}article{border-top:1px solid #acbcc0;padding:12px 0}h1{font-size:38px}h2{font-size:22px}table{border-collapse:collapse;width:100%}td,th{padding:8px;border-bottom:1px solid #b4cac7;text-align:left}button{background:none;border:none;text-align:left;font-weight:bold}small{display:block}a{color:#007361}code{overflow-wrap:anywhere}progress{width:100%}summary{font-weight:bold}.vstats,.vfields{display:flex;gap:18px}.vfields div,.vstats article{flex:1}strong{display:block;font-size:24px}</style><h1>Сравнительное досье · Pharma Radar</h1><p>${e(arch?d.at:x.created)} · ${display.length} из ${rows.length} записей. Составные вмешательства и повторяющиеся исследования не являются отдельными доказательствами эффекта. Итоговое решение принимает эксперт.</p>${arch?'<p>Проверка локальных карточек. Дата относится к обновлению записи. Отсутствие подтверждения не означает отрицательный эффект.</p>':coverage(x)}${table(display,arch)}${display.map(({a})=>`<article><h2>${e(rowname(a))}</h2>${link(a.nct?'https://clinicaltrials.gov/study/'+a.nct:a.url,a.nct||a.source)} · ${e(a.date)} · ${e(a.phase)} · ${e(a.status)}<p>${e(a.title||a.name)} · ${e(a.countries?.join(', '))}</p>${arch?a.routes.map(r=>`<p><b>${e(d.labels[r.route])} · ${e(verdict[r.decision])}</b><br>Открытые вопросы — ${r.unresolved.map(k=>names[d.domains.indexOf(k)]).join(', ')||'нет'}<br><code>${e(r.hash)}</code></p>`).join(''):`<p>${e(a.reason)} ${e(a.route)} Права, применимость для России и доступность производства требуют отдельной проверки.</p>${peers(a,false)}`}</article>`).join('')}</html>`;
  download('Radar-'+(arch?'archive':x.id)+'.html',doc,'text/html;charset=utf-8')
 }
 el.onclick=async ev=>{
  const b=ev.target.closest('button');if(!b)return;const t=b.dataset;
  try{
   if(t.igroup){
    el.querySelectorAll('[data-igroup]').forEach(x=>x.setAttribute('aria-pressed',String(x.dataset.igroup===t.igroup)));
    el.querySelectorAll('[data-iteration]').forEach(x=>{x.hidden=x.dataset.iteration!==t.igroup});
   }
   if(t.qbaseline!=null){const heading=$('#vbaseline');heading.focus({preventScroll:true});heading.scrollIntoView({block:'start'})}
   if(t.mode){
    const targetMode=t.mode, fragment=targetMode==='head'?'':targetMode==='early'&&x?.id?x.id:targetMode;
    const hash='#atlas/quality'+(fragment?'/'+fragment:'');
    if(location.hash!==hash)window.history.pushState(null,'',hash);
    const fromNav=!!b.closest('#vnav');await show(targetMode);
    (fromNav?$('#vnav [aria-pressed="true"]'):panel)?.focus({preventScroll:true});
   }
   if(t.reset!=null)await show('game');
   if(t.row!=null){version++;selected=rows[+t.row];let box=$('#vdetail');box.hidden=false;box.innerHTML=detail(selected,+t.row,mode==='archive',d);box.scrollIntoView({block:'start'})}
   if(t.close!=null){version++;$('#vdetail').hidden=true}
   if(t.graph!=null){const v=++version;let box=$('#vgraph');box.innerHTML='Сверяю граф…';let z=await call('quality/graph',{asset:selected.id,route:selected.routes[+t.graph].route});if(v===version){Y=z;box.innerHTML=graph(z)}}
   if(t.savegraph!=null)download('graph-'+selected.id+'.json',JSON.stringify(Y,null,2));
   if(t.paper){const v=++version,box=$('#vpub');box.scrollIntoView({block:'center'});box.textContent='Ищу публикации…';let z=await call('quality/papers',{nct:t.paper,cutoff:mode==='early'?x.params?.end:null});if(v===version)box.innerHTML=`<h3>${e(z.provider)} · ${e(z.nct)}</h3>${z.papers.map(p=>`<p>${link(p.url,p.title)} · ${e(p.date)}</p>`).join('')||(z.status==='unavailable'?'Поиск временно недоступен':'Нет подтверждённых совпадений')}<p>${e(z.notes.join(' '))}</p>`}
   if(t.save!=null)download('Radar-comparison.json',JSON.stringify({at:mode==='archive'?d.at:x.created,params:mode==='archive'?null:x.params,domains:d.domains,records:display.map(r=>r.a)},null,2));
   if(t.report!=null)report()
  }catch(er){error(er.message)}
 };
 el.onsubmit=async ev=>{
  ev.preventDefault();const f=ev.target;error('');
  try{
   if(f.id==='vperiod'){
    if($('#vfrom').value>$('#vto').value)throw Error('Проверьте даты периода.');
    f.querySelector('button').disabled=true;
    const result=await call('ask/submit',{question:'Найди исследования I и II фазы в США, Японии и Китае за период '+$('#vfrom').value+' — '+$('#vto').value,preset:'early'});
    if(el.isConnected)location.hash='atlas/quality/'+result.id
   }
   if(f.id==='vgame'){
    let v=[...f.querySelectorAll('input')].map(a=>Number(a.value));let y=await call('quality/game',{payoffs:Array.from({length:5},(_,i)=>v.slice(i*3,i*3+3))});
    if(f.isConnected)panel.innerHTML=game(y)
   }
  }catch(er){error(er.message);f.querySelector('button').disabled=false}
 };
 try{
  if(id){
   panel.textContent='Загружаю фазы и проверяю охват…';
   for(let j=0;j<100&&el.isConnected;j++){
    x=await call('ask/read',{id});if(x.state==='done')break;if(x.state==='error')throw Error(x.summary);
    await new Promise(r=>setTimeout(r,1200))
   }
   if(x?.state!=='done')throw Error('Выпуск ещё не готов. Обновите страницу позднее.');
   if(!x.items)throw Error('Для сравнения откройте выпуск поиска.')
  }
  if(el.isConnected)await show(id?'early':['history','audit','benchmarks'].includes(target)||qualityTabs.some(([key])=>key===target)?target:'head', /^(clinical|regulatory|economic)_/.test(target)?target:undefined)
 }catch(er){panel.textContent='';error(er.message)}
};
})();
