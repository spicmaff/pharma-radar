"use strict";
const pal=['#9bbffc','#d5b3f5','#dffc84','#f7aa81','#7bcdc1','#f6df98'], maps=['license_import','license_local_manufacture','contract_manufacture','own_development','outside'], short=['Импорт','Локализация','Контракт','Разработка','Отказ'], col=k=>pal[maps.indexOf(k)]||'#b8c2bd', nameOf=k=>short[maps.indexOf(k)]||k;
const q=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)], e=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
const num=(x,k=2)=>x==null?'—':Number(x).toLocaleString('ru-RU',{maximumFractionDigits:k}), mn=x=>x==null?'—':num(x/1e6), pct=v=>v==null?'нет оценки':num(100*v,1)+'%', plus=x=>x>0?'+'+num(x):num(x), color=(x,c)=>'<span style="color:'+c+'">'+e(x)+'</span>';
const legend=items=>'<div class="legend">'+items.map(([label,c])=>'<span style="--c:'+c+'">'+e(label)+'</span>').join('')+'</div>';
const svg=(w,h,content,title)=>'<div class="scroll"><div class="plot"><svg role="img" class="chart" viewBox="0 0 '+w+' '+h+'" aria-label="'+e(title)+'">'+content+'</svg></div></div>';
const txt=(x,y,t,c='#b8c2bd',size=14,a='start',bold=false)=>'<text x="'+x+'" y="'+y+'" fill="'+c+'" font-size="'+size+'" text-anchor="'+a+'" font-weight="'+(bold?700:400)+'">'+e(t)+'</text>';
const line=(x,y,x2,y2,c='#354241',w=1)=>'<line x1="'+x+'" y1="'+y+'" x2="'+x2+'" y2="'+y2+'" stroke="'+c+'" stroke-width="'+w+'"/>';
const tip=t=>' data-tip="'+e(t)+'"><title>'+e(t)+'</title>';
const dot=(x,y,r,c,t)=>'<circle cx="'+x+'" cy="'+y+'" r="'+r+'" fill="'+c+'"'+tip(t)+'</circle>';
const rect=(x,y,w,h,c,t)=>'<rect x="'+x+'" y="'+y+'" width="'+Math.max(0,w)+'" height="'+Math.max(0,h)+'" fill="'+c+'"'+tip(t)+'</rect>';
const bend=(x,y,X,Y,w,c,opacity,title)=>'<path d="M'+x+' '+y+' C'+(x+(X-x)*.44)+' '+y+' '+(X-(X-x)*.44)+' '+Y+' '+X+' '+Y+'" fill="none" stroke="'+c+'" stroke-width="'+w+'" opacity="'+opacity+'"'+tip(title)+'</path>';
const bar=(l,n,max,c,caption)=>'<div class="bar"><span>'+e(l)+'</span><i><b style="background:'+c+';width:'+(max>0?100*Math.min(1,Math.max(0,n/max)):0)+'%"></b></i><span class="numeric">'+e(caption??num(n))+'</span></div>';
function curves(data,kind='share'){
 let share=kind==='share', keys=maps.slice(0,4), vals=data.flatMap(r=>keys.map(k=>r.v[k])).filter(Number.isFinite);
 if(!vals.length)return '<p>Недостаточно данных для расчёта.</p>';
 let lo=Math.min(...vals,0),hi=Math.max(...vals,0),scale=Math.max(hi-lo,1),x=t=>66+656*t,y=v=>35+258*(hi-v)/scale,g='';
 for(let i=0;i<=4;i++){let v=lo+scale*i/4;g+=line(66,y(v),722,y(v))+txt(56,y(v)+4,num(Math.abs(v)<50000?0:v/1e6,1),'#b8c2bd',13,'end')}
 g+=line(66,y(0),722,y(0),'#82918d')+txt(66,16,'NPV, млн ₽');
 for(let i=0;i<=4;i++)g+=txt(x(i/4),318,(share?i*25+'%':i*6+' мес.'),'#b8c2bd',13,'middle');
 keys.forEach(k=>{let pts=data.filter(r=>Number.isFinite(r.v[k]));if(!pts.length)return;
 g+='<polyline stroke-linejoin="round" points="'+pts.map(r=>x(r.t)+','+y(r.v[k])).join(' ')+'" stroke="'+col(k)+'" fill="none" stroke-width="2.8"/>';
 for(let r of pts)g+=dot(x(r.t),y(r.v[k]),share?3:2.5,col(k),nameOf(k)+' · '+(share?pct(r.t):Math.round(24*r.t)+' мес.')+' · '+mn(r.v[k])+' млн ₽')});
 return svg(764,336,g,'Дисконтированный денежный поток по четырём маршрутам')+legend(keys.map(k=>[nameOf(k),col(k)]))}
