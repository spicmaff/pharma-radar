"""Clinical evidence, cohort logic and admissibility. All operations are read-only.

The service returns JSON-compatible research objects. Clinical gates are checks on
submitted metadata, not signatures or authorizations to make treatment decisions.
"""
import math
import operator
import re
from datetime import date


SCHEMA = "clinical-space/1.0"
FDA = "https://www.accessdata.fda.gov/drugsatfda_docs/label/"
CAP = FDA + "2023/218197s000lbl.pdf"
STRENGTHENED = "d8bbf851aeafce4736bdb850d80548280ddb7bb742f5b0b5bd53d242c18d979a"
COMPLETE = "b35fe31859695fc7b91ec1059e0cb0f077e3f532a4e2a77c44f50b37f5762461"
BINDING = "9a0c2e535570095677a75558244aba631ca244ea147012141a92ab35c73503f8"


def _object(x, name):
    if not isinstance(x, dict):
        raise ValueError(f"{name}: ожидается объект")
    return x


def _text(x, name):
    if not isinstance(x, str) or not x.strip() or len(x) > 1024:
        raise ValueError(f"{name}: требуется непустая строка длиной до 1024")
    return x.strip()


def _number(x, name, lo=None, hi=None):
    if type(x) not in (int, float) or not -1e15 <= x <= 1e15 or not math.isfinite(x):
        raise ValueError(f"{name}: требуется конечное число")
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        raise ValueError(f"{name}: за пределами допустимых значений")
    return x


def _count(x, name):
    if type(x) is not int or not 0 <= x <= 10**12:
        raise ValueError(f"{name}: требуется неотрицательное целое число")
    return x


def _flag(x, name):
    if type(x) is not bool:
        raise ValueError(f"{name}: требуется true или false")
    return x


def _iso(x):
    try:
        if len(x) != 10:
            raise ValueError()
        return date.fromisoformat(x)
    except (TypeError, ValueError):
        raise ValueError("Ожидается дата YYYY-MM-DD") from None


def _array(x, name, limit):
    if not isinstance(x, list) or len(x) > limit:
        raise ValueError(f"{name}: ожидается массив до {limit} элементов")
    return x


def _validate_rule(rule, depth=0):
    _object(rule, "criteria")
    if depth > 8:
        raise ValueError("Слишком большая глубина критерия")
    op = rule.get("op")
    if op in ("and", "or"):
        children = _array(rule.get("args"), "args", 16)
        if not children:
            raise ValueError("Пустое логическое условие")
        return 1 + sum(_validate_rule(child, depth + 1) for child in children)
    if op == "not":
        return 1 + _validate_rule(rule.get("arg"), depth + 1)
    if op not in ("eq", "ge", "le", "before", "after"):
        raise ValueError("Неизвестный оператор критерия")
    _text(rule.get("field"), "field")
    val = rule.get("value")
    if op in ("ge","le"):
        _number(val, "value")
    elif op in ("before","after"):
        _iso(val)
    elif type(val) not in (str,int,float,bool):
        raise ValueError("eq требует скалярного непустого значения")
    elif type(val) in (float,int):
        _number(val, "value")
    return 1


def _truth(rule, history):
    op = rule["op"]
    if op == "not":
        outcome = _truth(rule["arg"], history)
        return None if outcome is None else not outcome
    if op in ("and", "or"):
        vals = [_truth(r, history) for r in rule["args"]]
        decisive = op == "or"
        if decisive in vals:
            return decisive
        return None if None in vals else not decisive
    observed = history.get(rule["field"])
    if observed is None:
        return None
    target = rule["value"]
    if op == "eq":
        if type(observed) in (float,int) and type(target) in (float,int):
            return _number(observed, "observed") == target
        if type(observed) is not type(target):
            raise ValueError("Несовместимые типы при сравнении критерия")
        return observed == target
    if op in ("before", "after"):
        left, right = _iso(observed), _iso(target)
        return left < right if op == "before" else left > right
    left = _number(observed, "observed")
    return operator.ge(left, target) if op == "ge" else operator.le(left, target)


def _members(records, rule):
    if _validate_rule(rule) > 100:
        raise ValueError("Превышен размер критерия")
    ids = set()
    members = []
    counts = dict(confirmed=0, possible=0, excluded=0, conflict=0)
    for record in _array(records, "records", 256):
        _object(record, "record")
        rid = _text(record.get("id"), "record.id")
        if rid in ids:
            raise ValueError("Повтор идентификатора эпизода")
        ids.add(rid)
        histories = _array(record.get("histories"), "histories", 32)
        values = [_truth(rule, _object(h, "history")) for h in histories]
        if not values:
            state = "conflict"
        elif all(v is True for v in values):
            state = "confirmed"
        elif all(v is False for v in values):
            state = "excluded"
        else:
            state = "possible"
        counts[state] += 1
        members.append(dict(id=rid, state=state))
    upper = counts["confirmed"] + counts["possible"]
    return dict(members=members, counts=counts, lower=counts["confirmed"],
                upper=None if counts["conflict"] else upper,
                unit="indexed_episode", knowledge="conditional_on_submitted_histories",
                limitation="Незаполненный признак сохраняет неизвестность; противоречивый набор историй требует разбора.")


