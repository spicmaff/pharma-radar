"use strict";
(() => {
  const title = {
    population:"Популяция", intervention:"Вмешательство",comparator:"Сравнение",endpoint:"Исход",metric:"Показатель",
    outcome:"Исход",estimand:"Estimand",time:"Горизонт",time_horizon:"Горизонт",unit:"Единица измерения",
    analysis_set:"Популяция анализа",evidence_family:"Семейство доказательств",incomparable:"Несопоставимые утверждения",
    insufficient:"Недостаточно данных",dispute:"Прямое противоречие",compatible:"Совместимые утверждения",
    same_study:"Одно исследование", interval_type:"Тип интервала", model:"Статистическая модель",
    same_reported_fact:"Повтор одного факта в источнике",comparable_descriptions:"Области утверждений согласуются",
    same_snapshot:"Общий снимок документа",shared_trial_family:"Одно семейство исследования",shared_report_identifier:"Общая публикация",
    different_trial_ids_overlap_unassessed:"Разные исследования, зависимость не установлена",reported_point_estimate:"Заявленная точечная оценка",biomarker:"Биомаркер",line:"Линия терапии",time_origin:"Начало отсчёта",intercurrent_strategy:"Интеркуррентные события",
    uncertainty_kind:"Тип неопределённости",same:"Совпадает",equal:"Совпадает",unknown:"Неизвестно",different:"Различается"
  };
  const n=(tag,text,attrs={})=>{
    const e=document.createElement(tag);if(text!=null)e.textContent=String(text);
    for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);
    return e;
  };
  const txt=v=>v==null?"—":typeof v==="string"?(title[v]||v):typeof v!=="object"?String(v):Array.isArray(v)?v.map(txt).join(" · "):Object.entries(v).map(([k,val])=>(title[k]||k)+" — "+txt(val)).join(" · ");
  const rpc=(s,p)=>api("science/claim-comparison/"+s,p);
  window.renderClaimCompare=function(host,aid){
    if (!host) return;
    host.replaceChildren();
    const box=n("details"), choose=n("div",null,{class:"sc-form"}), msg=n("p","",{"aria-live":"polite"}), out=n("div",null,{"data-claim-comparison":""});
    const cutoff=n("input",null,{name:"compare_as_of",type:"date"});
    const search=n("input",null,{type:"search",name:"compare_search",placeholder:"Название актива, исход или исследование"});
    const include=n("input",null,{type:"checkbox",name:"include_registry"});
    const left=n("select",null,{name:"claim_left"}),right=n("select",null,{name:"claim_right"});
    for(const [caption,entry] of [["Локальная дата отсечения (UTC)",cutoff],["Добавить утверждения о статусе набора",include],["Поиск среди версий",search],["Первое утверждение",left],["Второе утверждение",right]]){
      const label=n("label",caption+" ");label.append(entry);choose.append(label);
    }
    const show=n("button","Сопоставить",{type:"button","data-claim":"compare"});
    box.append(n("summary","Сопоставление клинических утверждений"),choose,show,msg,out);
    host.append(box);
    let list=[],snap=null,generation=0;
    function populate(){
      const term=search.value.trim().toLowerCase();
      for(const select of [left,right]){
        const previous=select.value;
        const values=list.filter(item=>!term || [item.label,item.asset_id,item.metric,item.id].join(" ").toLowerCase().includes(term));
        select.replaceChildren();
        for(const row of values)select.append(n("option",row.asset_id+" · "+row.label+" · v"+row.version,{value:row.id}));
        if(values.some(row=>row.id===previous))select.value=previous;
        else if(select===right && select.options.length>1)select.selectedIndex=1;
      }
    }
    async function load(){
      const seq=++generation;msg.textContent="Загружаются сохранённые версии…";
      try{
        const q={limit:100,include_registry:include.checked};if(cutoff.value)q.as_of=cutoff.value;
        const r=await rpc("list",q);
        if(seq!==generation || !host.isConnected)return;
        list=[...r.candidates];snap=r.as_of;
        while(list.length<r.total && list.length<500){
          const next=await rpc("list",{...q,as_of:snap,offset:list.length});
          if(seq!==generation || !host.isConnected)return;
          if(!next.candidates.length)break;
          list.push(...next.candidates);
        }
        list.sort((a,b)=>Number(b.asset_id===aid)-Number(a.asset_id===aid));
        populate();out.replaceChildren();msg.textContent="Сохранённых версий "+list.length+" из "+r.total+".";
      }catch(e){if(seq===generation)msg.textContent=e.message;}
    }
    box.addEventListener("toggle",()=>{if(box.open && !snap)load();});
    cutoff.addEventListener("change",load);include.addEventListener("change",load);
    search.addEventListener("input",populate);
    show.addEventListener("click",async()=>{
      if(!left.value || !right.value || left.value===right.value){msg.textContent="Выберите две разные сохранённые версии.";return;}
      show.disabled=true;
      try{
        const r=await rpc("compare",{left_id:left.value,right_id:right.value,...(snap?{as_of:snap}:{})});
        out.replaceChildren(n("h3",txt(r.classification)),n("p",txt(r.interpretation)),n("p","Зависимость источников: "+txt(r.dependency?.status)));
        const t=n("table"),head=n("tr");
        for(const h of ["Измерение","Первое","Второе","Сопоставимость"])head.append(n("th",h));t.append(head);
        for(const [k,row] of Object.entries(r.dimensions || {})){
          const tr=n("tr");
          for(const cell of [row.dimension||row.name||k,row.left,row.right,row.state||row.status||row.relation])tr.append(n("td",txt(cell)));
          t.append(tr);
        }
        const sc=n("div",null,{class:"scroll"});sc.append(t);out.append(sc);
        for(const obj of [r.left,r.right]){
          const section=n("div");section.append(n("strong",obj.label||obj.id));
          for(const src of obj.source_refs||[]){
            const href=src.url;
            if(typeof href!=="string" || !/^https?:\/\//i.test(href))continue;
            section.append(document.createTextNode(" · "),n("a",(src.locators || []).join(", ") || src.provider || "Документ",{href,target:"_blank",rel:"noopener noreferrer"}));
          }
          out.append(section);
        }
        msg.textContent="Сопоставление на "+r.as_of+".";
      }catch(e){msg.textContent=e.message;}finally{show.disabled=false;}
    });
  };
})();
