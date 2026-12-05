'use strict';
const assert=require('node:assert/strict');
const {build,evaluate,sensitivity,defaults}=require(require('node:fs').existsSync(__dirname+'/static/obs_game.js')?'./static/obs_game.js':'./obs_game.js');
let total=0;
const t=(s,fn)=>{fn();total++;console.log('✓ '+s)};
const near=(a,b)=>assert(Math.abs(a-b)<1e-10);
const m=build(),r=evaluate(m);
t('Исходные выплаты и два равновесия',()=>{
  near(m[0][0][0],-7.75);near(m[0][0][1],-7.5);assert.deepEqual(m[0][1],[17,0]);
  assert.deepEqual(m[1][0],[0,20]);assert.deepEqual(r.nash,[[0,1],[1,0]]);
});
t('Смешивание по условию безразличия другого игрока',()=>{
  near(r.mixed.own,20/27.5);near(r.mixed.rival,17/24.75);
  near(sensitivity(m,r.mixed.rival),0);
  near(r.gapsB[0]*r.mixed.own+(1-r.mixed.own)*r.gapsB[1],0);
});
t('Минимакс сожаления у обеих сторон',()=>{
  assert.deepEqual(r.own.choices,[0]);near(r.own.value,7.75);near(r.rival.value,7.5);
  near(sensitivity(m,0),17);near(sensitivity(m,1),-7.75);
});
t('Все ответы равноценны',()=>{
  const z=evaluate([[[0,0],[0,0]],[[0,0],[0,0]]]);
  assert.equal(z.nash.length,4);assert.equal(z.mixed,null);assert.equal(z.threshold.status,'all');assert.deepEqual(z.rival.choices,[0,1]);
});
t('Граница без внутренней пары',()=>{
  const z=evaluate(build({...defaults,ownCost:45}));
  assert.equal(z.mixed,null);assert.equal(z.threshold.status,'boundary');assert.equal(z.threshold.value,0);
  assert.deepEqual(z.nash,[[0,1],[1,0]]);
});
t('Отсутствие конкурентной потери',()=>{
  const z=evaluate(build({...defaults,loss:0}));assert.deepEqual(z.nash,[[0,0]]);assert.equal(z.mixed,null);
});
t('Единственный отказ обеих фирм',()=>{
  const z=evaluate(build({...defaults,ownCost:100,rivalCost:90}));assert.deepEqual(z.nash,[[1,1]]);assert.deepEqual(z.own.choices,[1]);
});
t('Ручной ввод игры без чистого равновесия',()=>{
  const z=evaluate([[[1,-1],[-1,1]],[[-1,1],[1,-1]]]);
  assert.deepEqual(z.nash,[]);near(z.mixed.own,.5);near(z.mixed.rival,.5);
});
t('Ошибочные значения не дают расчёта',()=>{
  for(const x of [{loss:1.1},{ownCost:-1},{rival:null},{own:Infinity},{rivalCost:NaN}])assert.throws(()=>build({...defaults,...x}));
  assert.throws(()=>evaluate([[0,1],[0,1]]));assert.throws(()=>sensitivity(m,-.1));
});
t('Сверка всех 256 бинарных матриц',()=>{
 for(let n=0;n<256;n++){
  const matrix=[0,1].map(i=>[0,1].map(j=>[0,1].map(k=>(n>>(i*4+j*2+k))&1)));
  const z=evaluate(matrix);
  for(let i=0;i<2;i++)for(let j=0;j<2;j++){
    const changeA=matrix[1-i][j][0]-matrix[i][j][0],changeB=matrix[i][1-j][1]-matrix[i][j][1];
    assert.equal(z.nash.some(([a,b])=>a===i&&b===j),Math.max(changeA,changeB)<=0);
  }
  if(z.mixed)near(sensitivity(matrix,z.mixed.rival),0);
 }
});
console.log('Пройдено проверок: '+total);
