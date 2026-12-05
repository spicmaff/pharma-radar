"""Finite decision analyses for consumed evidence. No authority to make a commercial decision.

The caller provides scenario assumptions. Named approvals are declarations, not
verified signatures. No generated demonstration can be saved as an expert vote.
"""
import datetime
import hashlib
import json
from copy import deepcopy
from functools import lru_cache
from fractions import Fraction
from decision_lab import execute,require,ids,count,nonneg,states,aligned,METHODS,_q,_mass,_finite_table,_weighted

VERSION='decision-policy/2'
RULES={'M16':'expected_utility_or_maximin','M17':'rank_acceptability','M18':'dated_option','M19':'minimax_regret','M20':'finite_information'}
EXTRA={
 'M16':dict(rule='expected_utility'),
 'M17':dict(weight_law='uniform_interval',criteria_distinct=True,common_scales=True),
 'M18':dict(signal_date='2027-01-01',exercise_date='2027-02-01',settlement_date='2027-12-31',information=['positive','negative'],contract_terms_known=True),
 'M19':dict(scenario_coverage=True,nested_sets=[[0],[0,1]],rule='minimax_regret'),
 'M20':dict(duration_days=7,available_days=8,study_budget=7,common_currency_and_year=True,perspective='company')}
def example(mid):
 require(isinstance(mid,str) and mid in RULES,'Выберите метод M16–M20.')
 x=deepcopy(METHODS[mid]['example'])
 return dict(id=mid,inputs=x,context=dict(unit='условная единица',policy_version='illustration/1',allowed_actions=list(x.get('utilities',x.get('criteria',{'exercise':1,'abandon':1}))),preferences_declared=True,**deepcopy(EXTRA[mid])))
def _keys(o,k):
 require(isinstance(o,dict) and set(o)==set(k),'Проверьте перечень обязательных полей.')
def _actions(items):
 require(isinstance(items,list) and 0<len(items)<=48,'Требуется перечень разрешённых действий.')
 for name in items:require(ids(name)==name,'Не допускаются пробелы по краям ID.')
 require(len(set(items))==len(items),'Повтор ID действия.')
 return items
def _date(x):
 require(isinstance(x,str),'Задайте дату.')
 v=datetime.date.fromisoformat(x);require(v.isoformat()==x,'Требуется ГГГГ-ММ-ДД.')
 return v
