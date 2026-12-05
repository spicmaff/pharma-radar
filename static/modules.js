"use strict";
let folioVersion=0, factoryState;
async function portfolioPage(t){
 const versions=await api("portfolios");if(t!==ticket)return;
 const recent=versions[0];folioVersion=recent?.version||0;portfolio();
 const form=$("#portfolio");
 if(recent){form.querySelector('[name=capacity]').value=recent.inputs.capacity;$("#projects").replaceChildren();recent.inputs.projects.forEach(p=>projectRow([p.name,p.value,p.resource]));}
 const save=document.createElement("button");save.className="quiet";save.name="savefolio";save.textContent="Сохранить версию";form.querySelector(".tools").append(save);
 const select=document.createElement("select");select.id="addAsset";select.innerHTML=opt("","Выбрать актив из каталога")+state.assets.map(a=>opt(a.id,a.name)).join("");select.setAttribute("aria-label","Добавить актив из каталога по имени");form.querySelector(".tools").prepend(select);
 if(versions.length)root.insertAdjacentHTML("beforeend",card("Сохранённые решения портфеля",table(["Версия","Дата","Проекты","Ценность","Ресурс"],versions.map(x=>[num(x.version),when(x.at),esc(x.result.selected.join(", ")),num(x.result.value),num(x.result.used)]))));
}
document.addEventListener("change",e=>{if(e.target.id!=="addAsset"||!e.target.value)return;let a=state.assets.find(a=>a.id===e.target.value);if(a&&document.querySelectorAll(".project").length<16)projectRow([a.name,0,1]);e.target.value="";});
async function factoryPage(t){
 let f=await api("factory");if(t!==ticket)return;factoryState=f;
 root.innerHTML=heading("Фабрика модулей","Из спецификации в исполняемый калькулятор. Каждый выпуск проходит контрольные примеры и получает SHA-256.")+
 card("Очередь разработки",'<form id="factoryjob"><div class="formgrid"><label>Спецификация<select name="module">'+Object.entries(f.catalog).map(x=>opt(...x)).join('')+'</select></label></div><button class="primary">Собрать и проверить</button></form>')+
 card("Новая спецификация",'<details><summary>Создать собственный калькулятор</summary><form id="customspec"><label>Спецификация и контрольные примеры, JSON<textarea name="spec" rows="12" required>'+esc(JSON.stringify(CUSTOM_EXAMPLE,null,2))+'</textarea></label><p class="muted">Операции add, sub, mul, div, ceil. Для нового выпуска укажите уникальный идентификатор и от трёх до двадцати контрольных примеров.</p><button class="primary">Передать в фабрику</button></form></details>')+card("Выпущенные калькуляторы",f.releases.length?f.releases.map(r=>'<details class="line"><summary>'+esc(r.title)+'</summary><form class="factorycalc" data-module="'+esc(r.module)+'"><div class="formgrid">'+r.inputs.map(([k,l,v])=>'<label>'+esc(l)+'<input type="number" step="any" required name="'+esc(k)+'" value="'+v+'"></label>').join('')+'</div><button class="quiet">Рассчитать</button><output></output></form><small>SHA-256 · '+esc(r.hash)+'</small></details>').join(''):empty("Выпущенных модулей пока нет."))+
 card("Журнал выпусков",table(["Дата","Спецификация","Состояние","Проверки"],f.jobs.map(j=>[when(j.created),esc(f.catalog[j.module]),esc(j.status),esc(JSON.parse(j.log).join(" → "))])));
 if(f.jobs.some(x=>["queued","checking"].includes(x.status)))tick=setTimeout(render,1600);
}
document.addEventListener("submit",async e=>{
 const form=e.target;if(form.id!=="factoryjob"&&!form.matches(".factorycalc"))return;e.preventDefault();
 try{let vals=Object.fromEntries(new FormData(form));if(form.id==="factoryjob"){await api("factory/jobs",vals);await render();return;}
 for(let k in vals)vals[k]=Number(vals[k]);let r=await api("factory/calculate",{module:form.dataset.module,values:vals});form.querySelector("output").textContent="   "+num(r.value)+" "+r.unit;
 }catch(err){toast(err.message);}
});

const CUSTOM_EXAMPLE={
  "module": "unit_margin_v1",
  "title": "Маржа одной упаковки",
  "unit": "₽",
  "inputs": [
    [
      "price",
      "Цена, ₽",
      40000
    ],
    [
      "cost",
      "Переменные затраты, ₽",
      17500
    ]
  ],
  "formula": [
    "sub",
    "price",
    "cost"
  ],
  "requires": [],
  "tests": [
    {
      "values": {
        "price": 40000,
        "cost": 17500
      },
      "expected": 22500
    },
    {
      "values": {
        "price": 20,
        "cost": 25
      },
      "expected": -5
    },
    {
      "values": {
        "price": 0,
        "cost": 0
      },
      "expected": 0
    }
  ]
};

document.addEventListener('submit',async e=>{
 if(e.target.id!=='customspec')return;
 e.preventDefault();
 try{await api('factory/specifications',JSON.parse(e.target.elements.spec.value));await render();toast('Спецификация передана в фабрику');}
 catch(err){toast(err.message);}
});
