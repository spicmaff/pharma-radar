"""Finite-group bounds for missing bounded outcomes. Inputs are aggregate counts and means."""
from copy import deepcopy
from fractions import Fraction
from math import ceil, floor

import decision_lab

VERSION = "M06.bounded_outcomes.v1"
PURPOSES = ("bounded_mean", "group_mean_difference")
DIRECTIONS = ("missing_mean_ge_observed", "missing_mean_le_observed")
SCOPE = "Среднее в заданной конечной группе или описательная разность двух групп в порядке входа."
FORMULA = "μ ∈ [(n·m+(N−n)·L)/N, (n·m+(N−n)·U)/N], Δ ∈ [l₁−u₂, u₁−l₂]."
REFS = ["method_registry.json#M06", "https://doi.org/10.1016/j.ijar.2004.10.006"]
UNITS = {"bounds": "outcome.unit", "unrestricted_bounds": "outcome.unit",
         "observed_fraction": "доля", "n_total": "наблюдения", "n_observed": "наблюдения",
         "n_missing": "наблюдения"}


def _fields(obj, required, optional=()):
    if not isinstance(obj, dict) or set(required)-obj.keys() or obj.keys()-set(required)-set(optional):
        raise ValueError("invalid_fields — неизвестные или отсутствующие поля контракта M06.")


def _require(condition, code, message):
    if not condition:
        raise ValueError(code+" — "+message)


def _real(value):
    return Fraction(str(decision_lab.number(value)))


def _numbers(values):
    return [int(x) if x.denominator==1 else float(x) for x in values]


def _exact(values):
    return [str(x) for x in values]


def _mean(n, m, nmiss, limits):
    # With no observed outcomes the observed sum is exactly zero and m remains undefined.
    observed_sum = 0 if n==0 else n*m
    return tuple((observed_sum+nmiss*x)/(n+nmiss) for x in limits)


def _group(g, scale, direction):
    _fields(g, ("id","n_total","n_observed","lower","upper"), ("observed_mean","observed_events"))
    name=decision_lab.ids(g["id"])
    total,known=decision_lab.count(g["n_total"]),decision_lab.count(g["n_observed"])
    _require(known<=total,"invalid_counts","Число наблюдавшихся превышает размер группы.")
    _require(total>0,"unknown_empty_population","Среднее не определено при нулевом размере группы.")
    _require(g["lower"] is not None and g["upper"] is not None,"unknown_outcome_support",
             "Для границ требуется конечный диапазон исхода.")
    low,high=(_real(g[k]) for k in ("lower","upper"))
    _require(low<=high,"invalid_outcome_support","Нижняя граница исхода превышает верхнюю.")
    if scale=="binary_01":
        _require((low,high)==(0,1),"invalid_binary_support","Для бинарного исхода нужны L=0 и U=1.")
    missing=total-known
    value=g.get("observed_mean")
    m=_real(value) if value is not None else None
    if "observed_events" in g:
        _require(scale=="binary_01","invalid_event_count","Число событий разрешено для бинарной шкалы.")
        events=decision_lab.count(g["observed_events"])
        _require(events<=known,"invalid_event_count","Число событий превышает число наблюдавшихся.")
        exact=Fraction(events,known) if known else None
        _require(m is None or m==exact,"inconsistent_mean","Среднее и числитель событий расходятся.")
        m=exact
    _require(known>0 or m is None,"undefined_observed_mean","При n=0 среднее наблюдавшихся должно отсутствовать.")
    _require(known==0 or m is not None,"unknown_observed_mean","При n>0 требуется среднее или точное число событий.")
    if m is not None:
        _require(low<=m<=high,"invalid_observed_mean","Среднее выходит за диапазон исхода.")
        _require(scale!="binary_01" or (m*known).denominator==1,"noninteger_observed_events",
                 "Для бинарной шкалы нужен целочисленный числитель. При округлённом среднем передайте observed_events.")
    unrestricted=_mean(known,m,missing,(low,high))
    feasible=[low,high]
    if direction and missing:
        _require(known>0,"undefined_monotonicity_reference",
                 "Невозможно упорядочить среднее пропусков относительно неизвестного среднего наблюдавшихся.")
        if direction==DIRECTIONS[0]:
            feasible[0]=Fraction(ceil(m*missing),missing) if scale=="binary_01" else m
        else:
            feasible[1]=Fraction(floor(m*missing),missing) if scale=="binary_01" else m
    bounded=_mean(known,m,missing,feasible)
    info=dict(id=name,n_total=total,n_observed=known,n_missing=missing,
              observed_fraction=known/total,observed_mean=None if m is None else float(m),
              support=_numbers((low,high)),unrestricted_bounds=_numbers(unrestricted),
              bounds=_numbers(bounded),bounds_exact=_exact(bounded),monotonicity_direction=direction,
              missing_mean_at_extrema=_numbers(feasible) if missing else None)
    return info,unrestricted,bounded


