/* Read-only views of controller records. No model-generated completion labels. */
(()=>{
'use strict';
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const array=value=>Array.isArray(value)?value:[];
function safeURL(value){
 try{const u=new URL(String(value));return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password?u.href:null}catch{return null}
}
function evidence(item){
 const links=array(item.links).map(link=>{const url=safeURL(link?.url);return url?'<a href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">'+esc(link.label||'Источник')+' ↗</a>':''}).filter(Boolean);
 const technical=[item.source_path?'Запись: '+item.source_path:'',item.result_sha256?'SHA-256 результата: '+item.result_sha256:''].filter(Boolean);
 const data=item.details&&typeof item.details==='object'?JSON.stringify(item.details,null,2):'';
 if(!links.length&&!technical.length&&!data)return '';
 return '<details class="execution-evidence"><summary>Исходные данные и результат</summary>'+links.map(link=>'<p>'+link+'</p>').join('')+
 (data?'<pre class="execution-values">'+esc(data.slice(0,16000))+'</pre>'+(data.length>16000?'<p>Показан фрагмент; полная запись находится в данных досье.</p>':''):'')+
 technical.map(value=>'<p class="execution-proof">'+esc(value)+'</p>').join('')+'</details>';
}
function render(summary,options={}){
 if(!summary||summary.schema!=='execution-summary/1')return '<details class="execution-summary"><summary><strong>Что реально выполнено</strong></summary><p>Для этой версии досье сводка выполнения недоступна. Отсутствие записи не подтверждает, что этап был выполнен или не требовался.</p></details>';
 const items=array(summary.items);
 return '<details class="execution-summary" data-execution-summary><summary><strong>'+esc(summary.title||'Что реально выполнено')+'</strong>'+(summary.mode?'<span class="execution-mode">'+esc(summary.mode)+'</span>':'')+'</summary>'+
 (options.scenario?'<p class="execution-note">Сводка относится к сохранённому досье. Текущая пользовательская гипотеза в неё не включена.</p>':'')+
 (summary.summary?'<p class="execution-overview">'+esc(summary.summary)+'</p>':'')+
 (items.length?'<ul class="execution-items">'+items.map(item=>'<li><div class="execution-row"><strong>'+esc(item.label||'Этап')+'</strong><span class="execution-state">'+esc(item.status_label||'Состояние не установлено')+'</span></div>'+(item.reason?'<p>'+esc(item.reason)+'</p>':'')+evidence(item)+'</li>').join('')+'</ul>':'<p>Записи о выполнении отдельных этапов отсутствуют.</p>')+
 (summary.unselected_catalog_methods?'<p>Методов в каталоге, не назначенных этому досье: '+esc(summary.unselected_catalog_methods)+'. Их применимость не установлена.</p>':'')+
 '<p class="execution-note">Сводка показывает сохранённые действия и ограничения. Выполненный расчёт сам по себе не подтверждает достоверность исходных данных.</p></details>';
}
function availability(snapshot){
 if(!snapshot||!Array.isArray(snapshot.components))return '<p>Состояние компонентов сейчас не установлено. Проверка при выполнении остаётся обязательной.</p>';
 const date=new Date(snapshot.checked_at),time=Number.isNaN(date.getTime())?'':date.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit',second:'2-digit'});
 return '<div class="execution-availability-head"><strong>Доступность перед запуском</strong><small>'+esc(snapshot.mode||'')+(time?' · '+esc(time):'')+'</small></div><ul class="execution-components">'+snapshot.components.map(item=>'<li><strong>'+esc(item.label||'Компонент')+'</strong><span>'+esc(item.detail||item.status_label||'Состояние не установлено')+'</span></li>').join('')+'</ul><small>Это предварительная проверка. Фактически выполненные этапы будут указаны в досье.</small>'+
 (array(snapshot.caveats).length?'<details class="execution-evidence"><summary>Границы проверки</summary>'+snapshot.caveats.map(note=>'<p>'+esc(note)+'</p>').join('')+'</details>':'');
}
function mountAvailability(root,call,getMode){
 if(!root)return {refresh:()=>Promise.resolve()};
 let serial=0,pending=null,pendingMode=null;
 root.innerHTML='<div data-availability-body role="status">Проверяю доступность компонентов…</div><button type="button" class="execution-refresh" data-availability-refresh>Обновить состояние</button>';
 const body=root.querySelector('[data-availability-body]'),button=root.querySelector('[data-availability-refresh]');
 async function refresh(){
  if(!root.isConnected)return;
  const mode=String(getMode()).toUpperCase();
  if(pending&&pendingMode===mode)return pending;
  const ticket=++serial;pendingMode=mode;button.disabled=true;
  body.textContent='Проверяю доступность для '+mode+'…';
  pending=(async()=>{
   try{const result=await call('execution/preflight',{mode});if(root.isConnected&&ticket===serial)body.innerHTML=availability(result)}
   catch{if(root.isConnected&&ticket===serial)body.textContent='Не удалось проверить доступность. Запрос можно отправить; состояние каждого этапа будет записано при выполнении.'}
   finally{if(ticket===serial){pending=null;pendingMode=null;if(root.isConnected)button.disabled=false}}
  })();
  return pending;
 }
 button.addEventListener('click',()=>refresh());
 refresh();
 return {refresh};
}
window.radarExecution={render,availability,mountAvailability};
})();
