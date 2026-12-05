"""Exact two-state information model. Monetary inputs in millions of RUB."""
from math import isfinite
from decision_lab import information
from fractions import Fraction

def analyze(b):
    keys={'low','high','advance','prior','sensitivity','specificity','cost'}
    if not isinstance(b,dict) or set(b)!=keys:raise ValueError('Требуется полный набор параметров.')
    for k,x in b.items():
        if type(x) not in (int,float) or abs(x)>1000000 or not isfinite(x):raise ValueError('Параметр вне допустимого диапазона.')
        if k in ('prior','sensitivity','specificity') and not 0<=x<=100:raise ValueError('Вероятность должна быть от 0 до 100%.')
    if b['low']>b['high'] or min(b['cost'],b['advance'])<0:raise ValueError('Проверьте границы стоимости и аванс.')
    p,se,sp=[Fraction(str(b[k]))/100 for k in ('prior','sensitivity','specificity')]
    v0,v1,fee,cost=[Fraction(str(b[k])) for k in ('low','high','advance','cost')]
    pa=(1-p,p)
    q=((sp,1-sp),(1-se,se))
    net=(v0-fee,v1-fee)
    value=information({'license':list(map(float,net)),'pass':[0,0]},list(map(float,pa)),[list(map(float,t)) for t in q],1,b['cost'])
    def action(x):return 'Принять условия' if x>0 else 'Отклонить условия' if x<0 else 'Равноценные варианты'
    mean=v0*(1-p)+p*v1
    branches=[]
    for j in range(2):
        mass=sum(pa[k]*q[k][j] for k in range(2))
        post=p*q[1][j]/mass if mass else None
        x=(1-post)*net[0]+post*net[1] if mass else None
        branches.append(dict(prob=float(mass),post=float(post) if mass else None,net=float(x) if mass else None,action=action(x) if mass else 'Ветвь недостижима'))
    return dict(**value,branches=branches,expected=float(mean),net=float(mean-fee),action=action(mean-fee),threshold=float((fee-v0)/(v1-v0)) if v1>v0 and v0<=fee<=v1 else None)
