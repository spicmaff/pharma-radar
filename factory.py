"""One bounded development lane: compile, independently evaluate and release formula modules."""
import datetime as dt
import hashlib
import re
import module_versions
from formula_spec import checked
import json
import math
import os
from pathlib import Path
import sqlite3
import time
import uuid
from contextlib import contextmanager

ROOT=Path(os.environ.get('RADAR_FACTORY',Path(__file__).parent/'factory_state'))
SPECS={
 'break_even':dict(title='Объём безубыточности',unit='упаковок',inputs=[['cost','Постоянные затраты, ₽',1000000],['price','Цена за упаковку, ₽',40000],['unit_cost','Переменные затраты, ₽',10000]],formula=['ceil',['div','cost',['sub','price','unit_cost']]],requires=[['greater','price','unit_cost']]),
 'budget_impact':dict(title='Изменение бюджета',unit='₽',inputs=[['population','Число пациентов',1000],['share','Доля переключения',0.2],['new','Новые затраты на курс, ₽',120000],['old','Текущие затраты на курс, ₽',90000]],formula=['mul',['mul','population','share'],['sub','new','old']],requires=[['fraction','share']]),
 'weighted_sales':dict(title='Ожидаемая выручка',unit='₽',inputs=[['units','Объём, упаковок',570],['price','Цена за упаковку, ₽',40000],['prob','Вероятность реализации',0.5]],formula=['mul',['mul','units','price'],'prob'],requires=[['fraction','prob']])}

@contextmanager
def ledger():
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    conn=sqlite3.connect(ROOT/'releases.sqlite3',timeout=10)
    conn.row_factory=sqlite3.Row
    try:
        conn.executescript("CREATE TABLE IF NOT EXISTS job(id TEXT PRIMARY KEY, module TEXT, status TEXT, created TEXT, log TEXT, hash TEXT); CREATE TABLE IF NOT EXISTS artifact(hash TEXT PRIMARY KEY, module TEXT, body TEXT); CREATE TABLE IF NOT EXISTS active(module TEXT PRIMARY KEY,hash TEXT REFERENCES artifact);")
        conn.execute("CREATE TABLE IF NOT EXISTS specification(module TEXT PRIMARY KEY,body TEXT NOT NULL,fixtures TEXT NOT NULL)")
        yield conn
        conn.commit()
    finally:conn.close()

def timestamp():return dt.datetime.now(dt.timezone.utc).isoformat()
def submit(module):
    with ledger() as c:
        if module not in SPECS and not c.execute('SELECT 1 FROM specification WHERE module=?',(module,)).fetchone():raise ValueError('Неизвестный модуль')
        c.execute('BEGIN IMMEDIATE')
        existing=c.execute("SELECT id FROM job WHERE module=? AND status IN ('queued','checking')",(module,)).fetchone()
        if existing:return existing[0]
        key=uuid.uuid4().hex
        c.execute('INSERT INTO job VALUES(?,?,?,?,?,NULL)',(key,module,'queued',timestamp(),json.dumps(['Задание принято'],ensure_ascii=False)))
    return key

def submit_custom(body):
    module,spec,fixtures=checked(body)
    if module in SPECS:raise ValueError('Этот идентификатор занят')
    if 'contract' in body:
        spec['contract']=module_versions.validate_contract(spec,body['contract'])
    if 'family' in body:
        if not isinstance(body['family'],str) or not re.fullmatch('[a-z][a-z0-9_]{2,48}',body['family']):raise ValueError('Неизвестный формат семейства')
        spec['family']=body['family']
    with ledger() as c:
        c.execute('BEGIN IMMEDIATE')
        packed=json.dumps(spec,sort_keys=True,ensure_ascii=False)
        tests=json.dumps(fixtures,sort_keys=True,ensure_ascii=False)
        prev=c.execute('SELECT body,fixtures FROM specification WHERE module=?',(module,)).fetchone()
        if prev and tuple(prev)!=(packed,tests):raise ValueError('Идентификатор версии уже занят. Укажите новую версию в имени.')
        c.execute('INSERT OR IGNORE INTO specification VALUES(?,?,?)',(module,packed,tests))
    return submit(module)

def compile_module(module,spec=None):
    spec=spec if spec is not None else SPECS[module]
    instructions=[]
    def visit(node):
        if isinstance(node,str):instructions.append(['load',node]);return
        for arg in node[1:]:visit(arg)
        instructions.append([node[0]])
    visit(spec['formula'])
    return dict(schema=1,module=module,title=spec['title'],inputs=spec['inputs'],unit=spec['unit'],requires=spec['requires'],program=instructions)

