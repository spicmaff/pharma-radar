"""Read-only, scoped route screen over shared cohort scenarios.

Calendar DCF and the local research engine are run on a single SQLite read
transaction. Economic assumptions never turn into evidence or expert clearance.
"""
from copy import deepcopy
from decimal import Decimal
from itertools import combinations
from math import fsum, isfinite

import economics_ext as ec
import quality_check
import run_evidence as ev
import store

VERSION = "calendar-route-screen/1.1"
LABELS = dict(license_import="Лицензия и импорт",
              license_local_manufacture="Лицензия и локализация",
              contract_manufacture="Контрактный выпуск",
              own_development="Своя разработка")
NAMES = ("LOW", "BASE", "HIGH")
HORIZON = 24
TITLES = {"price":"Чистая цена", "share":"Доля продукта", "access":"Доступ",
          "eligible":"Приток пациентов", "launch":"Месяц запуска", "duration":"Длительность курса"}


def example():
    def route(cost, upfront, fixed, delay, cap):
        return dict(unit_cost_rub=cost, upfront_rub=upfront, monthly_fixed_rub=fixed,
                    delay_months=delay, capacity_monthly=cap, mandate="unknown")
    return dict(cases=deepcopy(ec.SCENARIOS), annual_discount=.12, collection_lag_months=2,
                hurdle_rub=0, outside_option_rub=0, probabilities=None, own_site="unknown",
                routes=dict(license_import=route(27000,250000,25000,0,18),
                            license_local_manufacture=route(11000,5000000,80000,2,25),
                            contract_manufacture=route(21000,950000,20000,1,18),
                            own_development=route(7000,9000000,110000,3,30)))


def _keys(x, required, optional=()):
    if not isinstance(x,dict) or set(required)-x.keys() or x.keys()-set(required)-set(optional):
        raise ValueError("Нужны полные входы без посторонних полей: " + ", ".join(required))


def _num(x, name, lo, hi, *, integer=False, nullable=False):
    if x is None and nullable:
        return
    if type(x) not in ((int,) if integer else (int,float)) or not lo <= x <= hi or not isfinite(x):
        raise ValueError(f"{name}: ожидается число от {lo} до {hi}")


def validate(x):
    ex=example()
    _keys(x,ex)
    _num(x['annual_discount'],'annual_discount',0,2)
    _num(x['collection_lag_months'],'collection_lag_months',0,12,integer=True)
    for key in ('hurdle_rub','outside_option_rub'):
        _num(x[key],key,0,1e13,nullable=True)
    if x['own_site'] not in ('unknown','available','unavailable'):
        raise ValueError('own_site: unknown / available / unavailable')
    _keys(x['cases'],NAMES)
    _keys(x['routes'],ev.ROUTES)
    if x['probabilities'] is not None:
        _keys(x['probabilities'],NAMES)
        for p in x['probabilities'].values():
            _num(p,'probability',0,1)
        if abs(fsum(x['probabilities'].values())-1)>1e-12:
            raise ValueError("Сумма весов сценариев должна быть равна единице")
    for case in x['cases'].values():
        _keys(case,ex['cases']['BASE'])
        _num(case['eligible'],'eligible',0,1e7)
        _num(case['price'],'price',0,1e7,nullable=True)
        for key in ('share','access'):
            _num(case[key],key,0,1)
        _num(case['launch'],'launch',1,12,integer=True)
        _num(case['duration'],'duration',1,12,integer=True)
        if case['duration']+11+x['collection_lag_months']>HORIZON:
            raise ValueError("Курс и лаг выводят платежи за пределы 24 месяцев. Уменьшите лаг или длительность.")
    for r in x['routes'].values():
        _keys(r,ex['routes']['license_import'])
        _num(r['capacity_monthly'],'capacity_monthly',0,1e7)
        _num(r['delay_months'],'delay_months',0,12,integer=True)
        _num(r['unit_cost_rub'],'unit_cost_rub',0,1e7,nullable=True)
        for key in ('upfront_rub','monthly_fixed_rub'):
            _num(r[key],key,0,1e13,nullable=True)
        if r['mandate'] not in ('unknown','allowed','excluded'):
            raise ValueError("mandate: unknown / allowed / excluded")