function routePlot(r){
 let g='', seen=new Set(), by=r.scenarios.map(s=>Object.entries(s.values_rub).filter(([k,v])=>Number.isFinite(v)&&!Object.hasOwn(s.excluded||{},k)).sort((a,b)=>b[1]-a[1]));
 for(let i=0;i<3;i++){let x=142+i*310;g+=txt(x,22,['Низкий спрос','Базовый спрос','Высокий спрос'][i],'#f2f1e9',17,'middle',true);by[i].forEach(([k,v],j)=>{let y=65+60*j, c=col(k);seen.add(k);
 if(i<2){let a=by[i+1].findIndex(o=>o[0]===k);if(a>=0)g+=bend(x+83,y,x+227,65+60*a,4,c,.68,nameOf(k))}
 g+=rect(x-83,y-21,166,42,r.scenarios[i].leaders.includes(k)?c:'#202a29',nameOf(k))+txt(x-73,y+5,nameOf(k),r.scenarios[i].leaders.includes(k)?'#101414':c,13,'start',true)+txt(x+73,y+5,mn(v),r.scenarios[i].leaders.includes(k)?'#101414':'#f2f1e9',13,'end',true)})}
 return svg(904,340,g,'Порядок вариантов по NPV в каждом сценарии')+'<p class="fine">В ячейках указан NPV в млн ₽. Цветная заливка отмечает экономического лидера. Линии связывают один вариант при разном спросе.</p>'}
function matrixPlot(rows,fields){
 let data=rows.slice().sort((a,b)=>Object.values(b.fields).filter(Boolean).length-Object.values(a.fields).filter(Boolean).length||a.nct.localeCompare(b.nct)),g='',cw=652/Math.max(1,data.length);
 if(!rows.length)return '<p>К выбранной дате подтверждённых снимков нет.</p>';
 let rad=Math.min(5,cw*.38);
 Object.entries(fields).forEach(([key,label],i)=>{let y=40+i*32,n=0;
 g+=txt(0,y+5,label,'#293836',15);data.forEach((r,j)=>{let b=r.fields[key],x=164+(j+.5)*cw;n+=Number(b);g+=dot(x,y,b?rad:rad*.67,b?'#34664d':'#b65b36',r.nct+' · '+label+' · '+(b?'есть':'нет'))});
 g+=txt(894,y+5,n+' / '+rows.length,'#263d38',14,'end',true)});
 g+=txt(164,14,'Один столбец — одно исследование','#485d55',14);
 return svg(900,325,g,'Заполненность девяти полей в исследованиях')+legend([['Заполнено','#34664d'],['Не указано или неприменимо','#b65b36']])}
