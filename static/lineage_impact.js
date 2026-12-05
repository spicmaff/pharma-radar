"use strict";
(() => {
  const put=(tag,value,attrs={})=>{const el=document.createElement(tag);if(value!=null)el.textContent=String(value);for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);return el;};
  const names={SourceSnapshot:"Снимок источника",ClaimVersion:"Утверждение",ParameterBinding:"Привязка",Calculation:"Расчёт",Decision:"Решение",ExpertReview:"Рецензия",ClinicalCohort:"Когорта",accepted:"Подтверждено",supported:"Есть опора",archived:"В архиве",conditional:"Условно",stale:"Устарело",unavailable:"Опора утрачена",unresolved:"Требуется проверка",not_applicable:"Неприменимо",withdrawn:"Отозвано",superseded:"Заменено новой версией"};
  const word=v=>names[v]||v||"—";
  window.renderLineageImpact=(host,aid,initial)=>{
    if(!host)return;
    const box=put("details"),sel=put("select",null,{name:"lineage_node"}),date=put("input",null,{type:"date",name:"lineage_as_of"}),res=put("div",null,{"aria-live":"polite","data-lineage-result":""}),note=put("p","",{"aria-live":"polite"});
    const controls=put("div",null,{class:"sc-fields"});for(const [name,input] of [["Срез знаний (UTC)",date],["Снимок или версия узла",sel]]){const l=put("label",name+" ");l.append(input);controls.append(l);}
    const run=put("button","Проверить последствия отзыва",{type:"button","data-lineage":"withdraw"});
    let observed=null,ticket=0;
    async function read(withdraw){
      const seq=++ticket;
      run.disabled=true;
      try{
        const body={asset_id:aid,...(date.value?{as_of:date.value}:{})};
        if(withdraw){if(!sel.value)throw Error("Выберите узел.");body.intervention="withdraw";body.node_id=sel.value;}
        const r=await api("science/lineage/impact",body);
        if(seq!==ticket||!host.isConnected)return;
        if(!withdraw){
          observed=r;
          const previous=sel.value||initial;
          sel.replaceChildren();
          for(const row of r.nodes)sel.append(put("option",word(row.kind)+" · "+row.label+" · "+row.id.slice(0,8),{value:row.id}));
          if(r.nodes.some(n=>n.id===previous))sel.value=previous;
          res.replaceChildren();note.textContent="В выбранном срезе "+r.summary.node_count+" узлов и "+r.summary.edge_count+" связей. Отзыв рассчитывается как отдельный сценарий.";
          return;
        }
        note.textContent="Сценарий отзыва на "+r.as_of+".";
        const c=r.counterfactual,comparison=r.comparison,labels=new Map(r.nodes.map(n=>[n.id,n.label]));
        res.replaceChildren(put("h4","Изменение доказательных оснований"));
        res.append(put("p",comparison.matching_states===true?"Адресная проверка совпала с полной пересборкой для объявленных зависимостей.":comparison.matching_states===false?"Адресный расчёт расходится с полной пересборкой.":"Эквивалентность требует полной проверки недостающих зависимостей."));
        res.append(put("p","Узлов в адресном расчёте: "+comparison.targeted_evaluations+". В полной проверке: "+comparison.full_evaluations+". Изменённых решений: "+c.decisions.length+"."));
        const table=put("table"),head=put("tr");["Узел","Наблюдаемое состояние","После условного отзыва"].forEach(t=>head.append(put("th",t)));table.append(head);
        for(const row of c.affected){const tr=put("tr");[labels.get(row.id)||row.id,word(row.actual),word(row.counterfactual)].forEach(t=>tr.append(put("td",t)));table.append(tr);}
        const sc=put("div",null,{class:"sc-scroll",role:"region",tabindex:"0","aria-label":"Зависимые результаты"});sc.append(table);res.append(sc);
        if(c.retained_alternatives?.length)res.append(put("p","Подтверждения на альтернативном источнике: "+c.retained_alternatives.length+"."));
        if(comparison.full_recheck_reasons?.length){
          const details=put("details");details.append(put("summary","Основания полной перепроверки"));
          for(const why of comparison.full_recheck_reasons)details.append(put("p",(why.reason||why.code||"Проверить зависимость")+" · "+(labels.get(why.node)||why.node||"")));res.append(details);
        }
      }catch(e){if(seq===ticket)note.textContent=e.message;}finally{if(seq===ticket)run.disabled=false;}
    }
    run.addEventListener("click",()=>read(true));date.addEventListener("change",()=>read(false));
    box.addEventListener("toggle",()=>{if(box.open&&!observed)read(false);});
    box.append(put("summary","Что изменится при отзыве источника или привязки"),controls,run,note,res);host.replaceChildren(box);
  };
})();
