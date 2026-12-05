/* Per-case policy view. All scores, ranges and weights come from the dossier. */
(() => {
  'use strict';
  let sequence = 0;
  const html = v => String(v ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  })[c]);
  const valid = n => Number.isFinite(n) && n >= 0 && n <= 100;
  const fmt = new Intl.NumberFormat('ru-RU', {maximumFractionDigits:1});
  const number = n => valid(n) ? fmt.format(n) : '—';
  const percent = n => valid(n) ? number(n)+'%' : '—';
  const at = v => (8 + v * 3.84).toFixed(2);
  const range = r => valid(r.low) && valid(r.high) && r.low <= r.high;
  const bounds = r => range(r) ? number(r.low)+'–'+number(r.high) : 'нет границ';
  function plot(r) {
    const x = at(r.score), left = at(r.low), right = at(r.high);
    const grid = Array.from({length:21},(_,i) =>
      '<path class="fc-tick" d="M'+at(i*5)+' '+(i%5?12:5)+'V'+(i%5?18:25)+'"/>').join('');
    return `<svg class="fc-plot" viewBox="0 0 400 30" preserveAspectRatio="none" aria-hidden="true" focusable="false">
      <path class="fc-axis" d="M8 15H392"/>${grid}
      ${range(r)?`<path class="fc-band" d="M${left} 15H${right}"/><path class="fc-ends" d="M${left} 9V21M${right} 9V21"/>`:''}
      ${valid(r.score)?`<path class="fc-point" d="M${x} 7l7 8-7 8-7-8Z"/>`:''}
    </svg>`;
  }
  function coverage(v) {
    return `<svg viewBox="0 0 100 8" aria-hidden="true" focusable="false" preserveAspectRatio="none">
      <path class="fc-base" d="M0 4H100"/>${valid(v)?`<path class="fc-filled" d="M0 4H${v}"/>`:''}
      <path class="fc-notch" d="M10 0V8M20 0V8M30 0V8M40 0V8M50 0V8M60 0V8M70 0V8M80 0V8M90 0V8"/>
    </svg>`;
  }
  function breakdown(r, keys, labels, metrics, base) {
    const w = r.weights || {};
    const order = [...keys].sort((a,b) => (w[b]||0)-(w[a]||0));
    const missing = order.filter(k => !valid(metrics[k]) && valid(w[k]) && w[k]>0);
    const s = r.sensitivity || {};
    const stress = Number.isInteger(s.n) && s.n>0 && Number.isInteger(s.wins)
      ? `Первое место без ничьей в ${s.wins} из ${s.n} проверок. В каждой проверке один вес меняли на ±20%.`
      : 'Проверка чувствительности к весам недоступна.';
    return `<div class="fc-detail">
      <div class="fc-read"><div><em>Границы оценки</em><strong>${bounds(r)}</strong></div>
      <div><em>Известный вес</em><strong>${percent(r.coverage)}</strong></div>
      <div>${stress}</div></div>
      ${missing.length?`<div class="fc-gap">Больше всего на разброс влияет критерий «${html(labels[missing[0]]||missing[0])}» · вес ${percent(w[missing[0]])}.</div>`:''}
      <div class="fc-table" role="table" aria-label="Оценки и веса критериев">
        <div role="row" class="fc-tr fc-th"><div role="columnheader">Критерий</div><div role="columnheader">Балл / 100</div><div role="columnheader">Вес</div></div>
        ${order.map(k => {
          const v=metrics[k], known=valid(v), edit=base && Object.hasOwn(base,k) && base[k]!==v;
          return `<div role="row" class="fc-tr${known?'':' fc-miss'}">
            <div role="cell">${html(labels[k]||k)}${edit?' <em>гипотеза</em>':''}</div>
            <div role="cell">${known?number(v):'нет оценки'}</div>
            <div role="cell">${coverage(w[k])}${percent(w[k])}</div>
          </div>`;
        }).join('')}
      </div>
    </div>`;
  }
  window.fastCase = a => {
    const p=a?.policy, rows=Array.isArray(p?.scenarios)?p.scenarios.filter(Boolean):[];
    if (!rows.length) return '';
    const labels=p.labels||{}, metrics=p.metrics||{}, keys=Object.keys(labels);
    const known=keys.filter(k=>valid(metrics[k])).length;
    const id='fc-case-'+(++sequence);
    const hypothesis=keys.some(k=>a.metrics && Object.hasOwn(a.metrics,k) && a.metrics[k]!==metrics[k]) ||
      String(p.text||'').startsWith('Пользовательская гипотеза');
    const title=hypothesis?'Пользовательская гипотеза':'Сценарии проверки';
    return `<div class="fca" role="region" aria-label="${title}">
      <div class="fc-head"><div><div class="fc-kicker">${hypothesis?'Условные оценки':'Приоритет изучения'} · ${rows.length} ${rows.length===1?'вариант':rows.length<5?'варианта':'вариантов'}</div><div class="fc-title" role="heading" aria-level="3">${title}</div></div>
      <div class="fc-count"><strong>${known} <i>/ ${keys.length}</i></strong> критериев оценено</div></div>
      <div class="fc-legend"><span><i class="fc-diamond"></i>Балл по известным данным</span><span><i class="fc-line"></i>Разброс при пропусках</span><span><i class="fc-bar"></i>Вес известных критериев</span></div>
      <div class="fc-grid fc-scale" aria-hidden="true"><div>Откройте строку для разбора</div><div class="fc-ruler"><b>0</b><b>25</b><b>50</b><b>75</b><b>100</b></div><div>Балл</div><div>Покрытие</div><div></div></div>
      ${rows.map(r=>`<details class="fc-row" name="${id}">
        <summary class="fc-grid" aria-label="${html(r.title)}. Балл ${valid(r.score)?number(r.score):'не рассчитан'}. Границы ${bounds(r)}. Вес известных критериев ${percent(r.coverage)}. Разобрать веса.">
          <div class="fc-name">${html(r.title)}</div>
          <div class="fc-rail" title="Границы при пропусках · ${bounds(r)}">${plot(r)}<div class="fc-popup" aria-hidden="true">${bounds(r)}</div></div>
          <div class="fc-score">${number(r.score)}</div>
          <div class="fc-cov">${coverage(r.coverage)}${percent(r.coverage)}</div>
          <div class="fc-toggle" aria-hidden="true">+</div>
        </summary>
        ${breakdown(r,keys,labels,metrics,a.metrics)}
      </details>`).join('')}
      <div class="fc-note">Балл показывает очередь проверки. Границы получены подстановкой 0 и 100 вместо пропусков. Это не доверительный интервал и не вероятность успеха. Веса пока не калиброваны экспертами.</div>
    </div>`;
  };
})();