def _money(v):
    return None if v is None else round(v,2)


def _profile(aid, company, site):
    """Project exactly the same readers as a deep run. No writer, job or network."""
    profiles={}
    with store.db() as c:
        c.execute('BEGIN')
        rev=c.execute('select revision from asset where id=?',(aid,)).fetchone()
        if rev is None:
            raise KeyError('Досье не найдено')
        for route in ev.ROUTES:
            packet=ev.local_context(aid,route=route,private=True,territory='RU',company=company,
                                    site=site,horizon='24m',_connection=c)
            scope=dict(asset_id=aid,route=route,company=company or 'unspecified',
                       site=site or 'unspecified',horizon='24m',territory='RU',
                       indication=packet.get('indication') or 'unspecified',
                       population='unspecified',company_version='unspecified')
            packet['assumptions']=None
            ev.validate_packet(packet,scope,None)
            observed={d:ev.evaluate(d,ev.domain_input(d,scope,packet)) for d in ev.DOMAINS if d!='economics'}
            profiles[route]=(scope,observed,packet)
        facts=dict(asset_id=aid,asset_name=packet['title'],revision=rev[0],territory='RU',
                   source_count=sum(ev.current_source(s) for s in packet['sources']),
                   source_manifest=ev.fingerprint(sorted((s['id'],s['hash'],s['integrity'],s.get('status')) for s in packet['sources'])),
                   states={r:{k:v['state'] for k,v in obs.items()} for r,(_,obs,_) in profiles.items()})
    return facts,profiles


def _project(x, case, route):
    terms=x['routes'][route]
    fin={k:terms[k] for k in ('upfront_rub','monthly_fixed_rub','unit_cost_rub')}
    fin.update(annual_discount=x['annual_discount'],collection_lag_months=x['collection_lag_months'])
    return ec.economic_case(dict(case,launch=case['launch']+terms['delay_months'],
                                 start_capacity_monthly=terms['capacity_monthly'],
                                 horizon_months=HORIZON,finance=fin))


def _exclude(x,route,obs):
    reasons=[]
    if x['routes'][route]['mandate']=='excluded':
        reasons.append('scenario_mandate')
    if route in ('own_development','license_local_manufacture') and x['own_site']=='unavailable':
        reasons.append('scenario_no_own_site')
    reasons.extend(k for k,v in obs.items() if v['state'] in ('blocked','adverse_review','disputed'))
    return reasons


def _gate(x,calc,scope,observed,packet):
    """Exact point NPV -> discounted volume × effective margin minus fixed PV and fee.
    Conserve DCF timing with sales discounted on shipment and collections at settlement.
    """
    s=calc['summary']
    fin=calc['finance']
    threshold=x['hurdle_rub']
    assumptions=None
    if s['npv_rub'] is None or threshold is None:
        econ=dict(domain='economics',state='unknown',reason='missing_scenario_input')
        bridge=None
    else:
        rows=calc['monthly']
        volumes=fsum(t['packs']/(1+fin['annual_discount'])**(t['month']/12) for t in rows)
        fixed=fsum(t['fixed_cost_rub']/(1+fin['annual_discount'])**(t['month']/12) for t in rows)
        margin=calc['inputs']['price']/(1+fin['annual_discount'])**(fin['collection_lag_months']/12)-fin['unit_cost_rub']
        bridge=dict(joint_set='rectangular',currency='RUB',discounted_volume_kpacks=[volumes/1000]*2,
                    discounted_margin_krub_per_pack=[margin/1000]*2,upfront_mrub=fin['upfront_rub']/1e6,
                    other_cost_mrub=fixed/1e6,threshold_mrub=threshold/1e6)
        assumptions=dict(bridge,scope=scope,kind='route_threshold')
        data=dict(scope=scope,records=[],sources=[],knowledge=[],assumptions=assumptions)
        econ=ev.evaluate('economics',data)
        implied=econ['calculation']['interval'][0]*1e6
        if abs(implied-s['npv_rub']) > max(.005,abs(implied)*1e-10):
            raise ValueError('Порог и календарные потоки не согласованы')
        # Economic decisions follow the displayed RUB-kopeck resolution at a tie.
        econ['reason']='meets_threshold' if _money(s['npv_rub'])>=_money(threshold) else 'below_threshold'
    outcomes=dict(observed,economics=econ)
    decision=ev.decision(scope,outcomes,ev.DOMAINS)
    audit=None
    if decision['disposition']=='shortlist_for_review':
        audit=quality_check.verify(dict(packet,assumptions=assumptions),outcomes,ev.DOMAINS,scope=scope)
    return quality_check.apply_admission(decision,audit),bridge,econ['reason']

