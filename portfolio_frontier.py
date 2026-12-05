"""Exhaustive two-resource portfolio analysis. All outcomes are conditional and additive.

Money is in million RUB, capacity is measured in a single common unit. Inputs must
share a period, currency basis, horizon and resource pool. No database or network I/O.
"""
from __future__ import annotations

from hashlib import sha256
from itertools import combinations, groupby
import json
from decimal import Decimal
from economics_ext import _project, _label, _number

VERSION = 'portfolio-frontier-v1.1'
SCENARIOS = ('low', 'base', 'high')
SCALE = 10**6
MAX_PROJECTS = 12
UNITS = {'value': 'млн ₽ NPV', 'budget': 'млн ₽', 'capacity': 'ед. общей мощности'}


def example():
    """New mutable object per call. Every amount and project below is fictional."""
    rows = [
        ('A','Альфа · свой выпуск',48,5,-12,92,158),
        ('B','Бета · лицензия',33,3,30,70,89),
        ('C','Гамма · партнёрство',27,3,26,57,78),
        ('D','Дельта · расширение',38,4,7,61,118),
        ('E','Эпсилон · контракт',18,2,6,33,54),
        ('F','Дзета · локализация',51,5,-28,84,180),
    ]
    return dict(basis='illustrative',budget=100,capacity=10,baseline=['B','D','E'],
                scenario='base',assume_additive=True,
                projects=[dict(id=i,name=n,budget=b,capacity=c,low=l,base=m,high=h,eligible=True)
                          for i,n,b,c,l,m,h in rows])


def _fixed(name,x,signed=False):
    maximum = 10**12 if signed else 10**9
    _number(name,x,(-maximum if signed else 0,maximum))
    d = Decimal(str(x))*SCALE
    if d != d.to_integral_value():
        raise ValueError(name+': не более 6 знаков после запятой')
    return int(d)


def _out(n):
    return n//SCALE if n%SCALE==0 else n/SCALE


def _only(data, allowed, label):
    if not isinstance(data,dict) or set(data)-set(allowed):
        raise ValueError(label+': проверьте структуру и имена полей')


def _normalize(body):
    if not isinstance(body,dict):
        raise ValueError('Требуются параметры расчёта')
    if 'demo' in body:
        _only(body,('demo','budget','capacity','scenario','baseline'),'Демонстрация')
        if body['demo'] is not True:
            raise ValueError('Для примера укажите demo=true, иначе передайте данные портфеля')
        body={**example(),**{k:v for k,v in body.items() if k!='demo'}}
    _only(body,('projects','baseline','budget','capacity','scenario','basis','assume_additive'),'Портфель')
    if body.get('assume_additive') is not True:
        raise ValueError('Подтвердите сопоставимость и аддитивность NPV проектов')
    scenario=body.get('scenario','base')
    if scenario not in SCENARIOS:
        raise ValueError('Сценарий должен быть low, base или high')
    basis=body.get('basis','submitted')
    if basis not in ('illustrative','submitted','demand_scenarios'):
        raise ValueError('Недопустимое основание расчёта')
    limits=tuple(_fixed(k,body.get(k)) for k in ('budget','capacity'))
    src=body.get('projects')
    if not isinstance(src,list) or len(src)>MAX_PROJECTS:
        raise ValueError('Поддерживается от 0 до 12 вариантов')
    projects={}
    for p in src:
        _only(p,('id','name','asset','route','budget','capacity','low','base','high',
                 'eligible','exclusion_groups'),'Вариант')
        if type(p.get('eligible')) is not bool:
            raise ValueError('Для каждого варианта явно укажите допустимость eligible')
        # Share identity, asset, route and group validation with the existing portfolio engine.
        legacy=_project({k:p[k] for k in ('id','asset','route','eligible','exclusion_groups') if k in p}
                        | {'value':p.get('base'),'resource':p.get('capacity')})
        i=legacy['id']
        if i in projects:
            raise ValueError('Повторяется идентификатор варианта')
        vals={k:_fixed(i+'.'+k,p.get(k),k in SCENARIOS) for k in ('budget','capacity',*SCENARIOS)}
        if basis!='demand_scenarios' and not vals['low']<=vals['base']<=vals['high']:
            raise ValueError(i+': требуется low ≤ base ≤ high')
        projects[i]=dict(id=i,name=_label('name',p.get('name',i)),asset=legacy['asset'],
                         route=legacy['route'],eligible=legacy['eligible'],
                         exclusion_groups=sorted(legacy['exclusion_groups']),**vals)
    baseline=body.get('baseline')
    if not isinstance(baseline,list) or len(baseline)>len(projects) or any(
            not isinstance(i,str) or i not in projects for i in baseline) or len(set(baseline))!=len(baseline):
        raise ValueError('Укажите исходный портфель без повторов, используя ID из списка проектов')
    normalized=[{**p,**{k:_out(p[k]) for k in ('budget','capacity',*SCENARIOS)}} for i,p in sorted(projects.items())]
    inputs=dict(basis=basis,budget=_out(limits[0]),capacity=_out(limits[1]),scenario=scenario,
                baseline=sorted(baseline),projects=normalized,assume_additive=True)
    return inputs,projects,limits