def cohort_analysis(params):
    """Aggregated assay counts and/or explicit possible patient histories."""
    p = _object(params, "cohort")
    out = dict(schema=SCHEMA, kind="cohort")
    if any(k in p for k in ("records", "criteria")):
        out["membership"] = _members(p.get("records"), p.get("criteria"))
    if any(k in p for k in ("total","tested","positive","perfect_test")):
        total, tested, positive = (_count(p.get(k), k) for k in ("total","tested","positive"))
        if not 0 <= positive <= tested <= total:
            raise ValueError("Требуется positive ≤ tested ≤ total")
        # A perfect assay is an explicit assumption, never a default fact.
        perfect = _flag(p.get("perfect_test",False),"perfect_test")
        bounds = [positive,positive+total-tested] if perfect else [0,total]
        out.update(total=total,tested=tested,positive=positive,untested=total-tested,
                   detected_positive=positive,positive_among_tested=positive/tested if tested else None,
                   known_positive_fraction=positive/total if total else None,
                   perfect_test=perfect,bounds=bounds,lower=bounds[0],upper=bounds[1],
                   bounds_type="identification",unit="patients",universal_prevalence=None,
                   assumption="Идеальная классификация у обследованных" if perfect else
                              "Точность теста не установлена. Биологический статус и положительный результат различаются.",
                   provenance={"sha256":BINDING, "locator":"стр.44–60"})
    if "bounds" not in out and "membership" not in out:
        raise ValueError("Укажите total/tested/positive или records/criteria")
    return out


_SAME_SCOPE = ("population","intervention","comparator","endpoint","time_zero",
               "horizon","intercurrent_strategy","summary_measure","effect_scale")
_METHODS = {
    "direct": ("randomized","valid_assignment","adequate_follow_up"),
    "indirect": ("common_anchor","transitivity","effect_modifier_overlap","compatible_designs"),
    "nma": ("connected_network","transitivity","consistency_assessed","within_trial_covariance"),
    "maic": ("index_ipd","target_moments","common_anchor","overlap",
             "all_effect_modifiers","weight_diagnostics"),
    "stc": ("index_ipd","target_joint_distribution","valid_outcome_model","common_anchor",
            "overlap","all_effect_modifiers","consistent_scale"),
    "transport": ("consistency","source_treatment_exchangeability","source_treatment_positivity",
                  "pretreatment_covariates","target_exchangeability","selection_positivity","target_distribution"),
    "surrogate": ("trial_level_validation","prediction_interval","matched_validation_context"),
    "rmst": ("survival_curve","sufficient_risk_sets","common_observed_horizon","censoring_justified"),
}


def method_gate(params):
    """Assess explicit evidence assertions for admissibility; never fits a causal model."""
    p = _object(params, "method_gate")
    method = _text(p.get("method"), "method")
    if method not in _METHODS:
        raise ValueError(f"Неизвестный метод {method}")
    source = _object(p.get("source_scope",{}), "source_scope")
    target = _object(p.get("target_scope",{}), "target_scope")
    evidence = _object(p.get("evidence",{}), "evidence")
    for value in evidence.values():
        _flag(value, "evidence")
    reasons = []
    for field in _SAME_SCOPE:
        left, right = source.get(field), target.get(field)
        if not isinstance(left,str) or not left.strip() or not isinstance(right,str) or not right.strip():
            reasons.append("missing_scope:"+field)
        elif left != right:
            # Effect transport can change populations. Indirect comparisons can bridge comparator arms.
            if field == "population" and method in ("transport","maic","stc"):
                continue
            if field == "comparator" and method in ("indirect","nma","maic","stc"):
                continue
            reasons.append("scope_mismatch:"+field)
    reasons.extend("unmet:"+k for k in _METHODS[method] if not evidence.get(k))
    return dict(schema=SCHEMA, method=method, status="eligible_for_review" if not reasons else "abstain",
                reasons=reasons, required_evidence=list(_METHODS[method]), effect_estimate=None,
                limit="Допуск по заявленным признакам. Достоверность основания и перенос проверяет рецензент.")


_BIND_SCOPE = ("population","intervention","endpoint","denominator","time_zero","horizon",
               "summary_measure","unit")