function flow(r){
 let a=r.contributions;
 if(a.some(x=>x.before<0||x.after<0))return '<p>Есть отрицательные вклады. Смотрите таблицу изменений ниже.</p>';
 let left=a.filter(x=>x.before>0),right=a.filter(x=>x.after>0),ratio=244/Math.max(1,r.baseline.value,r.optimal.value),yy=[0,0],g='',before={},after={};
 let which=t=>({added:'#dffc84',removed:'#d5b3f5',kept:'#9bbffc'}[t]);
 [left,right].forEach((ar,i)=>{let x=i?548:95,s=i?after:before,v=i?r.optimal.value:r.baseline.value;yy[i]=296-v*ratio;
 g+=txt(x+48,22,i?'После отбора':'До отбора','#b8c2bd',15,'middle');for(let o of ar){let value=i?o.after:o.before,h=value*ratio,y=yy[i];s[o.id]=[y+h/2,h];g+=rect(x,y,96,h,which(o.change),o.name+' · '+num(value))+(h>19?txt(x+48,y+h/2+5,o.id+' · '+num(value),'#101414',14,'middle',true):'');yy[i]+=h}
 g+=txt(x+48,337,num(v),'#f2f1e9',32,'middle',true)});
 let paths='';for(let o of a){let l=before[o.id],r2=after[o.id],c=which(o.change);
 if(l&&r2)paths+=bend(191,l[0],548,r2[0],l[1],c,.22,o.name+' · сохранено '+num(o.before));
 else if(l)paths+=bend(191,l[0],288,70,l[1],c,.28,o.name+' · исключено '+num(o.before));
 else if(r2)paths+=bend(454,70,548,r2[0],r2[1],c,.28,o.name+' · добавлено '+num(o.after))}
 g+=rect(291,134,157,80,'#101414','Изменение NPV')+txt(369,166,plus(r.delta),'#dffc84',34,'middle',true)+txt(369,193,'млн ₽ NPV','#b8c2bd',15,'middle');
 return svg(740,357,paths+g,'Состав и изменение стоимости портфеля')+legend([['Сохранили',pal[0]],['Исключили',pal[1]],['Добавили',pal[2]]])}
function grid(r){let xs=[...new Set(r.grid.map(x=>x.budget_limit))],ys=[...new Set(r.grid.map(x=>x.capacity_limit))].reverse(),m=Math.max(...r.grid.map(x=>x.value),1),w=594/xs.length,h=242/ys.length,g=txt(5,16,'Мощность, ед.');
 for(let [i,v] of xs.entries())g+=txt(63+(i+.5)*w,297,num(v,1),'#b8c2bd',12,'middle');
 for(let [i,v] of ys.entries())g+=txt(51,32+(i+.5)*h+4,num(v,1),'#b8c2bd',12,'end');
 for(let v of r.grid){let x=63+xs.indexOf(v.budget_limit)*w,y=31+ys.indexOf(v.capacity_limit)*h,t=v.value/m;
 let c='rgb('+[36+186*t,51+200*t,51+81*t].map(Math.round).join(',')+')';
 g+=rect(x,y,w-2,h-2,c,'Бюджет '+num(v.budget_limit)+' · Мощность '+num(v.capacity_limit)+' · '+v.selected.join(' + ')+' · '+num(v.value)+' млн ₽')+txt(x+w/2,y+h/2+4,num(v.value,0),t>.42?'#101414':'#e9eee3',11,'middle');
 if(v.budget_limit===r.inputs.budget&&v.capacity_limit===r.inputs.capacity)g+='<rect x="'+x+'" y="'+y+'" width="'+(w-2)+'" height="'+(h-2)+'" fill="none" stroke="#d5b3f5" stroke-width="3"/>'}
 return svg(678,330,g+txt(655,322,'Бюджет, млн ₽','#b8c2bd',14,'end'),'Максимальный NPV при разных ограничениях')}
function timeline(rows,company){
 const arr=rows.filter(x=>x.status==='eligible'&&x.label).sort((a,b)=>a.cutoff.localeCompare(b.cutoff));
 const day=86400000,first=Date.UTC(2019,0,1),end=Date.UTC(2025,0,1),pos=d=>202+765*(Date.parse(d)-first)/(end-first);
 let h=arr.length*42+66,g='';
 for(let j=2019;j<=2025;j++){let x=pos(j+'-01-01');g+=line(x,30,x,h-19,'#364342')+txt(x,19,j,'#b8c2bd',14,'middle')}
 for(let [j,r] of arr.entries()){let a=pos(r.cutoff),b=pos(r.label.date),y=54+42*j,c=r.outcome===1?pal[2]:pal[1],label=r.asset+' · '+r.cutoff+' → '+r.label.date+' · '+r.label.note;
 g+=txt(1,y+5,r.asset,'#f2f1e9',14,'start',true)+line(202,y,967,y,'#25312e')+line(a,y,b,y,c,2)+dot(a,y,5,pal[0],r.cutoff+' · '+r.study)+rect(b-4,y-6,8,12,c,label)+txt(1060,y+5,r.lag_days+' дн.','#f2f1e9',14,'end')}
 return svg(1070,h,g,'Время от отчёта до зарегистрированного действия')+legend([['Публикация исходных данных',pal[0]],[company?'Продвижение заявки':'Положительное голосование',pal[2]],[company?'Сворачивание':'Отрицательное голосование',pal[1]]])+fine('Интервал между выбранными публичными датами не измеряет длительность внутреннего решения. Для нескольких программ дата сообщения отличается от фактического события.')}

