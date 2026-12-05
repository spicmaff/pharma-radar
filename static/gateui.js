;(()=>{
'use strict';
const esc=t=>String(t??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const domains={clinical:'Клиника',regulatory:'Регистрация',rights:'Права',cmc:'Производство',market:'Рынок',competition:'Конкуренты'};
const routes={license_import:'Лицензия и импорт',contract_manufacture:'Контрактное производство',license_local_manufacture:'Лицензия и местный выпуск',own_development:'Своя разработка'};
const scopeFields={company:['Компания',180],company_version:['Версия профиля компании',100],territory:['Территория',100],site:['Площадка или модель поставок',180],horizon:['Горизонт решения',120],indication:['Показание',400],population:['Целевая группа',400]};
const missing=v=>/^(?:unspecified|unknown|n\/a|не указано|—|-)?$/i.test(String(v??'').trim());
const iso=t=>new Date(t).toISOString().slice(0,10);
const id=()=> 'gate-'+Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('');
const validPerson=s=>/^[A-Za-z0-9][A-Za-z0-9._@:-]{0,127}$/.test(s)&&!/^(operator|reviewer|admin|system|anonymous)$/i.test(s);
function mountGate(el,run,call,applyScope){
 const S=run?.state?.G?.scope||{},src=(run?.state?.K?.sources||[]).filter(s=>s.integrity==='verified'&&s.id&&/^[a-f0-9]{64}$/.test(s.hash));
 const queue='<a class="axlink" href="/#science/reviews/'+encodeURIComponent(S.asset_id||'')+'">Очередь экспертов ↗</a>';
 el.innerHTML='<details class="axmore gx"><summary>Независимая проверка маршрута</summary><div class="gxwork"></div></details>';
 const q=x=>el.querySelector(x),work=q('.gxwork');
 if(!run?.result||run.state.G.cutoff||run.request?.cutoff||run.mode==='AS-OF'||run.mode==='BENCHMARK'||!src.length||!S.asset_id||!Object.hasOwn(routes,S.route)){
  work.innerHTML='<p>Для назначения нужен завершённый текущий прогон с проверенным снимком источника. Исторические и учебные прогоны исключены.</p>'+queue;return
 }
 const now=Date.now(),day=86400000,sourceLabel=(s,i)=>[i+1,s.provider||'Источник',String(s.captured_at||'').slice(0,10),String(s.id).slice(0,10)].join(' · ');
 const field=(key,label,max=128,val='',type='text',attrs='')=>'<label>'+label+'<input data-g="'+key+'" type="'+type+'" maxlength="'+max+'" value="'+esc(val)+'" autocomplete="off" required '+attrs+'></label>';
 const options=(obj)=>Object.entries(obj).map(([key,label])=>'<option value="'+esc(key)+'">'+esc(label)+'</option>').join('');
 const info='<p>Подготовьте один вопрос для двух разных специалистов. Каждое назначение отдельно сохраняется во внутренней очереди. Сообщения не отправляются. Идентификаторы сами по себе не подтверждают независимость специалистов.</p>';
 work.innerHTML=info+'<div class="axk">'+esc(S.asset_id)+' · '+esc(routes[S.route])+'</div><div class="gxfields"><div class="axinputs">'+Object.entries(scopeFields).map(([k,[label,n]])=>field(k,label,n,missing(S[k])?'':S[k])).join('')+
  '<label>Раздел<select data-g="domain">'+options(domains)+'</select></label><label>Исходный снимок<select data-g="source_id">'+src.map((s,i)=>'<option value="'+esc(s.id)+'">'+esc(sourceLabel(s,i))+'</option>').join('')+'</select></label>'+
  field('locator','Страница, раздел или поле источника',230)+field('as_of','Дата среза, UTC',10,iso(now),'date','max="'+iso(now)+'"')+field('revisit_on','Пересмотр, UTC',10,iso(now+30*day),'date','min="'+iso(now+day)+'"')+
  field('due','Ответ до, местное время',32,'','datetime-local')+field('a','Идентификатор эксперта A')+field('b','Идентификатор эксперта B')+'</div><p class="gxsource"></p></div>'+
  '<div class="axactions"><button type="button" class="gxprep">Подготовить пару</button>'+queue+'</div><p class="gxmsg" role="status"></p><div class="gxpreview"></div>';
 const item=k=>q('[data-g="'+k+'"]'),val=k=>item(k).value.trim(),prep=q('.gxprep'),msg=q('.gxmsg'),preview=q('.gxpreview'),inputs=[...el.querySelectorAll('[data-g]')];
 const srcPick=()=>src.find(s=>s.id===val('source_id'));
 function showSource(){let s=srcPick();q('.gxsource').textContent=(s.url||s.provider||'')+' · SHA-256 '+s.hash.slice(0,16)+'…';item('as_of').min=String(s.captured_at||'').slice(0,10)}
 showSource();
 const openDomain=(run.result.unresolved||[]).find(d=>Object.hasOwn(domains,d));if(openDomain)item('domain').value=openDomain;
 let draft=null,busy=false,locked=false;
 function enable(){for(let e of inputs)e.disabled=busy||locked;prep.disabled=busy||locked;[...preview.querySelectorAll('[data-gsend]')].forEach(b=>b.disabled=busy||!!draft?.done[b.dataset.gsend])}
 function invalidate(){if(locked||busy)return;draft=null;preview.innerHTML='';msg.textContent='';showSource()}
 for(const e of inputs)e.oninput=e.onchange=invalidate;
 async function create(i){
  if(!draft||busy||draft.done[i])return;
  const body=draft.bodies[i];
  if(new Date(body.due_at).getTime()<=Date.now()){msg.textContent='Срок ответа прошёл. Проверьте очередь и подготовьте новое назначение.';return}
  if(!window.confirm('Создать внутреннее задание для '+body.assignee+'?\n'+body.question+'\nСрок '+new Date(body.due_at).toLocaleString('ru-RU')+'.'))return;
  locked=true;busy=true;enable();msg.textContent='Создаю задание…';
  try{
   const result=await call('expert/create',body);
   if(!result?.id||result.assignee!==body.assignee)throw Error('Не получено подтверждение назначения.');
   draft.done[i]=result.id;q('[data-gsend="'+i+'"]').textContent='Создано · '+body.assignee;
   q('.gxids').textContent=draft.done.map((v,k)=>v?draft.bodies[k].assignee+' — '+v:'').filter(Boolean).join(' · ');
   msg.textContent=draft.done.every(Boolean)?'Оба задания в очереди. После ответов проверьте и примите каждое заключение. Затем повторите прогон с теми же условиями.':'Одно задание создано. Второе требует отдельного подтверждения.';
  }catch(err){msg.textContent=(err.message||'Назначение не подтверждено.')+' Проверьте очередь. Повтор этой кнопкой сохранит идентификатор запроса.'}
  finally{busy=false;enable()}
 }
 prep.onclick=async()=>{
  if(busy||locked)return;
  invalidate();
  for(const field of inputs){if(!field.reportValidity())return}
  const names=[val('a'),val('b')];
  if(!names.every(validPerson)||names[0].toLowerCase()===names[1].toLowerCase()){msg.textContent='Укажите два разных персональных идентификатора латиницей.';return}
  const due=new Date(val('due'));
  if(!Number.isFinite(+due)||+due<=Date.now()||iso(due)>=val('revisit_on')){msg.textContent='Срок ответа должен быть в будущем и до начала даты пересмотра по UTC.';return}
  const scope={asset_id:S.asset_id,route:S.route};for(const key of Object.keys(scopeFields)){if(missing(val(key))){msg.textContent='Уточните поле «'+scopeFields[key][0]+'».';return}scope[key]=val(key)}
  const plan={scope,domain:val('domain'),source_id:val('source_id'),locator:val('locator'),as_of:val('as_of'),revisit_on:val('revisit_on')};
  busy=true;enable();msg.textContent='Сверяю снимок и версию досье…';
  try{
   const t=await call('expert/gate-template',plan);
   if(!t?.question||t.asset_id!==scope.asset_id||t.source_ref!=='PRG1|'+plan.source_id+'|'+srcPick().hash+'|'+plan.locator||!t.decision_ref.startsWith('PRG1:'+plan.domain+':'))throw Error('Снимок или область решения изменились. Обновите прогон.');
   draft={bodies:names.map(assignee=>({...t,assignee,due_at:due.toISOString(),idempotency_key:id()})),done:[null,null]};
   msg.textContent='Черновик готов. Назначений пока нет.';
   preview.innerHTML='<div class="axk">Досье v'+esc(t.dossier_revision)+' · '+esc(domains[plan.domain])+'</div><h3>'+esc(t.question)+'</h3><p>'+esc(t.decision)+'</p><p>'+esc(t.missing_evidence)+'</p><p>'+esc(t.challenge)+'</p><p>Источник · '+esc(t.source_ref)+'</p><p>Сохраните параметры для повторного прогона. Изменение области, версии или снимка требует новой проверки.</p><div class="axactions">'+names.map((n,i)=>'<button type="button" data-gsend="'+i+'">Назначить '+esc(n)+'</button>').join('')+'<button type="button" class="gxsave">Скачать параметры</button>'+(typeof applyScope==='function'?'<button type="button" class="gxapply">Применить к следующему запуску</button>':'')+'</div><p class="gxids"></p>';
   preview.querySelectorAll('[data-gsend]').forEach(b=>b.onclick=()=>create(+b.dataset.gsend));
   q('.gxsave').onclick=()=>{let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(plan,null,2)],{type:'application/json'}));a.download='Radar_scope.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)};
   if(q('.gxapply'))q('.gxapply').onclick=()=>applyScope({...scope});
   el.dispatchEvent(new CustomEvent('gate-scope',{detail:{scope:{...scope}},bubbles:true}));
  }catch(err){msg.textContent=err.message||'Не удалось подготовить задания.'}
  finally{busy=false;enable()}
 };
}
globalThis.mountGate=mountGate;
})();