_FORBIDDEN = {("pfs","time_on_treatment"),("pfs","treatment_duration"),("pfs","exposure"),
              ("pfs","os"),("median_ratio","hazard_ratio"),("hazard_ratio","median_ratio")}


def _endpoint_type(value):
    """Canonical estimand names for the binding safety checks, including common trial labels."""
    normalized = re.sub(r"[^\w]+","_",str(value).casefold()).strip("_")
    code = normalized
    for endpoint in ("pfs","os","survival"):
        if code.startswith(endpoint+"_"):
            code=code[len(endpoint)+1:]
            break
        if code.endswith("_"+endpoint):
            code=code[:-len(endpoint)-1]
            break
    if code in {"hr","hazardratio","hazard_ratio","hazards_ratio","отношение_рисков","отношение_интенсивностей"}:
        return "hazard_ratio"
    if code in {"median_ratio","medianratio","medians_ratio","ratio_of_medians","ratio_of_median",
                "ratio_of_median_times","median_survival_ratio","отношение_медиан","отношение_медиан_выживаемости"}:
        return "median_ratio"
    return normalized


def binding_check(params):
    """Admission of a proposed scalar plus a separate operator-compatibility check."""
    p = _object(params, "binding")
    source = _object(p.get("source"),"source")
    target = _object(p.get("target"),"target")
    transform = p.get("transformation","exact")
    op = p.get("operator","read")
    if transform not in ("exact","days_to_weeks","proxy") or op not in ("read","fixed_course","calendar_exposure"):
        raise ValueError("Неизвестное преобразование или оператор")
    scenario = p.get("scenario_id")
    if scenario is not None:
        _text(scenario,"scenario_id")
    state = source.get("state","observed")
    if state not in ("observed","assumed","unknown","not_applicable"):
        raise ValueError("Неизвестное состояние источника")
    reasons = []
    for key in ("url","locator"):
        if not isinstance(source.get(key),str) or not source[key].strip():
            reasons.append("missing_source:"+key)
    for key in _BIND_SCOPE:
        a,b = source.get(key),target.get(key)
        if not isinstance(a,str) or not a.strip() or not isinstance(b,str) or not b.strip():
            reasons.append("missing_scope:"+key)
        elif a != b:
            if key == "unit" and transform == "days_to_weeks" and (a,b) == ("day","week"):
                continue
            if key == "endpoint" and transform == "proxy" and (a,b) not in _FORBIDDEN:
                continue
            reasons.append("scope_mismatch:"+key)
    if transform == "days_to_weeks" and (source.get("unit"),target.get("unit")) != ("day","week"):
        reasons.append("invalid_conversion")
    assumption=p.get("assumption")
    if transform == "proxy" and (not scenario or not isinstance(assumption,str) or not assumption.strip()):
        reasons.append("proxy_requires_scenario_and_assumption")
    if state == "assumed" and not scenario:
        reasons.append("assumption_requires_scenario")
    source_endpoint = _endpoint_type(source.get("endpoint",""))
    target_endpoint = _endpoint_type(target.get("endpoint",""))
    source_measures = {source_endpoint,_endpoint_type(source.get("summary_measure",""))}
    target_measures = {target_endpoint,_endpoint_type(target.get("summary_measure",""))}
    # Numeric duration, exposure, survival and HR are protected target types. In particular,
    # free-text aliases for PFS must not create an alternate path to a duration operator.
    protected = {"time_on_treatment","treatment_duration","exposure","os","hazard_ratio"}
    different_survival_ratios = (("hazard_ratio" in source_measures and "median_ratio" in target_measures) or
                                 ("median_ratio" in source_measures and "hazard_ratio" in target_measures))
    if (different_survival_ratios or (source_endpoint,target_endpoint) in _FORBIDDEN or
        (target_endpoint in protected and source_endpoint != target_endpoint and transform=="proxy")):
        reasons.append("unsupported_substitution")
    if state in ("unknown","not_applicable"):
        if source.get("value") is not None:
            raise ValueError("Отсутствующему значению запрещено задавать число")
        value = None
    else:
        value = _number(source.get("value"), "source.value")
    operator_reasons = []
    if value is None:
        operator_reasons.append("no_numeric_value")
    if op in ("fixed_course","calendar_exposure"):
        if target.get("endpoint") not in ("time_on_treatment","treatment_duration","exposure"):
            operator_reasons.append("wrong_operator_endpoint")
        if value is not None and value < 0:
            operator_reasons.append("negative_duration")
        if target.get("unit") not in ("day","week","month"):
            operator_reasons.append("wrong_time_unit")
    if op == "fixed_course" and target.get("summary_measure") != "fixed_course":
        operator_reasons.append("operator_requires_fixed_course")
    if op == "calendar_exposure" and target.get("summary_measure") != "fixed_course":
        operator_reasons.append("requires_fixed_course_or_separate_time_profile")
    if reasons or operator_reasons:
        output = None
    else:
        output = value / 7 if transform == "days_to_weeks" else value
    return dict(schema="ClinicalParameterBinding/0.2.0-plan.1", transformation=transform,
                scenario_id=scenario, record_status="blocked" if reasons else "well_formed",
                execution_status="blocked" if reasons or operator_reasons else "conditional" if scenario else "compatible",
                record_reasons=reasons,operator_reasons=operator_reasons,value=output,
                provenance={"url":source.get("url"), "locator":source.get("locator")},
                approval_status="not_granted",expert_review_status="not_granted",
                limitation="Совместимость по входным полям. DTO не удостоверяет подлинность источника и независимое одобрение.")