def _target(groups):
    if len(groups)==1:
        return groups[0]
    a,b=groups
    return a[0]-b[1],a[1]-b[0]


def _assumptions(p, purpose, group_ids):
    _fields(p,("joint_support",),("monotonicity",))
    required="single_group" if purpose=="bounded_mean" else "cartesian_product"
    _require(p["joint_support"]==required,"unidentified_joint_support",
             "Для одной группы укажите single_group. Для резкой разности требуется декартово произведение допустимых заполнений.")
    mon=p.get("monotonicity")
    if mon is None:return {},None
    _fields(mon,("id","version","source_ref","directions"))
    decision_lab.ids(mon["id"]);decision_lab.ids(mon["source_ref"])
    _require(type(mon["version"]) is int and 1<=mon["version"]<=10**12,"unversioned_assumption",
             "Для дополнительной предпосылки требуется положительный номер версии.")
    d=mon["directions"]
    _require(isinstance(d,dict) and bool(d) and not d.keys()-set(group_ids),"unscoped_assumption",
             "Укажите хотя бы одну из переданных групп.")
    _require(all(v in DIRECTIONS for v in d.values()),"unsupported_monotonicity",
             "Поддерживается только заданный порядок среднего пропущенных относительно среднего наблюдавшихся внутри группы.")
    return dict(d),deepcopy(mon)


def analyze(data):
    _fields(data,("purpose","outcome","groups","assumptions"))
    purpose=data["purpose"]
    _require(purpose in PURPOSES,"unknown_purpose","Неизвестная цель расчёта.")
    outcome=data["outcome"]
    _fields(outcome,("id","unit","time"),("scale",))
    outcome={k:decision_lab.ids(v) for k,v in outcome.items()}
    scale=outcome.setdefault("scale","bounded_real")
    _require(scale in ("bounded_real","binary_01"),"unknown_outcome_scale","Неизвестная шкала исхода.")
    groups=data["groups"]
    size=1 if purpose=="bounded_mean" else 2
    _require(isinstance(groups,list) and len(groups)==size,"invalid_group_count","Число групп не соответствует цели расчёта.")
    group_ids=[decision_lab.ids(g.get("id")) if isinstance(g,dict) else None for g in groups]
    _require(None not in group_ids and len(set(group_ids))==size,"invalid_group_id","Требуются различные идентификаторы групп.")
    dirs,mon=_assumptions(data["assumptions"],purpose,group_ids)
    rows=[_group(g,scale,dirs.get(gid)) for g,gid in zip(groups,group_ids)]
    unconstrained=_target([x[1] for x in rows])
    target=_target([x[2] for x in rows])
    return dict(schema=VERSION,purpose=purpose,outcome=outcome,groups=[x[0] for x in rows],
                contrast_order=group_ids if size==2 else None,
                bounds=_numbers(target),bounds_exact=_exact(target),unrestricted_bounds=_numbers(unconstrained),
                unrestricted_bounds_exact=_exact(unconstrained),identification="point" if target[0]==target[1] else "interval",
                bounds_type="sharp_identification_endpoints",endpoint_attainment="group_extrema_attainable_under_declared_support",
                support_model="real_values_in_each_closed_interval" if scale=="bounded_real" else "finite_binary_counts",
                joint_support=data["assumptions"]["joint_support"],monotonicity=mon,
                sampling_uncertainty={"status":"not_estimated","confidence_interval":None},
                causal_effect=None,probability_distribution=None)


def execute(inputs):
    """Use only for explicitly purpose-tagged M06 inputs. The legacy method keeps its original contract."""
    out=dict(id="M06",scope=SCOPE,formula=FORMULA,units=dict(UNITS),
             registry_ref=REFS[0],input_basis="supplied",method_status="bounded_calculation")
    try:
        result=analyze(inputs)
        out["units"].update(bounds=result["outcome"]["unit"],unrestricted_bounds=result["outcome"]["unit"])
        return dict(out,status="calculated",result=result)
    except (ValueError,TypeError,OverflowError) as exc:
        return dict(out,status="abstained",result=None,reason=str(exc))


def _obj(required,properties):
    return dict(type="object",required=list(required),properties=properties,additionalProperties=False)


