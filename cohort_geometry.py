"""Finite exact comparison of predicates over categorical and continuous domains.

Definitions apply to one frame and index event. The real line is partitioned at
every predicate threshold. Truth is constant on each retained open interval and
each retained singleton, so region existence proves the corresponding relation.
A witness cell is a compatible description, never an observed patient.
"""
from copy import deepcopy
from fractions import Fraction
from itertools import product
from math import isfinite, prod


MAX_CELLS = 32768
MAX_EVALUATIONS = 3000000
REGIONS = ("neither", "right_only", "left_only", "intersection")
QUERIES = {"left": {"left_only", "intersection"}, "right": {"right_only", "intersection"},
           "intersection": {"intersection"}, "union": {"left_only", "intersection", "right_only"}}
SOURCES = ["clinical_space.py §criteria AST (and/or/not/eq/ge/le)",
           "Phase 0 DOMAIN_METHODS.md §CohortDefinition; совместимые дополнения, рамка и индексное событие",
           "04_market_economics_cmc/economics_model_specification.md §§1, 3.1, 4.1"]


def geometry_example():
    return dict(
        frame=dict(id="учебный-реестр", index_event="одна исходная оценка каждого пациента", count_unit="unique_patients"),
        domains=dict(age=dict(type="real", unit="лет", lower=0, upper=110, lower_closed=True, upper_closed=True),
                     marker=dict(type="categorical", values=["положительный", "отрицательный"])),
        left=dict(op="between", field="age", lower=18, upper=65, lower_closed=True, upper_closed=False),
        right=dict(op="eq", field="marker", value="положительный"),
        patients=[dict(patient_id="P1",values=dict(age=29, marker="положительный")),
                  dict(patient_id="P1",values=dict(age=29)),  # second compatible row of the same patient
                  dict(patient_id="P2",values=dict(age=65, marker="положительный")),
                  dict(patient_id="P3",values=dict(age=44, marker="отрицательный")),
                  dict(patient_id="P4",values=dict(age=54, marker=None))])


def _object(x, name):
    if not isinstance(x,dict):
        raise ValueError(f"{name}: ожидается объект")
    return x


def _check_fields(x, required, optional=()):
    if not set(required) <= x.keys() or not x.keys() <= set(required) | set(optional):
        raise ValueError(f"Недостающие или неизвестные поля. Ожидаются {sorted(required)}; дополнительно {sorted(optional)}.")


def _label(x):
    if not isinstance(x,str) or not x.strip() or len(x)>200:
        raise ValueError("Ожидается непустая строка длиной до 200.")
    return x


def _real(x):
    if type(x) not in (int,float) or not -1e15<=x<=1e15 or not isfinite(x):
        raise ValueError("Числовая граница должна быть конечной, в диапазоне ±10¹⁵.")
    # JSON decimals, with no machine epsilon merging distinct threshold values.
    return Fraction(str(x))


def _bool(x):
    if type(x) is not bool:
        raise ValueError("Открытость границы должна быть указана логическим значением.")
    return x


def _interval(x):
    lo = None if x["lower"] is None else _real(x["lower"])
    hi = None if x["upper"] is None else _real(x["upper"])
    lc, hc = _bool(x["lower_closed"]), _bool(x["upper_closed"])
    if (lo is None and lc) or (hi is None and hc):
        raise ValueError("Бесконечная граница всегда открыта.")
    if lo is not None and hi is not None and lo>hi:
        raise ValueError("Нижняя граница выше верхней.")
    return lo,hi,lc,hc


def _inside(x, bounds):
    a,b,ac,bc=bounds
    return (a is None or x>a or ac and x==a) and (b is None or x<b or bc and x==b)