def _obs(key, label, value, unit, population, denominator, url, locator, kind="reported", **more):
    return dict(id=key,label=label,value=value,unit=unit,population=population,
                denominator=denominator,kind=kind,source={"url":url,"locator":locator}, **more)


def _cap():
    altered = "CAPItello-291 / PIK3CA, AKT1 или PTEN альтерация / efficacy"
    population = "HR+/HER2− местнораспространённый или метастатический рак молочной железы, altered-подгруппа"
    scope = dict(population=population, intervention="capivasertib + fulvestrant",
                 comparator="placebo + fulvestrant", endpoint="PFS по оценке исследователя",
                 time_zero="рандомизация",horizon="анализ до среза; время до события",
                 intercurrent_strategy=None,summary_measure="стратифицированный HR; медианы по группам",
                 effect_scale="отношение интенсивностей / месяцы", territory="US",
                 treatment_history="Прогрессирование после эндокринного режима при метастатической болезни или рецидив в течение 12 месяцев после завершения адъювантной терапии.",
                 biomarker="PIK3CA/AKT1/PTEN; требуется подтверждение валидированным тестом согласно показанию",
                 study_family="CAPItello-291",phase="III")
    obs = [
        _obs("pfs-median","Медиана ВБП по группам",[7.3,3.1],"month",altered,[155,134],CAP,"§14 Table 7",
             arms=["capivasertib + fulvestrant","placebo + fulvestrant"], ci95=[[5.5,9.0],[2.0,3.7]]),
        _obs("pfs-hr","Отношение интенсивностей ВБП",.50,"HR",altered,[155,134],CAP,"§14 Table 7, stratified Cox",ci95=[.38,.65]),
        _obs("orr","Объективный ответ в измеряемой подгруппе",[.26,.08],"proportion","altered / measurable disease",[132,124],CAP,"§14 Table 7"),
        _obs("safety-n","Знаменатели безопасности",[155,133],"patients","altered / safety",None,CAP,"§6.1 Table 4"),
        _obs("cycle-units","Номинальный расход компонента за 28 дней",400/200*2*4*4,
             "tablet_200mg","US label / полный режим без перерывов сверх недельной схемы","per_completed_nominal_cycle",CAP,
             "§2.3 Table 1; §16.1 Table 8",kind="derived",formula="(400/200) × 2 × 4 × 4",source_pack_size=64)
    ]
    return ("Capivasertib","NCT04305496","2023-11-16",scope,obs)


def _ad(asset):
    is_lec = asset == "lecanemab"
    name, nct, released, url, pop, week = (
        ("Lecanemab","NCT03887455","2023-07-06",FDA+"2023/761269Orig1s001lbl.pdf",
         "Clarity AD, ранняя симптоматическая болезнь Альцгеймера, подтверждённая амилоидная патология","18 месяцев")
        if is_lec else
        ("Donanemab","NCT04437511","2024-07-02",FDA+"2024/761248s000lbl.pdf",
         "TRAILBLAZER-ALZ 2, combined low/medium + high tau population","76 недель"))
    scope=dict(population=pop,intervention=name,comparator="placebo",endpoint="CDR-SB" if is_lec else "iADRS",
               time_zero="исходное измерение",horizon=week, intercurrent_strategy=None,
               summary_measure="разность оценок изменения от исходного уровня",effect_scale="баллы шкалы",
               territory="US",study_family="Clarity AD" if is_lec else "TRAILBLAZER-ALZ 2",phase="III")
    if is_lec:
        obs=[_obs("cdr-change","Скорректированное среднее изменение CDR-SB",[1.21,1.66],"CDR-SB points",pop,[859,875],url,"§14 Study 2 Table 8"),
             _obs("cdr-difference","Разность изменений CDR-SB",-.45,"CDR-SB points",pop,[859,875],url,"§14 Study 2 Table 8")]
    else:
        obs=[_obs("iadrs-difference","Разность изменений iADRS",2.92,"iADRS points",pop,None,url,"§14 Study 1, combined population"),
             _obs("cdr-difference","Разность изменений CDR-SB",-.70,"CDR-SB points",pop,None,url,"§14 Study 1 Table 8")]
    return name,nct,released,scope,obs


