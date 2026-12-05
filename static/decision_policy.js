"use strict";
(() => {
  const modes = {
    M16:["Выбор","Ожидание или худший исход?","Сопоставьте два решения в двух состояниях рынка. Заранее выберите, по какому правилу их сравнивать."],
    M17:["Веса","Как часто каждый вариант выходит на первое место?","Задайте оценки по двум критериям. Чем выше оценка, тем лучше. Вес первого критерия равномерно распределён в заданном интервале, вес второго дополняет его до единицы."],
    M18:["Опцион","Сколько стоит возможность отказаться?","Сравните обязательный запуск и право выбора. Если сигнал приходит позже решения, воспользоваться им при выборе уже нельзя."],
    M19:["Устойчивость","Сколько можно потерять из-за неверного выбора?","Сожаление — разница между наилучшим результатом в конкретном сценарии и результатом выбранного действия. Укажите, какая полезность ещё приемлема."],
    M20:["Ценность данных","Стоит ли оплачивать ещё одну проверку?","Укажите возможные выигрыши, вероятность состояний и точность сигнала. Чистая выгода учитывает число решений, к которым применим результат."],
    "M20-sequential":["Цепочка проверок","Когда две проверки полезнее одной?","Условный пример с четырьмя равновероятными состояниями. Сначала система решает, какую проверку провести, затем учитывает ответ и пересматривает следующий шаг."]
  };
  const seq="M20-sequential", titles={left:"Проверка 1",right:"Проверка 2",defer:"Отложить",proceed:"Продолжить",exercise:"Исполнить",abandon:"Отказаться",positive:"Положительный",negative:"Отрицательный",unobserved:"Сигнал недоступен",same:"Общий сигнал",n:"Нет",y:"Да"};
  const label=v=>Object.hasOwn(titles,v)?titles[v]:String(v);
  const nfmt=new Intl.NumberFormat("ru-RU",{maximumFractionDigits:4});
  const fmt=x=>x==null?"—":nfmt.format(x), percent=x=>fmt(100*x)+"%";
  function el(tag,content,cl) {
    const node=document.createElement(tag);
    if(cl)node.className=cl;
    if(content!=null)node.textContent=content;
    return node;
  }
  function box(cl,...children){const z=el("div",null,cl);z.append(...children);return z}
  function button(name,fn,cl){const b=el("button",name,cl);b.type="button";b.addEventListener("click",fn);return b}
  function metric(v,description){return box("metric",el("b",v),el("i",description))}
  function field(container,title,node,inline=false) {
    const l=el("label",null,inline?"inline":"");
    node.setAttribute("aria-label",title);
    if(inline) l.append(node,document.createTextNode(title));else l.append(document.createTextNode(title),node);
    container.append(l);return node;
  }
  function table(head,rows){
    const t=el("table"),th=el("thead"),tr=el("tr"),body=el("tbody");
    for(const h of head){const c=el("th",h);c.scope="col";tr.append(c)}
    th.append(tr);t.append(th,body);
    for(const row of rows){const r=el("tr");for(const v of row){const cell=el("td");cell.append(v instanceof Node?v:document.createTextNode(String(v)));r.append(cell)}body.append(r)}
    return box("scroll",t);
  }
  function bar(name,x,scale,tone,display=fmt(x)) {
    const rail=el("i"),fill=el("b");
    fill.style.width=(scale?Math.max(0,Math.min(100,100*Math.abs(x)/scale)):0)+"%";
    fill.style.background="var(--"+tone+")";rail.append(fill);
    return box("bar",el("span",name),rail,el("span",display,"numeric"));
  }
  function sequentialExample(){
    return {id:seq,inputs:{utilities:{defer:[0,0,0,0],proceed:[-40,-40,-40,60]},probabilities:[.25,.25,.25,.25],studies:[
      {id:"left",signals:["n","n","y","y"],cost:6,duration_days:1},
      {id:"right",signals:["n","y","n","y"],cost:6,duration_days:1}],
      available_days:2,budget:12,population:1,policy_version:"illustration/1",unit:"условная единица",perspective:"компания",
      allowed_actions:["defer","proceed"],preferences_declared:true,common_currency_and_year:true}};
  }
  function describe(id,answer,req) {
    const pane=el("div"),r=answer.result;
    if(answer.status!=="conditional"||!r){
      pane.append(el("h3","Расчёт приостановлен","warn"),el("p",answer.reason||"Уточните исходные условия."));return pane;
    }
    const metrics=box("metrics"),plot=box(""),note=box("callout");
    pane.append(metrics,plot,note);
    if(id==="M16"){
      const names=Object.keys(r.maximin_values), chosen=r.scenario_selection;
      metrics.append(metric(chosen.join(" / "),chosen.length>1?"Равноценны по заданному правилу":"Выбор по заданному правилу"),
                     metric(fmt((r.rule==="maximin"?r.maximin_values:r.expected)[chosen[0]]),r.rule==="maximin"?"Гарантированный минимум":"Ожидаемая полезность"));
      plot.append(table(["Вариант","Ожидание","Худший исход"],names.map(a=>[a,fmt(r.expected?.[a]),fmt(r.maximin_values[a])])));
      note.textContent=r.rule==="maximin"?"Максимин выбирает наибольший из минимальных выигрышей. Вероятности не нужны.":"Ожидание учитывает заданные вероятности. Сравните его с правилом, которое ориентируется на самый неблагоприятный исход.";
    }else if(id==="M17"){
      const entries=Object.entries(r.rank1);
      for(const [a,q] of entries)metrics.append(metric(percent(q),"Вариант "+a+" · первое место"));
      for(const [a,q] of entries)plot.append(bar("Вариант "+a,q,1,a==="A"?"lime":"blue",percent(q)));
      plot.append(table(["Вариант","Первый ранг","Второй ранг"],entries.map(([k,q])=>[k,percent(q),percent(r.rank2[k])])));
      note.textContent="Доля ничьих — "+percent(r.tie_probability)+". При равенстве баллов первое место делится поровну. Результат рассчитан точно для выбранного распределения весов.";
    }else if(id==="M18"){
      metrics.append(metric(fmt(r.option_increment),"Ценность гибкости"),metric(fmt(r.flexible),"С правом выбора"));
      const values=[["Обязательство",r.committed,"blue"],["С опционом",r.flexible,"lime"],["Полное знание",r.full_information_upper_bound,"purple"]];
      const max=Math.max(...values.map(z=>Math.abs(z[1])));
      for(const [a,v,c] of values)plot.append(bar(a,v,max,v<0?"orange":c));
      plot.append(table(["Сигнал","Вероятность","Действие"],r.policy.map(t=>[label(t.signal),percent(t.probability),t.actions.map(label).join(" / ")])));
      note.textContent=r.signal_available?"Решение учитывает только различимые сигналы. Стоимость опциона вычтена из гибкого варианта.":"На дату решения сигнал ещё не поступил. Для обоих состояний приходится выбирать одно действие.";
    }else if(id==="M19"){
      metrics.append(metric(r.minimax_actions.join(" / "),"Минимум худшей потери"),metric(fmt(Math.min(...Object.values(r.worst_regret))),"Наименьшая из максимальных потерь"));
      plot.append(table(["Вариант","Сценарий 1","Сценарий 2","Худшая потеря"],Object.entries(r.regret).map(([k,v])=>[k,...v.map(fmt),fmt(r.worst_regret[k])])));
      for(const [k,v] of Object.entries(r.worst_regret))plot.append(bar("Вариант "+k,v,Math.max(...Object.values(r.worst_regret)),r.minimax_actions.includes(k)?"lime":"purple"));
      note.textContent=(r.robust_actions.length?"Минимум во всех сценариях обеспечивают "+r.robust_actions.join(", ")+".":"Ни один вариант не гарантирует заданный минимум во всех сценариях.")+" Проверка охватывает только перечисленные состояния.";
    }else if(id==="M20"){
      metrics.append(metric(fmt(r.enbs),"Чистая выгода от проверки"),metric(fmt(r.evsi),"Выгода на одно решение"));
      const N=req.inputs.population,cost=req.inputs.study_cost,m=Math.max(r.evpi*N,cost);
      plot.append(bar("Полное знание",r.evpi*N,m,"purple"),bar("Сигнал",r.evsi*N,m,"lime"),bar("Затраты",cost,m,"orange"));
      plot.append(el("p","Выгода от полного знания на одно решение — "+fmt(r.evpi)+". Для "+fmt(N)+" решений ожидаемая выгода от сигнала составляет "+fmt(r.evsi*N)+".","fine"));
      note.textContent=(r.enbs>0?"При заданных предпосылках выгода покрывает затраты.":r.enbs===0?"Выгода равна затратам.":"Отдельная проверка не окупается.")+" При взаимодополняющих сигналах стоит рассмотреть их последовательность.";
    }else{
      metrics.append(metric(fmt(r.increment_vs_stop),"Выгода относительно остановки"),metric(fmt(r.expected_net),"Итог после затрат"));
      const rows=[];
      const visit=(t,path)=>{
        rows.push([path||"Начало",t.query?label(t.query):t.actions.map(label).join(" / "),fmt(t.remaining_budget),fmt(t.remaining_days)]);
        t.branches.forEach(b=>visit(b.then,(path?path+" → ":"")+label(b.signal)));
      };
      visit(r.tree,"");plot.append(table(["Ответы","Следующий шаг","Остаток средств","Дни"],rows));
      note.textContent=(r.tree.query?"Первый шаг — "+label(r.tree.query).toLocaleLowerCase("ru")+". ":"В этом сценарии выгоднее остановиться. ")+"Перебор ограничен указанными затратами и временем. Остановка не означает достаточности научных доказательств.";
    }
    const meta=el("details"),raw=el("pre",JSON.stringify({request:req,response:answer},null,2),"mono");
    raw.style.whiteSpace="pre-wrap";raw.style.overflowWrap="anywhere";
    meta.append(el("summary","Входы, результат и контрольная сумма"),raw);pane.append(meta);
    return pane;
  }
  const mounts=new WeakMap();
  window.policyLab=async function(root,request){
    if(!root||typeof request!=="function")throw new TypeError("Нужен контейнер и обработчик расчёта.");
    const key=Symbol();mounts.set(root,key);
    const mounted=()=>mounts.get(root)===key;
    root.replaceChildren(el("p","Загружаю учебные сценарии…"));
    let examples;
    try{
      const meta=await request({});
      if(!mounted())return;
      examples=Object.assign({},meta.examples,{[seq]:sequentialExample()});
      if(!Object.keys(modes).every(k=>examples[k]?.inputs))throw new Error("Неполная версия каталога методов.");
    }catch(e){
      if(mounted())root.replaceChildren(el("p",e.message,"warn"),button("Повторить",()=>window.policyLab(root,request)));return;
    }
    const tabs=box("multi"),intro=box("intro"),host=box(""),saved={};
    tabs.setAttribute("role","group");tabs.setAttribute("aria-label","Выбор модели");
    root.replaceChildren(tabs,intro,host);
    let version=0,current=null;
    async function draw(mid,reset=false){
      if(current===mid&&!reset)return;
      const runVersion=++version;
      current=mid;
      const [short,title,description]=modes[mid];
      for(const b of tabs.children)b.setAttribute("aria-pressed",String(b.dataset.mode===mid));
      intro.replaceChildren(el("div","Модели решений　 /　 "+(mid===seq?"M20 · Беллман":mid),"over"),el("h2",title),el("p",description));
      const initial=structuredClone(examples[mid]);
      if(reset)delete saved[mid];
      const body=saved[mid]||initial;saved[mid]=body;
      const x=body.inputs,c=body.context||x;
      const form=el("form"),left=box("well",form),right=box(""),out=box(""),status=el("p",null,"statusline");
      status.setAttribute("role","status");
      right.append(box("spread",el("h3","Итог сценария"),el("span","Условный расчёт","mark")),status,out);
      host.replaceChildren(box("cols",left,right),el("p","Учебные данные можно менять. Выбор по модели требует проверки экспертом. Приложение не сохраняет эти значения как решение компании.","fine"));
      let stamp=0,edited=!!saved[mid]&&body!==initial;
      const run=el("button","Рассчитать","primary");run.type="submit";
      const stale=()=>{edited=true;stamp++;out.replaceChildren();status.textContent="Данные изменены. Выполните новый расчёт.";run.disabled=false};
      function number(grid,name,obj,k,min,max,step="any"){
        const input=el("input");input.type="number";input.step=String(step);input.required=true;
        if(min!==undefined)input.min=String(min);if(max!==undefined)input.max=String(max);
        input.value=obj[k]??"";input.addEventListener("input",()=>{obj[k]=input.value===""?null:input.valueAsNumber;stale()});
        return field(grid,name,input);
      }
      function checkbox(grid,name,obj,k){
        const input=el("input");input.type="checkbox";input.checked=obj[k]===true;
        input.addEventListener("change",()=>{obj[k]=input.checked;stale()});return field(grid,name,input,true);
      }
      function selector(grid,name,obj,k,options){
        const s=el("select");for(const [v,l] of Object.entries(options)){const opt=el("option",l);opt.value=v;s.append(opt)}
        s.value=obj[k];s.addEventListener("change",()=>{obj[k]=s.value;stale()});return field(grid,name,s);
      }
      function dateField(grid,name,k){
        const input=el("input");input.type="date";input.required=true;input.value=c[k];
        input.addEventListener("input",()=>{c[k]=input.value;stale()});return field(grid,name,input);
      }
      function group(title){
        if(title)form.append(el("h3",title));
        const grid=box("formgrid");form.append(grid);return grid;
      }
      function pairProbability(title,arr){
        const g=group(),control=number(g,title,arr,0,0,1),other=el("output",fmt(arr[1]),"numeric");
        const update=()=>{arr[1]=arr[0]==null?null:Number((1-arr[0]).toPrecision(14));other.textContent=fmt(arr[1])};
        control.addEventListener("input",update);
        const tip=el("div",null,"fine");tip.append("Дополнение до 1",el("br"),other);g.append(tip);
        return [control,tip];
      }
      if(mid==="M16"||mid==="M19"||mid==="M20"||mid==="M17"){
        const map=x.utilities||x.criteria;
        const g=group(mid==="M17"?"Оценки вариантов":"Полезность вариантов");
        for(const name of ["A","B"])for(const i of [0,1])number(g,name+" · "+(mid==="M17"?"критерий ":"сценарий ")+(i+1),map[name],i);
      }
      if(mid==="M16"){
        const choose=selector(group("Правило выбора"),"Сравнить по",c,"rule",{expected_utility:"Ожидаемой полезности",maximin:"Худшему исходу"});
        const prob=x.probabilities||[.5,.5];
        const [input,tip]=pairProbability("Вероятность сценария 1",prob);
        const apply=()=>{const disabled=c.rule==="maximin";input.disabled=disabled;input.closest("label").hidden=disabled;tip.hidden=disabled;x.probabilities=disabled?null:prob};
        choose.addEventListener("change",apply);apply();
      }else if(mid==="M17"){
        const g=group("Интервал веса первого критерия");
        number(g,"Нижняя граница",x.weight_bounds,0,0,1);number(g,"Верхняя граница",x.weight_bounds,1,0,1);
        checkbox(form,"Критерии не дублируют друг друга",c,"criteria_distinct");
        checkbox(form,"Оценки приведены к общей шкале",c,"common_scales");
      }else if(mid==="M18"){
        pairProbability("Вероятность сценария 1",x.probabilities);
        const g=group("Выплаты по сценариям");
        for(const k of ["exercise","abandon"])for(const i of [0,1])number(g,label(k)+" · "+(i+1),x[k],i);
        const t=group("Даты и условия");
        dateField(t,"Сигнал", "signal_date");dateField(t,"Выбор","exercise_date");dateField(t,"Выплата","settlement_date");
        const info={kind:c.information[0]===c.information[1]?"common":"split"};
        selector(t,"Различимость сигнала",info,"kind",{split:"Состояния различимы",common:"Одинаковый ответ"}).addEventListener("change",()=>{c.information=info.kind==="common"?["same","same"]:["positive","negative"]});
        const terms=group();number(terms,"Цена опциона",x,"option_cost",0);number(terms,"Годовая ставка, доля",x,"discount",0);number(terms,"Срок дисконтирования, лет",x,"years",0);
        form.append(el("p","Даты определяют, что известно к моменту выбора. Для дисконтирования срок задаётся отдельно.","fine"));
        checkbox(form,"Условия контракта известны",c,"contract_terms_known");
      }else if(mid==="M19"){
        number(group("Проверка минимального результата"),"Минимальная полезность",x,"aspiration");
        const start={s:String(c.nested_sets[0][0])};
        selector(group(),"Исходный сценарий",start,"s",{"0":"Сценарий 1","1":"Сценарий 2"}).addEventListener("change",()=>c.nested_sets=[[Number(start.s)],[0,1]]);
        checkbox(form,"Сценарии охватывают условия сравнения",c,"scenario_coverage");
      }else if(mid==="M20"){
        pairProbability("Вероятность сценария 1",x.probabilities);
        form.append(el("h3","Вероятность положительного сигнала"));
        pairProbability("В сценарии 1",x.signals_given_state[0]);pairProbability("В сценарии 2",x.signals_given_state[1]);
        const g=group("Ресурсы");
        number(g,"Число решений",x,"population",1,undefined,1);
        number(g,"Стоимость проверки",x,"study_cost",0);number(g,"Бюджет",c,"study_budget",0);
        number(g,"Длительность, дней",c,"duration_days",1,undefined,1);number(g,"Запас времени, дней",c,"available_days",0,undefined,1);
        checkbox(form,"Цены и выгоды сопоставимы по валюте и году",c,"common_currency_and_year");
      }else{
        const g=group("Ограничения");
        number(g,"Бюджет",x,"budget",0);number(g,"Доступно дней",x,"available_days",0,undefined,1);
        for(const [i,q] of x.studies.entries()){
          const z=group("Проверка "+(i+1));number(z,"Цена",q,"cost",0);number(z,"Срок, дней",q,"duration_days",1,undefined,1);
        }
        const dep={law:x.studies[1].signals[1]==="y"?"independent":"copy"};
        selector(group(),"Связь между ответами",dep,"law",{independent:"Независимы",copy:"Второй повторяет первый"}).addEventListener("change",()=>{x.studies[1].signals=dep.law==="copy"?["n","n","y","y"]:["n","y","n","y"];refresh()});
        const pay=group("Выигрыш при продолжении"),inputs=[];
        for(let i=0;i<4;i++)inputs.push(number(pay,"Состояние "+(i+1),x.utilities.proceed,i));
        function refresh(){
          inputs.forEach((v,i)=>{const title=(i+1)+" · "+x.studies.map(s=>label(s.signals[i])).join(" / ");v.parentNode.firstChild.nodeValue=title;v.setAttribute("aria-label",title)});
        }
        refresh();
        form.append(el("p","Подпись показывает номер состояния и ответы на две проверки. Отложить проект можно без затрат, выигрыш в этом случае равен нулю.","fine"));
        checkbox(form,"Все значения в одной единице и ценах одного года",x,"common_currency_and_year");
      }
      if(["M16","M19","M20"].includes(mid)){
        const allowed=group("Допустимые действия");
        for(const a of ["A","B"]){
          const check=el("input");check.type="checkbox";check.checked=c.allowed_actions.includes(a);
          field(allowed,"Вариант "+a,check,true);
          check.addEventListener("change",()=>{c.allowed_actions=["A","B"].filter(k=>k===a?check.checked:c.allowed_actions.includes(k));stale()});
        }
      }
      const consent=box("controls");
      checkbox(consent,"Цели и предпочтения для сценария заданы",c,"preferences_declared");
      form.append(consent,box("controls",run,button("Вернуть пример",()=>draw(mid,true))));
      const submit=async()=>{
        if(!form.reportValidity())return;
        const ticket=++stamp,req=structuredClone(body);
        run.disabled=true;status.textContent="Выполняю расчёт…";out.replaceChildren();
        try{
          const answer=await request(req);
          if(!mounted()||ticket!==stamp||runVersion!==version)return;
          status.textContent=answer.status==="conditional"?(edited?"Параметры пользователя":"Учебный пример"):"Уточните условия";
          out.replaceChildren(describe(mid,answer,req));
        }catch(e){if(mounted()&&ticket===stamp&&runVersion===version){status.textContent="Не удалось выполнить расчёт";out.replaceChildren(el("p",e.message||"Проверьте входные данные.","warn"))}}
        finally{if(ticket===stamp)run.disabled=false}
      };
      form.addEventListener("submit",e=>{e.preventDefault();submit()});
      await submit();
    }
    for(const [id,[name]] of Object.entries(modes)){
      const b=button((id===seq?"M20+ ":id+" ")+name,()=>{if(id!==current)draw(id)});
      b.dataset.mode=id;tabs.append(b);
    }
    await draw("M16");
  };
})();
