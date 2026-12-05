/* Pharma Radar | FAST, календарный спрос и условные денежные потоки.
   Все денежные значения в RUB, кроме отдельного примера portfolio (млн RUB).
   Работа без сети, хранилищ и зависимостей. */
(function(root){
  'use strict';
  const freeze = Object.freeze;
  const version = 'fast-ru-1.0.0';
  const sources = freeze({
    demand:'economics_model_specification_ru(1).md · §§ 2.1, 4.1–4.3, 12',
    finance:'economics_model_specification_ru(1).md · §§ 8.1–8.2, 9',
    portfolio:'economics_model_specification_ru(1).md · § 10.4',
    inputs:'economics_sources_and_inputs_ru(1).md · §§ 6–7',
    metrics:'Pharma_Decision_Metrics_Registry_RU(1).xlsx · Реестр_метрик_35, строки 16, 33, 35–36 и Правила_и_ветвление, строка 11',
    framework:'Pharma_Decision_Models_Framework_RU(1).xlsx · Зависимости_и_правила, строка 22 и Архитектура_FAST_DEEP, строки 12–17'
  });
  const labels = freeze({
    eligible:'Подходящие решения о начале лечения за год', access:'Доля с доступом',
    share:'Доля продукта среди имеющих доступ', launch:'Месяц запуска с начала первого года',
    duration:'Длительность курса, мес.', packsPerMonth:'Упаковки за месяц курса',
    price:'Чистая цена за упаковку, ₽', maxStarts:'Предел новых начал в месяц',
    unitCost:'Переменные затраты на упаковку, ₽', upfront:'Стартовые вложения, ₽',
    fixed:'Фиксированные расходы в месяц с запуска, ₽', annualRate:'Годовая реальная ставка',
    horizon:'Горизонт в месяцах',royalty:'Доля роялти от чистой выручки'
  });
  const scenarios = freeze({
    LOW:freeze({label:'Низкий спрос',eligible:900,access:.4,share:.1,launch:7,duration:4,packsPerMonth:1,price:45000}),
    BASE:freeze({label:'Базовый спрос',eligible:1000,access:.6,share:.2,launch:1,duration:6,packsPerMonth:1,price:40000}),
    HIGH:freeze({label:'Высокий спрос',eligible:1200,access:.8,share:.25,launch:1,duration:8,packsPerMonth:1,price:35000})
  });
  const assumptions = freeze([
    'Учебный сценарий из § 12. Данные конкретного препарата и компании не использованы.',
    'Равномерный приток новых решений. В начале первого года нет продолжающих лечение. Дробные числа отражают средний объём.',
    'Начало курса и первая упаковка приходятся на один месяц. Продолжительность постоянна. Продажи совпадают с потреблением, запасов нет.',
    'Чистая цена постоянна. Выручка показана в рублях, год цен в примере не указан. Прибыль и коммерческий допуск из выручки не следуют.'
  ]);
  const requests = freeze([
    'Маркетинг · подтвердить популяцию, доступ, долю и конкурентное окружение на дату оценки.',
    'Коммерческий отдел · подтвердить чистую цену и условия договора.',
    'Производство · подтвердить свободную мощность, себестоимость и сроки поставок.',
    'Финансы · подтвердить бюджет, инвестиции и ставку дисконтирования.',
    'Юристы и регуляторный отдел · подтвердить права и допустимую дату запуска.'
  ]);
  const finite=Number.isFinite, missing=v=>v===null||v===undefined||v==='';
  function check(key,v,min=0,max=Number.MAX_SAFE_INTEGER,integer=false){
    if(!finite(v)||v<min||v>max||(integer&&!Number.isInteger(v))) throw new RangeError((labels[key]||key)+' — недопустимое значение');
    return v;
  }
  const shape={
    eligible:[0,1e10], access:[0,1], share:[0,1], launch:[1,1200,true], duration:[1,1200,true],
    packsPerMonth:[Number.MIN_VALUE,1e6],price:[0,1e12],maxStarts:[0,1e10]
  };
  function opts(id,overrides){
    if(!Object.hasOwn(scenarios,id)) throw new RangeError('Неизвестный сценарий');
    if(!overrides||typeof overrides!=='object'||Array.isArray(overrides)) throw new TypeError('Нужен объект параметров');
    const inputs={...scenarios[id]};
    for(const [k,v] of Object.entries(overrides)){
      if(k==='label'&&v===inputs.label)continue;
      if(!Object.hasOwn(shape,k))throw new RangeError('Неизвестный параметр '+k);
      inputs[k]=missing(v)?null:check(k,v,...shape[k]);
    }
    return inputs;
  }
  function month(x,m,n){
    const elapsed=x.launch==null?null:Math.max(0,m-x.launch+1);
    const starts=elapsed===0?0:elapsed==null?null:n;
    const active=elapsed===0?0:elapsed==null||n==null||x.duration==null?null:n*Math.min(x.duration,elapsed);
    const packs=active==null||x.packsPerMonth==null?null:active*x.packsPerMonth;
    return {month:m,starts,active,packs,revenue:packs==null||x.price==null?null:packs*x.price};
  }
  function run(id='BASE',overrides={}){
    const x=opts(id,overrides);
    const unavailable=Object.keys(x).filter(k=>missing(x[k]));
    const tam=x.eligible, sam=tam==null||x.access==null?null:tam*x.access;
    const somFull=sam==null||x.share==null?null:sam*x.share;
    const n=somFull==null||x.maxStarts===null?null:Math.min(somFull/12,x.maxStarts??Infinity);
    const months=Array.from({length:12},(_,i)=>month(x,i+1,n));
    const total=k=>months.every(r=>r[k]!=null)?months.reduce((s,r)=>s+r[k],0):null;
    const som=total('starts'), packs=total('packs'), revenue=total('revenue');
    const coursePacks=som==null||x.duration==null||x.packsPerMonth==null?null:som*x.duration*x.packsPerMonth;
    const carry=coursePacks==null||packs==null?null:Math.max(0,coursePacks-packs);
    const changed=Object.keys(x).filter(k=>x[k]!==scenarios[id][k]);
    return {id,label:x.label,version,inputs:x,tam,sam,somFull,som,packs,carry,coursePacks,revenue,
      courseRevenue:coursePacks==null||x.price==null?null:coursePacks*x.price,
      months,monthlyStarts:n,status:unavailable.length?'unresolved':'illustrative',missing:unavailable,
      missingLabels:unavailable.map(k=>labels[k]),changed,assumptions,source:sources.demand,
      approval:false,requests};
  }
  function compare(byId={}){
    for(const id of Object.keys(byId)) if(!Object.hasOwn(scenarios,id))throw new RangeError('Неизвестный сценарий');
    return Object.keys(scenarios).map(id=>run(id,byId[id]));
  }
  function sensitivity(id='BASE',overrides={}){
    const ref=run(id,overrides), x=ref.inputs;
    if(ref.status==='unresolved')return [];
    const cases=[
      ['Цена −10%','price',x.price*.9],['Цена +10%','price',x.price*1.1],
      ['Доля −5 п. п.','share',x.share-.05],['Доля +5 п. п.','share',x.share+.05],
      ['Запуск на 6 мес. позже','launch',x.launch+6],
      ['Когорта −10%','eligible',x.eligible*.9],['Когорта +10%','eligible',x.eligible*1.1],
      ['Курс на месяц короче','duration',x.duration-1],['Курс на месяц дольше','duration',x.duration+1],
      ['Доступ −5 п. п.','access',x.access-.05],['Доступ +5 п. п.','access',x.access+.05]
    ];
    return cases.filter(([,k,v])=>v>=shape[k][0]&&v<=shape[k][1]).map(([label,k,v])=>{
      const t=run(id,{...overrides,[k]:v});
      return {label,key:k,value:v,revenue:t.revenue,packs:t.packs,delta:t.revenue-ref.revenue};
    });
  }
  // Равные годовые притоки. Фиксированные расходы возникают с запуска, вложения в t=0.
  function finance(id='BASE',overrides={},costs={}){
    const d=run(id,overrides);
    const limits={upfront:[0],fixed:[0],unitCost:[0],annualRate:[0,10],royalty:[0,1],horizon:[1,600,true]};
    for(const k of Object.keys(costs))if(!Object.hasOwn(limits,k))throw new RangeError('Неизвестный параметр '+k);
    const unknown=[...d.missing];
    for(const k of Object.keys(limits))if(missing(costs[k]))unknown.push(k);else check(k,costs[k],...limits[k]);
    const common={source:sources.finance,approval:false,missing:unknown,missingLabels:unknown.map(k=>labels[k]),
      inputs:d.inputs,costs:{...costs},version,rnpv:null,
      assumptions:[...assumptions,'Сценарий успешного запуска. Денежный поток до налогообложения в постоянных рублях. Каждый год приток одинаков. Все вложения в момент 0. Расходы с запуска и выручка в конце месяца. Без оборотного капитала и терминальной стоимости. Порог NPV = 0 учебный.']};
    if(unknown.length)return {...common,status:'unresolved',npv:null,months:[],priceFloor:null,maxUpfront:null};
    const {upfront,fixed,unitCost,annualRate,royalty,horizon}=costs;
    let npv=-upfront, discountedPacks=0, overhead=0;
    const months=[];
    for(let m=1;m<=horizon;m++){
      const t=month(d.inputs,m,d.monthlyStarts), base=m>=d.inputs.launch?fixed:0;
      const cash=t.revenue*(1-royalty)-t.packs*unitCost-base;
      const df=Math.pow(1+annualRate,-m/12);
      npv+=cash*df; discountedPacks+=t.packs*df; overhead+=base*df;
      months.push({...t,cash,discounted:cash*df,cumulative:npv});
    }
    const priceFloor=discountedPacks>0&&royalty<1?(upfront+overhead+unitCost*discountedPacks)/(discountedPacks*(1-royalty)):null;
    return {...common,status:'illustrative',months,npv,maxUpfront:npv+upfront,priceFloor,
      priceStatus:priceFloor!==null?'finite':npv>=0?'already_met':'unreachable'};
  }
  const projects=freeze([freeze({id:'A',npv:110,units:6}),freeze({id:'B',npv:80,units:4}),freeze({id:'C',npv:75,units:4})]);
  function portfolio(capacity=8){
    check('Мощность',capacity);
    const alternatives=[];
    for(let mask=0;mask<8;mask++){
      const subset=projects.filter((_,i)=>mask&(1<<i)),used=subset.reduce((a,p)=>a+p.units,0);
      if(used<=capacity) alternatives.push({selected:subset.map(p=>p.id),used,npv:subset.reduce((a,p)=>a+p.npv,0)});
    }
    let greedyNpv=0,free=capacity;
    for(const p of projects)if(free>=p.units){free-=p.units;greedyNpv+=p.npv;}
    alternatives.sort((a,b)=>b.npv-a.npv||a.used-b.used);
    const top=alternatives[0];
    return {...top,capacity,greedyNpv,gain:top.npv-greedyNpv,alternatives,source:sources.portfolio,
      status:'illustrative',approval:false,unit:'млн ₽',assumptions:['Вымышленные проекты. У всех есть допуск в рамках примера. Ограничение одно — объём общего ресурса.']};
  }
  const api=freeze({version,sources,labels,scenarios,assumptions,requests,run,compare,sensitivity,finance,portfolio,projects});
  if(typeof module==='object'&&module.exports)module.exports=api;
  else root.RadarEconomics=api;
})(globalThis);