def clinical_profile(asset, params=None):
    """Retrieve a dated, curated analysis or an explicit missing profile for a new asset."""
    if isinstance(asset,dict):
        asset=asset.get("id",asset.get("asset_id"))
    key=_text(asset,"asset").lower()
    p=_object(params if params is not None else {}, "params")
    cut = p.get("as_of")
    cutoff = _iso(cut) if cut is not None else None
    base=dict(schema=SCHEMA,asset_id=key,kind="curated_historical_source",name=key,
              study_id=None,as_of=cut,status="insufficient_context",scope={},observations=[],
              graph={"nodes":[],"edges":[]},bindings=[],unknowns=[],provenance=[],
              approval_status="unknown_from_source",current_regulatory_status="unknown",
              regulatory_action_date=None,expert_review_status="not_granted")
    if key not in ("capivasertib","lecanemab","donanemab"):
        base["unknowns"]=["Клинический профиль по первоисточнику ещё не подготовлен."]
        return base
    name,nct,released,scope,obs=_cap() if key=="capivasertib" else _ad(key)
    base.update(name=name,study_id=nct,replay_eligible=False,
                time_basis="historical FDA regulatory action; first availability of PDF requires a snapshot")
    if cutoff and cutoff < _iso(released):
        base.update(status="unavailable_as_of",unknowns=["Запрошенный срез предшествует использованному регистрационному документу."])
        return base
    nodes=[dict(id=k,label=v,kind=k) for k,v in (
        ("asset",name),("trial",scope["study_family"]),("cohort",scope["population"]),
        ("endpoint",scope["endpoint"]),("source","FDA · историческая инструкция"))]
    edges=[dict(source=a,target=b,relation=r) for a,b,r in (
        ("asset","trial","изучался"),("trial","cohort","популяция анализа"),
        ("trial","endpoint","измерялся исход"),("source","trial","описывает"))]
    for o in obs:
        nodes.append(dict(id=o["id"],label=o["label"],kind="observation"))
        edges.append(dict(source="source",target=o["id"],relation="локатор "+o["source"]["locator"]))
    unknowns=["Стратегия для каждого intercurrent event устанавливается по протоколу/SAP.",
              "Применимость к целевой популяции РФ требует проверки состава, компаратора и режима помощи.",
              "Средняя фактическая длительность лечения и рыночные параметры требуют собственных источников."]
    bindings=[]
    if key=="capivasertib":
        src=dict(population=scope["population"],intervention=scope["intervention"],endpoint="pfs",
                 denominator="initial_randomized_arm",time_zero="randomization",horizon="reported_cutoff",
                 summary_measure="median",unit="month",url=CAP,locator="§14 Table 7",value=7.3)
        dest={k:src[k] for k in _BIND_SCOPE}
        dest.update(endpoint="treatment_duration",summary_measure="fixed_course")
        bindings.append(binding_check({"source":src,"target":dest,"operator":"fixed_course"}))
    base.update(status="documented",regulatory_action_date=released,scope=scope,observations=obs,bindings=bindings,
                graph={"nodes":nodes,"edges":edges},unknowns=unknowns,
                provenance=[dict(url=obs[0]["source"]["url"],jurisdiction="US",
                                 version=obs[0]["source"]["url"].split("/")[-1],status="curated_unadjudicated")])
    if "cohort" in p:
        base["user_cohort"]=cohort_analysis(p["cohort"])
    if "comparison" in p:
        base["comparison"]=method_gate(p["comparison"])
    return base


