"""Independent, bounded second implementation of arithmetic using Decimal operands."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING
import json
import math
import operator
import sys

UNITS={'1':{},'fraction':{},'RUB':{'RUB':1},'pack':{'pack':1},'month':{'month':1},'person':{'person':1},
       'RUB/pack':{'RUB':1,'pack':-1},'RUB/person':{'RUB':1,'person':-1},'pack/month':{'pack':1,'month':-1},
       'pack/person':{'pack':1,'person':-1},'person/month':{'person':1,'month':-1}}
def dimensions(expr,units):
    if isinstance(expr,str):return dict(UNITS[units[expr]])
    op=expr[0]; left=dimensions(expr[1],units)
    if op=='ceil':return left
    right=dimensions(expr[2],units)
    if op in ('add','sub'):
        if left!=right:raise ValueError('Слагаемые имеют несовместимые размерности')
        return left
    return {k:v for k in set(left)|set(right) if (v:=left.get(k,0)+(1 if op=='mul' else -1)*right.get(k,0))}

def validate_contract(spec,contract):
    if not isinstance(contract,dict):raise ValueError('Нужен контракт единиц')
    units=contract.get('input_units')
    if not isinstance(units,dict) or set(units)!={r[0] for r in spec['inputs']} or any(u not in UNITS for u in units.values()):raise ValueError('Укажите поддерживаемую единицу каждого входа')
    out=contract.get('output_unit')
    if out not in UNITS or dimensions(spec['formula'],units)!=UNITS[out]:raise ValueError('Выходная размерность не совпадает с формулой')
    labels={'RUB':{'₽','RUB','руб.'},'pack':{'pack','упаковок','упаковки'},'1':{'1'},'fraction':{'fraction','доля'}}
    if spec['unit'] not in labels.get(out,{out}):raise ValueError('Несогласованы отображаемая и вычислительная единицы')
    return {'input_units':units,'output_unit':out,'method':'dimension-checked-dsl/1'}
def reference(expr,values):
    if isinstance(expr,str):return Decimal(str(values[expr]))
    op=expr[0];left=reference(expr[1],values)
    if op=='ceil':return left.to_integral_value(rounding=ROUND_CEILING)
    right=reference(expr[2],values)
    return {'div':operator.truediv,'add':operator.add,'sub':operator.sub,'mul':operator.mul}[op](left,right)
def test_values(spec):
    base={k:v for k,_,v in spec['inputs']}
    cases=[base,{k:0 for k in base},{k:1 for k in base}]
    for k in base:
        for v in (0,.5,2,100):cases.append(dict(base,**{k:v}))
    return cases
def evaluate(spec):
    rows=[]
    for values in test_values(spec):
        rejected=any((r[0]=='fraction' and not 0<=values[r[1]]<=1) or (r[0]=='greater' and not values[r[1]]>values[r[2]]) for r in spec['requires'])
        try:
            expected=None if rejected else float(reference(spec['formula'],values))
            if expected is not None and not math.isfinite(expected):expected=None
        except (ArithmeticError,ValueError,InvalidOperation):expected=None
        rows.append(dict(values=values,expected=expected))
    return rows
if __name__=='__main__':
    print(json.dumps(evaluate(json.load(sys.stdin)),allow_nan=False))

