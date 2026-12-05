/* Pharma Radar — сопоставления из приложенных документов. Без сетевых запросов. */
(function () {
  'use strict';
  const escape = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const num = n => n.toLocaleString('ru-RU',{maximumFractionDigits:2});
  const colors = ['#dffc84','#9bbffc','#d5b3f5'];
  const style = `
.prcases{background:#101414;color:#f2f1e9;line-height:1.48;min-width:0;max-width:100%;overflow-wrap:anywhere;container-type:inline-size;text-align:left;font-variant-numeric:tabular-nums}
.prcases *{box-sizing:border-box;min-width:0}
.prcases .pc-note,.prcases .pc-foot{font-size:14px;line-height:1.5;color:#b8c2bd;margin:0 0 16px}
.prcases .pc-foot{font-size:12px;margin:9px 0 0}
.prcases .pc-pick{display:flex;gap:7px;flex-wrap:wrap;padding:0;margin:0 0 18px;background:none;position:static;border:none}
.prcases .pc-pick button,.prcases button.pc-reset{background:transparent;border:1px solid #45514e;border-radius:5px;color:#f2f1e9;cursor:pointer;font:inherit;font-size:14px;min-height:42px;padding:8px 14px;transition:background .15s,color .15s}
.prcases .pc-pick button[aria-pressed=true]{background:#dffc84;color:#101414;border-color:#dffc84;font-weight:650}
.prcases .pc-pick button:hover,.prcases button.pc-reset:hover{border-color:#dffc84}
.prcases :is(button,input,summary):focus-visible{outline:2px solid #9bbffc;outline-offset:3px}
.prcases .pc-grid{display:grid;grid-template-columns:1fr minmax(0,1.08fr);gap:clamp(18px,4cqw,50px);align-items:center;border-block:1px solid #35413e;padding:23px 0}
.prcases .pc-over{font:600 11px/1.5 ui-monospace,monospace;letter-spacing:.09em;text-transform:uppercase;color:#dffc84;margin-bottom:10px}
.prcases .pc-title{font:inherit;font-size:clamp(22px,3cqw,34px);line-height:1.12;font-weight:650;letter-spacing:-.035em;color:#f2f1e9;margin:0 0 12px;text-wrap:balance}
.prcases .pc-copy{font-size:15px;margin:9px 0;color:#e8eae5;line-height:1.5}
.prcases .pc-compare{color:#9bbffc;font-size:14px;line-height:1.5;margin:12px 0}
.prcases details.pc-more{border:0;padding:0;background:none;margin:0;color:#b8c2bd}
.prcases details.pc-more>summary{font-size:14px;cursor:pointer;color:#dffc84;line-height:1.45;padding:10px 0;min-height:40px;list-style:revert}
.prcases .pc-graphic{padding:15px 17px;border-radius:7px;background:#18201f}
.prcases .pc-graphic svg,.prcases .pc-line svg{display:block;width:100%;max-width:100%;height:auto;overflow:visible;margin:0;padding:0;background:none}
.prcases .pc-graphic svg text{font-family:inherit;font-size:13px;letter-spacing:0}
.prcases .pc-controls,.prcases .pc-values{display:flex;align-items:center;gap:12px;flex-wrap:wrap;justify-content:space-between}
.prcases .pc-controls label{font-size:13px;color:#f2f1e9;display:block;margin:0}
.prcases .pc-controls output{font-weight:600;color:#dffc84}
.prcases input[type=range]{width:100%;margin:4px 0 9px;display:block;accent-color:#dffc84;cursor:pointer;min-height:28px;padding:0}
.prcases button.pc-reset{font-size:12px;padding:5px 8px;min-height:34px}
.prcases .pc-values{align-items:flex-start;gap:8px;margin-top:12px}
.prcases .pc-values span{font-size:12px;color:#b8c2bd}
.prcases .pc-values b{font-size:clamp(17px,2.6cqw,24px);color:#dffc84;display:block;line-height:1.2}
.prcases details.pc-reg{padding:6px 0;border-bottom:1px solid #35413e}
.prcases details.pc-reg>summary{color:#f2f1e9;font-size:16px;font-weight:600;padding:12px 0}
.prcases .pc-line{display:grid;grid-template-columns:112px minmax(0,1fr) 56px;gap:9px;align-items:center;margin:5px 0;font-size:13px}
.prcases .pc-line b{text-align:right;color:#dffc84;font-weight:500}
.prcases .pc-line svg{cursor:crosshair;height:20px}
.prcases .pc-readout{margin:12px 0 0;color:#f2f1e9;font-size:14px}
.prcases .pc-readout strong{color:#dffc84}
.prcases .pc-readout span{display:inline-block;margin:3px 12px 2px 0;font-size:13px}
.prcases .pc-chip{display:inline-block;width:9px;height:9px;margin-right:5px}
@container (max-width:720px){.prcases .pc-grid{grid-template-columns:1fr;gap:12px;padding:17px 0}.prcases .pc-graphic{padding:13px}.prcases .pc-pick button{padding:7px 10px;font-size:13px}.prcases .pc-pick{margin-bottom:12px}}
@container (max-width:480px){.prcases .pc-line{grid-template-columns:1fr auto;gap:2px;margin:6px 0}.prcases .pc-line svg{grid-column:1/-1;grid-row:2;height:13px}.prcases .pc-graphic{padding:10px}.prcases .pc-values{gap:8px}.prcases .pc-note{font-size:13px}}
@media print{.prcases .pc-grid{grid-template-columns:1fr 1fr}.prcases{print-color-adjust:exact}.prcases .pc-pick button[aria-pressed=false],.prcases button.pc-reset{display:none}}
`;
  function diagram(c) {
    if (c.economics) return `<div class="pc-controls"><label>Доля от ${num(c.economics.pool)} пациентов <output></output></label><button class="pc-reset" type="button">По карточке</button></div>
      <input type="range" min="0" max="100" step="5" value="${Number(c.economics.share_pct)}" aria-label="Доля продукта в процентах">
      <div class="pc-dots"></div><div class="pc-values" aria-live="polite"></div>
      <div class="pc-foot">${num(c.economics.packs_per_patient_year)} уп. на человека в год × ${num(c.economics.price_rub)} ₽ за упаковку. В документе пик округлён до ${num(c.economics.document_peaks_mrub[1])} млн ₽. Ползунок меняет только сценарий.</div>`;
    if (c.shortlist) {
      const marks=c.pool.map((name,i)=>{
        const pos=c.shortlist.indexOf(name), y=13+i*21, color=colors[pos]||'#9eaaa6';
        return `<text x="0" y="${y+4}" fill="${color}">${escape(name)}</text><rect x="74" y="${y-3}" width="6" height="6" fill="${pos<0?'#475451':color}"/>` +
          (pos<0?'':`<path d="M80 ${y} C140 ${y},115 ${30+pos*75},180 ${30+pos*75}" fill="none" stroke="${color}" stroke-width="2.5"/>`);
      }).join('');
      return `<div class="pc-over">Отбор из ${c.pool.length} кандидатов</div><svg role="img" aria-label="Три роли в обзоре HER2" viewBox="0 0 314 218">${marks}${c.shortlist.map((n,i)=>`<g transform="translate(185,${30+i*75})"><text y="-2" fill="${colors[i]}" font-weight="700">${escape(n)}</text><text y="15" fill="#b8c2bd">${['Приоритет','Резерв','Для сравнения'][i]}</text></g>`).join('')}</svg><div class="pc-foot">Порядок слева повторяет презентацию. Цветом отмечены три выбранных ориентира.</div>`;
    }
    const lanes=[['Наблюдение','Следить за изменениями'],['Лицензирование','Изучить условия'],['Быстрый запуск','Отложить']];
    return `<div class="pc-over">Варианты из разбора</div><svg role="img" aria-label="Наблюдать, изучить лицензию, отложить быстрый запуск" viewBox="0 0 320 175"><g fill="none" stroke="#4c5c58"><circle cx="37" cy="86" r="34"/><circle cx="37" cy="86" r="23"/><circle cx="37" cy="86" r="12"/><path d="M3 86H71M37 52V120"/></g><rect x="33" y="82" width="8" height="8" fill="#dffc84"/>${lanes.map(([a,b],i)=>`<path d="M41 86 C82 86,73 ${24+62*i},120 ${24+62*i}" fill="none" stroke="${colors[i]}" stroke-width="2.2" ${i===2?'stroke-dasharray="5 4"':''}/><rect x="116" y="${20+62*i}" width="8" height="8" fill="${colors[i]}"/><text x="134" y="${22+62*i}" fill="${colors[i]}" font-weight="700">${a}</text><text x="134" y="${39+62*i}" fill="#dfe4e0">${b}</text>`).join('')}</svg><div class="pc-foot">Для пересмотра нужны результаты патентной проверки и подтверждение возможностей площадки.</div>`;
  }
  function economics(root,e){
    const slider=root.querySelector('input');
    function update(){
      const pct=Number(slider.value), count=Math.round(e.pool*pct/100), packs=count*e.packs_per_patient_year;
      root.querySelector('output').textContent=pct+'%';
      root.querySelector('.pc-dots').innerHTML=`<svg role="img" viewBox="0 0 300 90" aria-label="${count} из ${e.pool} пациентов">${Array.from({length:e.pool},(_,i)=>`<rect x="${i%20*15+2}" y="${Math.floor(i/20)*15+2}" width="11" height="11" rx="2" fill="${i<count?'#dffc84':'#384542'}"/>`).join('')}</svg>`;
      root.querySelector('.pc-values').innerHTML=`<span><b>${num(count)}</b>пациентов</span><span><b>${num(packs)}</b>упаковок</span><span><b>${num(packs*e.price_rub/1e6)}</b>млн ₽ в год</span>`;
    }
    slider.oninput=update;
    root.querySelector('.pc-reset').onclick=()=>{slider.value=e.share_pct;update();};
    update();
  }
  function registry(root,r){
    if(!r?.items?.length)return;
    const fills={A:'#dffc84',N:'#9bbffc',X:'#45504e',M:'#d5b3f5'};
    const names={A:'извлечено',N:'есть недостигнутая медиана',X:'не извлечено',M:'нет численной оценки'};
    const chip=k=>`<i class="pc-chip" style="background:${fills[k]}"></i>`;
    const total=r.items.length;
    root.innerHTML=`<details class="pc-more pc-reg"><summary>Полнота реестра РПЖ · ${total} записей</summary>
      <p class="pc-note">Один столбец соответствует одной строке реестра. В нём могут встречаться разные срезы одного исследования. Нажмите на столбец или передвиньте ползунок.</p>
      ${r.fields.map((f,j)=>`<div class="pc-line"><span>${escape(f.field)}</span><svg aria-hidden="true" viewBox="0 0 ${total*12} 12" preserveAspectRatio="none">${r.items.map((item,i)=>`<rect x="${12*i+1}" y="1" width="10" height="10" fill="${fills[item.status[j]]}"/>`).join('')}<rect class="pc-cursor" y="0.5" width="11" height="11" stroke="#fff" stroke-width="1" fill="none"/></svg><b>${f.available} / ${f.total}</b></div>`).join('')}
      <input type="range" min="1" max="${total}" step="1" value="1" aria-label="Строка реестра РПЖ">
      <div class="pc-readout" aria-live="polite"></div>
      <p class="pc-foot">${Object.keys(fills).map(k=>chip(k)+names[k]).join('　')}<br>В итог входят зелёные и голубые клетки. Отсутствие извлечённого значения ничего не говорит об эффекте препарата.</p>
      <p class="pc-foot">Общая дата проверки · ${escape(r.date.split('-').reverse().join('.'))}. Источник указан в ${r.with_source} из ${total} строк, дата по отдельным строкам в ${r.with_individual_date} из ${total}.<br>${escape(r.source)}</p></details>`;
    const slider=root.querySelector('input');
    function show(i){
      const item=r.items[i];
      slider.value=i+1;
      slider.setAttribute('aria-valuetext',item.id+' '+item.name);
      root.querySelectorAll('.pc-cursor').forEach(mark=>mark.setAttribute('x',i*12+.5));
      root.querySelector('.pc-readout').innerHTML=`<strong>${escape(item.id)} · ${escape(item.name)}</strong><br>`+r.fields.map((f,j)=>`<span>${chip(item.status[j])}${escape(f.field)} — ${names[item.status[j]]}</span>`).join('');
    }
    root.querySelectorAll('.pc-line svg').forEach(g=>g.onclick=ev=>{
      const b=g.getBoundingClientRect();show(Math.max(0,Math.min(total-1,Math.floor((ev.clientX-b.left)*total/b.width))));
    });
    slider.oninput=()=>show(Number(slider.value)-1);show(0);
  }
  window.mountCases=function(el,human){
    if(!el)return;
    if(!human?.cases?.length){el.textContent='Разборы не загружены.';return;}
    el.innerHTML=`<section class="prcases"><style>${style}</style><p class="pc-note">${escape(human.note)}</p>
      <div class="pc-pick" role="group" aria-label="Выберите разбор">${human.cases.map(c=>`<button type="button">${escape(c.title)}</button>`).join('')}</div>
      <div class="pc-grid"></div><div class="pc-aux"></div></section>`;
    const box=el.querySelector('.pc-grid'),buttons=el.querySelectorAll('.pc-pick button');
    function select(i){
      const c=human.cases[i];
      buttons.forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)));
      box.innerHTML=`<div><div class="pc-over">${escape(c.kind)}</div><h3 class="pc-title" aria-live="polite">${escape(c.decision)}</h3>
        <p class="pc-copy">${escape(c.detail)}</p><p class="pc-compare">${escape(c.comparison)}</p>
        <details class="pc-more"><summary>Источник и ограничения</summary><p class="pc-note">${escape(c.limits)}</p>
        <p class="pc-foot">${escape(c.source)}</p></details></div><div class="pc-graphic">${diagram(c)}</div>`;
      if(c.economics)economics(box,c.economics);
    }
    buttons.forEach((b,i)=>b.onclick=()=>select(i));
    select(0);
    registry(el.querySelector('.pc-aux'),human.registry);
  };
})();