def calculate(artifact,values):
    keys={r[0] for r in artifact['inputs']}
    if set(values)!=keys:raise ValueError('Требуются все параметры модуля')
    if any(type(v) not in (int,float) for v in values.values()):raise ValueError("Требуются числовые параметры")
    vals={k:float(v) for k,v in values.items()}
    if not all(math.isfinite(v) and 0<=v<=1e15 for v in vals.values()):raise ValueError('Параметры должны быть конечными и неотрицательными')
    for rule in artifact['requires']:
        if rule[0]=='fraction' and not 0<=vals[rule[1]]<=1:raise ValueError('Доля задаётся от 0 до 1')
        if rule[0]=='greater' and vals[rule[1]]<=vals[rule[2]]:raise ValueError('Цена должна превышать переменные затраты')
    stack=[]
    for op,*args in artifact['program']:
        if op=='load':stack.append(vals[args[0]])
        elif op=='ceil':stack[-1]=math.ceil(stack[-1])
        else:
            right=stack.pop();left=stack.pop()
            if op=='div':
                if right==0:raise ValueError('Деление на ноль')
                stack.append(left/right)
            elif op=='add':stack.append(left+right)
            elif op=='sub':stack.append(left-right)
            elif op=='mul':stack.append(left*right)
            else:raise ValueError('Неизвестная инструкция')
    if len(stack)!=1 or not math.isfinite(stack[0]): raise ValueError('Недопустимый результат')
    return stack[0]

def evaluate(module,artifact):
    # Fixed acceptance cases supplied to the evaluator; the compiler only reads SPECS.
    cases={
     'break_even':[({'cost':100,'price':8,'unit_cost':2},17),({'cost':0,'price':3,'unit_cost':2},0),({'cost':100,'price':2,'unit_cost':2},None)],
     'budget_impact':[({'population':100,'share':.2,'new':7,'old':10},-60),({'population':25,'share':0,'new':8,'old':9},0),({'population':5,'share':1.5,'new':2,'old':0},None)],
     'weighted_sales':[({'units':5,'price':4,'prob':.25},5),({'units':0,'price':9,'prob':1},0),({'units':2,'price':8,'prob':1.1},None)]}
    for values,expected in cases[module]:
        try:result=calculate(artifact,values)
        except ValueError:
            if expected is not None:raise
        else:
            if expected is None or not math.isclose(result,expected):raise ValueError('Расхождение с контрольным примером')
    return len(cases[module])

def work():
    with ledger() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute("SELECT id,module FROM job WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
        if not row:return False
        key,module=row
        c.execute("UPDATE job SET status='checking' WHERE id=?",(key,))
    steps=['Спецификация выбрана','Модуль скомпилирован']
    try:
        with ledger() as c:
            spec=c.execute('SELECT body,fixtures FROM specification WHERE module=?',(module,)).fetchone()
        if spec:
            obj=compile_module(module,json.loads(spec['body']))
            fixtures=json.loads(spec['fixtures'])
            for idx,case in enumerate(fixtures,1):
                try:actual=calculate(obj,case['values'])
                except ValueError:
                    if case['expected'] is not None:raise
                else:
                    if case['expected'] is None or not math.isclose(actual,case['expected'],rel_tol=1e-9,abs_tol=1e-9):raise ValueError(f'Расхождение в контрольном примере {idx}')
            total=len(fixtures)
        else:
            obj=compile_module(module);total=evaluate(module,obj)
        definition=json.loads(spec['body']) if spec else SPECS[module]
        obj['review']=module_versions.review(definition,obj,calculate)
        if definition.get('contract'):obj['contract']=definition['contract']
        obj['family']=definition.get('family',module)
        steps.append('Независимый Decimal-проверяющий процесс: '+str(obj['review']['tested'])+' примеров')
        body=json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'))
        digest=hashlib.sha256(body.encode()).hexdigest()
        steps.extend([f'Контрольных примеров пройдено: {total}','Релиз опубликован'])
        with ledger() as c:
            c.execute('INSERT OR IGNORE INTO artifact VALUES(?,?,?)',(digest,module,body))
            c.execute('INSERT INTO active VALUES(?,?) ON CONFLICT(module) DO UPDATE SET hash=excluded.hash',(module,digest))
            c.execute("UPDATE job SET status='released',log=?,hash=? WHERE id=?",(json.dumps(steps,ensure_ascii=False),digest,key))
    except Exception as e:
        with ledger() as c:c.execute("UPDATE job SET status='failed',log=? WHERE id=?",(json.dumps(steps+[str(e)],ensure_ascii=False),key))
    return True

def status():
    with ledger() as c:
        catalog={k:v['title'] for k,v in SPECS.items()}
        catalog.update({r['module']:json.loads(r['body'])['title'] for r in c.execute('SELECT * FROM specification')})
        return dict(catalog=catalog,releases=[dict(hash=r['hash'],**json.loads(r['body'])) for r in c.execute('SELECT a.* FROM artifact a JOIN active b ON a.hash=b.hash ORDER BY a.module')],jobs=[dict(r) for r in c.execute('SELECT * FROM job ORDER BY created DESC LIMIT 20')])
def compute(module,values):
    with ledger() as c:
        row=c.execute('SELECT body FROM artifact JOIN active USING(hash) WHERE active.module=?',(module,)).fetchone()
    if not row:raise KeyError('Модуль ещё не выпущен')
    obj=json.loads(row[0]);return dict(value=calculate(obj,values),unit=obj['unit'])
if __name__=='__main__':
    os.umask(0o077)
    with ledger() as c:c.execute("UPDATE job SET status='queued' WHERE status='checking'")
    while True:
        if not work():time.sleep(2)

