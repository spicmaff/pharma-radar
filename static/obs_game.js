/* Two-player simultaneous entry. All monetary amounts are illustrative, in million RUB. */
(function(root){
'use strict';
const defaults=Object.freeze({own:45,rival:50,ownCost:28,rivalCost:30,loss:.55});
const actions=['Войти','Не входить'];
const positions=[0,1];
const valid=x=>typeof x==='number'&&Number.isFinite(x)&&Math.abs(x)<=1e9;
function build(x=defaults){
  const {own:a,rival:b,ownCost:c,rivalCost:d,loss:l}=x;
  if(![a,b,c,d,l].every(valid)||l<0||l>1||c<0||d<0)
    throw RangeError('Нужны конечные значения, неотрицательные затраты и доля потери от 0 до 1.');
  return [[[a*(1-l)-c,b*(1-l)-d],[a-c,0]],[[0,b-d],[0,0]]];
}
function evaluate(m){
  if(!Array.isArray(m)||m.length!==2||!m.every(r=>Array.isArray(r)&&r.length===2&&r.every(pair=>Array.isArray(pair)&&pair.length===2&&pair.every(valid))))
    throw RangeError('Нужны четыре пары чисел в пределах ±1 млрд.');
  const eps=(...v)=>Math.max(1,...v.map(Math.abs))*Number.EPSILON*32;
  const same=(x,y)=>Math.abs(x-y)<=eps(x,y);
  const best=(x,y)=>x>y||same(x,y);
  const nash=[];
  const responses=positions.map(i=>positions.map(j=>{
    const a=m[i][j][0],b=m[i][j][1],a2=m[1-i][j][0],b2=m[i][1-j][1];
    const br=[best(a,a2),best(b,b2)];
    if(br[0]&&br[1])nash.push([i,j]);
    return br;
  }));
  const gapsA=positions.map(j=>m[0][j][0]-m[1][j][0]),gapsB=positions.map(i=>m[i][0][1]-m[i][1][1]);
  function threshold([entry,stay]){
    if(same(entry,stay))return {status:same(entry,0)?'all':'none',value:null};
    const z=stay/(stay-entry);
    if(same(stay,0))return {status:'boundary',value:0};
    if(same(entry,0))return {status:'boundary',value:1};
    return z>0&&z<1?{status:'interior',value:z}:{status:'none',value:null};
  }
  const a=threshold(gapsA),b=threshold(gapsB);
  // The opponent's indifference identifies our mixing weight, and conversely.
  const mixed=a.status==='interior'&&b.status==='interior'?{own:b.value,rival:a.value}:null;
  function regret(gaps){
    const worst=[Math.max(0,...gaps.map(x=>-x)),Math.max(0,...gaps)];
    return {worst,choices:positions.filter(i=>best(worst[1-i],worst[i])),value:Math.min(...worst)};
  }
  return {nash,responses,mixed,own:regret(gapsA),rival:regret(gapsB),threshold:a,rivalThreshold:b,gapsA,gapsB};
}
function sensitivity(m,z){
  if(!valid(z)||z<0||z>1)throw RangeError('Вероятность должна быть в пределах от 0 до 1.');
  const [u,v]=evaluate(m).gapsA;
  return z*u+(1-z)*v;
}
const formatter=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:3});
const fmt=x=>formatter.format(Math.abs(x)<1e-10?0:x);
const pct=x=>fmt(100*x)+'%';
function obsGame(el){
  const block=document.createElement('section');block.className='obg';
  let cfg={...defaults},manual=false,matrix=build(),prob=.5;
  const $=s=>block.querySelector(s);
  const simple=(id,label,min)=>'<label><span>'+label+'</span><input data-g="'+id+'" type="number" min="'+min+'" max="1000000000" step="any" value="'+cfg[id]+'"></label>';
  block.innerHTML='<div class="og-row"><span class="og-cap">Игра двух компаний · условный пример</span><button type="button" data-game-reset>Сбросить</button></div>'+
    '<h3>Выходить ли на рынок одновременно?</h3><p>Две компании независимо решают, выходить ли на рынок. В каждой клетке сначала указан наш результат, затем результат конкурента. Единица — млн ₽.</p>'+
    '<div class="og-row og-toolbar"><label class="og-toggle"><input type="checkbox" data-game-mode> Ввести выигрыши вручную</label><span class="og-fine" data-model-caption></span></div>'+
    '<div data-g-inputs><div class="og-params">'+simple('own','Наша ценность входа',-1e9)+simple('rival','Ценность конкурента',-1e9)+simple('ownCost','Наши затраты',0)+simple('rivalCost','Затраты конкурента',0)+'</div>'+
    '<label class="og-range"><span class="og-row"><span>Снижение ценности при совместном входе</span><output data-loss></output></span><input type="range" data-g="loss" min="0" max="1" step=".01" value=".55"></label></div>'+
    '<div role="alert" data-game-error></div><div class="og-grid"><div><table class="og-matrix"><thead><tr><th>Мы ↓<br>Конкурент →</th><th scope="col">Входит</th><th scope="col">Не входит</th></tr></thead><tbody>'+
    positions.map(i=>'<tr><th scope="row">'+(i?'Не входим':'Входим')+'</th>'+positions.map(j=>'<td data-cell="'+i+j+'"><div class="og-scores">'+positions.map(k=>'<span data-score="'+i+j+k+'"></span><input type="number" step="any" min="-1000000000" max="1000000000" data-pay="'+i+j+k+'" aria-label="Мы '+(i?'не входим':'входим')+', конкурент '+(j?'не входит':'входит')+', результат '+(k?'конкурента':'нашей компании')+'" hidden>').join('<span class="og-div"> / </span>')+'</div><small data-ne="'+i+j+'"></small></td>').join('')+'</tr>').join('')+
    '</tbody></table><p class="og-fine">Подсвечены все пары решений, где ни одна из компаний не улучшит результат, изменив только свой ход. Равенства учитываются.</p></div>'+
    '<div data-game-summary aria-live="polite"><div class="og-cap">Чистые равновесия Нэша</div><div data-nash></div><div class="og-cap">Смешанное равновесие</div><div data-mixed></div><div class="og-cap">Минимакс сожаления</div><div data-regret></div></div></div>'+
    '<div class="og-sens" data-game-sense><div><h4>Когда меняется наш выбор?</h4><p>Разница между входом и отказом при заданной вероятности входа конкурента. Положительная разница означает преимущество входа.</p><div data-threshold></div></div>'+
    '<div><div data-g-plot></div><label class="og-range"><span class="og-row"><span>Конкурент входит</span><output data-prob></output></span><input type="range" min="0" max="100" step="1" value="50" data-rival-prob></label><div data-delta></div></div></div>'+
    '<details><summary>Метод и ограничения</summary><p>В исходной модели при единоличном входе из ценности вычитаются фиксированные затраты. При совместном входе сначала снижается ценность каждого участника, затем вычитаются его затраты. Выигрыш от отказа равен нулю. Ручной режим допускает любые четыре пары выигрышей.</p>'+
    '<p>Сожаление равно разнице с лучшим ответом на тот же ход конкурента. Выбирается действие с наименьшим наихудшим сожалением. Для смешанного равновесия решаются два условия безразличия. Показана только единственная пара весов строго между 0 и 1, если она существует.</p>'+
    '<p>Источник начальных параметров — PHARMA RADAR Observatory, «Игра на вход в рынок». Условные числа и равновесные веса не описывают фактические решения компаний, вероятность сделки или финансовый прогноз.</p></details>';
  el.replaceChildren(block);
  function updateSensitivity(){
    const result=evaluate(matrix),t=result.threshold,d=sensitivity(matrix,prob);
    const [v1,v0]=result.gapsA;
    const bound=Math.max(Math.abs(v1),Math.abs(v0),1e-8);
    const x=q=>15+q*300,y=v=>65-v*47/bound;
    const delta=Math.abs(d)<32*Number.EPSILON*Math.max(1,bound)?0:d;
    const threshold=t.status==='all'?'При любой вероятности оба хода равноценны.':t.status==='none'?(v0>0?'Вход выгоднее при любой вероятности.':'Отказ выгоднее при любой вероятности.'):
      'При '+pct(t.value)+' ходы равноценны. '+(t.status==='boundary'?'В остальных точках выгоднее '+(v1+v0>0?'вход.':'отказ.'):(v1<v0?'Ниже порога выгоднее войти, выше — отказаться.':'Выше порога выгоднее войти, ниже — отказаться.'));
    $('[data-threshold]').textContent=threshold;
    $('[data-prob]').textContent=pct(prob);
    $('[data-delta]').textContent=(delta>0?'+':'')+fmt(delta)+' млн ₽ · '+(delta===0?'равенство':delta>0?'преимущество входа':'преимущество отказа');
    $('[data-g-plot]').innerHTML='<svg viewBox="0 0 330 140" role="img" aria-label="Разница результатов при изменении вероятности входа конкурента от нуля до ста процентов">'+
      '<path d="M15 12V117H315V12" fill="none" stroke="#364943"/><path d="M15 65H315" stroke="#7a918a" stroke-dasharray="4 3"/>'+
      '<path d="M15 '+y(v0)+'L315 '+y(v1)+'" stroke="#a9c8ff" stroke-width="2.5" fill="none"/>'+
      (t.value!==null?'<path d="M'+x(t.value)+' 10V117" stroke="#d4b6ff" stroke-dasharray="3 3"/><rect x="'+(x(t.value)-4)+'" y="61" width="8" height="8" fill="#d4b6ff"/>':'')+
      '<path d="M'+x(prob)+' 117V'+y(d)+'" stroke="#dcfb84"/><circle cx="'+x(prob)+'" cy="'+y(d)+'" r="5" fill="#dcfb84" stroke="#12211b" stroke-width="1.5"/>'+
      '<g fill="#b4c7bf" font-size="12" font-family="monospace"><text x="15" y="134">0%</text><text x="165" y="134" text-anchor="middle">50%</text><text x="315" y="134" text-anchor="end">100%</text><text x="2" y="69">0</text></g></svg>';
  }
  function render(){
    const error=$('[data-game-error]');
    const amount=n=>n.value.trim()!==''?Number(n.value):NaN;
    let model;
    try{
      if(manual){
        matrix=positions.map(i=>positions.map(j=>positions.map(k=>amount($('[data-pay="'+i+j+k+'"]')))));
      }else{
        cfg=Object.fromEntries(Object.keys(defaults).map(k=>[k,amount($('[data-g="'+k+'"]'))]));
        matrix=build(cfg);
      }
      model=evaluate(matrix);
      error.textContent='';
    }catch(err){error.textContent=err.message;}
    $('[data-game-summary]').hidden=!model;$('[data-game-sense]').hidden=!model;
    $('[data-g-inputs]').hidden=manual;
    $('[data-model-caption]').textContent=manual?'Четыре независимые пары · млн ₽':'Ценность за вычетом затрат · млн ₽';
    $('[data-loss]').textContent=pct(cfg.loss);
    for(const i of positions)for(const j of positions){
      const ne=!!model&&model.nash.some(([r,c])=>r===i&&c===j);
      $('[data-cell="'+i+j+'"]').classList.toggle('og-ne',ne);
      $('[data-ne="'+i+j+'"]').textContent=ne?'Равновесие':'';
      for(const k of positions){
        const span=$('[data-score="'+i+j+k+'"]'),control=$('[data-pay="'+i+j+k+'"]');
        span.hidden=manual;control.hidden=!manual;
        span.textContent=model?fmt(matrix[i][j][k]):'—';
        if(!manual&&model)control.value=Number(matrix[i][j][k].toPrecision(15));
      }
    }
    if(!model)return;
    $('[data-nash]').textContent=model.nash.length?'Всего '+model.nash.length+' · '+model.nash.map(([i,j])=>['Обе компании входят','Входим только мы','Входит только конкурент','Обе отказываются'][2*i+j]).join(' · '):'Чистых равновесий нет.';
    $('[data-mixed]').textContent=model.mixed?'Вес входа для нас '+pct(model.mixed.own)+', для конкурента '+pct(model.mixed.rival)+'.':'Единственная внутренняя пара весов не определена.';
    $('[data-regret]').innerHTML=[['Мы',model.own],['Конкурент',model.rival]].map(([label,r])=>'<div><b>'+label+' · '+(r.choices.length===2?'равенство':actions[r.choices[0]])+'</b><div class="og-fine">Вход '+fmt(r.worst[0])+' / отказ '+fmt(r.worst[1])+' млн ₽</div></div>').join('');
    updateSensitivity();
  }
  block.addEventListener('input',ev=>{
    const n=ev.target;
    if(n.hasAttribute('data-rival-prob')){prob=Number(n.value)/100;if(!$('[data-game-sense]').hidden)updateSensitivity()}
    else if(n.hasAttribute('data-g')||n.hasAttribute('data-pay'))render();
  });
  block.addEventListener('change',ev=>{
    if(ev.target.hasAttribute('data-game-mode')){
      manual=ev.target.checked;
      if(manual&&$('[data-game-error]').textContent){ev.target.checked=false;manual=false;return}
      render();
    }
  });
  $('[data-game-reset]').addEventListener('click',()=>{
    manual=false;prob=.5;
    $('[data-game-mode]').checked=false;$('[data-rival-prob]').value=50;
    Object.entries(defaults).forEach(([k,v])=>{$('[data-g="'+k+'"]').value=v});
    render();
  });
  render();
}
if(typeof module==='object'&&module.exports)module.exports={defaults,build,evaluate,sensitivity,obsGame};
else root.obsGame=obsGame;
})(globalThis);