def _enumerate(projects):
    ids=sorted(projects)
    for n in range(len(ids)+1):
        for selected in combinations(ids,n):
            items=[projects[i] for i in selected]
            reasons=[]
            if any(not p['eligible'] for p in items):
                reasons.append('ineligible')
            if len({p['asset'] for p in items})!=n:
                reasons.append('same_asset')
            groups=[g for p in items for g in p['exclusion_groups']]
            if len(set(groups))!=len(groups):
                reasons.append('mutual_exclusion')
            yield dict(selected=selected,blocks=reasons,
                       **{k:sum(p[k] for p in items) for k in ('budget','capacity',*SCENARIOS)})


def _tie(r):
    return r['budget'],r['capacity'],len(r['selected']),r['selected']


def _best(pool,key):
    # The empty subset is always included, including when all projects lose money.
    return min(pool,key=lambda r:(-r[key],*_tie(r)))


def _view(r,scenario,limits,value=None):
    b,c=limits
    reasons=r['blocks']+(['budget'] if r['budget']>b else [])+(['capacity'] if r['capacity']>c else [])
    slack={'budget':_out(b-r['budget']),'capacity':_out(c-r['capacity'])}
    return dict(selected=list(r['selected']),value=_out(r[scenario] if value is None else value),
                **{k:_out(r[k]) for k in ('budget','capacity',*SCENARIOS)},
                feasible=not reasons,reasons=reasons,slack=slack,
                binding=[k for k,v in slack.items() if v==0] if not reasons else [])


def _pareto(pool,scenario):
    # Minimise cost and capacity, maximise NPV. Group identical triples before
    # updating the prefix maximum, so duplicate nondominated decisions survive.
    caps={c:i+1 for i,c in enumerate(sorted({r['capacity'] for r in pool}))}
    tree=[None]*(len(caps)+1)
    def point(r):return r['budget'],r['capacity'],-r[scenario]
    for (_,cap,neg),group in groupby(sorted(pool,key=point),key=point):
        i=caps[cap]
        while i and (tree[i] is None or tree[i]<-neg):
            i-=i & -i
        if not i:
            yield from group
        i=caps[cap]
        while i<len(tree):
            tree[i]=max(tree[i],-neg) if tree[i] is not None else -neg
            i+=i & -i