def comparison_policy(risk_intervals, coverage_floor_interval, coverage_loss_interval,
                      savings_interval, *, max_risk_increase, min_coverage, max_coverage_loss,
                      min_savings, full_cost, aligned):
    """SA-02: intervals supplied by a preregistered, multiplicity-aware design.

    Risk increases and losses use positive=worse. Savings and coverage use positive=better.
    The input risk intervals must cover each prespecified critical stratum.
    """
    if not _flag(full_cost,"full_cost") or not _flag(aligned,"aligned"):
        return "invalid"
    if not isinstance(risk_intervals, (list,tuple)) or not risk_intervals:
        return "invalid"
    def per_stratum(values):
        if not isinstance(values, (list,tuple)):
            return []
        if len(risk_intervals)==1 and len(values)==2 and all(type(x) in (float,int) for x in values):
            return [values]
        return values
    floors = per_stratum(coverage_floor_interval)
    losses = per_stratum(coverage_loss_interval)
    if len(floors)!=len(risk_intervals) or len(losses)!=len(risk_intervals):
        return "invalid"
    for v in [*risk_intervals,*floors,*losses,savings_interval]:
        if not isinstance(v,(list,tuple)) or len(v)!=2:
            return "invalid"
        if _number(v[0],"lower")>_number(v[1],"upper"):
            raise ValueError("Перевёрнутый интервал")
    _number(max_risk_increase,"risk margin",0,1)
    _number(min_coverage,"coverage floor",0,1)
    _number(max_coverage_loss,"coverage loss",0,1)
    _number(min_savings,"savings threshold",0)
    if (any(v[0]>=max_risk_increase for v in risk_intervals) or savings_interval[1]<=min_savings
        or any(v[1]<min_coverage for v in floors) or any(v[0]>max_coverage_loss for v in losses)):
        return "refuted"
    if (all(v[1]<max_risk_increase for v in risk_intervals) and savings_interval[0]>min_savings
        and all(v[0]>=min_coverage for v in floors) and all(v[1]<=max_coverage_loss for v in losses)):
        return "supported"
    return "inconclusive"


def weighted_recall(rows):
    """SA-03. Ratio of design-weighted estimates of total TP and FN, not a census result."""
    tp=fn=0.0
    for row in _array(rows,"rows",10000):
        _object(row,"row")
        arm=row.get("frame")
        if arm not in ("hit","reject"):
            raise ValueError("frame должен быть hit или reject")
        pi=_number(row.get("pi"),"pi",0,1)
        n=_count(row.get("verified_positives"),"verified_positives")
        if pi==0:
            return dict(status="not_estimable",value=None,reason="zero_inclusion_probability")
        if arm=="hit":
            tp+=n/pi
        else:
            fn+=n/pi
    if tp+fn==0 or set(r["frame"] for r in rows)!={"hit","reject"}:
        return dict(status="not_estimable",value=None,reason="zero_denominator_or_missing_frame")
    return dict(status="design_weighted_estimate",value=tp/(tp+fn),estimated_tp=tp,estimated_fn=fn,
                interval=None,limitation="Для интервала нужны дизайн выборки, страты и кластерная информация.")


