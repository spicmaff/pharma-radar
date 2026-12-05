'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const env={window:{},URL,console};
vm.runInNewContext(fs.readFileSync(__dirname+'/static/execution.js','utf8'),env);
const view=env.window.radarExecution;
const summary={schema:'execution-summary/1',title:'Что реально выполнено',summary:'Выполнено 1 из 2',items:[
 {label:'Расчёт <script>alert(1)</script>',status_label:'Не хватает входных данных',reason:'<img src=x onerror=alert(1)>',
  details:{inputs:{sales:[120,null,140]},result:null},links:[{label:'опасная ссылка',url:'javascript:alert(1)'},{label:'источник',url:'https://example.org/source'}]}
]};
const html=view.render(summary,{scenario:true});
assert(!html.includes('<script>'));
assert(!html.includes('<img'));
assert(!html.includes('javascript:'));
assert(html.includes('https://example.org/source'));
assert(html.includes('null'));
assert(html.includes('Текущая пользовательская гипотеза в неё не включена'));
assert(view.render(null).includes('Отсутствие записи не подтверждает'));
assert(view.availability({components:[],caveats:['Основной поиск вне проверки']}).includes('Основной поиск вне проверки'));

async function main(){
 let click,mode='FAST',answers=[];
 const body={innerHTML:'',textContent:''},button={disabled:false,addEventListener:(_,fn)=>click=fn};
 const root={isConnected:true,innerHTML:'',querySelector:key=>key==='[data-availability-body]'?body:button};
 const pending=()=>new Promise(resolve=>answers.push(resolve));
 const mounted=view.mountAvailability(root,pending,()=>mode);
 mode='FULL';const next=mounted.refresh();
 answers[1]({mode:'FULL',components:[{label:'Модель',detail:'GPU занят'}]});await next;
 answers[0]({mode:'FAST',components:[{label:'Модель',detail:'Не требуется'}]});
 await new Promise(resolve=>setImmediate(resolve));
 assert(body.innerHTML.includes('GPU занят'));
 assert(!body.innerHTML.includes('Не требуется'));
 assert.equal(button.disabled,false);
 assert.equal(typeof click,'function');
 console.log('Execution UI: escaped evidence, preserved null, scope caveats, scenario label, mode-race guard PASS');
}
main().catch(error=>{console.error(error);process.exitCode=1});