function reviewMap(d){
 let g='',names=[...new Set(d.rows.map(r=>r.name))],states={match:pal[2],mismatch:pal[3],disagreement:pal[1],missing:'#53605d',different_packet:pal[5],abstained:pal[0],mixed_policies:pal[4]};
 g+=txt(5,27,'Досье');short.slice(0,4).forEach((s,j)=>g+=txt(268+177*j,27,s,'#b8c2bd',13,'middle'));
 names.forEach((name,j)=>{let y=63+39*j;g+=txt(5,y+5,name,'#f2f1e9',15,'start',true)+line(186,y+19,888,y+19);
 for(let i=0;i<4;i++){
 let r=d.rows.find(t=>t.name===name&&t.route===maps[i]),x=268+177*i;
 let hint=name+' · '+short[i]+' / '+['a','b','machine'].map(k=>({a:'A',b:'B',machine:'Система'}[k])+' — '+(d.choices[r[k]]||r[k]||'нет ответа')).join(' / ');
 for(let [idx,k] of ['a','b','machine'].entries()){
 let c=!r[k]?'#3e4948':k==='machine'?pal[0]:r[k]==='abstain'||r[k]==='different_packet'?pal[5]:r[k]===r.machine?pal[2]:pal[3];
 g+=dot(x+(idx-1)*24,y,8,c,hint)}
 g+=rect(x-33,y+12,66,2,states[r.status],hint)
 }});
 return svg(900,294,g,'Оценки двух рецензентов и системы по каждому маршруту')+legend([['Нет ответа','#53605d'],['Система',pal[0]],['Согласие с системой',pal[2]],['Расхождение',pal[3]],['Исключено',pal[5]]])+fine('Три точки в каждой ячейке показывают ответы A, B и системы слева направо. Подчёркивание отмечает общий результат. Фиолетовая линия означает спор между рецензентами. Наведите курсор для чтения решений.')
}
function runtimeChart(t){
 let g='',x=v=>143+v*2.94;
 for(let m=0;m<=250;m+=50)g+=line(x(m),38,x(m),250)+txt(x(m),24,m+' мс','#b8c2bd',12,'middle');
 for(let [i,cap] of [5,20].entries()){
 let y=88+i*111,c=pal[i*2],s=t.timing[cap],rows=t.cases.filter(r=>r.cap===cap).sort((a,b)=>a.duration_ms-b.duration_ms);
 g+=txt(0,y-10,'Лимит '+cap,'#f2f1e9',16,'start',true)+txt(0,y+13,'p95  '+num(s.p95,1)+' мс',c,13);
 let bins={};for(let r of rows){let cell=Math.round(r.duration_ms/3),idx=bins[cell]||0;bins[cell]=idx+1;
 g+=dot(x(3*cell),y+(idx%2?-1:1)*Math.ceil(idx/2)*7,3.25,c,assets[r.asset_id]+' · '+short[maps.indexOf(r.route)]+' · серия '+r.rep+' · '+num(r.duration_ms,2)+' мс')}
 g+=line(x(s.median),y-39,x(s.median),y+39,'#fff',1.2)+txt(x(s.median)+8,y-35,num(s.median,1)+' мс','#f2f1e9',13)
 }
 return svg(907,260,g,'Длительность сравнения пяти политик на одном маршруте')+fine('Одна точка — пять политик на одном маршруте. Белая линия обозначает медиану. В 95% сравнений время не превысило p95. Каждая группа содержит 72 замера на локальной копии без внешних запросов. Для группировки точек время округлено до 3 мс.')+fine(t.matching_decisions+' из 720 ветвей в трёх повторных сериях совпали с эталоном по решению и хешу входного набора. Повторяемость сама по себе не подтверждает качество решения.')
}
