"use strict";
(() => {
  const ns=(tag,t,attrs={})=>{const el=document.createElement(tag);if(t!=null)el.textContent=t;for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);return el;};
  const states={pass:"Пройдено",partial:"Частичная проверка",not_verified:"Полная проверка не выполнена",externally_blocked:"Внешнее условие",failed:"Проверка провалена"};
  const reports={
    "RELEASE_REPORT.md":"Отчёт о выпуске","VALIDATION_REPORT.md":"Результаты испытаний","SCIENTIFIC_AUDIT.md":"Научная проверка","ENGINEERING_AUDIT.md":"Инженерная проверка","BROWSER_TEST_REPORT.md":"Браузерные испытания",
    "SOURCE_COVERAGE.json":"Источники и охват","IMPLEMENTATION_COVERAGE.json":"Полная матрица","RESUME_STATE.md":"Состояние для продолжения"
  };
  let loaded;
  function showEvidence(container,row) {
    container.replaceChildren(ns("h4",row.id+" · "+states[row.full_status]));
    for(const [label,body] of [["Процедура",row.procedure],["Условие приёмки",row.expected],["Отрицательный контроль",row.negative_cases],["Ответственный за приёмку",row.declared_oracle_owner],["Способ независимой проверки",row.normative_oracle],["Этапы приёмки",row.gate_ids],["Связанные требования",row.requirement_ids],["Остаётся проверить",row.blocking_reasons],["Артефакты проверки",row.partial_evidence]]){
      const convert=v=>typeof v==="string"?v:v?.artifact?[v.artifact,v.test||v.case,v.scope].filter(Boolean).join(" · "):v?.reason||JSON.stringify(v);
      const vals=(Array.isArray(body)?body:[body]).filter(Boolean).map(convert);
      if(!vals.length)continue;
      container.append(ns("strong",label));
      for(const value of vals)container.append(ns("p",value));
    }
  }
  window.renderAcceptanceRegistry=(host,opened)=>{
    if(!host)return;
    const box=ns("details"),summary=ns("summary","Реестр приёмочных испытаний"),tools=ns("div",null,{class:"sc-form"}),result=ns("p","",{"aria-live":"polite"});
    const q=ns("input",null,{type:"search",name:"acceptance_search",placeholder:"ID, требование или текст процедуры"}),group=ns("select",null,{name:"acceptance_state"});
    const gate=ns("select",null,{name:"acceptance_gate"});gate.append(ns("option","Все этапы",{value:""}));
    group.append(ns("option","Все статусы",{value:""}));
    for(const [k,t] of Object.entries(states))group.append(ns("option",t,{value:k}));
    for(const [label,input] of [["Найти испытание",q],["Статус проверки",group],["Этап приёмки",gate]]){const el=ns("label",label+" ");el.append(input);tools.append(el);}
    const table=ns("div",null,{class:"scroll"}),pager=ns("div",null,{class:"sc-actions"}),info=ns("article",null,{"data-acceptance-detail":""}),files=ns("div",null,{class:"sc-actions"});
    box.append(summary,result,tools,table,pager,info,files);host.replaceChildren(box);
    let list=null,page=0;
    function draw(){
      if(!list)return;
      const term=q.value.trim().toLowerCase(),rows=list.acceptance.filter(r=>(!group.value||r.full_status===group.value)&&(!gate.value||r.gate_ids?.includes(gate.value))&&(!term||[r.id,r.procedure,r.expected,...(r.requirement_ids||[])].join(" ").toLowerCase().includes(term)));
      result.textContent="Показаны испытания "+(rows.length?Math.min(page*12+1,rows.length):0)+"–"+Math.min(page*12+12,rows.length)+" из "+rows.length+". Полностью пройдено "+(list.acceptance_counts.pass||0)+" из "+list.acceptance.length+".";
      const grid=ns("table"),head=ns("tr");["Испытание","Состояние","Проверяемое действие"].forEach(t=>head.append(ns("th",t)));grid.append(head);
      for(const row of rows.slice(page*12,page*12+12)){
        const tr=ns("tr"),td=ns("td"),button=ns("button",row.id,{type:"button","data-criterion":row.id});
        button.addEventListener("click",()=>showEvidence(info,row));td.append(button);tr.append(td,ns("td",states[row.full_status]||row.full_status),ns("td",row.procedure));grid.append(tr);
      }
      table.replaceChildren(grid);pager.replaceChildren();info.replaceChildren();
      for(const [label,delta,ok] of [["Предыдущие",-1,page>0],["Следующие",1,(page+1)*12<rows.length]]){
        const b=ns("button",label,{type:"button"});b.disabled=!ok;b.addEventListener("click",()=>{page+=delta;draw();});pager.append(b);
      }
    }
    for(const [filename,label] of Object.entries(reports)){
      const b=ns("button",label,{type:"button"});b.addEventListener("click",async()=>{try{download(await api("release/"+filename,undefined,true),filename);}catch(e){result.textContent=e.message;}});files.append(b);
    }
    box.addEventListener("toggle",async()=>{
      if(!box.open||list)return;
      result.textContent="Загружается реестр…";
      try{
        if(!loaded)loaded=api("release/IMPLEMENTATION_COVERAGE.json");
        list=await loaded;
        for(const key of [...new Set(list.acceptance.flatMap(r=>r.gate_ids||[]))].sort())gate.append(ns("option",key,{value:key}));
        draw();
      }catch(e){loaded=null;result.textContent=e.message;}
    });
    q.addEventListener("input",()=>{page=0;draw();});group.addEventListener("change",()=>{page=0;draw();});gate.addEventListener("change",()=>{page=0;draw();});
    box.open=Boolean(opened);
  };
})();
