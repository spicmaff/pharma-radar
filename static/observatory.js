(()=>{
const full='7530b997d9aa43bbad4efa0d97693c1b',isId=i=>/^[a-f0-9]{32}$/.test(i||'');
let current=full;
const num=(v,n=2)=>v==null?'—':Number(v).toLocaleString('ru-RU',{maximumFractionDigits:n}),pct=v=>v==null?'—':num(v*100,1)+'%';
window.obsRemember=i=>{if(isId(i)){current=i;let a=document.querySelector('.axtabs a[data-area="1"]');if(a)a.href='#atlas/prism/'+i}};
window.obsHeader=(host,mode,offline)=>{
 const parts=location.hash.split('/'),k=parts[2]||'',id=isId(k)?k:current;
 if(mode==='prism'&&isId(k))current=k;
 const key=mode==='fast'?'fast/'+(['hiv','bc','gn','cases','outlook','firms','pair'].includes(k)?k:'hiv'):mode==='prism'&&['cohort','proof','deal'].includes(k)?'prism/'+k:mode;
 const sections=[
 ['Поиск',[['ask','Поиск по реестрам'],['flow','Запуск и мониторинг анализа']]],
 ['Досье',[['prism','Сопоставление препаратов','prism/'+current],['map','Карта клинических исследований'],['fast/cases','Клинические и экономические примеры'],['prism/cohort','Оценка численности когорты'],['radar','Каталог исходных досье']]],
 ['Атлас',[['fast/hiv','ВИЧ · история регистраций'],['fast/bc','Рак молочной железы · история регистраций'],['fast/gn','Грамотрицательные инфекции · история регистраций'],['fast/firms','Доли рынка и прогноз по компаниям'],['fast/outlook','Сценарии спроса до 2031 года']]],
 ['Экономика',[['prism/deal','Спрос, выручка и лицензионный аванс'],['money','Портфель и бюджетные ограничения'],['value','Ценность информации для сделки'],['entry','Выход на рынок и конкуренция']]],
 ['Контроль',[['quality','Оценка качества и полноты данных'],['fast/pair','Сопоставление FAST и полного режима'],['past','Ретроспективная оценка решений'],['people','Независимая экспертная оценка'],['test','Воспроизводимость расчётов'],['prism/proof','Происхождение показателей постера']]]
 ];
 const target=a=>a[0]==='radar'?'#radar':'#atlas/'+(a[2]||a[0]);
 const active=Math.max(0,sections.findIndex(s=>s[1].some(a=>a[0]===key)));
 const menu=host.querySelector('.axtabs');
 menu.innerHTML=sections.map(([n,items],i)=>`<a data-area="${i}" href="${target(items[0])}" ${active===i?'aria-current="page"':''}>${n}</a>`).join('');
 const head=host.querySelector('.axhead');head.querySelector(':scope > a:last-child:not(.axlogo)')?.remove();
 const catalogue=document.createElement('a');catalogue.className='obscat';catalogue.href=(offline?'http://127.0.0.1:8926/':'')+'#radar';catalogue.textContent='Каталог ↗';head.append(catalogue);
 const panel=document.createElement('div');panel.className='obsbar';
 const links=sections[active][1],trigger=links.find(a=>a[0]===key)||links[0];
 const subtitle=key==='ask'&&isId(k)?'Результаты запроса':key==='quality'&&isId(k)?'Аудит выборки':trigger[1];
 panel.innerHTML=`<details class="obsmenu"><summary>${subtitle}<span>⌄</span></summary><div>${links.map(a=>`<a href="${target(a)}" ${key===a[0]?'aria-current="page"':''}>${a[1]}</a>`).join('')}</div></details><span class="obsmeta">${key==='prism'?`<a href="#atlas/ask/${id}">Исходная выборка ↗</a>`:key==='ask'&&isId(k)?`<a href="#atlas/quality/${id}">Охват источников ↗</a>`:key.startsWith('fast/')&&['hiv','bc','gn'].includes(key.slice(5))?`<a href="#atlas/fast/firms">Стратегии компаний ↗</a>`:active===3?'<span>Условные сценарии · млн ₽</span>':'Исследовательский режим'}</span>`;
 head.after(panel);
 const details=panel.querySelector('details');details.addEventListener('keydown',ev=>{if(ev.key==='Escape'){details.open=false;details.querySelector('summary').focus()}});
 panel.querySelectorAll('a').forEach(a=>a.onclick=()=>{details.open=false});
};
document.addEventListener('click',ev=>{for(const n of document.querySelectorAll('.obsmenu[open]'))if(!n.contains(ev.target))n.open=false});
window.obsValue=(el,call)=>{
 const spec=[['low','Низкая стоимость проекта',20,-50,100],['high','Высокая стоимость проекта',40,0,150],['advance','Лицензионный аванс',30,0,100],['prior','Вероятность высокой стоимости',50,0,100],['sensitivity','Положительный сигнал при высокой стоимости',80,0,100],['specificity','Отрицательный сигнал при низкой стоимости',80,0,100],['cost','Стоимость исследования',1,0,10]];
 el.innerHTML=`<div class="obsval"><small>ЛИЦЕНЗИРОВАНИЕ　/　АНАЛИЗ НЕОПРЕДЕЛЁННОСТИ</small><h1>Ценность дополнительного исследования</h1><p>Сравнение покупки лицензии и отказа от сделки. Стоимость проекта задана до аванса, после прочих затрат. Все суммы приведены к одной дате в млн ₽. Параметры учебные.</p><div class="obsgrid"><div><div class="obscalc" role="status"></div><div class="obsbranches"></div></div><div class="obsinputs">${spec.map(([k,t,v,min,max],i)=>`<label>${t} <output></output><input type="range" data-ov="${k}" aria-label="${t}" min="${min}" max="${max}" step="${k==='cost'?.1:1}" value="${v}"></label>`).join('')}<button data-oreset>Восстановить исходные параметры</button></div></div><details><summary>Методика и ограничения</summary><p>Модель M20 рассматривает два состояния проекта и два исхода одного исследования. Базовый результат равен максимуму из нуля и ожидаемой стоимости за вычетом аванса. EVPI — верхняя граница прироста при полном устранении неопределённости. EVSI — ожидаемый прирост при пересмотре выбора по результату конкретного исследования. Из EVSI вычитается стоимость исследования.</p><p>Вероятности сигнала заданы пользователем. Задержка запуска, повторные исследования и изменение условий сделки не учтены. Для принятия решения нужны обоснованные денежные потоки, вероятности и экспертная проверка.</p><a href="https://pubmed.ncbi.nlm.nih.gov/32540231/" target="_blank" rel="noopener">Методы оценки EVSI · Value in Health ↗</a></details></div>`;
 const $=s=>el.querySelector(s),inputs=[...el.querySelectorAll('[data-ov]')];let serial=0,timer;
 function update(){
 const data={};inputs.forEach((v,i)=>{data[v.dataset.ov]=+v.value;v.parentElement.querySelector('output').value=num(v.value)+(i>=3&&i<=5?'%':'')});
 let seq=++serial;clearTimeout(timer);
 if(data.low>data.high){$('.obscalc').textContent='Нижняя граница превышает верхнюю. Измените параметры.';$('.obsbranches').innerHTML='';return}
 timer=setTimeout(async()=>{try{
 let d=await call('obs/value',data);if(seq!==serial||!el.isConnected)return;
 let max=Math.max(d.evpi,data.cost,1);
 $('.obscalc').innerHTML=`<small>ОЖИДАЕМЫЙ ЧИСТЫЙ ЭФФЕКТ ИССЛЕДОВАНИЯ</small><strong data-enbs>${d.enbs>0?'+':''}${num(d.enbs)} млн ₽</strong><b>${d.enbs>0?'Ожидаемый выигрыш превышает затраты':d.enbs<0?'Затраты превышают ожидаемый выигрыш':'Ожидаемый выигрыш равен затратам'}</b>${[['Полная информация · EVPI',d.evpi,'#c7abff'],['Результат исследования · EVSI',d.evsi,'#dbfc86'],['Затраты на исследование',data.cost,'#96b9fa']].map(([t,v,c])=>`<div class="obsline">${t}<b>${num(v)}</b><svg viewBox="0 0 480 8"><path d="M0 4H480" stroke="#30413b" stroke-width="7"/><path d="M0 4H${v/max*480}" stroke="${c}" stroke-width="7"/></svg></div>`).join('')}`;
 $('.obsbranches').innerHTML=`<h3>Условия пересмотра сделки</h3><p>До исследования · ${d.action.toLowerCase()}. Ожидаемая стоимость до аванса · ${num(d.expected)} млн ₽. ${d.threshold==null?'':'Порог вероятности высокой стоимости · '+pct(d.threshold)+'.'}</p>${d.branches.map((v,i)=>`<div><small>${i?'ПОЛОЖИТЕЛЬНЫЙ':'ОТРИЦАТЕЛЬНЫЙ'} СИГНАЛ　/　${pct(v.prob)}</small><b>${v.action}</b><p>${v.net==null?'При этих параметрах исход невозможен.':'Вероятность высокой стоимости после сигнала · '+pct(v.post)+'. Ожидаемый результат сделки · '+num(v.net)+' млн ₽.'}</p></div>`).join('')}`
 }catch(err){if(seq===serial){$('.obscalc').textContent=err.message;$('.obsbranches').innerHTML=''}}},85)
 }
 inputs.forEach(x=>x.oninput=update);$('[data-oreset]').onclick=()=>{inputs.forEach((x,i)=>x.value=spec[i][2]);update()};update()
}
})();