def scientific_calculation(method, inputs):
    """Run one identified analytical operator (synthetic controls can reuse these operators)."""
    p=_object(inputs,"inputs")
    if method=="repeat_report":
        se=_number(p.get("se"),"se",0)
        reports=_array(p.get("family_ids"),"family_ids",1000)
        if not reports or len({_text(f,"family_id") for f in reports})!=1:
            raise ValueError("Этот оператор принимает повтор одного результата одной семьи")
        return {"families":1,"reports":len(reports),"se":se,"incorrect_independent_se":se/math.sqrt(len(reports))}
    if method=="dependent_evidence":
        prior=_number(p.get("prior"),"prior",0,1)
        if prior in (0,1):
            raise ValueError("Требуется исходная вероятность между 0 и 1")
        bf=_number(p.get("bf"),"bf",0)
        if not _flag(p.get("same_observation"),"same_observation"):
            return {"status":"unidentified","reason":"joint_or_conditional_likelihood_needed"}
        odds=prior/(1-prior)*bf
        return {"posterior":odds/(1+odds),"second_conditional_bf":1,
                "incorrect_double_counted_posterior":(odds*bf)/(1+odds*bf)}
    if method=="noncollapsibility":
        risks=_array(p.get("control_risks"),"control_risks",1024)
        weights=_array(p.get("weights"),"weights",1024)
        odds_ratio=_number(p.get("conditional_or"),"conditional_or",0)
        if len(risks)!=len(weights) or not weights or odds_ratio==0:
            raise ValueError("Нужны общие по слоям риски и веса, положительный OR")
        risks=[_number(x,"risk",0,1) for x in risks]
        weights=[_number(x,"weight",0,1) for x in weights]
        if not math.isclose(sum(weights),1,abs_tol=1e-10):
            raise ValueError("Сумма весов должна быть равна единице")
        treatment=[odds_ratio*x/(1-x+odds_ratio*x) for x in risks]
        p0=sum(w*v for w,v in zip(weights,risks))
        p1=sum(w*v for w,v in zip(weights,treatment))
        if p0 in (0,1) or p1 in (0,1):
            return {"status":"unidentified","reason":"odds_undefined"}
        return dict(conditional_or=odds_ratio,treatment_risks=treatment,control_marginal=p0,
                    treated_marginal=p1,marginal_or=(p1/(1-p1))/(p0/(1-p0)))
    if method=="joint_distribution":
        px=_number(p.get("px"),"px",0,1)
        py=_number(p.get("py"),"py",0,1)
        intercept=_number(p.get("intercept"),"intercept",0,1)
        interaction=_number(p.get("interaction"),"interaction",-1,1)
        if not 0<=intercept+interaction<=1:
            raise ValueError("Модель даёт риск вне [0,1]")
        joint=[max(0,px+py-1),min(px,py)]
        return dict(joint_bounds=joint,
                    risk_bounds=sorted(intercept+interaction*v for v in joint),
                    formula="E[m]=intercept + interaction × P(X=1,Y=1)")
    if method=="support_bounds":
        q=_number(p.get("supported_fraction"),"supported_fraction",0,1)
        d=_number(p.get("supported_rd"),"supported_rd",-1,1)
        return dict(bounds=[q*d-(1-q),q*d+(1-q)],bounds_type="identification",unit="risk_difference")
    if method=="single_arm":
        rate=_number(p.get("response"),"response",0,1)
        return dict(bounds=[rate-1,rate],bounds_type="identification",estimand="RD among treated")
    if method=="surrogate_paradox":
        treatment_probability=_number(p.get("randomization_probability"),"randomization_probability",0,1)
        uvar=_number(p.get("variance_u"),"variance_u",0)
        if treatment_probability in (0,1) or uvar==0:
            raise ValueError("Нужны ненулевые дисперсии в двух группах")
        avar=treatment_probability*(1-treatment_probability)
        return dict(surrogate_mean_effect=1,clinical_mean_effect=-1,
                    individual_correlation=(uvar-avar)/(uvar+avar),causal_surrogate_validated=False)
    if method=="missing_outcomes":
        missing=_number(p.get("missing_fraction"),"missing_fraction",0,1)
        observed=_number(p.get("observed_risk"),"observed_risk",0,1)
        return dict(bounds=[(1-missing)*observed,(1-missing)*observed+missing],
                    bounds_type="identification",point=None)
    if method=="exposure_binding":
        stopped=_count(p.get("stopped"),"stopped")
        censored=_count(p.get("censored"),"censored")
        last=_number(p.get("last_month"),"last_month",0)
        terminal=[_number(t,"tail_month",last) for t in _array(p.get("tail_months"),"tail_months",32)]
        tau=_number(p.get("tau"),"tau",0)
        n=stopped+censored
        if n==0 or not terminal:
            raise ValueError("Нет участников или сценариев хвоста")
        return dict(full_mean=[(stopped*last+censored*t)/n for t in terminal],
                    restricted_mean=[(stopped*min(tau,last)+censored*min(tau,t))/n for t in terminal],
                    tau=tau,identified_population_mean=None,
                    binding=clinical_profile("capivasertib")["bindings"][0])
    if method=="transport_rd":
        strata=_array(p.get("strata"),"strata",100)
        gate=method_gate({"method":"transport","source_scope":p.get("source_scope",{}),
                          "target_scope":p.get("target_scope",{}),"evidence":p.get("evidence",{})})
        if gate["reasons"]:
            return dict(status="not_identified",value=None,reasons=gate["reasons"])
        rd=0.0
        total_weight=0.0
        for s in strata:
            _object(s,"stratum")
            weight=_number(s.get("target_weight"),"target_weight",0,1)
            total_weight+=weight
            if weight==0:
                continue
            n1,n0=(_count(s.get(k),k) for k in ("n1","n0"))
            if not n1 or not n0:
                return dict(status="not_identified",value=None,reasons=["missing_treatment_or_target_support"])
            y1,y0=(_count(s.get(k),k) for k in ("y1","y0"))
            if y1>n1 or y0>n0:
                raise ValueError("Число событий не может превышать численность группы")
            rd+=weight*(y1/n1-y0/n0)
        if not math.isclose(total_weight,1,abs_tol=1e-10):
            raise ValueError("Масса цели должна составлять единицу")
        return dict(status="conditional_on_declared_assumptions",value=rd,unit="risk_difference")
    raise ValueError("Нет такого вычислительного оператора")