def contract():
    """Contract for the additional variant; callers merge with the legacy M06 input/result alternatives."""
    text={"type":"string","minLength":1,"maxLength":160}
    integer={"type":"integer","minimum":0,"maximum":10**12}
    real={"type":["number","null"],"minimum":-1e15,"maximum":1e15}
    outcome=_obj(("id","unit","time"),dict(id=text,unit=text,time=text,scale={"enum":["bounded_real","binary_01"]}))
    group=_obj(("id","n_total","n_observed","lower","upper"),dict(id=text,n_total=integer,n_observed=integer,
               lower=real,upper=real,observed_mean=real,observed_events=integer))
    monotone=_obj(("id","version","source_ref","directions"),dict(id=text,
               version={"type":"integer","minimum":1,"maximum":10**12},source_ref=text,
               directions={"type":"object","minProperties":1,"maxProperties":2,"additionalProperties":{"enum":list(DIRECTIONS)}}))
    assume=_obj(("joint_support",),dict(joint_support={"enum":["single_group","cartesian_product"]},
                                      monotonicity={"anyOf":[{"type":"null"},monotone]}))
    inputs=_obj(("purpose","outcome","groups","assumptions"),dict(purpose={"enum":list(PURPOSES)},outcome=outcome,
                groups={"type":"array","minItems":1,"maxItems":2,"items":group},assumptions=assume))
    # Shapes are declared here; count inequalities, endpoint membership, and direction scope require numeric validation.
    inputs["allOf"]=[]
    for purpose,n,joint in ((PURPOSES[0],1,"single_group"),(PURPOSES[1],2,"cartesian_product")):
        inputs["allOf"].append({"if":{"properties":{"purpose":{"const":purpose}}},
                                "then":{"properties":{"groups":{"minItems":n,"maxItems":n},
                                     "assumptions":{"properties":{"joint_support":{"const":joint}}}}}})
    pair={"type":"array","minItems":2,"maxItems":2,"items":{"type":"number"}}
    exact={"type":"array","minItems":2,"maxItems":2,"items":{"type":"string"}}
    row=_obj(("id","n_total","n_observed","n_missing","observed_fraction","observed_mean","support","unrestricted_bounds",
              "bounds","bounds_exact","monotonicity_direction","missing_mean_at_extrema"),dict(id=text,n_total=integer,
              n_observed=integer,n_missing=integer,observed_fraction={"type":"number","minimum":0,"maximum":1},
              observed_mean=real,support=pair,unrestricted_bounds=pair,bounds=pair,bounds_exact=exact,
              monotonicity_direction={"enum":[None,*DIRECTIONS]},missing_mean_at_extrema={"anyOf":[{"type":"null"},pair]}))
    fields=dict(schema={"const":VERSION},purpose={"enum":list(PURPOSES)},outcome=outcome,
           groups={"type":"array","items":row,"minItems":1,"maxItems":2},
           contrast_order={"anyOf":[{"type":"null"},{"type":"array","minItems":2,"maxItems":2,"items":text}]},
           bounds=pair,bounds_exact=exact,unrestricted_bounds=pair,unrestricted_bounds_exact=exact,
           identification={"enum":["point","interval"]},bounds_type={"const":"sharp_identification_endpoints"},
           endpoint_attainment={"const":"group_extrema_attainable_under_declared_support"},
           support_model={"enum":["real_values_in_each_closed_interval","finite_binary_counts"]},
           joint_support={"enum":["single_group","cartesian_product"]},monotonicity={"anyOf":[{"type":"null"},monotone]},
           sampling_uncertainty=_obj(("status","confidence_interval"),dict(status={"const":"not_estimated"},confidence_interval={"type":"null"})),
           causal_effect={"type":"null"},probability_distribution={"type":"null"})
    results=_obj(fields,fields)
    one=dict(purpose="bounded_mean",outcome=dict(id="event-by-visit",unit="fraction",time="visit 1",scale="binary_01"),
             groups=[dict(id="A",n_total=100,n_observed=60,observed_events=30,lower=0,upper=1)],
             assumptions=dict(joint_support="single_group"))
    two=dict(purpose="group_mean_difference",outcome=dict(id="aggregate-score",unit="points",time="visit 1",scale="bounded_real"),
             groups=[dict(id="A",n_total=10,n_observed=8,observed_mean=6,lower=0,upper=10),
                     dict(id="B",n_total=12,n_observed=6,observed_mean=4,lower=0,upper=10)],
             assumptions=dict(joint_support="cartesian_product"))
    return dict(version=VERSION,inputs=inputs,outputs=results,examples={"bounded_mean":one,"group_mean_difference":two},
                units=dict(UNITS),formula=FORMULA,scope=SCOPE,input_basis="synthetic_fixture",references=list(REFS))