def _leaders(values):
    if any(v is None for v in values.values()):
        return []
    return [k for k,v in values.items() if v==max(values.values())]


def _world(x,case,profiles,name,full=True):
    outcomes={}
    rows=[]
    excluded={}
    for r,(scope,obs,packet) in profiles.items():
        reasons=_exclude(x,r,obs)
        if reasons:
            excluded[r]=reasons
        calc=_project(x,case,r)
        s=calc['summary']
        value=_money(s['npv_rub'])
        if not reasons:
            outcomes[r]=value
        if not full:
            continue
        result,bridge,threshold=_gate(x,calc,scope,obs,packet)
        terms=x['routes'][r]
        monthlies=None
        if value is not None:
            cumulative=-terms['upfront_rub']
            monthlies=[_money(cumulative)]
            for m in calc['monthly']:
                cumulative+=m['discounted_cashflow_rub']
                monthlies.append(_money(cumulative))
        unresolved=list(result['unresolved'])
        if terms['mandate']=='unknown':
            unresolved.append('mandate')
        if x['own_site']=='unknown' and r in ('license_local_manufacture','own_development'):
            unresolved.append('own_site')
        if x['outside_option_rub'] is None:
            unresolved.append('outside_option')
        disposition=result['disposition']
        if any(k.startswith('scenario_') for k in reasons):
            disposition='excluded_under_scenario'
        elif disposition=='shortlist_for_review' and unresolved:
            disposition='request_expert'
        rows.append(dict(route=r,label=LABELS[r],npv_rub=value,monthly_npv_rub=monthlies,
                         threshold_status=threshold,threshold_assumptions=bridge,
                         disposition=disposition,engine_disposition=result['disposition'],
                         unresolved=unresolved,blockers=result['blockers'],excluded_by=reasons,
                         launch_month=s['effective_launch_month'],starts_y1=s['starts_y1'],
                         unmet_starts=s['unmet_starts_after_gate'],packs_y1=s['packs_y1'],
                         course_packs=s['course_packs'],carry_packs=s['carry_packs'],
                         revenue_y1_rub=_money(s['revenue_y1_rub']),
                         break_even_net_price_rub=_money(s['break_even_net_price_rub']),
                         max_upfront_vs_zero_rub=_money(s['max_upfront_rub']),
                         price_units='net_RUB_per_pack'))
    # A positive hurdle is a reservation value, not an invented cash flow.
    # Keep it outside the NPV/EVPI sum. Mark routes below it unavailable for selection.
    outcomes['outside']=_money(x['outside_option_rub'])
    missing=[k for k,v in outcomes.items() if v is None]
    if x['hurdle_rub'] is None:
        missing.append('hurdle')
    viable={k:v for k,v in outcomes.items() if k=='outside' or
            (v is not None and x['hurdle_rub'] is not None and v>=_money(x['hurdle_rub']))}
    leaders=[] if missing else _leaders(viable)
    for row in rows:
        r=row['route']
        comparisons={k:v for k,v in outcomes.items() if k!=r}
        comparisons['hurdle']=_money(x['hurdle_rub'])
        known=None not in comparisons.values()
        reference=max(comparisons.values()) if known else None
        gross=row['max_upfront_vs_zero_rub']
        row.update(best_alternative_rub=reference,
                   limiting_comparators=_leaders(comparisons),
                   max_upfront_vs_best_rub=_money(gross-reference) if gross is not None and known and not row['excluded_by'] else None,
                   advantage_rub=_money(row['npv_rub']-reference) if row['npv_rub'] is not None and known and not row['excluded_by'] else None,
                   economic_leader=r in leaders)
    return dict(name=name,leaders=leaders,rows=rows,values_rub=outcomes,missing=missing,
                status='incomplete' if missing else 'conditional',excluded=excluded)


