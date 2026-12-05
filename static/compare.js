;(() => {
"use strict";
// Frozen manifest extracted from Form_A.html and Form_B.html. No responses are embedded.
const M={"version":"BR1-5fa154f03ab888498ad644a7","header":["version","reviewer_id","item","asset_id","drug","nct","territory","route","manifest","decision","same_packet"],"choices":{"request_expert":"Запросить экспертизу из-за недостатка оснований","defer_route":"Отложить маршрут из-за подтверждённого препятствия","defer_pending_expert":"Отложить до проверки отрицательного свидетельства","defer_route_under_scenario":"Отложить при указанных экономических предпосылках","shortlist_for_review":"Включить в предварительный отбор для проверки","abstain":"Не могу оценить, исключить из сравнения"},"routes":{"license_import":"Лицензия и импорт","license_local_manufacture":"Лицензия и местный выпуск","contract_manufacture":"Контрактное производство","own_development":"Собственная разработка"},"assets":[["capivasertib","Capivasertib","NCT04305496","RU","0076e26c297c7a0c8cd51f229d7bf21d11dafbe0c46028e09108eaef16f845fe"],["donanemab","Donanemab","NCT04437511","RU","e6e6f5c27d55e5dd547f8e4a0cfd32a13c665517fa5a41bf501bde33b7f351ae"],["lecanemab","Lecanemab","NCT03887455","RU","b4e7011cd97e2a2a6cf20e53b17e91338f16ad255be3bd3bd8bd26866bcd9564"],["nct03318523","Cinpanemab","NCT03318523","RU","bff87d6977915c33ed72b566f035c286d0b1d5113bcc6f98afaff771a9daa2ce"],["nct04881760","Retatrutide","NCT04881760","RU","753df8846f413d392f51427fafbf49e318add086a1c4abdc8fad675a1356a86f"],["nct05051579","Orforglipron","NCT05051579","RU","e8042021e742be46a49a6d3733fdded4babb4ca61e3c8a64cdc280acd1a9be1d"]],"pairs":[[0,2,"I-83714c04ef292d4e24","I-f8b1d1f502d6346353"],[0,0,"I-9753506874ed4fbcfa","I-de861726782edf760c"],[0,1,"I-4810c2cab39f1677fa","I-dcd1bafa3c84dedf98"],[0,3,"I-639e2e94521b72e3e4","I-e6770f265b4a46d0ac"],[1,2,"I-7ca319e81f4e637714","I-d40f6bef2ea274f4be"],[1,0,"I-349ca7f8d81d08294b","I-7fce9d5486bb562a42"],[1,1,"I-a424d8f27cd2fd3dc7","I-645dbc9e61d2030b8f"],[1,3,"I-eeaaf0fbfcc685e671","I-244a1ed89be53210fc"],[2,2,"I-d08a838af0d2935e61","I-dc0a0fde077eeb8f30"],[2,0,"I-025b4a5191220fd13f","I-4e1ec900f03dad2bb1"],[2,1,"I-57a1ead12b402f76ab","I-156d3cfc9bf7a9ac35"],[2,3,"I-dc60244a653a996ed3","I-353ebf630b13176d6e"],[3,2,"I-d187f329af6ea4e3ae","I-159160b27c5f9c3ac0"],[3,0,"I-0a8f5e005be666a072","I-82d0c6aca0ffa03326"],[3,1,"I-0effa37f9d2cf844c1","I-6be1fab56f8abad75d"],[3,3,"I-dcb0ca1421fe64aabd","I-165f1e17896fd45287"],[4,2,"I-efc05de2fe0c2ad77e","I-2e2939a6d7cede9957"],[4,0,"I-79ab3a225c12117a8b","I-4adc6c54576b4f793f"],[4,1,"I-2ca544b1bcb77ab949","I-ab21ef7c93f9b58bb7"],[4,3,"I-c2149f69761e1153cb","I-f78a9092c066a4ad71"],[5,2,"I-b1e171af6205e1b0a3","I-b25fb034e7968298c4"],[5,0,"I-f4531b6c4d2bd5c7f9","I-8dffa67737d491ded5"],[5,1,"I-a79ac91db85dc83b7a","I-7459ddd2146904e5f9"],[5,3,"I-5bb96f94f549ffdae2","I-b0534da5769b12dcfa"]],"reviewers":["R-A-05b7930ba1","R-B-57c7dae469"]};
const routes=Object.keys(M.routes), valid=Object.keys(M.choices), limit=65536;
const index=new Map(), total=M.pairs.length;
M.pairs.forEach(([d,r,a,b],i)=>{
 const [id,drug,nct,territory,manifest]=M.assets[d];
 [a,b].forEach((item,k)=>index.set(item,{k,i,fields:[M.version,M.reviewers[k],item,id,drug,nct,territory,routes[r],manifest]}));
});
function parse(text) {
 if(typeof text!=='string'||text.length>limit)throw Error('Загрузите CSV формы A и B до 64 КБ каждый.');
 const lines=text.replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n').replace(/\n$/,'').split('\n');
 // Only the semicolon-delimited export format. None of the permitted fields contains separators.
 const split=line=>line.split(';').map(v=>v.replace(/^"([^"]*)"$/,'$1'));
 if(split(lines.shift()).join(';')!==M.header.join(';'))throw Error('Заголовок не совпадает. Нужен исходный CSV с разделителем «;».');
 if(lines.length!==total)throw Error('В каждой форме должно быть ровно 24 строки, включая пустые ответы.');
 const answers=new Map();
 let k;
 lines.forEach((line,i)=>{
  const row=split(line), x=index.get(row[2]);
  const fail=s=>{throw Error('Строка '+(i+2)+' — '+s);};
  if(row.length!==11)fail('должно быть 11 полей.');
  if(row[0]!==M.version)fail('другая версия набора.');
  if(!x||x.fields.some((v,j)=>row[j]!==v))fail('не совпадает код формы, препарат, маршрут или версия досье.');
  if(k!==undefined&&k!==x.k)fail('смешаны две разные формы.');
  k=x.k;
  if(answers.has(x.i))fail('повторяется пара «препарат и маршрут».');
  const [answer,confirmed]=row.slice(9);
  if(confirmed==='yes'?!valid.includes(answer):!['no',''].includes(confirmed)||answer!=='')fail('проверьте решение и подтверждение пакета.');
  answers.set(x.i,confirmed==='no'?'mismatch':answer||'missing');
 });
 return {k,answers};
}
const comparable=d=>valid.includes(d)&&d!=='abstain';
const fraction=(x,n)=>n?x/n:null;
function summary(answers) {
 const values=[...answers.values()], count=d=>values.filter(v=>v===d).length;
 const answered=values.filter(comparable).length, matches=count('request_expert');
 return {answered,abstain:count('abstain'),missing:count('missing'),mismatch:count('mismatch'),matches,agreement:fraction(matches,answered)};
}
function compare(text1,text2) {
 const [a,b]=[parse(text1),parse(text2)].sort((x,y)=>x.k-y.k);
 if(a.k===b.k)throw Error('Загружены две формы одного участника. Нужны A и B.');
 const rows=M.pairs.map(([d,r],i)=>{
  const A=a.answers.get(i),B=b.answers.get(i);
  return {id:M.assets[d][0],asset:M.assets[d][1],route:routes[r],A,B,match:comparable(A)&&comparable(B)?A===B:null};
 });
 const paired=rows.filter(r=>r.match!==null), n=paired.length,matches=paired.filter(r=>r.match).length;
 const expected=valid.reduce((s,key)=>s+paired.filter(r=>r.A===key).length*paired.filter(r=>r.B===key).length,0);
 const kappa=n*n===expected?null:(matches*n-expected)/(n*n-expected);
 return {version:M.version,total,A:summary(a.answers),B:summary(b.answers),pair:{n,matches,agreement:fraction(matches,n),kappa},rows};
}
async function files(f1,f2) {
 if(!f1||!f2||[f1,f2].some(f=>!f.size||f.size>limit))throw Error('Выберите два непустых CSV до 64 КБ каждый.');
 const texts=await Promise.all([f1,f2].map(f=>f.text()));
 return compare(...texts);
}
const desc={...M.choices,missing:'Нет ответа',mismatch:'Другой пакет'};
const glyph={request_expert:['◆','var(--lime)','Экспертиза'],shortlist_for_review:['▲','var(--ice)','В отбор'],defer_route:['■','var(--violet)','Отложить'],defer_pending_expert:['◩','#f6aa80','Проверить'],defer_route_under_scenario:['▣','#f6aa80','Ниже порога'],abstain:['×','var(--dim)','Отказ от оценки'],mismatch:['≠','#f6aa80','Другой пакет'],missing:['·','#91a29e','Нет ответа']};
const machine='request_expert';
const mark=k=>'<span data-v="'+k+'" style="color:'+glyph[k][1]+'">'+glyph[k][0]+'</span>';
const pct=x=>x==null?'нет данных':(100*x).toLocaleString('ru-RU',{maximumFractionDigits:1})+'%';
const css=`
.ax .rcbox{margin:16px 0;display:grid;align-items:start;grid-template-columns:minmax(0,1.8fr) minmax(255px,1fr);gap:clamp(16px,3vw,44px)}
.ax .rcrow{display:grid;grid-template-columns:minmax(112px,1.5fr) repeat(4,minmax(0,1fr));gap:3px;padding:4px;align-items:center;border-bottom:1px solid var(--line)}
.ax .rcrow[data-hot]{background:#202e2b;color:var(--lime)}
.ax .rcrow b{font-size:14px;padding-left:4px}
.ax .rcrow small{color:var(--dim);font:12px/1.22 var(--mono);text-align:center}
.ax .rcrow button{display:flex;align-items:center;justify-content:space-evenly;padding:3px 1px;font:19px/1 var(--mono);background:#17201f;border:1px solid transparent;min-height:39px;gap:1px}
.ax .rcrow button:hover{border-color:var(--ice)}
.ax .rcrow button[aria-pressed=true]{border-color:var(--lime);background:#293429}
.ax .rcrow button span{pointer-events:none}
.ax .rcdetail{border-top:1px solid var(--lime);padding-top:15px}
.ax .rcdetail h3{font-size:23px;color:var(--p);overflow-wrap:anywhere}
.ax .rcdetail div{display:grid;grid-template-columns:24px minmax(0,1fr);padding:10px 0;border-top:1px solid var(--line);font-size:14px}
.ax .rcdetail b{display:block;color:var(--dim);font:12px/1.5 var(--mono);text-transform:uppercase}
.ax .rckey{display:flex;gap:6px 14px;flex-wrap:wrap;font:13px/1.4 var(--mono);color:var(--dim);margin:12px 0}
.ax .rcfiles{display:flex;align-items:center;flex-wrap:wrap;gap:10px 20px}
.ax .rcfiles input{display:block;max-width:100%;min-width:0;width:310px;color:var(--dim);font:14px/1.4 var(--mono)}
.ax .rcfiles input::file-selector-button{cursor:pointer;border:0;border-radius:3px;background:var(--lime);color:#101414;padding:10px;margin-right:8px;font:bold 14px Arial}
.ax .rcfiles label{min-width:0;max-width:100%}
@media(max-width:940px){.ax .rcbox{grid-template-columns:minmax(0,1fr)}}
@media(max-width:570px){.ax .rcrow{grid-template-columns:repeat(4,minmax(0,1fr));padding:4px 0}.ax .rcrow b{grid-column:1/-1;font-size:13px}.ax .rcrow small{font-size:11px}.ax .rcrow button{font-size:17px}.ax .rcrow small:first-child{display:none}}
`;
function matrix(result){
 const rows=result?.rows||M.pairs.map(([d,r])=>({asset:M.assets[d][1],route:routes[r],A:'missing',B:'missing'}));
 const keys=new Set(rows.flatMap(r=>[machine,r.A,r.B]));
 return '<div class="rckey">В каждой ячейке слева направо — A, B, радар</div><div class="rcbox"><div><div class="rcrow"><small></small>'+['Импорт','Локально','Контракт','Своя разработка'].map(n=>'<small>'+n+'</small>').join('')+'</div>'+
 M.assets.map(([,drug])=>'<div class="rcrow"><b>'+drug+'</b>'+routes.map(route=>{
  const i=rows.findIndex(r=>r.asset===drug&&r.route===route),r=rows[i];
  const label=drug+' · '+M.routes[route]+'. A — '+desc[r.A]+'. B — '+desc[r.B]+'. Радар — запрос экспертизы.';
  return '<button type="button" aria-pressed="false" aria-label="'+label+'" data-route-index="'+i+'">'+mark(r.A)+mark(r.B)+mark(machine)+'</button>';
 }).join('')+'</div>').join('')+'<div class="rckey">'+[...keys].map(k=>'<span>'+mark(k)+' '+glyph[k][2]+'</span>').join('')+'</div></div><div class="rcdetail" aria-live="polite"></div></div>';
}
function draw(target,result){
 target.innerHTML=matrix(result);
 const buttons=target.querySelectorAll('[data-route-index]'), detail=target.querySelector('.rcdetail');
 function select(btn){
  const i=Number(btn.dataset.routeIndex),[d,r]=M.pairs[i],choice=result?.rows[i];
  buttons.forEach(b=>{b.setAttribute('aria-pressed',String(b===btn));b.parentElement.removeAttribute('data-hot')});
  btn.parentElement.setAttribute('data-hot','');
  detail.innerHTML='<h3>'+M.assets[d][1]+'</h3><p>'+M.routes[routes[r]]+'</p>'+[['Эксперт A',choice?.A||'missing'],['Эксперт B',choice?.B||'missing'],['Радар',machine]].map(([label,v])=>'<div>'+mark(v)+'<span><b>'+label+'</b>'+desc[v]+'</span></div>').join('');
 }
 buttons.forEach(b=>b.addEventListener('click',()=>select(b)));select(buttons[0]);
}
function mount(el) {
 el.innerHTML='<style>'+css+'</style><div class="rcfiles"><label><input type="file" aria-label="Две формы CSV" accept=".csv,text/csv" multiple></label><button type="button" hidden>Очистить ответы</button></div><div role="status" aria-live="polite"></div><div class="rcplot"></div><p>Радар запросил экспертизу во всех 24 случаях. Совпадение с этим действием не измеряет правильность решения. В расчёт входят только подтверждённые пакеты с выбранным действием.</p>';
 const input=el.querySelector('input'), out=el.querySelector('[role=status]'), plot=el.querySelector('.rcplot'), clear=el.querySelector('button');
 let epoch=0;
 function reset(){++epoch;clear.hidden=true;input.value='';out.textContent='';draw(plot,null)}
 clear.addEventListener('click',reset);reset();
 input.addEventListener('change',async()=>{
  const t=++epoch;
  out.textContent='';clear.hidden=false;draw(plot,null);
  try {
   if(input.files.length!==2)throw Error('Выберите одновременно два файла CSV, по одному для каждого эксперта.');
   const result=await files(...input.files);
   if(t!==epoch)return;
   const p=result.pair;
   const row=(label,r)=>'<p><strong>'+label+'</strong> · решений '+r.answered+'/24 · отказов '+r.abstain+' · пропусков '+r.missing+' · другой пакет '+r.mismatch+'. Совпало с запросом экспертизы '+r.matches+' из '+r.answered+' ('+pct(r.agreement)+').</p>';
   out.innerHTML='<h3>Согласие экспертов · '+pct(p.agreement)+'</h3><p>Совпадений '+p.matches+' из '+p.n+' сопоставимых пар. κ Коэна '+(p.kappa===null?(p.n?'не определена при одной общей категории':'не определена без пар'):p.kappa.toLocaleString('ru-RU',{maximumFractionDigits:3}))+'.</p>'+row('A',result.A)+row('B',result.B);
   draw(plot,result);
  }catch(err){if(t===epoch)out.textContent=err.message;}
 });
}
globalThis.RadarCompare=Object.freeze({version:M.version,compare,files,mount});
})();
