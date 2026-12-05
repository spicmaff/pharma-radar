"""Validate input specifications for new local economic calculators."""
import math
import re
def checked(body):
    if not isinstance(body,dict):raise ValueError('Ожидается объект спецификации')
    module=body.get('module','')
    if not re.fullmatch(r'[a-z][a-z0-9_]{2,48}',module):raise ValueError('Идентификатор: от 3 до 49 строчных латинских букв, цифр или подчёркиваний')
    for key in ('title','unit'):
        if not isinstance(body.get(key),str) or not 1<=len(body[key])<=100:raise ValueError('Укажите название и единицу')
    inputs=body.get('inputs',[])
    if not isinstance(inputs,list) or not 1<=len(inputs)<=12:raise ValueError('Допустимо 1–12 входов')
    def number(x):return type(x) in (float,int) and math.isfinite(x) and abs(x)<=1e15
    keys=set()
    for row in inputs:
        if not isinstance(row,list) or len(row)!=3:raise ValueError('Формат входа: [ключ, подпись, начальное значение]')
        k,label,val=row
        if not isinstance(k,str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,30}',k) or k in keys or not isinstance(label,str) or not 1<=len(label)<=100 or not number(val) or val<0:raise ValueError('Некорректное описание входа')
        keys.add(k)
    count=0
    def walk(node,depth=0):
        nonlocal count
        count+=1
        if count>64 or depth>12:raise ValueError('Формула слишком велика')
        if isinstance(node,str) and node in keys:return
        if not isinstance(node,list) or not node or not isinstance(node[0],str):raise ValueError('Неизвестный вход или операция')
        arity={'ceil':1,'add':2,'sub':2,'mul':2,'div':2}.get(node[0])
        if not arity or len(node)!=arity+1:raise ValueError('Допустимые операции: add, sub, mul, div, ceil')
        for child in node[1:]:walk(child,depth+1)
    walk(body.get('formula'))
    rules=body.get('requires',[])
    if not isinstance(rules,list) or len(rules)>12:raise ValueError('Некорректные ограничения')
    for rule in rules:
        if not isinstance(rule,list) or len(rule)<2 or rule[0] not in ('greater','fraction') or len(rule)!=(3 if rule[0]=='greater' else 2) or any(k not in keys for k in rule[1:]):raise ValueError('Ограничения: fraction или greater')
    fixtures=body.get('tests')
    if not isinstance(fixtures,list) or not 3<=len(fixtures)<=20:raise ValueError('Требуются 3–20 контрольных примеров')
    distinct=set()
    for test in fixtures:
        if not isinstance(test,dict) or not isinstance(test.get('values'),dict) or set(test['values'])!=keys or 'expected' not in test or any(not number(x) for x in test['values'].values()):raise ValueError('Проверьте входы контрольного примера')
        if test['expected'] is not None and not number(test['expected']):raise ValueError('Ожидается число либо null для отказа')
        distinct.add(tuple(sorted(test['values'].items())))
    if len(distinct)<3 or not any(t['expected'] is not None for t in fixtures):raise ValueError('Нужны три различных входа и числовой результат')
    return module,dict(inputs=inputs,title=body['title'],unit=body['unit'],formula=body['formula'],requires=rules),fixtures