def _domains(raw):
    obj=_object(raw,"domains")
    if not 1<=len(obj)<=8:
        raise ValueError("От 1 до 8 измерений.")
    domains={}
    for name,value in sorted(obj.items()):
        _label(name)
        d=_object(value,"domain")
        if d.get("type")=="real":
            _check_fields(d,("type","unit","lower","upper","lower_closed","upper_closed"))
            _label(d["unit"])
            limits=_interval(d)
            if limits[0] is not None and limits[0]==limits[1] and not(limits[2] and limits[3]):
                raise ValueError("Пустой объявленный домен.")
            domains[name]=dict(kind="real", limits=limits, cuts={v for v in limits[:2] if v is not None})
        elif d.get("type")=="categorical":
            _check_fields(d,("type","values"))
            items=d["values"]
            if not isinstance(items,list) or not 1<=len(items)<=64:
                raise ValueError("Категориальный домен требует от 1 до 64 известных уровней.")
            vals=[_label(v) for v in items]
            if len(vals)!=len(set(vals)):
                raise ValueError("Повтор категории в домене.")
            domains[name]=dict(kind="categorical",values=tuple(sorted(vals)))
        else:
            raise ValueError("Тип домена должен быть real или categorical.")
    return domains


def _compile(rule, domains, counter, depth=0):
    rule=_object(rule,"predicate")
    counter[0]+=1
    if counter[0]>160 or depth>8:
        raise ValueError("Лимит AST: 160 узлов на запрос и глубина 8.")
    op=rule.get("op")
    if op in ("all","none"):
        _check_fields(rule,("op",))
        return lambda row: op=="all"
    if op in ("and","or"):
        _check_fields(rule,("op","args"))
        args=rule["args"]
        if not isinstance(args,list) or not 1<=len(args)<=24:
            raise ValueError("Пустая/слишком широкая логическая операция.")
        tests=[_compile(x,domains,counter,depth+1) for x in args]
        combine=all if op=="and" else any
        return lambda row: combine(test(row) for test in tests)
    if op=="not":
        _check_fields(rule,("op","arg"))
        child=_compile(rule["arg"],domains,counter,depth+1)
        return lambda row: not child(row)
    field=_label(rule.get("field"))
    if field not in domains:
        raise ValueError("Недекларированное измерение: "+field)
    d=domains[field]
    if op=="in" or op=="eq" and d["kind"]=="categorical":
        key="values" if op=="in" else "value"
        _check_fields(rule,("op","field",key))
        values=rule[key] if op=="in" else [rule[key]]
        if d["kind"]!="categorical" or not isinstance(values,list) or len(values)>64:
            raise ValueError("in принимает список до 64 категорий.")
        allowed=frozenset(_label(v) for v in values)
        if not allowed<=set(d["values"]):
            raise ValueError("Критерий содержит категорию из другого домена.")
        return lambda row: row[field] in allowed
    if d["kind"]!="real":
        raise ValueError("Для числового оператора нужен непрерывный домен.")
    if op=="between":
        _check_fields(rule,("op","field","lower","upper","lower_closed","upper_closed"))
        bounds=_interval(rule)
    elif op in ("eq","gt","ge","lt","le"):
        _check_fields(rule,("op","field","value"))
        v=_real(rule["value"])
        bounds=(v if op in ("eq","gt","ge") else None,
                v if op in ("eq","lt","le") else None, op in ("eq","ge"), op in ("eq","le"))
    else:
        raise ValueError("Неизвестный оператор критерия.")
    d["cuts"].update(v for v in bounds[:2] if v is not None)
    return lambda row: _inside(row[field],bounds)


def _cell_sample(a,b):
    if a is None:
        return 0 if b is None else b-1
    return a+1 if b is None else (a+b)/2


def _cells(d):
    if d["kind"]=="categorical":
        return [(v,v) for v in d["values"]]
    cuts=sorted(d["cuts"])
    cells=[]
    for a,b in zip([None]+cuts,cuts+[None]):
        sample=_cell_sample(a,b)
        if _inside(sample,d["limits"]):
            cells.append((sample,(a,b,False,False)))
        if b is not None and _inside(b,d["limits"]):
            cells.append((b,(b,b,True,True)))
    return cells