def _axis(limit,maximum,baseline):
    # Fixed-point thresholds retain the exact entered limit even for a tiny budget.
    return sorted({0,limit,maximum,baseline,*(limit*k//100 for k in (50,75,90,110,125,150))})


def analyze(body):
    inputs,p,limits=_normalize(body)
    scenario=inputs['scenario']
    budget,capacity=limits
    all_rows=list(_enumerate(p))
    original=next(r for r in all_rows if list(r['selected'])==inputs['baseline'])
    eligible=[r for r in all_rows if not r['blocks']]
    feasible=[r for r in eligible if r['budget']<=budget and r['capacity']<=capacity]
    chosen=_best(feasible,scenario)
    initial,final=set(original['selected']),set(chosen['selected'])
    before=_view(original,scenario,limits)
    after=_view(chosen,scenario,limits)
    changes=[]
    for i in sorted(initial|final):
        v=p[i][scenario]
        a=v if i in initial else 0
        b=v if i in final else 0
        changes.append(dict(id=i,name=p[i]['name'],change='kept' if i in initial&final else
                            'added' if i in final else 'removed',before=_out(a),after=_out(b),delta=_out(b-a),
                            budget_delta=_out(p[i]['budget']*((i in final)-(i in initial))),
                            capacity_delta=_out(p[i]['capacity']*((i in final)-(i in initial)))))
    best={s:_best(feasible,s) for s in SCENARIOS}
    scenarios=[dict(scenario=s,optimal=_view(best[s],s,limits),baseline_value=_out(original[s]),
                    chosen_value=_out(chosen[s]),regret=_out(best[s][s]-chosen[s]),
                    delta=_out(best[s][s]-original[s]),chosen_delta=_out(chosen[s]-original[s]),
                    ties=sum(r[s]==best[s][s] for r in feasible)) for s in SCENARIOS]
    def regret(r):return max(best[s][s]-r[s] for s in SCENARIOS)
    robust=min(feasible,key=lambda r:(regret(r),-r[scenario],*_tie(r)))
    # Independent interval-box stress test. Equal projects cancel in each pair.
    def disadvantage(r):
        rival=set(r['selected'])
        return sum(max(p[i][s] for s in SCENARIOS) for i in rival-final)-sum(min(p[i][s] for s in SCENARIOS) for i in final-rival)
    worst=max(feasible,key=disadvantage)
    stability=dict(optimal_in=sum(z['regret']==0 for z in scenarios),scenario_count=3,
                   stable=regret(chosen)==0,max_regret=_out(regret(chosen)),
                   minimax=_view(robust,scenario,limits),minimax_regret=_out(regret(robust)),
                   box_guaranteed=disadvantage(worst)==0,box_max_regret=_out(disadvantage(worst)),
                   box_challenger=_view(worst,scenario,limits))
    sensitivity=[]
    for i in sorted(p):
        with_i=[r for r in feasible if i in r['selected']]
        without_i=_best((r for r in feasible if i not in r['selected']),scenario)
        candidate=_best(with_i,scenario) if with_i else None
        threshold=None if candidate is None else without_i[scenario]-candidate[scenario]+p[i][scenario]
        def perturb(s):
            change=p[i][s]-p[i][scenario]
            opts=[without_i] if candidate is None else [candidate,without_i]
            def value(r):return r[scenario]+(change if i in r['selected'] else 0)
            top=min(opts,key=lambda r:(-value(r),*_tie(r)))
            return dict(selected=list(top['selected']),value=_out(value(top)),delta=_out(value(top)-chosen[scenario]),
                        included=i in top['selected'],input_value=_out(p[i][s]))
        sensitivity.append(dict(id=i,name=p[i]['name'],low=perturb('low'),high=perturb('high'),
                                inclusion_threshold=None if threshold is None else _out(threshold),
                                can_include=bool(with_i),selected=i in final,
                                force_in_cost=None if candidate is None else _out(chosen[scenario]-candidate[scenario]),
                                force_out_cost=_out(chosen[scenario]-without_i[scenario])))
    budgets=_axis(budget,max(r['budget'] for r in eligible),original['budget'])
    capacities=_axis(capacity,max(r['capacity'] for r in eligible),original['capacity'])
    ranked=sorted(eligible,key=lambda r:(-r[scenario],*_tie(r)))
    grid=[]
    for b in budgets:
        for c in capacities:
            winner=next(r for r in ranked if r['budget']<=b and r['capacity']<=c)
            grid.append(dict(budget_limit=_out(b),capacity_limit=_out(c),
                             **_view(winner,scenario,(b,c))))
    frontier=[_view(r,scenario,limits) for r in _pareto(feasible,scenario)]
    digest=sha256(json.dumps([VERSION,inputs],ensure_ascii=False,sort_keys=True,separators=(',',':'),
                             allow_nan=False).encode()).hexdigest()
    ties=[list(r['selected']) for r in feasible if r[scenario]==chosen[scenario]]
    alternatives=[]
    for r in all_rows:
        view=_view(r,scenario,limits)
        view['opportunity_cost']=_out(chosen[scenario]-r[scenario]) if view['feasible'] else None
        alternatives.append(view)
    runner_up=next((r for r in ranked if r is not chosen and r['budget']<=budget and r['capacity']<=capacity),None)
    return dict(method=VERSION,receipt=digest,units=dict(UNITS),inputs=inputs,scenario=scenario,
                status='illustrative' if inputs['basis']=='illustrative' else 'conditional',
                baseline=before,optimal=after,delta=_out(chosen[scenario]-original[scenario]),
                comparable=before['feasible'],contributions=changes,scenarios=scenarios,robustness=stability,
                sensitivity=sensitivity,grid=grid,frontier=frontier,optimal_ties=ties,alternatives=alternatives,
                runner_up=None if runner_up is None else _view(runner_up,scenario,limits),
                runner_up_gap=None if runner_up is None else _out(chosen[scenario]-runner_up[scenario]),
                counts=dict(total=len(all_rows),structurally_allowed=len(eligible),feasible=len(feasible),
                            frontier=len(frontier),optimal_ties=len(ties)),
                notes=['Все NPV условны. Задан единый горизонт, общая мощность и аддитивность без синергии.',
                       'LOW, BASE и HIGH — совместные сценарии без вероятностей. Интервалы не являются доверительными.',
                       'При равном NPV выбирается меньший бюджет, затем мощность, число проектов и порядок ID.',
                       'Чувствительность меняет NPV одного варианта. На пороге включения возможна ничья.',
                       'Для недопустимого исходного набора разность арифметическая и не означает достижимую выгоду.'])