def _joint(x,worlds):
    """Only within-world differences. A scenario envelope is not a confidence interval."""
    if any(w['missing'] for w in worlds):
        return dict(status='missing_comparator',pairs=[],robust_leaders=[],evpi_rub=None,regret_rub={})
    values={k:[w['values_rub'][k] for w in worlds] for k in worlds[0]['values_rub']}
    pairs=[]
    for a,b in combinations(values,2):
        diffs=[_money(i-j) for i,j in zip(values[a],values[b])]
        pairs.append(dict(left=a,right=b,delta_rub=diffs,min_rub=min(diffs),max_rub=max(diffs)))
    robust=[r for r in values if all(r in w['leaders'] for w in worlds)]
    maxima=[max(w['values_rub'].values()) for w in worlds]
    regret={r:_money(max(best-v for best,v in zip(maxima,vs))) for r,vs in values.items()}
    result=dict(status='three_shared_scenarios',pairs=pairs,robust_leaders=robust,
                regret_rub=regret,minimax_regret=[k for k,v in regret.items() if v==min(regret.values())],
                evpi_rub=None,expected_rub=None,utility='pre_tax_npv_before_hurdle_and_unresolved_gates')
    if x['probabilities'] is not None:
        weights=[x['probabilities'][n] for n in NAMES]
        means={k:fsum(p*v for p,v in zip(weights,vs)) for k,vs in values.items()}
        oracle=fsum(p*v for p,v in zip(weights,maxima))
        result.update(evpi_rub=_money(max(0,oracle-max(means.values()))),
                      expected_rub={k:_money(v) for k,v in means.items()},
                      oracle_rub=_money(oracle),weight_basis='user_scenario_weights')
    return result


def _sensitivity(x,base,profiles):
    c=x['cases']['BASE']
    levels={'eligible':(.8*c['eligible'],min(1e7,1.2*c['eligible'])),
            'access':(max(0,c['access']-.1),min(1,c['access']+.1)),
            'share':(max(0,c['share']-.05),min(1,c['share']+.05)),
            'launch':(max(1,c['launch']-3),min(12,c['launch']+3)),
            'duration':(max(1,c['duration']-1),min(12,13-x['collection_lag_months'],c['duration']+1))}
    if c['price'] is not None:
        levels['price']=(.9*c['price'],min(1e7,1.1*c['price']))
    rows=[]
    for field,(lo,hi) in levels.items():
        tests=[_world(x,dict(c,**{field:v}),profiles,'stress',False) for v in (lo,hi)]
        leaders=[t['leaders'] for t in tests]
        changed=bool(base['leaders'] and all(leaders) and any(set(w)!=set(base['leaders']) for w in leaders))
        swings=[]
        if all(leaders) and base['leaders']:
            for t in tests:
                best=t['values_rub'][t['leaders'][0]]
                swings.append(max(0,best-max(t['values_rub'][r] for r in base['leaders'])))
        rows.append(dict(field=field,label=TITLES[field],base=c[field],low=lo,high=hi,
                         low_leaders=leaders[0],high_leaders=leaders[1],switches=changed,
                         opportunity_loss_rub=_money(max(swings)) if swings else None,
                         low_values_rub=tests[0]['values_rub'],high_values_rub=tests[1]['values_rub']))
    rows.sort(key=lambda q:(not q['switches'],-(q['opportunity_loss_rub'] or 0),q['field']))
    return rows