def conditional(mid,x,c):
 _keys(x,METHODS[mid]['example'])
 _keys(c,example(mid)['context'])
 unit=ids(c['unit']);policy=ids(c['policy_version'])
 require(c['preferences_declared'] is True,'Цели и предпочтения не заданы.')
 allowed=_actions(c['allowed_actions'])
 key='utilities' if mid in ('M16','M19','M20') else 'criteria' if mid=='M17' else None
 if key:
  require(isinstance(x[key],dict),'Нужна матрица по действиям.')
  normalized=_actions(list(x[key]))
  require(set(allowed)<=set(normalized),'Действие отсутствует в матрице.')
  x=dict(x);x[key]={a:x[key][a] for a in allowed}
  matrix=states(x[key]);n=len(next(iter(matrix.values())))
 else:require(set(allowed)=={'exercise','abandon'},'Нужны оба разрешённых действия.')
 if mid=='M16':
  rule=c['rule'];require(rule in ('expected_utility','maximin'),'Неизвестное правило при неоднозначности.')
  require(rule=='maximin' or x['probabilities'] is not None,'Нет вероятностей. Выберите правило заранее.')
 if mid=='M17':
  require(c['weight_law']=='uniform_interval' and c['criteria_distinct'] is True and c['common_scales'] is True,'Не подтверждены критерии, шкала или распределение весов.')
 if mid=='M18':
  require(c['contract_terms_known'] is True,'Неизвестны договорные условия.')
  observe,exercise,settle=map(_date,[c['signal_date'],c['exercise_date'],c['settlement_date']])
  require(exercise<=settle,'Исполнение не может происходить после расчёта.')
  groups=c['information']
  require(isinstance(groups,list) and isinstance(x['probabilities'],list) and len(groups)==len(x['probabilities']),'Не указаны доступные сведения по состояниям.')
  groups=[ids(g) for g in groups]
  if observe>exercise:groups=['unobserved']*len(groups)
 if mid=='M19':
  require(c['scenario_coverage'] is True and c['rule']=='minimax_regret','Покрытие сценариев и правило не подтверждены.')
  family=c['nested_sets']
  require(isinstance(family,list) and 0<len(family)<=n,'Задайте семейство вложенных множеств.')
  prev=set()
  for group in family:
   require(isinstance(group,list) and 0<len(group)<=n and all(type(i)==int and 0<=i<n for i in group) and len(group)==len(set(group)) and prev<set(group),'Нарушена вложенность сценариев.')
   prev=set(group)
  require(prev==set(range(n)),'Последнее множество должно покрывать все сценарии.')
 if mid=='M20':
  require(c['common_currency_and_year'] is True and ids(c['perspective']),'Разные базы оценки затрат и выгод.')
  require(count(c['duration_days'])>0 and count(c['available_days'])>=c['duration_days'],'Имеющегося времени недостаточно.')
  require(nonneg(c['study_budget'])>=nonneg(x['study_cost']),'Стоимость превышает лимит исследования.')
  require(count(x['population'])>0,'Укажите применимую численность.')
 base=execute(mid,x)
 require(base['status']=='calculated',base.get('reason','Расчёт недоступен.'))
 result=base['result']
 if mid=='M16':
  result.update(rule=rule,scenario_selection=result['eu_actions'] if rule=='expected_utility' else result['maximin_actions'])
 if mid=='M17':
  result.update(rank2=dict(zip(result['rank1'],reversed(result['rank1'].values()))),integration='analytic',mcse=None,seed=None,tie_policy='equal_split',law='uniform_interval')
 if mid=='M18':
  # Maximise only within information cells visible before exercise.
  p=_mass(x['probabilities']);df=_q((1+x['discount'])**(-x['years']));cells=[];gross=Fraction(0)
  for g in sorted(set(groups)):
   ix=[i for i,b in enumerate(groups) if b==g]
   mass=sum(p[i] for i in ix)
   if mass==0:continue
   pay={k:sum(p[i]*_q(x[k][i]) for i in ix) for k in ['exercise','abandon']}
   gross+=max(pay.values())
   cells.append(dict(signal=g,probability=float(mass),actions=[k for k,v in pay.items() if v==max(pay.values())],unconditional_contribution=float(max(pay.values()))))
  val=df*gross-_q(x['option_cost'])
  committed=df*_weighted(list(map(_q,x['exercise'])),p)
  result=dict(committed=result['committed'],flexible=float(val),option_increment=float(val-committed),policy=cells,full_information_upper_bound=result['flexible'],signal_available=observe<=exercise,elapsed_years_assumption=x['years'])
 if mid=='M19':
  result['last_acceptable_level']={a:max([i for i,s in enumerate(family) if min(v[j] for j in s)>=x['aspiration']],default=None) for a,v in matrix.items()}
  result['nested_sets']=family
 if mid=='M20':
  result.update(scope='one_query_only',global_stop_proven=False,duration_days=c['duration_days'],perspective=c['perspective'])
 return dict(result=result,policy_version=policy,units=unit,scope='conditional_on_submitted_assumptions')
