(function () {
  'use strict';
  const mounts = new WeakMap();
  const enc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const ru = iso => iso.split('-').reverse().join('.');
  const path = (u,t) => /^https:\/\//i.test(u) ? '<a href="'+enc(u)+'" target="_blank" rel="noopener noreferrer">'+enc(t)+' ↗</a>' : enc(t);
  const types = [
    ['approval','Одобрения','Одобрения'],
    ['trial','Решения по исследованиям','Исследования'],
    ['stop','Паузы по безопасности','Безопасность'],
    ['withdrawal','Отзыв регистрации','Отзыв']
  ];
  const typ = k => types.find(t=>t[0]===k) || types[0];
  const idx = d => Date.parse(d+'T00:00:00Z')/86400000;
  function fastTimeline(el,data) {
    mounts.get(el)?.();
    const first = +data.start, last = +data.end, dateMax = data.as_of;
    const events = data.events.filter(e=>e.date<=dateMax && e.year>=first && e.year<=last && types.some(t=>t[0]===e.type))
      .slice().sort((a,b)=>a.date.localeCompare(b.date)).map((e,id)=>({...e,id}));
    const names = new Map((data.sources||[]).map(s=>[s.url,s.title]));
    const box = document.createElement('section');
    box.className='fht';box.setAttribute('aria-label','История решений по препаратам против ВИЧ');
    el.replaceChildren(box);
    box.innerHTML=`
      <div class="fht-top"><div><div class="fht-kicker">ВИЧ　/　ЛЕЧЕНИЕ И ПРОФИЛАКТИКА</div>
      <h2>Как менялись решения</h2></div><div class="fht-stamp"><strong></strong><span></span></div></div>
      <p class="fht-sub">Выбранные решения по клиническим исследованиям и регистрации препаратов. Это историческая подборка, без прогнозов задним числом.</p>
      <div class="fht-controls">
        <button type="button" data-act="play" class="fht-play">▶ Пуск</button>
        <button type="button" data-act="prev" aria-label="На год назад">−</button>
        <input type="range" min="${first}" max="${last}" step="1" value="${last}" aria-label="Показывать события по выбранный год включительно">
        <button type="button" data-act="next" aria-label="На год вперёд">+</button>
        <button type="button" data-act="end" class="fht-end">К концу</button>
      </div>
      <div class="fht-grid"></div><div class="fht-chain"></div>
      <div class="fht-bar"><span class="fht-count"></span><span>Выберите метку или событие из списка</span></div>
      <div class="fht-card" aria-live="polite"></div>
      <details class="fht-list"><summary>События к выбранной дате</summary><div></div></details>
      <details class="fht-about"><summary>Что показывает хронология</summary>
      <p>Для каждого года показаны события по 31 декабря включительно. Последняя дата наблюдения — ${ru(dateMax)}. Время события основано на дате решения или публичного сообщения. Ссылки ведут и на более поздние ретроспективные документы.</p>
      ${(data.limitations||[]).map(s=>'<p>'+enc(s)+'</p>').join('')}</details>`;
    const q = sel=>box.querySelector(sel), grid=q('.fht-grid'), range=q('input'), panel=q('.fht-card'), play=q('[data-act=play]');
    let year=last, current=null, shown=[], timer=null, obs=null, width=0;
    const cut=()=>year===last?dateMax:year+'-12-31';
    function pause(){
      if(timer!==null)clearTimeout(timer);
      timer=null;play.textContent='▶ Пуск';play.setAttribute('aria-pressed','false');
    }
    function draw(){
      const w=Math.max(200,Math.floor(grid.clientWidth||box.clientWidth||700));width=w;
      const mini=w<670, left=mini?12:190, right=w-14, gap=mini?75:68, y0=mini?71:54;
      const bottom=y0+3*gap+28, height=bottom+8, a=idx(first+'-01-01'), b=idx(dateMax);
      const x=iso=>left+(idx(iso)-a)/(b-a)*(right-left), pointer=x(cut());
      const line=(x1,y1,x2,y2,cls)=>'<line x1="'+x1+'" y1="'+y1+'" x2="'+x2+'" y2="'+y2+'" class="'+cls+'"/>';
      const labels=[first,1980,1990,2000,2010,2020,last].filter(y=>y>=first&&y<=last);
      let s='<svg class="fht-svg" xmlns="http://www.w3.org/2000/svg" role="group" aria-label="Четыре дорожки событий до '+ru(cut())+'" width="'+w+'" height="'+height+'" viewBox="0 0 '+w+' '+height+'">';
      for (const y of labels){
        if(w<430 && ![first,1990,2010,last].includes(y))continue;
        const px=y===last?right:x(y+'-01-01');
        s+=line(px,25,px,bottom,'fht-guide')+'<text class="fht-tick" x="'+px+'" y="14" text-anchor="'+(y===first?'start':y===last?'end':'middle')+'">'+y+'</text>';
      }
      s+=line(pointer,24,pointer,bottom,'fht-cursor')+'<path class="fht-tip" d="M'+(pointer-4)+' 22 h8 l-4 5 Z"/>';
      let dots='';
      types.forEach(([type,title,short],track)=>{
        const y=y0+track*gap, subset=shown.filter(e=>e.type===type), prior=[];
        s+='<g class="fht-'+type+'">'+line(left,y,right,y,'fht-rail')+line(left,y,pointer,y,'fht-done')+
          '<text x="'+(mini?left:0)+'" y="'+(mini?y-26:y+4)+'" class="fht-track">'+enc(mini?short:title)+'　'+subset.length+'</text></g>';
        for(const e of subset){
          const px=x(e.date);
          let shift=0;
          for(const off of [0,-17,17,-9,9]) {shift=off;if(!prior.some(p=>Math.hypot(p.x-px,p.dy-shift)<16))break;}
          prior.push({x:px,dy:shift});
          const label=ru(e.date)+' · '+e.asset+' · '+e.title, on=e.id===current?.id;
          dots+='<g class="fht-dot fht-'+type+'" role="button" tabindex="0" data-event="'+e.id+'" aria-label="'+enc(label)+'" aria-pressed="'+on+'" transform="translate('+px+' '+(y+shift)+')"><title>'+enc(label)+'</title>'+
            (shift?line(0,-shift,0,0,'fht-stem'):'')+'<circle class="fht-hit" r="10"/><circle class="fht-ring" r="9"/>'+
            (type==='approval'?'<rect x="-4.4" y="-4.4" width="8.8" height="8.8" rx="1"/>':type==='trial'?'<circle r="5"/>':type==='stop'?'<path d="M-5 -5h3.6V5H-5zM1.4 -5H5V5H1.4z"/>':'<path d="M0 -6L6 0L0 6L-6 0Z"/>')+'</g>';
        }
      });
      const arcs=shown.filter(v=>current&&family(v)===family(current));
      for(let i=1;i<arcs.length;i++){
        const point=t=>[x(t.date),y0+gap*types.findIndex(a=>a[0]===t.type)];
        const [ax,ay]=point(arcs[i-1]),[bx,by]=point(arcs[i]),mx=(ax+bx)/2;
        s+='<path fill="none" stroke="#dbfd87" stroke-width="1.4" opacity=".74" d="M'+ax+' '+ay+' C'+mx+' '+(ay-30)+' '+mx+' '+(by-30)+' '+bx+' '+by+'"/>';
      }
      grid.innerHTML=s+dots+'</svg>';
    }
    const family=e=>e.asset.split(' · ')[0];
    const action=e=>({
      approval:['Проверить лицензию','Уточнить правообладателя, форму, территорию и показание. Одобрение за рубежом само по себе не подтверждает доступность прав в РФ.'],
      trial:['Углубить клинический разбор','Запросить полный отчёт и правила досрочного анализа. Решение комитета не заменяет итоговую оценку величины эффекта и безопасности.'],
      stop:['Приостановить продвижение','Проверить охват ограничения по протоколам и дозам. Для пересмотра нужно последующее решение о снятии ограничений.'],
      withdrawal:['Пересмотреть доступность','Уточнить коммерческую причину и затронутую территорию. Отзыв в одной юрисдикции не устанавливает клиническую неэффективность.']
    })[e.type];
    function detail(){
      const chain=q('.fht-chain');
      if(chain)chain.innerHTML=shown.length?'<span>Перейти к продукту</span>'+[...new Set(shown.map(family))].map(name=>{
        const items=shown.filter(v=>family(v)===name),tail=items[items.length-1];
        return '<button type="button" data-event="'+tail.id+'" aria-pressed="'+(current&&name===family(current))+'">'+enc(name)+' · '+items.length+'</button>'
      }).join(''):'';
      if(!current){
        const r=(data.empty_ranges||[]).find(r=>year>=r.start&&year<=r.end);
        panel.className='fht-card';
        panel.innerHTML='<strong>К этой дате в подборке нет событий</strong><p>'+enc(r?.reason||'Сдвиньте ползунок вправо, чтобы открыть следующие годы.')+'</p>'+(r?path(r.url,'Историческая справка'):'');
        return;
      }
      const e=current;
      panel.className='fht-card fht-'+e.type;
      const refs=[...new Set([e.url,...(e.refs||[])])];
      panel.innerHTML='<div class="fht-meta">'+ru(e.date)+'　/　'+enc(e.region)+'　/　'+(e.date_kind==='announcement'?'Сообщение спонсора':'Дата решения')+'</div>'+
        '<h3>'+enc(e.asset)+'</h3><strong>'+enc(e.title)+'</strong><p>'+enc(e.note)+'</p>'+
        '<div class="fht-then"><small>СЦЕНАРИЙ ПО ТИПУ СОБЫТИЯ · '+ru(e.date)+'</small><b>'+action(e)[0]+'</b><p>'+action(e)[1]+'</p><span>Реакция сегодняшнего правила на известное событие. Архивного прогноза нет.</span></div>'+
        '<div class="fht-refs">'+refs.map((u,i)=>path(u,i?(names.get(u)||'Дополнительный источник'):e.source)).join('')+'</div>';
    }
    function yearTo(next){
      year=Math.max(first,Math.min(last,next));
      shown=events.filter(e=>e.date<=cut());current=shown[shown.length-1]||null;
      range.value=year;range.setAttribute('aria-valuetext','По '+ru(cut()));
      q('.fht-stamp strong').textContent=year;q('.fht-stamp span').textContent='по '+ru(cut());
      q('[data-act=prev]').disabled=year===first;q('[data-act=next]').disabled=q('[data-act=end]').disabled=year===last;
      q('.fht-count').textContent='Открыто событий · '+shown.length;
      q('.fht-list').hidden=!shown.length;
      q('.fht-list div').innerHTML=shown.slice().reverse().map(e=>'<button type="button" class="fht-'+e.type+'" aria-pressed="'+(current?.id===e.id)+'" data-event="'+e.id+'"><time>'+ru(e.date)+'</time><span>'+enc(e.asset)+' · '+enc(e.title)+'</span></button>').join('');
      draw();detail();
    }
    function choose(id){
      const item=shown.find(e=>e.id===id);
      if(!item)return;
      pause();current=item;draw();
      box.querySelectorAll('[data-event]').forEach(g=>g.setAttribute('aria-pressed',String(+g.dataset.event===id)));
      detail();
    }
    function advance(){
      if(!box.isConnected){dispose();return;}
      if(year>=last){pause();return;}
      yearTo(year+1);
      if(year===last){pause();return;}
      timer=setTimeout(advance,shown.some(e=>e.year===year)?1500:190);
    }
    function dispose(){pause();obs?.disconnect();if(mounts.get(el)===dispose)mounts.delete(el);}
    box.addEventListener('click',ev=>{
      const t=ev.target.closest('[data-event],[data-act]');if(!t)return;
      if(t.hasAttribute('data-event')){choose(+t.dataset.event);return;}
      if(t.dataset.act==='play'){
        if(timer!==null){pause();return;}
        if(year===last)yearTo(first);
        play.textContent='Ⅱ Пауза';play.setAttribute('aria-pressed','true');
        timer=setTimeout(advance,450);return;
      }
      pause();yearTo(t.dataset.act==='end'?last:year+(t.dataset.act==='prev'?-1:1));
    });
    box.addEventListener('keydown',ev=>{
      const point=ev.target.closest('.fht-dot');
      if(point&&['Enter',' '].includes(ev.key)){ev.preventDefault();choose(+point.dataset.event);}
      if(ev.key==='Escape')pause();
    });
    range.addEventListener('input',()=>{pause();yearTo(+range.value);});
    if(typeof ResizeObserver==='function'){
      obs=new ResizeObserver(()=>{if(Math.abs(grid.clientWidth-width)>1&&grid.clientWidth>0)draw();});
      obs.observe(grid);
    }
    mounts.set(el,dispose);pause();yearTo(last);
    return dispose;
  }
  window.fastTimeline=fastTimeline;
})();
