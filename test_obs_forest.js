'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
global.window = {};
require('./static/obs_forest.js');
const {obsForest, obsCaseForest} = window;
const trials = require('./fast_cases.json').prostate.trials;
const nct = 'NCT04700124';
const analysis={paramType:'Cox Proportional Hazard',paramValue:'0.53',ciNumSides:'TWO_SIDED',ciPctValue:'95',ciLowerLimit:'0.41',ciUpperLimit:'0.70',groupIds:['a','b']};
function live(diff={},clinical={},root={}){
  const endpoint={title:'EFS <script>',reporting:'POSTED',groups:{a:'Scheme A',b:'Scheme B'},analyses:[{...analysis,...diff}]};
  return obsForest({name:'Agent',clinical:[{nct,primary:[endpoint],...clinical}],...root});
}
const count=s=>(s.match(/class="of-entry"/g)||[]).length;
const archive=id=>obsCaseForest(trials.filter(t=>t.id===id));
test('valid interval, role and canonical NCT source',()=>{
  const s=live({},{role:'ACTIVE_COMPARATOR',sources:[{url:'https://unrelated.test/study/'+nct}]});
  assert.equal(count(s),1);
  for(const label of ['Контроль в протоколе','Эффект отдельного препарата не выделен','Scheme A / Scheme B','0,53','[0,41–0,7]','of-ref','https://clinicaltrials.gov/study/'+nct+'?tab=results'])assert.ok(s.includes(label),label);
  assert.doesNotMatch(s,/unrelated\.test|<script>/);
});
test('distinguish shared, mixed, unknown and protocol-specific combination',()=>{
  assert.match(live({}, {role:'SHARED'}),/нескольких группах/);
  assert.match(live({}, {role:'EXPERIMENTAL',metrics:{role:'ACTIVE_COMPARATOR'}}),/Роли в протоколе различаются/);
  assert.match(live(),/Роль в протоколе не установлена/);
  const combo=study=>live({}, {role:'EXPERIMENTAL'}, {triage:{study,combined:true}});
  assert.match(combo(nct),/Комбинированная схема/);
  assert.doesNotMatch(combo('NCT00000001'),/Комбинированная схема/);
});
test('unknown, malformed and ambiguous comparisons excluded',()=>{
  for(const patch of [{ciNumSides:null},{ciNumSides:'ONE_SIDED'},{ciPctValue:null},{ciLowerLimit:'0'},{ciUpperLimit:'.40'},{paramType:'log HR'},{paramType:'Beta coefficient (log scale)'},{groupIds:['a','a']},{groupIds:['a','X']},{groupIds:['a',null,'b']},{paramValue:null},{ciUpperLimit:'NA'}])assert.equal(count(live(patch)),0);
  assert.equal(count(live({},{primary:[{reporting:'POSTED',title:'OS',groups:{a:'Group',b:' Group '},analyses:[analysis]}]})),0);
});
test('explicit levels including non-standard intervals and other ratios',()=>{
  for(const paramType of ['Relative Risk','Odds Ratio','Incidence Rate Ratio','Hazard Ratio (HR)']){
    const s=live({paramType,ciPctValue:'99.9',ciLowerLimit:'0.001',ciUpperLimit:45});
    assert.equal(count(s),1);
    assert.match(s,/99,9% ДИ/);
  }
});
test('prostate registry, correct field mapping and missing confidence levels',()=>{
  const s=obsCaseForest(trials);
  assert.equal(count(s),46);
  assert.match(s,/Ограничения извлечения · 24/);
  for(const ci of ['95,1%','99,2%','99,9%'])assert.ok(s.includes(ci));
  assert.equal(count(archive('KI-35')),0);
  assert.match(archive('KI-35'),/MFS по независимой центральной оценке/);
  assert.match(archive('KI-35'),/Два сравнения/);
  assert.equal(count(archive('KI-01')),1);
  assert.equal(count(archive('KI-08')),1);
});
test('background treatment, separate contrasts, overlapping cohorts',()=>{
  assert.match(archive('KI-05'),/Плацебо \+ АДТ \+ доцетаксел/);
  assert.match(archive('KI-16'),/Энзалутамид или абиратерон/);
  for(const id of ['KI-19','KI-20'])assert.match(archive(id),/169 участников/);
  const tax=archive('KI-13');
  assert.match(tax,/Контроль<\/b> Митоксантрон \+ преднизон<\/div>/);
  assert.match(tax,/Еженедельный доцетаксел в это сравнение не входит/);
});
test('incomplete cohorts and empty data fail closed',()=>{
  for(const patch of [{population:''},{arm:null},{control:'Контрольной группы нет'}])assert.equal(count(obsCaseForest([{...trials[0],...patch}])),0);
  assert.equal(count(obsCaseForest([])),0);
  assert.equal(count(obsForest({})),0);
});