def compare(body):
    _keys(body,['asset_id'],['inputs','company','site'])
    for key in ('asset_id','company','site'):
        if key in body and (not isinstance(body[key],str) or not body[key].strip() or
                not body[key].isprintable() or len(body[key])>150):
            raise ValueError('Укажите корректное поле '+key)
    x=body.get('inputs',example())
    validate(x)
    facts,profiles=_profile(body['asset_id'],body.get('company'),body.get('site'))
    worlds=[_world(x,x['cases'][n],profiles,n) for n in NAMES]
    sensitivity=_sensitivity(x,worlds[1],profiles)
    joint=_joint(x,worlds)
    result=dict(method=VERSION,inputs=x,scenarios=worlds,observed=facts,sensitivity=sensitivity,
                scope=next(iter(profiles.values()))[0].copy(),joint=joint,commercial_release=False,
                decisive_field=next((s['field'] for s in sensitivity if s['switches']),None),
                basis='illustrative' if x==example() else 'operator_scenario',
                horizon_months=HORIZON,start_year=ec.DEFAULTS['start_year'],
                labels=dict(LABELS,outside='Внешняя альтернатива / отказ'),
                notes=[
                  'Финансовые параметры задаёт сценарий. Они не извлечены из досье. Все маршруты предполагают успешный выход готового продукта на рынок РФ.',
                  'Первые 12 месяцев дают приток пациентов. Горизонт расчёта 24 месяца, одна упаковка в месяц. Лимит мощности задан в новых курсах за месяц. Расходы фиксированы на всём горизонте.',
                  'Собственная разработка показана на стадии вывода. Прежние затраты, неудачи разработки и стоимость риска не моделируются. Это условный доналоговый NPV, не rNPV.',
                  'Лидер по экономике условен. Ни права, ни доступ, ни пригодность площадки не подтверждаются введёнными допущениями. Три сценария не исчерпывают область неопределённости.',
                  'Аванс ограничен лучшей из других не исключённых оценок, внешней альтернативой и порогом. Отрицательный предел требует улучшить условия. Неизвестная альтернатива блокирует выбор.',
                  'Стресс-тесты меняют один параметр BASE. Сожаление и цена совершенной информации учитывают только NPV до порога. EVPI вычисляется лишь при введённых весах и не равна выгоде конкретного исследования.'])
    result['share_frontier']=_share_frontier(x,profiles,worlds[1])
    result['threshold_example']=threshold_example()
    result['scope'].pop('route')
    result['receipt_sha256']=ev.fingerprint(result)
    return result