def _external(v):
    if v is None:
        return None
    return int(v) if v.denominator==1 else float(v)


def _witness(fields, domains, cells):
    witness={}
    for k,(_,cell) in zip(fields,cells):
        if domains[k]["kind"]=="categorical":
            witness[k]=dict(type="categorical",value=cell)
        else:
            a,b,ac,bc=cell
            witness[k]=dict(type="real",lower=_external(a),upper=_external(b),lower_closed=ac,upper_closed=bc)
    return witness


def _intersection_geometry(x, fields, domains, axes, grid):
    selected = [cells for cells, region in grid if region=="intersection"]
    coordinates = [{cells[i] for cells in selected} for i in range(len(fields))]
    projections = {}
    for i, field in enumerate(fields):
        kept = [v for v in axes[i] if v in coordinates[i]]
        if domains[field]["kind"] == "categorical":
            projections[field] = {"type":"categorical","values":[v[1] for v in kept]}
            continue
        merged = []
        for _,(lo,hi,lc,hc) in kept:
            if merged and merged[-1][1] == lo and (merged[-1][3] or lc):
                start,_,sc,_ = merged[-1]
                merged[-1] = (start,hi,sc,hc)
            else:
                merged.append((lo,hi,lc,hc))
        projections[field] = {"type":"real","unit":x["domains"][field]["unit"],
                              "intervals":[dict(lower=_external(lo),upper=_external(hi),
                              lower_closed=lc,upper_closed=hc) for lo,hi,lc,hc in merged]}
    return dict(predicate={"op":"and","args":deepcopy([x.get("admissible",{"op":"all"}),x["left"],x["right"]])},
                projections=projections,projections_are_exact_product=len(selected)==prod(map(len,coordinates)),
                interpretation="Проекции по признакам описывают точное декартово произведение только при projections_are_exact_product=true. Предикат всегда задаёт полное пересечение.")


def _people(records, domains):
    if not isinstance(records,list) or len(records)>512:
        raise ValueError("Не более 512 строк в предъявленной рамке.")
    people={}
    for row in records:
        _check_fields(_object(row,"patient"),("patient_id","values"))
        pid=_label(row["patient_id"]);values=_object(row["values"],"values")
        if not values.keys()<=domains.keys():
            raise ValueError("Недекларированное наблюдаемое измерение.")
        store=people.setdefault(pid,dict(values={},conflict=False))
        for field,v in values.items():
            if v is None:
                continue
            d=domains[field]
            if d["kind"]=="real":
                v=_real(v)
                in_domain=_inside(v,d["limits"])
            else:
                v=_label(v)
                in_domain=v in d["values"]
            if not in_domain or field in store["values"] and store["values"][field]!=v:
                store["conflict"]=True
            store["values"][field]=v
    return people


def _counts(people, fields, domains, grid):
    members=[]
    counters={q:dict(confirmed=0,possible=0,excluded=0) for q in QUERIES}
    conflicts=[]
    cache={}
    for pid, person in sorted(people.items()):
        observed=tuple(sorted(person["values"].items()))
        if person["conflict"]:
            possible=set()
        elif observed in cache:
            possible=cache[observed]
        else:
            possible=set()
            for cells, region in grid:
                for k,v in observed:
                    cell=cells[fields.index(k)][1]
                    if (cell!=v if domains[k]["kind"]=="categorical" else not _inside(v,cell)):
                        break
                else:
                    possible.add(region)
            cache[observed]=possible
        if not possible:
            conflicts.append(pid)
        states={}
        for q,regions in QUERIES.items():
            if not possible:
                state="conflict"
            else:
                state="confirmed" if possible<=regions else "possible" if possible & regions else "excluded"
                counters[q][state]+=1
            states[q]=state
        members.append(dict(patient_id=pid,compatible_regions=sorted(possible),states=states))
    for c in counters.values():
        c["lower"]=c["confirmed"]
        c["upper"]=None if conflicts else c["confirmed"]+c["possible"]
        c["exact"]=c["lower"] if c["lower"]==c["upper"] else None
    return dict(distinct_patients=len(people),conflicts=conflicts,patients=members,counts=counters,
                interpretation="Границы только для предъявленных уникальных пациентов в общей рамке. Возможность определяется совместным дополнением признаков. Конфликт блокирует верхнюю границу полного предъявленного набора.")