def sequential(x):
 """Exact finite horizon. Rows are possible joint signal vectors, not independent tests."""
 _keys(x,('utilities','probabilities','studies','available_days','budget','population','policy_version','unit','perspective','allowed_actions','preferences_declared','common_currency_and_year'))
 require(x['preferences_declared'] is True and x['common_currency_and_year'] is True,'Не заданы цели или сопоставимые денежные единицы.')
 for k in ('policy_version','perspective','unit'):ids(x[k])
 actions=_actions(x['allowed_actions'])
 require(isinstance(x['utilities'],dict) and set(actions)<=set(x['utilities']),'Проверьте матрицу допустимых действий.')
 utilities=_finite_table({k:x['utilities'][k] for k in actions})
 p=_mass(x['probabilities']);n=len(p);require(n<=64,'Не более 64 совместных состояний.');aligned(p,*utilities.values())
 N=count(x['population']);require(N>0,'Нужна положительная численность.')
 studies=x['studies'];require(isinstance(studies,list) and 1<=len(studies)<=6,'Необходимо 1–6 проверок.')
 budget=Fraction(str(nonneg(x['budget'])));days=count(x['available_days']);costs=[];durations=[];observations=[];names=[]
 for q in studies:
  _keys(q,['id','cost','duration_days','signals']);names.append(ids(q['id']));costs.append(Fraction(str(nonneg(q['cost']))));durations.append(count(q['duration_days']))
  require(durations[-1]>0 and isinstance(q['signals'],list) and len(q['signals'])==n,'Задайте время и наблюдения по всем состояниям.')
  observations.append([ids(v) for v in q['signals']])
 require(len(names)==len(set(names)),'Повтор проверки.')
 # At each set of acquired studies, cells partition the states. This
 # bounds both distinct cache entries and total utility operations.
 require(n*len(actions)*(1<<len(studies))<=65536,
         'Более 65 536 оценок полезности в дереве. Сократите число действий, состояний или проверок.')
 @lru_cache(maxsize=4096)
 def bellman(row,remaining):
  mass=sum(p[i] for i in row)
  terminal={a:N*sum(p[i]*u[i] for i in row) for a,u in utilities.items()}
  best=max(terminal.values());first=None;branches=[];options={}
  spent=sum(costs[i] for i in range(len(studies)) if i not in remaining)
  elapsed=sum(durations[i] for i in range(len(studies)) if i not in remaining)
  for j in remaining:
   if spent+costs[j]>budget or elapsed+durations[j]>days:continue
   partition={}
   for i in row:partition.setdefault(observations[j][i],[]).append(i)
   descend=tuple(k for k in remaining if k!=j)
   children=[(name,bellman(tuple(part),descend)) for name,part in sorted(partition.items())]
   value=sum(child[0] for name,child in children)-mass*costs[j]
   options[names[j]]=float((value-max(terminal.values()))/mass)
   if value>best:
    best=value;first=names[j];branches=[dict(signal=name,then=child[1]) for name,child in children]
  return best,dict(query=first,actions=[] if first else [a for a,v in terminal.items() if v==max(terminal.values())],branches=branches,expected_net_if_stop=float(max(terminal.values())/mass),available_query_gain=options,remaining_budget=float(budget-spent),remaining_days=days-elapsed)
 outcome,tree=bellman(tuple(i for i,v in enumerate(p) if v>0),tuple(range(len(studies))))
 stop=N*max(_weighted(v,p) for v in utilities.values())
 return dict(expected_net=float(outcome),increment_vs_stop=float(outcome-stop),tree=tree,states_evaluated=bellman.cache_info().currsize,scope='finite_joint_signals_fixed_horizon_constant_preferences',scientific_sufficiency=False)
def dispatch(body):
 require(isinstance(body,dict),'Ожидается объект параметров.')
 if body=={}:return dict(version=VERSION,examples={k:example(k) for k in RULES},rules=RULES)
 mid=body.get('id')
 require(isinstance(mid,str) and mid in (*RULES,'M20-sequential'),'Неизвестная модель.')
 envelope=dict(id=mid,version=VERSION,commercial_release=False,expert_signature_verified=False,authority='submitted_scenario_only')
 try:
  if mid=='M20-sequential':
   _keys(body,['id','inputs']);out=dict(result=sequential(body['inputs']))
  else:
   _keys(body,['id','inputs','context']);out=conditional(mid,body['inputs'],body['context'])
  seal=hashlib.sha256(json.dumps([VERSION,body,out],sort_keys=True,allow_nan=False,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
  return dict(envelope,status='conditional',receipt_sha256=seal,**out)
 except (ValueError,TypeError,KeyError,OverflowError,ZeroDivisionError) as err:
  return dict(envelope,status='abstained',reason=str(err),result=None)