def _share_frontier(x,profiles,world):
    """Exact up to floating point for BASE. Each capped route is piecewise affine."""
    if world['missing']:
        return dict(status='missing_comparator',segments=[],curves=[])
    case=x['cases']['BASE']
    demand=case['eligible']*case['access']/12
    routes=[r for r in profiles if r not in world['excluded']]
    knots={0.,1.}
    if demand>0:
        for r in routes:
            cap=x['routes'][r]['capacity_monthly']/demand
            if 0<cap<1:
                knots.add(cap)
    def curve(t):
        c=dict(case,share=t)
        return {**{r:_project(x,c,r)['summary']['npv_rub'] for r in routes},
                'outside':x['outside_option_rub'],'hurdle':x['hurdle_rub']}
    fixed=sorted(knots)
    data={t:curve(t) for t in fixed}
    for a,b in zip(fixed,fixed[1:]):
        for i,j in combinations(data[a],2):
            left=data[a][i]-data[a][j]
            right=data[b][i]-data[b][j]
            if left*right<0:
                knots.add(a+(b-a)*left/(left-right))
    ordered=sorted(knots)
    def winners_at(values):
        floor=values['hurdle']
        return _leaders({k:v for k,v in values.items()
                         if k=='outside' or (k!='hurdle' and v>=floor)})
    segments=[]
    curves=[]
    for share in ordered:
        values=data[share] if share in data else curve(share)
        curves.append(dict(share=share,values_rub={r:_money(v) for r,v in values.items()},
                           leaders=winners_at({r:_money(v) for r,v in values.items()})))
    for a,b in zip(ordered,ordered[1:]):
        if b-a<1e-12:
            continue
        leaders=winners_at(curve((a+b)/2))
        if segments and leaders==segments[-1]['leaders']:
            segments[-1]['to_share']=b
        else:
            segments.append(dict(from_share=a,to_share=b,leaders=leaders))
    return dict(status='conditional',segments=segments,curves=curves,
                method='piecewise_linear_capped_starts',variable='share',scenario='BASE',
                scope='Открытые интервалы по доле. В узлах равенства смотрите curves. Прочие условия BASE зафиксированы.')


def joint_threshold(points,upfront_mrub,other_cost_mrub,threshold_mrub):
    """Finite set of paired [volume in k packs, margin in k RUB, alternative NPV in m RUB].
    Preserve dependence between route and comparator. No rectangular expansion.
    """
    if not isinstance(points,list) or not 1<=len(points)<=500:
        raise ValueError('Требуются от 1 до 500 совместных состояний')
    for key,v in (('upfront',upfront_mrub),('fixed',other_cost_mrub),('hurdle',threshold_mrub)):
        _num(v,key,0,1e10)
    fee,fixed,target=(Decimal(str(v)) for v in (upfront_mrub,other_cost_mrub,threshold_mrub))
    net=[];diff=[];bounds=[]
    for point in points:
        if not isinstance(point,list) or len(point)!=3:
            raise ValueError('Укажите тройку из объёма, маржи и альтернативы')
        q,m,alt=point
        _num(q,'volume',0,1e10)
        _num(m,'margin',-1e10,1e10)
        _num(alt,'alternative',-1e10,1e10,nullable=True)
        value=Decimal(str(q))*Decimal(str(m))-fee-fixed
        net.append(value)
        if alt is not None:
            diff.append(value-Decimal(str(alt)))
            bounds.append(value+fee-max(target,Decimal(str(alt))))
    complete=len(net)==len(diff)
    return dict(method='paired_finite_set/1',unit='million RUB',points=len(points),
                interval=[float(min(net)),float(max(net))],
                threshold_status='below_threshold' if max(net)<target else 'meets_threshold' if min(net)>=target else 'straddles_threshold',
                max_upfront_vs_threshold_mrub=float(min(net)+fee-target),
                comparison_status='evaluated' if complete else 'unknown_alternative',
                delta_interval=[float(min(diff)),float(max(diff))] if complete else None,
                max_upfront_vs_best_mrub=float(min(bounds)) if complete else None,
                meaning='declared_finite_set_only')


def threshold_example():
    values=[]
    for lo,hi,ml,mh in [(13,20,5,7),(16,17,5,7),(16,17,6.8,7)]:
        req=dict(joint_set='rectangular',currency='RUB',discounted_volume_kpacks=[lo,hi],
                 discounted_margin_krub_per_pack=[ml,mh],upfront_mrub=60,
                 other_cost_mrub=20,threshold_mrub=25)
        values.append(dict(inputs=req,result=ev.threshold(req)))
    return dict(source='PHARMA_RADAR_Orchestrator_Core_v0.1.md §6',basis='separate_reference_fixture',
                source_sha256='d15aafe83dd8f1c55e975ad2b36ceee4ba687e33373044d3e05928e759fa41df',
                rectangles=values,paired_points=[[16,7,28],[17,6.8,32]],
                paired=joint_threshold([[16,7,28],[17,6.8,32]],60,20,25))