def geometry_case(params=None):
    """Compare two predicates over a shared frame. Missing definition is unresolved.

    Missing patient measurements admit every completion consistent with all
    submitted facts and the optional joint domain constraint. Repeated patient IDs
    aggregate within this single index event and contribute at most one count.
    """
    default=params is None or params=={}
    x=geometry_example() if default else _object(params,"geometry_case")
    _check_fields(x,("frame","domains","left","right"),("admissible","patients"))
    frame=_object(x["frame"],"frame")
    _check_fields(frame,("id","index_event","count_unit"))
    _label(frame["id"]);_label(frame["index_event"])
    if frame["count_unit"]!="unique_patients":
        raise ValueError("Разные эпизоды на человека требуют отдельной модели; единица — unique_patients.")
    domains=_domains(x["domains"])
    people=None if "patients" not in x else _people(x["patients"],domains)
    out=dict(status="unresolved",frame=deepcopy(frame),inputs=deepcopy(x),relation=None,regions=None,observed=None,
             intersection=None,definition_basis="synthetic_example" if default else "supplied",population_estimate=None,sources=list(SOURCES),
             scope="Точное сравнение на общем объявленном домене. Клетки — совместимые состояния, не наблюдения и не массы вероятности.")
    if any(x.get(k,{"op":"all"}) is None for k in ("left","right","admissible")):
        return dict(out,reason="Не задан предикат когорты или допустимости. Пропущенное определение не принимается за весь домен.")
    counter=[0]
    left,right,admit=[_compile(rule,domains,counter) for rule in (x["left"],x["right"],x.get("admissible",{"op":"all"}))]
    fields=list(domains)
    axes=[_cells(domains[k]) for k in fields]
    n=prod(len(a) for a in axes)
    if n>MAX_CELLS or n*(counter[0]+(len(people) if people else 0)*len(fields))>MAX_EVALUATIONS:
        return dict(out,reason="Превышен лимит точного разбиения. Частичное перечисление не доказывает отношения.",candidate_cells=n)
    grid=[]
    regions={name:dict(nonempty=False,witness=None) for name in REGIONS}
    for cells in product(*axes):
        row={k:c[0] for k,c in zip(fields,cells)}
        if not admit(row):
            continue
        name=REGIONS[2*left(row)+right(row)]
        if not regions[name]["nonempty"]:
            regions[name]=dict(nonempty=True,witness=_witness(fields,domains,cells))
        grid.append((cells,name))
    if not grid:
        return dict(out,status="conflict",reason="Совместные ограничения не допускают ни одного состояния.")
    has_intersection=regions["intersection"]["nonempty"]
    lsub=not regions["left_only"]["nonempty"]
    rsub=not regions["right_only"]["nonempty"]
    kind=("equal" if lsub and rsub else "left_proper_subset" if lsub else "right_proper_subset" if rsub
          else "overlap" if has_intersection else "disjoint")
    observed=None if people is None else _counts(people,fields,domains,grid)
    return dict(out,status="calculated",relation=dict(kind=kind,left_subset_right=lsub,right_subset_left=rsub,
                disjoint=not has_intersection,intersection_nonempty=has_intersection,
                left_empty=lsub and not has_intersection,right_empty=rsub and not has_intersection),
                regions=regions,intersection=_intersection_geometry(x,fields,domains,axes,grid),
                observed=observed,partition=dict(candidate_cells=n,admissible_cells=len(grid)))