def _suite():
    # Order follows the nine source questions. "F" is a joint UI test, not nine observed trials.
    return [
        ("F01","Повторный отчёт одной семьи","repeat_report",{"se":.20,"family_ids":["trial-1"]*3},
         STRENGTHENED,"§3.7, абз.278","Три публикации одного результата оставляют одну независимую оценку и SE=0,20."),
        ("F02","Зависимые свидетельства","dependent_evidence",{"prior":.1,"bf":3,"same_observation":True},
         COMPLETE,"§5.3, абз.619–625","У повторного пересказа того же факта условный BF=1; результат составляет 0,25."),
        ("F03","Условная и маргинальная меры","noncollapsibility",{"control_risks":[.1,.5],"weights":[.5,.5],"conditional_or":2},
         STRENGTHENED,"§3.7, абз.279","Маргинальный OR 98/57 и условный OR 2 описывают один согласованный мир."),
        ("F04","Совместное распределение признаков","joint_distribution",{"px":.5,"py":.5,"intercept":.1,"interaction":.4},
         STRENGTHENED,"§3.7, абз.280","Совпадение маргиналов допускает разные средние риски 0,10 и 0,30."),
        ("F05","Неполная поддержка при переносе","support_bounds",{"supported_fraction":.8,"supported_rd":.1},
         STRENGTHENED,"§3.5 / §3.7, абз.226–228,281","Для отсутствующих 20% эффекты неизвестны: полный RD лежит от −0,12 до 0,28."),
        ("F06","Одногрупповое наблюдение","single_arm",{"response":.4},
         STRENGTHENED,"§3.7, абз.281","Неизвестный контрфактический риск даёт RD в диапазоне от −0,60 до 0,40."),
        ("F07","Суррогатный парадокс","surrogate_paradox",{"randomization_probability":.5,"variance_u":4},
         STRENGTHENED,"§4.6, абз.349–352","S=A+U, Y=U−A. При положительной корреляции 15/17 клинический эффект отрицателен."),
        ("F08","Частичная идентификация при пропусках","missing_outcomes",{"missing_fraction":.2,"observed_risk":.5},
         STRENGTHENED,"§2.6, абз.135–137","Диапазон риска от 0,40 до 0,60 имеет смысл границ идентификации."),
        ("F09","Подмена параметра и неоднозначный хвост","exposure_binding",{"stopped":50,"censored":50,"last_month":6,"tail_months":[7,60],"tau":12},
         BINDING,"стр.82–100, 152–178, 190–210","При одинаковой наблюдаемой медиане средние равны 6,5 или 33; PFS не допускается как длительность терапии.")
    ]


def _audit_controls():
    scope={k:"synthetic/"+k for k in _SAME_SCOPE}
    evidence={k:True for k in _METHODS["transport"]}
    # Potential outcomes depend only on severity, which also affects treatment selection.
    p=dict(source_scope=scope,target_scope=scope,strata=[
        dict(target_weight=.5,n1=40,y1=40,n0=10,y0=10),
        dict(target_weight=.5,n1=10,y1=0,n0=40,y0=0)],evidence=evidence)
    failed=dict(p,evidence={**evidence,"source_treatment_exchangeability":False})
    risk=[[0,0],[0,0]]
    def policy(coverage,loss,cost,paid=True):
        return comparison_policy(risk,[coverage,coverage],[loss,loss],cost,max_risk_increase=.02,
                                 min_coverage=.60,max_coverage_loss=.1,min_savings=.05,full_cost=paid,aligned=True)
    ref=dict(frame="reject",pi=.1,verified_positives=5)
    hit=dict(frame="hit",pi=.1,verified_positives=5)
    return [
        dict(id="SA-01",title="Идентификация до переноса",
             inputs=p["strata"],crude_rd=40/50-10/50,adjusted=scientific_calculation("transport_rd",p),
             unadjusted_gate=scientific_calculation("transport_rd",failed),
             source="planning/roles/scientific-auditor/INITIAL.md; RECHECK.md SA-01"),
        dict(id="SA-02",title="Гипотеза H11: все предзарегистрированные границы",
             inputs={"baseline_coverage":.99,"candidate_coverage":.70,"allowed_drop":.1,"absolute_floor":.6},
             relative_to_baseline_loss=.99-.70,
             results={"coverage_deterioration":policy([.70,.70],[.29,.29],[.1,.1]),
                      "unknown_cost":policy([.99,.99],[0,0],[0,0],False),
                      "no_saving":policy([.99,.99],[0,0],[0,0]),
                      "supported":policy([.99,.99],[0,0],[.1,.1]),
                      "inconclusive":policy([.99,.99],[0,0],[.01,.07])},
             source="planning/roles/scientific-auditor/RECHECK.md SA-02"),
        dict(id="SA-03",title="Обе стороны выборки взвешены",
             inputs=[hit,ref],result=weighted_recall([hit,ref]),
             unequal_pi=weighted_recall([hit,{**ref,"pi":.25}]),
             source="planning/roles/scientific-auditor/RECHECK.md SA-03")
    ]


def counterexamples():
    cases=[]
    for cid,title,method,p,sha,loc,expected in _suite():
        cases.append(dict(id=cid,title=title,method=method,inputs=p,result=scientific_calculation(method,p),
                          expected_behavior=expected,source={"sha256":sha,"locator":loc},
                          kind="synthetic_analytical_control"))
    return dict(schema=SCHEMA,cases=cases,audit_controls=_audit_controls(),
                scope="Исходные аналитические проверки, отдельные от измерения реальной прогностической точности.")
