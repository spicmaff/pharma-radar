/* Pharma Radar · conditional monthly arithmetic. No dependencies, persistence or requests. */
window.prismEconomy=function prismEconomy(el){
  'use strict';
  const defs={
    LOW:{eligible:900,access:40,share:10,duration:4,price:45000,launch:7},
    BASE:{eligible:1000,access:60,share:20,duration:6,price:40000,launch:1},
    HIGH:{eligible:1200,access:80,share:25,duration:8,price:35000,launch:1}
  };
  const ids=Object.keys(defs), labels=['Низкий','Базовый','Высокий'], colors=['#9ec4ff','#dffc84','#d5b3fa'];
  const months=['Январь','Февраль','Март','Апрель','Май','Июнь','Июль','Август','Сентябрь','Октябрь','Ноябрь','Декабрь'];
  const fmt=(v,d=2)=>Number(v).toLocaleString('ru-RU',{maximumFractionDigits:d});
  const mval=v=>fmt(v/1e6,4)+' млн ₽';
  function run(x){
    const per=x.eligible*x.access/100*x.share/100/12;
    const rows=months.map((name,i)=>{
      const starts=i+1>=x.launch?per:0;
      const active=per*Math.min(x.duration,Math.max(0,i+2-x.launch));
      return {name,starts,active,old:Math.max(0,active-starts),revenue:active*x.price};
    });
    const starts=per*(13-x.launch),full=starts*x.duration;
    const packs=rows.reduce((s,r)=>s+r.active,0),carry=Math.max(0,full-packs);
    return {rows,starts,full,packs,carry,revenue:packs*x.price,courseRevenue:full*x.price};
  }
  const state=()=>Object.fromEntries(ids.map(k=>[k,{...defs[k]}]));
  const terms=()=>({low:20,high:40,advance:30});
  let input=state(),deal=terms(),current='BASE',focus=11,results={};
  const root=document.createElement('section');root.className='pec';
  root.setAttribute('aria-label','Учебная модель спроса и условий сделки');
  const $=s=>root.querySelector(s);
  const val=(key,v)=>{$('[data-v="'+key+'"]').textContent=v};
  const range=(k,name,min,max,step,unit)=>'<label class="ec-input"><span class="ec-row"><span>'+name+'</span><output data-o="'+k+'"></output></span><input type="range" min="'+min+'" max="'+max+'" step="'+step+'" data-k="'+k+'" data-unit="'+unit+'" aria-label="'+name+'"></label>';
  const kpi=(k,label)=>'<div class="ec-kpi"><b data-v="'+k+'"></b><small>'+label+'</small></div>';
  root.innerHTML='<div class="ec-row ec-head"><span class="ec-label">02 / Экономика препарата</span><span class="ec-axis">Условный пример · РФ</span></div>'+
    '<h2>Спрос и лицензионные условия</h2><div class="ec-row"><div class="ec-actions" role="group" aria-label="Сценарии первого года">'+
    ids.map((id,i)=>'<button type="button" data-scenario="'+id+'">'+labels[i]+'</button>').join('')+
    '</div><button type="button" data-reset>Восстановить базовый сценарий</button></div>'+
    '<div class="ec-kpis" aria-live="polite">'+kpi('eligible','подходящих за год')+kpi('starts','начнут лечение')+kpi('packs','упаковок в I году')+kpi('revenue','выручка I года')+'</div>'+
    '<div class="ec-grid"><div><div class="ec-row"><span class="ec-label">Помесячный спрос · упаковки</span><span class="ec-axis" data-v="mode"></span></div>'+
    '<div class="ec-key">'+labels.map((t,i)=>'<span><i></i>'+t+' <b data-v="y'+i+'"></b></span>').join('')+'</div>'+
    '<div data-chart></div><div class="ec-row ec-focus"><select data-month aria-label="Месяц для разбора">'+months.map((m,i)=>'<option value="'+i+'">'+m+'</option>').join('')+'</select><output data-v="month"></output></div>'+
    '<div class="ec-row"><span class="ec-label">Календарный эффект</span><span class="ec-note"><b data-v="full"></b> уп. на полные курсы</span></div>'+
    '<div class="ec-carry" aria-hidden="true"><i data-part="year"></i><i data-part="later"></i></div>'+
    '<div class="ec-row"><strong class="ec-lime"><span data-v="used"></span> уп. в I году</strong><strong class="ec-lilac"><span data-v="carry"></span> уп. после I года</strong></div>'+
    '<p data-v="course"></p><details><summary>Помесячный расчёт и формула</summary><div class="ec-scroll" data-table></div>'+
    '<p>При равномерном притоке число новых стартов в доступный месяц равно годовой группе × доступ × доля ÷ 12. В каждом месяце учитываются все когорты, у которых ещё идёт курс. Перенос равен объёму полных курсов за вычетом упаковок первого года.</p></details></div>'+
    '<div><div class="ec-flag">Параметры выбранного сценария</div><div class="ec-control-list">'+
    range('eligible','Подходящие пациенты',0,5000,10,'чел.')+range('access','Доступ к терапии',0,100,1,'%')+range('share','Доля назначений',0,100,1,'%')+range('duration','Длительность курса',1,24,1,'мес.')+range('price','Чистая цена упаковки',0,200000,500,'₽')+range('launch','Месяц запуска',1,12,1,'')+
    '</div><p>Параметры каждого сценария можно менять отдельно. Значения сохраняются до сброса или закрытия страницы.</p></div></div>'+
    '<div class="ec-pair ec-more"><div><div class="ec-label">Чувствительность выручки</div><h3>Чувствительность расчёта</h3><p>Один параметр меняется за раз. Разница с текущей выручкой I года, млн ₽.</p><div data-stresses></div><p data-v="sensitivity"></p></div>'+
    '<div class="ec-advanced"><div class="ec-flag">Отдельный пример · лицензия</div><h3>Порог авансового платежа</h3><div data-bounds></div>'+
    '<div class="ec-decision" aria-live="polite"><strong data-judgement></strong><p data-v="reason"></p></div>'+
    range('advance','Запрошенный аванс',0,80,1,'млн ₽')+range('low','Нижняя граница',0,80,1,'млн ₽')+range('high','Верхняя граница',0,80,1,'млн ₽')+
    '<p>Обе границы задаются вручную как условная приведённая стоимость проекта за вычетом лучшей альтернативы, до аванса. Для связи с продажами нужны затраты, график платежей, ставка и права.</p></div></div>'+
    '<div class="ec-source"><span class="ec-flag">Ограничения расчёта</span><p>Учебные сценарии, без привязки к препарату. Приток равномерный, курс фиксированный, одна упаковка в месяц. На начало года нет продолжающих лечение. Продажи равны потреблению, ограничений запаса нет. Дробные числа — ожидаемый объём. Выручка производителя не определяет прибыль или бюджет плательщика.</p>'+
    '<div class="ec-note">Источники · Pharma Radar Portrait A1, блок 02 и шкала аванса · Концепция, § 9 · economics_model_specification_ru, §§ 4, 8, 12.</div></div>';
  el.replaceChildren(root);
  function sync(){
    root.querySelectorAll('[data-scenario]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.scenario===current)));
    root.querySelectorAll('[data-k]').forEach(n=>{
      const k=n.dataset.k,v=Object.hasOwn(deal,k)?deal[k]:input[current][k];
      n.value=v;
      const label=k==='launch'?months[v-1]:fmt(v)+' '+n.dataset.unit;
      n.setAttribute('aria-valuetext',label);
      $('[data-o="'+k+'"]').textContent=label;
    });
  }
  const text=(x,y,v,anchor='start',cls='')=>'<text x="'+x+'" y="'+y+'" text-anchor="'+anchor+'" class="'+cls+'">'+v+'</text>';
  function graph(){
    const max=Math.max(1,...ids.map(k=>results[k].rows[11].active));
    const top=Math.ceil(max/2)*2,x=i=>51+i*41,y=n=>204-182*n/top;
    let s='';
    for(const v of [0,top/2,top])s+='<path d="M51 '+y(v)+'H502" stroke="#465753"/>'+text(44,y(v)+5,fmt(v),'end');
    for(const i of [0,2,4,6,8,11])s+=text(x(i),230,['янв','фев','мар','апр','май','июн','июл','авг','сен','окт','ноя','дек'][i],'middle');
    const coords=k=>results[k].rows.map((r,i)=>x(i)+','+y(r.active)).join(' ');
    s+='<polygon points="51,204 '+coords(current)+' 502,204" fill="'+colors[ids.indexOf(current)]+'" opacity=".06"/>';
    const order=ids.filter(k=>k!==current).concat(current);
    for(const k of order){
      const color=colors[ids.indexOf(k)];
      s+='<polyline data-series="'+k+'" points="'+coords(k)+'" fill="none" stroke="'+color+'" stroke-width="'+(k===current?3.6:2.2)+'" stroke-linejoin="round" opacity="'+(k===current?1:.8)+'"/>';
    }
    s+='<g data-marker pointer-events="none"></g>';
    $('[data-chart]').innerHTML='<svg class="ec-chart" viewBox="0 0 526 245" role="img" aria-label="Упаковки по месяцам для трёх сценариев">'+s+'</svg>';
    function marker(i){
      focus=i;
      const r=results[current].rows[i];
      $('[data-month]').value=i;
      val('month',fmt(r.starts)+' новых + '+fmt(r.old)+' продолжают · '+fmt(r.active)+' уп.');
      $('[data-marker]').innerHTML='<path d="M'+x(i)+' 16V204" stroke="#acbbb7" stroke-dasharray="3 4"/>'+order.map(k=>'<circle cx="'+x(i)+'" cy="'+y(results[k].rows[i].active)+'" r="'+(k===current?5:4)+'" stroke="#121919" stroke-width="1.5" fill="'+colors[ids.indexOf(k)]+'"/>').join('');
    }
    marker(focus);
    const chart=$('[data-chart] svg');
    function probe(ev){
      const rect=chart.getBoundingClientRect();
      const i=Math.min(11,Math.max(0,Math.round(((ev.clientX-rect.left)/rect.width*526-51)/41)));
      if(i!==focus)marker(i);
    }
    chart.addEventListener('pointermove',probe);
    chart.addEventListener('pointerdown',probe);
  }
  function stress(){
    const x=input[current];
    const changes=[['Цена −10%','price',x.price*.9],['Цена +10%','price',x.price*1.1],['Доля −5 п. п.','share',x.share-5],['Доля +5 п. п.','share',x.share+5],['Запуск на 1 мес. позже','launch',x.launch+1],['Курс +1 мес.','duration',x.duration+1],['Группа −10%','eligible',x.eligible*.9]];
    const rows=changes.filter(([,k,v])=>k!=='share'||(v>=0&&v<=100)).map(([n,k,v])=>[n,(run({...x,[k]:v}).revenue-results[current].revenue)/1e6]);
    const span=Math.max(...rows.map(([,v])=>Math.abs(v)))||1;
    $('[data-stresses]').innerHTML=rows.map(([name,v])=>{
      const w=Math.abs(v)*49/span;
      return '<div class="ec-stress"><span>'+name+'</span><svg aria-hidden="true" viewBox="0 0 100 18" preserveAspectRatio="none"><path d="M50 0V18" stroke="#819290"/><rect x="'+(v<0?50-w:50)+'" y="3" width="'+w+'" height="12" fill="'+(v<0?'#d5b3fa':'#dffc84')+'"/></svg><span>'+(v>0?'+':'')+fmt(v,4)+'</span></div>';
    }).join('');
    const worst=rows.reduce((a,b)=>b[1]<a[1]?b:a);
    val('sensitivity',worst[1]<0?'Наибольшее снижение в этих проверках даёт сценарий «'+worst[0]+'».':'При выбранных параметрах ни одна проверка не снижает выручку.');
  }
  function threshold(){
    const {low,high,advance}=deal,x=v=>12+v*4.7;
    const line=(a,b,color)=>'<path d="M'+x(a)+' 27H'+x(b)+'" stroke="'+color+'" stroke-width="7"/>';
    const tick=v=>'<path d="M'+x(v)+' 21V37" stroke="#f1f1ea"/>';
    $('[data-bounds]').innerHTML='<svg class="ec-chart" viewBox="0 0 400 57" role="img" aria-label="Диапазон предельного аванса от '+low+' до '+high+' млн рублей. Запрос '+advance+' млн рублей.">'+line(0,low,colors[0])+line(low,high,colors[2])+line(high,80,'#53645f')+tick(low)+tick(high)+
      '<path d="M'+x(advance)+' 14V38" stroke="#dffc84" stroke-width="2.5"/><circle cx="'+x(advance)+'" cy="27" r="5" fill="#dffc84"/>'+text(Math.max(19,Math.min(381,x(advance))),11,advance,'middle','ec-strong')+
      text(11,54,'0')+text(200,54,'Предел '+low+'–'+high+' млн ₽','middle')+text(389,54,'80','end')+'</svg>';
    const lowMargin=low-advance,highMargin=high-advance;
    $('[data-judgement]').textContent=lowMargin>0?'Аванс ниже обеих границ':highMargin<0?'Аванс выше обеих границ':lowMargin===highMargin?'Условия равноценны':lowMargin===0||highMargin===0?'Запрос на границе':'Уточнить условия лицензии';
    val('reason','Разница с альтернативой '+(lowMargin===highMargin?lowMargin:'от '+lowMargin+' до '+highMargin)+' млн ₽. '+(lowMargin<0&&highMargin>0?'Уточнение стоимости способно изменить выбор.':lowMargin>0?'Модель допускает переговоры при выполнении остальных условий.':highMargin<0?'При текущем запросе альтернатива выгоднее.':'При нулевой разнице экономического преимущества нет.'));
  }
  function update(){
    sync();
    ids.forEach((k,i)=>{results[k]=run(input[k]);val('y'+i,fmt(results[k].packs)+' уп.')});
    const b=results[current];
    val('mode',labels[ids.indexOf(current)]+(Object.keys(input[current]).some(k=>defs[current][k]!==input[current][k])?' · изменён':' · исходный'));
    val('eligible',fmt(input[current].eligible));val('starts',fmt(b.starts));val('packs',fmt(b.packs));val('revenue',mval(b.revenue));
    val('carry',fmt(b.carry));val('used',fmt(b.packs));val('full',fmt(b.full));
    $('[data-part=year]').style.width=(b.full?100*b.packs/b.full:0)+'%';
    $('[data-part=later]').style.width=(b.full?100*b.carry/b.full:0)+'%';
    val('course','За полные курсы, начатые в I году, получится '+mval(b.courseRevenue)+'. Из этой суммы '+mval(b.carry*input[current].price)+' приходится на последующие годы.');
    $('[data-table]').innerHTML='<table><thead><tr><th>Месяц</th><th>Новые</th><th>Продолжают</th><th>Уп.</th><th>Выручка, ₽</th></tr></thead><tbody>'+b.rows.map(r=>'<tr><td>'+r.name+'</td><td>'+fmt(r.starts)+'</td><td>'+fmt(r.old)+'</td><td>'+fmt(r.active)+'</td><td>'+fmt(r.revenue)+'</td></tr>').join('')+'</tbody></table>';
    graph();stress();threshold();
  }
  root.addEventListener('click',ev=>{
    const n=ev.target.closest('button');if(!n||!root.contains(n))return;
    if(n.dataset.scenario){current=n.dataset.scenario;update()}
    if(n.hasAttribute('data-reset')){input=state();deal=terms();current='BASE';focus=11;update()}
  });
  root.addEventListener('input',ev=>{
    const n=ev.target,k=n.dataset.k;if(!k)return;
    const v=Number(n.value);
    if(Object.hasOwn(deal,k)){
      deal[k]=v;
      if(k==='low')deal.high=Math.max(deal.high,v);
      if(k==='high')deal.low=Math.min(deal.low,v);
      sync();threshold();
    }else{input[current][k]=v;update()}
  });
  root.addEventListener('change',ev=>{if(ev.target.hasAttribute('data-month')){focus=Number(ev.target.value);graph()}});
  update();
};
