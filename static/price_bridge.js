"use strict";
(() => {
  function node(tag, value, attrs = {}) {
    const n = document.createElement(tag);
    if (value !== undefined) n.textContent = value;
    for (const [k,v] of Object.entries(attrs)) n.setAttribute(k,v);
    return n;
  }
  function labelled(parent, label, element) {
    const l = node("label", label + " ");
    l.append(element); parent.append(l);
    return element;
  }
  function table(title, headings, rows) {
    const frame = node("div", undefined, {class:"sc-scroll",tabindex:"0",role:"region","aria-label":title});
    const t = node("table");
    t.append(node("caption",title));
    const hr = node("tr");
    for (const h of headings) hr.append(node("th",h,{scope:"col"}));
    const head = node("thead");head.append(hr);t.append(head);
    const body = node("tbody");
    for (const row of rows) {
      const tr = node("tr");
      for (const cell of row) tr.append(node("td",cell));
      body.append(tr);
    }
    t.append(body);frame.append(t);
    return frame;
  }
  const stages = {order:"Заказ",delivery:"Поставка на консигнацию",consigned_loss:"Списание производителя",
    sale:"Продажа с переходом права",consumption:"Потребление",buyer_loss:"Списание покупателя",cash:"Чистая оплата"};
  const value = x => x == null ? "Неизвестно" :
    Array.isArray(x) ? (x[0]===x[1] ? x[0] : x.join(" … ")) : String(x);
  window.renderPriceBridge = function(host, assetId, getScenario) {
    if (!host) return;
    host.className = "sc-panel";
    const caption = node("p","Сверка одной SKU за период по партиям и владельцам. Оплаты учитываются по дате поступления в чистом базисе без косвенных налогов.");
    const group = node("div",undefined,{class:"sc-actions"});
    const sample = node("button","Загрузить изолированный пример",{type:"button","data-price":"example"});
    const run = node("button","Сверить регистры",{type:"button","data-price":"evaluate"});
    group.append(sample,run);
    const form = node("div",undefined,{class:"sc-form"});
    const rebate = labelled(form,"Ребейт за упаковку",node("select",undefined,{"data-price":"rebate-mode"}));
    for (const [k,t] of [["input","Как в реестре"],["unknown","Условие неизвестно"]])
      rebate.append(node("option",t,{value:k}));
    const source = labelled(form,"ID строки цены производителя (при наличии)",node("input",undefined,{"data-price":"observation"}));
    const details = node("details");
    const edit = node("textarea",undefined,{rows:"15","aria-label":"JSON исходных регистров","data-price":"inputs"});
    details.append(node("summary","Исходные регистры и условия цены"),edit);
    const msg = node("p","",{"aria-live":"polite","data-price":"status"});
    const result = node("div",undefined,{"data-price":"result"});
    host.replaceChildren(node("h2","Чистая цена и сверка продаж"),caption,group,form,details,msg,result);
    function inputs(){
          if (!edit.value.trim()) throw new Error("Введите регистры или загрузите изолированный пример.");
          const body = JSON.parse(edit.value);
          if (rebate.value==="unknown") body.rebate=null;
          if (source.value.trim()) {
            if (!assetId) throw new Error("Для строки цены требуется открытое досье.");
            body.price={basis:"market_observation",asset_id:assetId,observation_id:source.value.trim()};
          }
          return body;
    }
    const bindBox=node("fieldset"), bindButton=node("button","Рассчитать календарную выручку",{type:"button","data-price":"project"});
    const bindCheckbox=labelled(bindBox,"Использовать неизменную номинальную цену при разных календарных годах",node("input",undefined,{type:"checkbox","data-price":"constant"}));
    bindBox.prepend(node("legend","Перенос цены выбранной SKU в календарный сценарий"));
    const bound=node("div",undefined,{"data-price":"projection","aria-live":"polite"});
    bindBox.append(bindButton,bound);host.append(bindBox);
    bindButton.addEventListener("click",async()=>{
      bindButton.disabled=true;bound.replaceChildren();
      try {
        const register=inputs(),scenario=getScenario?.()||{};
        const r=await api("science/price/project",{register,sku:register.sku,scenario,use_constant_price:bindCheckbox.checked});
        if(r.status==="blocked"){bound.append(node("p",r.reason));return;}
        bound.append(node("p",r.scope),node("p","Год исходной цены "+r.source_year+" · год модели "+r.calendar_year),
          table("Граничные календарные сценарии",["SKU","Цена, ₽/уп.","Пациентов в когорте","Потребление, уп.","Выручка первого года, ₽"],
          r.endpoints.map(e=>[r.sku,e.price_rub_per_pack,e.eligible,e.packs_y1,e.revenue_y1_rub])),
          node("p","Чек сверки "+r.register_receipt+" · чек сценария "+r.receipt_sha256));
        const save=node("button","Скачать входы и результат",{type:"button"});
        save.addEventListener("click",()=>download(new Blob([JSON.stringify({register,result:r},null,2)],{type:"application/json"}),"PharmaRadar-price-calendar.json"));
        bound.append(save);
      }catch(e){bound.append(node("p",e.message,{role:"alert"}));}finally{bindButton.disabled=false;}
    });
    const rpc = (body) => api("science/price/reconcile",body);
    function draw(r) {
      const cc = r.currency;
      const noPin = r.price.pin.basis === "scenario_manufacturer_gross";
      const p = r.price.pin;
      const basis = noPin ? "Условная цена производителя · " + p.ref :
        "Наблюдение " + p.id + " · версия " + p.version + " · " + p.locator + " · " + p.source_hash;
      const dis = t => t==null ? "Неизвестно" : value(t.value ?? [t.low,t.high])+" · "+t.ref;
      result.replaceChildren(node("p",basis),table("Цена и сверка на " + r.cash_as_of,
        ["Показатель","Значение"],[
        ["Валовая цена, "+cc+"/уп.",value(r.price.gross)],
        ["Цена без НДС, "+cc+"/уп.",value(r.price.ex_vat)],
        ["Скидка (доля)",dis(r.price.discount)],["Прочие косвенные налоги, "+cc+"/уп.",dis(r.price.other_tax)],
        ["Ребейт, "+cc+"/уп.",dis(r.price.rebate)],["Чистая цена, "+cc+"/уп.",value(r.price.net_per_pack)],
        ["Чистая выручка за период продаж, "+cc,value(r.net_revenue)],["Чистая оплата к дате сверки, "+cc,value(r.net_cash)],
        ["Остаток к получению, "+cc,value(r.outstanding)],["Выручка в RUB по датам продаж",value(r.net_revenue_rub)],
        ["Оплата в RUB по датам поступления",value(r.net_cash_rub)]]),
        table("Движение по партиям",["Дата","Событие","Партия","Упаковок","Остаток производителя",
          "Остаток покупателя","Чистая выручка, "+cc,"Оплата, "+cc,"Основание"],
          r.events.map(e=>[e.date,stages[e.kind],e.lot,e.packs ?? "—",e.consigned_after,e.buyer_after,
            e.kind==="sale"?value(e.net_revenue):"—",e.kind==="cash"?value(e.net_cash):"—",e.ref])),
        node("p","Контрольная сумма расчёта · "+r.receipt_sha256,{class:"sc-caption"}));
    }
    async function act(isExample) {
      sample.disabled = run.disabled = true;
      msg.textContent = "";result.replaceChildren();bound.replaceChildren();
      try {
        let rec;
        if (isExample) {
          rec = await rpc({example:true});
          edit.value=JSON.stringify(rec.inputs,null,2);source.value="";rebate.value="input";
        } else {
          const body=inputs();
          rec=await rpc(body);
        }
        draw(rec);
        msg.textContent=isExample?"Изолированный пример. Все денежные и физические величины учебные.":"Сверка завершена.";
      } catch (e) {msg.textContent=e.message;msg.setAttribute("role","alert");}
      finally {sample.disabled=run.disabled=false;}
    }
    sample.addEventListener("click",()=>act(true));run.addEventListener("click",()=>act(false));
  };
})();
