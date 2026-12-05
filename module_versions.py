"""Version selection and independent formula checks for the protected workspace."""
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from store import Conflict,sha,dump
from module_review import validate_contract
def init(c):
    c.execute("CREATE TABLE IF NOT EXISTS family_release(family TEXT PRIMARY KEY,hash TEXT NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS family_history(id INTEGER PRIMARY KEY,family TEXT NOT NULL,hash TEXT NOT NULL,prior TEXT,at TEXT NOT NULL,reason TEXT NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS family_receipt(key TEXT PRIMARY KEY,request_hash TEXT NOT NULL,value TEXT NOT NULL)")
def review(spec,artifact,calculator):
    path=Path(__file__).with_name('module_review.py')
    with tempfile.TemporaryDirectory() as work:
        result=subprocess.run([sys.executable,'-I','-S',str(path)],input=json.dumps(spec),capture_output=True,text=True,cwd=work,env={'LC_ALL':'C.UTF-8'},timeout=12,check=True)
    cases=json.loads(result.stdout)
    for case in cases:
        ref=case['expected']
        try:actual=calculator(artifact,case['values'])
        except (ValueError,OverflowError,ArithmeticError):
            if ref is not None:raise ValueError('Внешняя проверка отклонила обработку чисел')
        else:
            if ref is None or not math.isclose(actual,ref,abs_tol=1e-8,rel_tol=1e-10):raise ValueError('Расхождение независимых вычислителей')
    return {'tested':len(cases),'reference':'decimal-expression-evaluator','absolute_tolerance':1e-8,'relative_tolerance':1e-10,'unit_status':'verified' if spec.get('contract') else 'undeclared','fingerprint':sha(path.read_bytes())}
def activate(params):
    from factory import ledger,timestamp
    family=params.get('family');digest=params.get('hash');prior=params.get('previous_hash');reason=params.get('reason');key=params.get('request_id')
    if not isinstance(family,str) or not re.fullmatch('[a-z][a-z0-9_]{2,48}',family) or not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('Укажите семейство и SHA-256 версии')
    if not isinstance(reason,str) or not 1<=len(reason.strip())<=2000 or not isinstance(key,str) or not 1<=len(key)<=128:raise ValueError('Требуются основание и ключ операции')
    with ledger() as c:
        init(c);c.execute('BEGIN IMMEDIATE')
        req=sha(dump(params).encode());saved=c.execute('SELECT * FROM family_receipt WHERE key=?',(key,)).fetchone()
        if saved:
            if saved['request_hash']!=req:raise Conflict('Конфликт повтора назначения версии')
            return json.loads(saved['value'])
        row=c.execute('SELECT body,module FROM artifact WHERE hash=?',(digest,)).fetchone()
        if not row:raise KeyError('Выпуск не найден')
        obj=json.loads(row['body'])
        if obj.get('family',row['module'])!=family:raise ValueError('Модуль принадлежит другому семейству')
        cur=c.execute('SELECT hash FROM family_release WHERE family=?',(family,)).fetchone()
        if prior!=(cur[0] if cur else None):raise Conflict('Изменилась текущая версия семейства')
        c.execute('INSERT INTO family_release VALUES(?,?) ON CONFLICT(family) DO UPDATE SET hash=excluded.hash',(family,digest))
        c.execute('INSERT INTO family_history(family,hash,prior,at,reason) VALUES(?,?,?,?,?)',(family,digest,prior,timestamp(),reason.strip()))
        result={'family':family,'hash':digest,'previous_hash':prior}
        c.execute('INSERT INTO family_receipt VALUES(?,?,?)',(key,req,dump(result)));return result
def by_version(params):
    from factory import ledger,calculate
    with ledger() as c:
        init(c);digest=params.get('hash')
        if not digest:
            r=c.execute('SELECT hash FROM family_release WHERE family=?',(params.get('family'),)).fetchone()
            if not r:raise KeyError('Для семейства не назначен выпуск')
            digest=r[0]
        row=c.execute('SELECT body FROM artifact WHERE hash=?',(digest,)).fetchone()
        if not row:raise KeyError('Выпуск не найден')
    obj=json.loads(row['body'])
    return {'hash':digest,'value':calculate(obj,params['values']),'unit':obj['unit'],'qualification':obj.get('review',{'unit_status':'legacy_undeclared'})}
def releases():
    from factory import ledger
    with ledger() as c:
        init(c)
        return {'families':[dict(r) for r in c.execute('SELECT * FROM family_release')],'history':[dict(r) for r in c.execute('SELECT * FROM family_history ORDER BY id DESC LIMIT 100')],'versions':[dict(hash=r['hash'],module=r['module'],family=a.get('family',r['module']),review=a.get('review',{'unit_status':'legacy_undeclared'})) for r in c.execute('SELECT * FROM artifact') if (a:=json.loads(r['body']))]}

