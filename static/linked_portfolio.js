"use strict";
(() => {
  const tpl = (tag, text, attrs = {}) => {
    const node = document.createElement(tag);
    if (text !== null && text !== undefined) node.textContent = text;
    for (const [k,v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  };
  const makeId = () => window.crypto?.randomUUID?.() || dateKey();
  function field(parent, label, name, value = "", tag = "input") {
    const wrapper = tpl("label", label + " ");
    const control = tpl(tag, null, {name});
    control.value = value;
    wrapper.append(control);
    parent.append(wrapper);
    return control;
  }
  function button(parent, label, key, handler) {
    const b = tpl("button",label,{type:"button","data-linked":key});
    parent.append(b);
    b.addEventListener("click", async () => {
      b.disabled = true;
      try { await handler(); }
      catch (err) {
        const status = parent.closest("#linked-portfolio").querySelector("[data-linked-message]");
        status.textContent = err.message;
        status.setAttribute("role","alert");
      } finally { b.disabled = false; }
    });
    return b;
  }
  const formatMoney = v => (typeof v === "number" || (typeof v === "string" && /^-?\d+(?:\.\d+)?$/.test(v))) ? new Intl.NumberFormat("ru-RU",{maximumFractionDigits:2}).format(v) : "неизвестно";
  const rpc = (name, body) => api("science/" + name, body);
  const preset = {
    eligible:1000, access:0.6, share:0.2, launch:1, duration:6, packs:1, price:40000,
    start_year:2027, horizon_months:24, finance:"illustrative"
  };
  window.renderLinkedPortfolio = async function (host) {
    if (!host) return;
    host.className = "sc-panel";
    host.replaceChildren(tpl("h2","Портфель по сохранённым расчётам"),tpl("p","Выберите версии расчётов, задайте общие ресурсы и сравните допустимые комбинации. Стоимость выражена в рублях на начало общего горизонта.",{class:"sc-caption"}));
    const message = tpl("p","",{"data-linked-message":"","aria-live":"polite"});
    const report = t => { message.textContent = t; message.setAttribute("role","status"); };
    host.append(message);
    const author = tpl("details"), summary = tpl("summary","Сохранить версию экономического сценария");
    const shape = tpl("div",null,{class:"sc-form"}), common = {};
    author.append(summary,shape);
    const currentAsset = decodeURIComponent(location.hash.split("/")[2] || "");
    const asset = field(shape,"Актив","asset_id","","select");
    for (const a of (Array.isArray(state.assets)?state.assets:Object.values(state.assets || {}))) asset.append(tpl("option",a.name || a.id,{value:a.id}));
    if (currentAsset) asset.value=currentAsset;
    for (const [key,label,value] of [
      ["territory","Территория","RU"],["indication","Показание",""],["population","Целевая популяция",""],
      ["company","Компания или учебная группа",""],["company_version","Версия возможностей",""],
      ["route","Продуктовый маршрут","license_import"],["site","Площадка или статус её проверки",""],
      ["horizon","Обозначение горизонта",""]
    ]) common[key]=field(shape,label,key,value);
    const inp=field(author,"Исходные допущения (JSON)","inputs","{}","textarea");
    inp.rows=5;inp.style.width="100%";
    button(author,"Подставить учебные значения","preset",()=>{
      inp.value=JSON.stringify(preset,null,2);report("Загружены условные входы из примера календарной модели.");
    });
    button(author,"Сохранить сценарий","scenario",async()=>{
      const inputs=JSON.parse(inp.value), aid=asset.value;
      if (!aid) throw Error("Выберите актив.");
      if (!Object.hasOwn(inputs,"eligible") && inputs.case_id!=="C") throw Error("Введите годовую когорту или выберите учебный пример.");
      for (const k of ["start_year","horizon_months","access","share","duration","price","packs","launch","finance"]) {
        if (!Object.hasOwn(inputs,k) && !(k==="price" && inputs.pricing)) throw Error("Укажите вход "+k+" либо выберите учебные значения.");
      }
      const assessment_scope={asset_id:aid};
      for (const [k, el] of Object.entries(common)) {
        if (!el.value.trim()) throw Error("Заполните поле «"+el.parentElement.firstChild.textContent.trim()+"».");
        assessment_scope[k]=el.value.trim();
      }
      const d=await rpc("save_calculation",{asset_id:aid,assessment_scope,inputs,request_id:makeId()});
      await refresh();report("Сохранена версия "+d.id+".");
    });
    host.append(author);
    const options=tpl("div"), limits=tpl("div",null,{class:"sc-form"});
    const budget=field(limits,"Бюджет, ₽","fund_limit"), capacity=field(limits,"Мощность, человеко-месяцы","staff_limit");
    for (const input of [budget,capacity]) {input.type="number";input.min="0";input.step="any";}
    const addLabel=tpl("label","Подтверждаю аддитивность NPV выбранных проектов и отсутствие общих денежных потоков ");
    const agree=tpl("input",null,{type:"checkbox",name:"additive"});addLabel.append(agree);
    const tools=tpl("div",null,{class:"sc-actions"});
    const output=tpl("div",null,{"data-linked-result":"","aria-live":"polite"});
    const history=tpl("details");history.append(tpl("summary","История сохранённых портфелей"));
    host.append(limits,options,addLabel,tools,output,history);
    let rows = [], lastPreview=null;
    const projectNames=new Map();
    const statusNames={conditional:"Условный расчёт",indeterminate:"Оптимум зависит от неопределённости",incomplete:"Недостаточно данных",incomparable:"Несопоставимые условия",stale:"Требует пересчёта",current:"Актуальна"};
    const reasons={inactive_calculation:"версия требует пересчёта",missing_scope:"не заполнена область решения",method_version_changed:"метод изменился",missing_method_pin:"отсутствует версия метода",unknown_npv:"NPV неизвестен",extended_ledger_bounds_unidentified:"границы расширенной модели не установлены",missing_or_unsupported_valuation_basis:"неполная база оценки",missing_calculation_receipt:"нет проверяемой версии",incompatible_comparison_basis:"несопоставимые условия",same_asset:"альтернативные маршруты одного актива",additivity_unconfirmed:"аддитивность не подтверждена"};
    const why = s=>s==="resource_limit:funds"?"превышен бюджет, ₽":s==="resource_limit:staff"?"превышена мощность, человеко-месяцы":reasons[s]||s;
    const describe = ids=>ids.length?ids.map(id=>projectNames.get(id)||id).join(" + "):"Без инвестиций";
    function amount(input) {
      if (!input.value.trim() || !Number.isFinite(Number(input.value)) || Number(input.value)<0) throw Error("Задайте неотрицательные лимиты и расход каждого выбранного проекта.");
      return Number(input.value);
    }
    function payload() {
      const chosen=rows.filter(r=>r.use.checked);
      if (!chosen.length) throw Error("Выберите сохранённый сценарий.");
      if (!agree.checked) throw Error("Для сложения NPV подтвердите допущение об аддитивности.");
      return {resources:[{id:"funds",unit:"RUB",limit:amount(budget)},{id:"staff",unit:"person-month",limit:amount(capacity)}],
        options:chosen.map(r=>({calculation_id:r.id,demand:{funds:amount(r.funds),staff:amount(r.staff)},...(r.exclusion.value.trim()?{exclusion_group:r.exclusion.value.trim()}:{})})),assume_additive:true};
    }
    async function refresh() {
      const [list,saved]=await Promise.all([rpc("linked/candidates",{}),rpc("linked/history",{})]);
      if (!host.isConnected) return;
      rows=[];options.replaceChildren();
      if (!list.candidates.length) options.append(tpl("p","В рабочем пространстве пока нет сохранённых экономических расчётов."));
      for (const row of list.candidates) {
        const el=tpl("fieldset"), legend=tpl("legend"), use=tpl("input",null,{type:"checkbox","data-calculation":row.id});
        const assetInfo=(Array.isArray(state.assets)?state.assets:Object.values(state.assets || {})).find(a=>a.id===row.asset_id);
        const display=(assetInfo?.name || row.asset_id)+" · "+(row.scope?.route || "маршрут не указан")+" · "+row.id.slice(0,7);
        projectNames.set(row.id,display);
        legend.append(use,document.createTextNode(" "+display));el.append(legend);
        const reason=(row.reasons || []).map(why).join(", ");
        el.append(tpl("p",row.id+" · "+(row.npv_bounds ? "NPV "+row.npv_bounds.map(formatMoney).join(" … ")+" ₽" : "NPV неизвестен")+" · "+(row.valuation_scope==="conditional_delivery_cashflows"?"денежные потоки поставок":"базовый календарь")+(reason?" · "+reason:""),{class:"sc-caption"}));
        el.append(tpl("a","Открыть доказательства",{href:"#science/evidence/"+encodeURIComponent(row.asset_id)}));
        const demand=tpl("div",null,{class:"sc-form"});el.append(demand);
        const funds=field(demand,"Занимаемый бюджет, ₽","funds"), staff=field(demand,"Потребность, человеко-месяцы","staff");
        for (const i of [funds,staff]) {i.type="number";i.min="0";i.step="any";}
        const exclusion=field(demand,"Группа взаимоисключения (если есть)","exclusion_group");
        options.append(el);rows.push({id:row.id,use,funds,staff,exclusion});
      }
      history.querySelectorAll("p").forEach(e=>e.remove());
      for (const item of saved.portfolios || []) history.append(tpl("p",item.id+" · "+(statusNames[item.current_status] || item.current_status || item.status || "")+" · "+(item.recorded || item.created_at || item.created || "")));
      if (!(saved.portfolios || []).length)history.append(tpl("p","Сохранённых портфелей пока нет."));
    }
    async function evaluate(save) {
      const body=payload(), key=JSON.stringify(body);
      if(save) {
        if(!lastPreview || lastPreview.key!==key) {
          const preview=await rpc("linked/evaluate",body);
          lastPreview={key,receipt:preview.version_receipt};
        }
        body.version_receipt=lastPreview.receipt;body.request_id=makeId();
      }
      const raw=await rpc("linked/"+(save?"save":"evaluate"),body), result=raw.result || raw;
      if(!save) lastPreview={key,receipt:result.version_receipt};
      output.replaceChildren(tpl("h3",save?"Сохранённый портфель":"Результат перебора"));
      const combos=result.combinations || [], best=result.best || [];
      output.append(tpl("p","Статус: "+(statusNames[result.status] || result.status)+". Комбинаций: "+combos.length+"."));
      for (const b of best) output.append(tpl("p","Сохраняет оптимальность при допустимых оценках: "+describe(b.ids)+" · "+formatMoney(b.lower)+" … "+formatMoney(b.upper)+" ₽."));
      if (!best.length && (result.possible_best || []).length) output.append(tpl("p","Несколько решений сохраняют возможность оптимальности. Данных для однозначного выбора недостаточно."));
      if (!best.length && result.status==="incomparable") output.append(tpl("p","Области оценки различаются. Сверьте компанию, территорию, календарный горизонт и ставку."));
      if (!best.length && result.status==="incomplete") output.append(tpl("p","Есть неизвестные значения или устаревшие версии. Общий выбор отложен."));
      const table=tpl("table"),head=tpl("tr");for(const h of ["Версии расчётов","Нижняя NPV, ₽","Верхняя NPV, ₽","Бюджет, ₽","Мощность, чел.-мес.","Допустимость"])head.append(tpl("th",h)); table.append(head);
      for(const row of combos) {const tr=tpl("tr");for(const v of [describe(row.ids),formatMoney(row.lower),formatMoney(row.upper),formatMoney(row.used?.funds)+" / "+formatMoney(body.resources[0].limit),formatMoney(row.used?.staff)+" / "+formatMoney(body.resources[1].limit),row.feasible===true?"Допустима":(row.feasible===false?"Превышение или исключение: ":"Недостаточно данных: ")+(row.reasons || []).map(why).join(", ")])tr.append(tpl("td",v));table.append(tr);}
      const scroll=tpl("div",null,{class:"scroll",tabindex:"0",role:"region","aria-label":"Стоимость, потребность и лимиты проектов"});scroll.append(table);output.append(tpl("p","В таблице для каждого ресурса указаны расход и лимит. На узком экране доступна горизонтальная прокрутка.",{class:"sc-caption"}),scroll);
      if(save){await refresh();report("Запись портфеля сохранена "+(raw.id || "")+".");}
    }
    button(tools,"Рассчитать комбинации","evaluate",()=>evaluate(false));
    button(tools,"Сохранить расчёт портфеля","save",()=>evaluate(true));
    try {await refresh();} catch(err){report(err.message);}
  };
})();
