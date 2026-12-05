"""Guarded clinical calculations; no retrieval, scoring, or invented observations.

Public functions return JSON-safe research results. Metadata gates are declared
assumptions, not independent evidence that those assumptions hold. No automatic
continuity correction, survival extrapolation, or causal attribution is used.
SciPy is optional: basic binary and survival computations use only the stdlib.
See clinical_intelligence_docs/METHODS_RU.md for scope and reference derivations.
"""
from functools import wraps, lru_cache
from math import ceil, exp, fsum, hypot, isfinite, log, sqrt
from statistics import NormalDist
from collections import Counter, defaultdict
import random

SCHEMA = "clinical-statistics/1"
SOURCE = {
    "wilson": "https://doi.org/10.1080/01621459.1927.10502953",
    "newcombe": "https://pubmed.ncbi.nlm.nih.gov/9595617/",
    "nnt": "https://pubmed.ncbi.nlm.nih.gov/9804726/",
    "nnt_survival": "https://pubmed.ncbi.nlm.nih.gov/10582940/",
    "cochrane6": "https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-06",
    "cochrane10": "https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-10",
    "cochrane11": "https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-11",
    "bayesmeta": "https://doi.org/10.18637/jss.v093.i06",
    "metafor": "https://wviechtb.github.io/metafor/reference/rma.uni.html",
    "netmeta": "https://doi.org/10.18637/jss.v106.i02",
    "km": "https://doi.org/10.1080/01621459.1958.10501452",
    "rmst": "https://doi.org/10.1186/1471-2288-13-152",
    "aj": "https://lifelines.readthedocs.io/en/latest/fitters/univariate/AalenJohansenFitter.html",
    "scipy_binom": "https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binomtest.html",
}

class PrerequisiteError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _require(condition, code, message):
    if not condition:
        raise PrerequisiteError(code, message)


def _abstain(code, message, **extra):
    return dict(status="abstained", value=None, ci=None, reason_codes=[code],
                reason=message, **extra)


def _result(method_id, estimates=None, sources=(), **extra):
    return dict(schema=SCHEMA, status="calculated", method_id=method_id,
                estimates=estimates or {}, reason_codes=[], limitations=[],
                method_sources=[SOURCE.get(x,x) for x in sources], **extra)


def _guarded(method_id):
    def decorate(fn):
        @wraps(fn)
        def run(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except PrerequisiteError as exc:
                return dict(schema=SCHEMA, method_id=method_id, estimates={},
                            limitations=[], **_abstain(exc.code, str(exc)))
            except (ValueError, TypeError, OverflowError, ArithmeticError) as exc:
                return dict(schema=SCHEMA, method_id=method_id, estimates={},
                            limitations=[], **_abstain("invalid_numeric_input", str(exc)))
        return run
    return decorate


def _number(value, name, minimum=None, maximum=None):
    _require(type(value) in (int,float) and isfinite(value) and abs(value)<=1e100,
             "invalid_number", name+": требуется конечное число, не bool.")
    _require(minimum is None or value>=minimum, "invalid_range", name+": ниже диапазона.")
    _require(maximum is None or value<=maximum, "invalid_range", name+": выше диапазона.")
    return float(value)


def _count(value, name):
    _require(type(value) is int and 0<=value<=10**12,
             "invalid_count", name+": требуется точное неотрицательное целое.")
    return value


def _counts(events, total):
    events, total = _count(events,"events"), _count(total,"total")
    _require(total>0 and events<=total,"invalid_counts","Нужны 0 <= events <= total и total > 0.")
    return events, total


def _level(value):
    value = _number(value,"ci_level")
    _require(.000001<value<.999999,"invalid_ci_level","ci_level должен быть внутри (0,1).")
    return value, NormalDist().inv_cdf((1+value)/2)


def _text(value,name):
    _require(isinstance(value,str) and bool(value.strip()) and len(value)<=512,
             "invalid_identifier",name+": требуется непустая строка.")
    return value.strip()


def _gates(given, required):
    _require(isinstance(given,dict),"missing_assumptions","Не переданы необходимые предпосылки.")
    absent = [x for x in required if given.get(x) is not True]
    _require(not absent,"unmet_assumptions","Не подтверждены предпосылки: "+", ".join(absent))


def _scipy():
    try:
        import numpy as np
        import scipy
        from scipy import stats, optimize, integrate
        return dict(np=np, stats=stats, optimize=optimize, integrate=integrate,
                    versions={"numpy":np.__version__, "scipy":scipy.__version__})
    except ImportError:
        return None


def _wilson(events,total,level):
    _, z = _level(level)
    p = events/total
    z2 = z*z
    center = (p+z2/(2*total))/(1+z2/total)
    half = z*sqrt(p*(1-p)/total+z2/(4*total*total))/(1+z2/total)
    return dict(value=p,ci=[max(0.,center-half),min(1.,center+half)],ci_level=level,
                interval_type="confidence_interval",method="Wilson",status="calculated")


@_guarded("binary_single")
def binary_single(events,total,*,ci_level=.95,prior=None):
    """Single observed arm; no external comparator or probability of trial success."""
    events,total = _counts(events,total)
    level,_ = _level(ci_level)
    out = _result("binary_single",{"proportion":_wilson(events,total,level)},
                  ("wilson","scipy_binom"),counts={"events":events,"total":total})
    out["limitations"] = [
        "Доля относится к указанному знаменателю и окну; цензурированные time-to-event данные сюда не подходят.",
        "Однораменная доля не устанавливает сравнительный эффект или причинность."]
    lib = _scipy()
    if lib is None:
        out["estimates"]["exact_proportion"] = _abstain("scipy_unavailable",
            "Для Clopper–Pearson требуется optional SciPy.")
    else:
        ci = lib["stats"].binomtest(events,total).proportion_ci(confidence_level=level,method="exact")
        out["estimates"]["exact_proportion"] = dict(value=events/total,
            ci=[float(ci.low),float(ci.high)],ci_level=level,
            interval_type="confidence_interval",method="Clopper_Pearson",status="calculated")
    if prior is not None:
        _require(isinstance(prior,dict),"invalid_prior","prior должен быть объектом alpha,beta.")
        a,b = (_number(prior.get(x),"prior."+x,1e-8,1e8) for x in ("alpha","beta"))
        if lib is None:
            out["posterior"] = _abstain("scipy_unavailable","Для beta posterior требуется SciPy.")
        else:
            pa,pb = a+events,b+total-events
            alpha = 1-level
            beta = lib["stats"].beta
            out["posterior"] = dict(status="calculated",alpha=pa,beta=pb,
                mean=pa/(pa+pb),ci=[float(beta.ppf(alpha/2,pa,pb)),float(beta.ppf(1-alpha/2,pa,pb))],
                ci_level=level,interval_type="credible_interval",method="beta_binomial_conjugate",
                prior={"alpha":a,"beta":b},prior_status="explicit_unvalidated_assumption")
            if "threshold" in prior:
                threshold = _number(prior["threshold"],"prior.threshold",0,1)
                out["posterior"]["threshold"] = threshold
                out["posterior"]["probability_above_threshold"] = float(beta.sf(threshold,pa,pb))
    return out


def _number_needed(benefit,ci,level):
    kind = "NNTB" if benefit>0 else "NNTH" if benefit<0 else "no_point_difference"
    value = 1/abs(benefit) if benefit else None
    branches=[]
    if ci is not None:
        lo,hi=ci
        if lo<0:
            branches.append(dict(kind="NNTH",lower=1/(-lo),
                                 upper=1/(-hi) if hi<0 else None))
        if hi>0:
            branches.append(dict(kind="NNTB",lower=1/hi,
                                 upper=1/lo if lo>0 else None))
    return dict(status="calculated" if ci is not None else "estimate_only",kind=kind,value=value,
                rounded_up=ceil(value) if value is not None else None,
                ci=[branches[0]["lower"],branches[0]["upper"]] if len(branches)==1 else None,
                ci_branches=branches,ci_level=level if ci is not None else None,
                interval_type="confidence_set",method="inverse_absolute_benefit",
                unbounded=ci is None or any(x["upper"] is None for x in branches),
                reason_codes=[] if ci is not None else ["absolute_effect_uncertainty_missing"])


def _relative_estimate(value,se,level,name,zero_cell=False):
    if zero_cell or value is None or value<=0 or se is None:
        return dict(status="estimate_only" if value is not None else "not_estimable",
                    value=value,ci=None,method=name,reason_codes=["zero_cell"],
                    continuity_correction=None)
    _,z = _level(level)
    ll,ul = log(value)-z*se,log(value)+z*se
    _require(-745<ll<709 and -745<ul<709,"numeric_range","Логарифмический ДИ вне безопасного диапазона.")
    return dict(status="calculated",value=value,ci=[exp(ll),exp(ul)],ci_level=level,
                interval_type="confidence_interval",method=name,
                log_effect=log(value),standard_error=se,continuity_correction=None)


@_guarded("binary_comparison")
def binary_comparison(a,n_a,c,n_c,*,event_type="benefit",comparison=None,
                      allow_descriptive=False,ci_level=.95):
    """Two independent arms, treatment first. event_type determines NNT direction."""
    a,n_a = _counts(a,n_a)
    c,n_c = _counts(c,n_c)
    level,z = _level(ci_level)
    _require(event_type in ("benefit","harm"),"invalid_event_type","event_type: benefit или harm.")
    _gates(comparison,("independent","same_endpoint","same_population","estimand_aligned"))
    same_time = comparison.get("same_timeframe") is True
    _require(same_time or allow_descriptive is True,"unequal_timeframe",
             "Без общего окна возможен лишь явно запрошенный описательный контраст долей.")
    pa,pc = a/n_a,c/n_c
    ia,ic = _wilson(a,n_a,level),_wilson(c,n_c,level)
    rd=pa-pc
    lo=max(-1.,rd-hypot(pa-ia["ci"][0],ic["ci"][1]-pc))
    hi=min(1.,rd+hypot(ia["ci"][1]-pa,pc-ic["ci"][0]))
    zero = 0 in (a,n_a-a,c,n_c-c)
    rr = pa/pc if pc>0 else None
    odds = a*(n_c-c)/((n_a-a)*c) if (n_a-a)*c>0 else None
    rrse=sqrt(1/a-1/n_a+1/c-1/n_c) if not zero else None
    orse=sqrt(1/a+1/(n_a-a)+1/c+1/(n_c-c)) if not zero else None
    estimates=dict(risk_treatment=ia,risk_control=ic,
        risk_difference=dict(status="calculated",value=rd,ci=[lo,hi],ci_level=level,
                             interval_type="confidence_interval",method="Newcombe_Wilson_method_10",
                             orientation="treatment_minus_control",unit="proportion"),
        risk_ratio=_relative_estimate(rr,rrse,level,"Katz_log_Wald",zero),
        odds_ratio=_relative_estimate(odds,orse,level,"Woolf_log_Wald",zero))
    needed=("randomized","same_trial","fixed_horizon","complete_followup","same_timeframe")
    missing=[key for key in needed if comparison.get(key) is not True]
    if event_type=="harm" and not (comparison.get("exposure_comparable") is True or
            comparison.get("safety_estimand")=="treatment_policy_fixed_horizon"):
        missing.append("comparable_exposure_or_treatment_policy_safety_estimand")
    if missing:
        estimates["number_needed"]=_abstain("nnt_estimand_not_supported",
            "NNT/NNH не вычислены: "+", ".join(missing))
    else:
        benefit=rd if event_type=="benefit" else -rd
        bci=[lo,hi] if event_type=="benefit" else [-hi,-lo]
        estimates["number_needed"]=_number_needed(benefit,bci,level)
    if event_type=="harm" and estimates["risk_ratio"]["ci"] is not None:
        estimates["relative_risk_reduction"]=dict(value=1-rr,
            ci=[1-estimates["risk_ratio"]["ci"][1],1-estimates["risk_ratio"]["ci"][0]],
            method="one_minus_risk_ratio",ci_level=level,interval_type="confidence_interval")
    exposure_aligned=(comparison.get("exposure_comparable") is True or
        (comparison.get("safety_estimand")=="treatment_policy_fixed_horizon" and
         comparison.get("fixed_horizon") is True and comparison.get("complete_followup") is True))
    risk_interpretation=same_time and (event_type!="harm" or exposure_aligned)
    out=_result("binary_comparison",estimates,("wilson","newcombe","nnt","cochrane6"),
                assumptions=dict(comparison),
                interpretation="same_window_probability_contrast" if risk_interpretation
                else "descriptive_observed_proportions",event_type=event_type)
    out["limitations"]=[
        "Ориентация всех контрастов: первая группа против второй; эффект комбинации не относится автоматически к компоненту.",
        "Проверка предпосылок по метаданным не заменяет проверку протокола, риска смещения и анализа популяции.",
        "Относительные log-Wald ДИ приближённые; при нулевой ячейке поправка 0.5 не добавляется."]
    if min(a,n_a-a,c,n_c-c)<5:
        out["limitations"].append("Разреженные события: нормальная аппроксимация RR/OR может быть неточной.")
    if not risk_interpretation:
        out["limitations"].append("Разная или не подтверждённая длительность наблюдения/экспозиции: контрасты наблюдавшихся долей описательные, не стандартизованный риск или частота.")
    return out


@_guarded("published_ratio")
def published_ratio(estimate,ci_low,ci_high,*,metric="HR",ci_level=.95,ci_method="reported"):
    """Preserve published ratio; reconstruct SE only for a declared log-Wald CI."""
    value=_number(estimate,"estimate",1e-100,1e100)
    low=_number(ci_low,"ci_low",1e-100,1e100)
    high=_number(ci_high,"ci_high",1e-100,1e100)
    level,z=_level(ci_level)
    _require(low<value<high,"invalid_interval","Требуется ci_low < estimate < ci_high.")
    _require(metric in ("HR","RR","OR"),"unsupported_metric","Поддержаны HR, RR, OR.")
    _require(ci_method in ("reported","log_wald"),"unsupported_ci_method","ci_method: reported или log_wald.")
    out=_result("published_ratio",{"ratio":dict(value=value,ci=[low,high],metric=metric,
        ci_level=level,method=ci_method,interval_type="reported_confidence_interval")},
        ("cochrane6",),log_effect=log(value),standard_error=None)
    if ci_method=="log_wald":
        span=log(high)-log(low)
        symmetry_error=abs(log(value)-(log(high)+log(low))/2)
        out["log_symmetry_error"]=symmetry_error
        if symmetry_error<=max(.02,.05*span):
            out["standard_error"]=span/(2*z)
            out["se_basis"]="reconstructed_from_declared_log_Wald_CI"
        else:
            out["reason_codes"].append("non_log_symmetric_interval")
            out["limitations"].append("ДИ не согласуется с log-Wald при допустимом округлении; SE не восстановлена.")
    else:
        out["reason_codes"].append("ci_construction_unknown")
    out["limitations"].extend([
        "Ориентация сравнения и благоприятность исхода должны быть подтверждены отдельным контрактом доказательств.",
        "HR не равен RR; из HR или отношения медиан нельзя получить абсолютный риск/NNT без S(t), горизонта и дополнительных предпосылок.",
        "Для HR следует проверить proportional hazards; при её нарушении HR не описывает постоянный эффект."])
    return out


@_guarded("landmark_comparison")
def landmark_comparison(survival_treatment,survival_control,*,time_horizon,comparison,
                        standard_error_treatment=None,standard_error_control=None,ci_level=.95):
    """Contrast supplied KM survival estimates at one common time, never binomial."""
    st=_number(survival_treatment,"survival_treatment",0,1)
    sc=_number(survival_control,"survival_control",0,1)
    _text(time_horizon,"time_horizon")
    level,z=_level(ci_level)
    _gates(comparison,("independent","same_endpoint","same_population","estimand_aligned","same_timeframe"))
    diff=st-sc
    ci=se=None
    if standard_error_treatment is not None or standard_error_control is not None:
        sa=_number(standard_error_treatment,"standard_error_treatment",0,1)
        sb=_number(standard_error_control,"standard_error_control",0,1)
        _require(sa>0 or sb>0,"degenerate_standard_error","Нулевая дисперсия не доказывает точность популяционного риска.")
        se=hypot(sa,sb)
        ci=[max(-1.,diff-z*se),min(1.,diff+z*se)]
    contrast=dict(value=diff,ci=ci,ci_level=level if ci else None,standard_error=se,
                  status="calculated" if ci else "estimate_only",
                  method="independent_KM_landmark_difference",orientation="treatment_minus_control")
    if all(comparison.get(x) is True for x in ("randomized","same_trial")):
        nnt=_number_needed(diff,ci,level)
    else:
        nnt=_abstain("nnt_estimand_not_supported","Не подтверждено рандомизированное сравнение одного испытания.")
    out=_result("landmark_comparison",{"survival_difference":contrast,"number_needed":nnt},
                ("nnt_survival","km"),time_horizon=time_horizon,assumptions=dict(comparison))
    if ci is None:
        out["reason_codes"].append("published_km_uncertainty_missing")
        out["limitations"].append("ДИ разности/NNT неизвестен: нужны Greenwood SE или совместная ковариация/исходные данные.")
    out["limitations"].append("Только один заданный горизонт; KM доли не превращаются в биномиальные числа событий. Данные не экстраполируются.")
    return out


_META_GATES=("independent_studies","same_endpoint","same_population","same_estimand",
             "same_comparison","same_timeframe","orientation_aligned")
_ADDITIVE_METRICS=("logHR","logRR","logOR","MD","RD")


def _study_rows(studies,comparability,network=False):
    needed=tuple(x for x in _META_GATES if not (network and x=="same_comparison"))
    _gates(comparability,needed)
    _require(isinstance(studies,list) and 2<=len(studies)<=500,
             "insufficient_studies","Нужны от 2 до 500 независимых исследований.")
    ids=set()
    overlap=set()
    rows=[]
    for row in studies:
        _require(isinstance(row,dict),"invalid_study","Каждая строка должна быть объектом.")
        study_id=_text(row.get("study_id"),"study_id")
        _require(study_id not in ids,"dependent_studies","Повтор trial ID: обновления/подгруппы одного исследования не независимы.")
        ids.add(study_id)
        _require(row.get("shared_control") is not True and row.get("multiarm") is not True,
                 "shared_control_covariance_required","Для общих групп или multiarm нужна ковариационная модель, здесь она не поддержана.")
        overlap_id=row.get("overlap_group")
        if overlap_id is not None:
            _require(overlap_id not in overlap,"overlapping_cohorts","Повтор группы перекрытия когорт.")
            overlap.add(overlap_id)
        metric=row.get("metric")
        _require(metric in _ADDITIVE_METRICS,"invalid_effect_scale",
                 "Эффект должен быть в явно указанной additive шкале logHR/logRR/logOR/MD/RD.")
        effect=_number(row.get("effect"),"effect",-1e6,1e6)
        se=_number(row.get("standard_error",row.get("se")),"standard_error",1e-10,1e6)
        cleaned=dict(study_id=study_id,effect=effect,standard_error=se,metric=metric)
        if network:
            cleaned["treatment"]=_text(row.get("treatment"),"treatment")
            cleaned["comparator"]=_text(row.get("comparator"),"comparator")
            _require(cleaned["treatment"]!=cleaned["comparator"],"invalid_contrast","Нельзя сравнить лечение с самим собой.")
        rows.append(cleaned)
    _require(len({r["metric"] for r in rows})==1,"mixed_metrics","HR, RR, OR и разные шкалы нельзя смешивать в одном pooled estimate.")
    return rows


def _weighted(y,v,tau2=0):
    w=[1/(vi+tau2) for vi in v]
    total=fsum(w)
    mu=fsum(wi*yi for wi,yi in zip(w,y))/total
    q=fsum(wi*(yi-mu)**2 for wi,yi in zip(w,y))
    return mu,1/total,q,w


def _fit_reml(y,v,optimize):
    def objective(tau2):
        mu,var,q,_=_weighted(y,v,tau2)
        return .5*(fsum(log(vi+tau2) for vi in v)-log(var)+q)
    center=fsum(y)/len(y)
    sample_variance=fsum((x-center)**2 for x in y)/(len(y)-1)
    upper=max(4*sample_variance,4*max(v),1e-10)
    fitted=None
    for _ in range(12):
        fitted=optimize.minimize_scalar(objective,bounds=(0,upper),method="bounded",
                                        options={"xatol":1e-12*max(1.,upper)})
        _require(fitted.success,"reml_failed","Оптимизация REML не сошлась.")
        if fitted.x<.98*upper:
            break
        upper*=4
    _require(fitted is not None and fitted.x<.98*upper,
             "reml_boundary","Не удалось ограничить максимум REML.")
    zero=objective(0)
    return 0. if zero<=fitted.fun+1e-10 else float(fitted.x)


def _tau_profile_interval(y,v,level,stats,optimize):
    df=len(y)-1
    alpha=1-level
    q0=_weighted(y,v,0)[2]
    targets=(float(stats.chi2.ppf(1-alpha/2,df)),float(stats.chi2.ppf(alpha/2,df)))
    def root(target):
        if q0<=target:
            return 0.
        high=max(max(v),1e-10)
        for _ in range(100):
            if _weighted(y,v,high)[2]<target:
                return float(optimize.brentq(lambda x:_weighted(y,v,x)[2]-target,
                                            0,high,xtol=1e-12))
            high*=4
        raise PrerequisiteError("q_profile_failed","Не удалось ограничить Q-profile interval.")
    return [root(targets[0]),root(targets[1])]


def _ratio_transformation(metric,value,ci):
    if not metric.startswith("log"):
        return None
    vals=[value]+list(ci or [])
    if not all(-745<x<709 for x in vals):
        return dict(status="not_estimable",value=None,ci=None,reason_codes=["exponential_overflow"])
    return dict(metric=metric[3:],value=exp(value),ci=[exp(x) for x in ci] if ci else None)


@_guarded("meta_analysis")
def meta_analysis(studies,*,comparability=None,method="reml",ci_level=.95):
    """Normal-approximation inverse-variance synthesis, common estimand required.

    REML + modified HKSJ (scale floored at 1) when k>2 and tau>0. For k=2 or
    tau=0, conventional normal CI is explicitly labelled. Q-profile uncertainty
    and approximate prediction interval (t with k-1 df) are reported separately.
    """
    rows=_study_rows(studies,comparability)
    _require(method in ("fixed","reml"),"unsupported_meta_method","method: fixed или reml.")
    level,z=_level(ci_level)
    lib=_scipy()
    if method=="reml":
        _require(lib is not None,"scipy_unavailable","Для REML/HKSJ/Q-profile требуется optional SciPy.")
    y=[r["effect"] for r in rows]
    v=[r["standard_error"]**2 for r in rows]
    k=len(y)
    fixed_mu,fixed_var,q_fixed,w_fixed=_weighted(y,v)
    tau2=_fit_reml(y,v,lib["optimize"]) if method=="reml" else 0.
    mu,variance_mu,q_random,w=_weighted(y,v,tau2)
    raw_hksj=q_random/(k-1)
    if method=="reml" and tau2>0 and k>2:
        scale=max(1.,raw_hksj)
        se=sqrt(scale*variance_mu)
        critical=float(lib["stats"].t.ppf((1+level)/2,k-1))
        ci_name="modified_HKSJ"
    else:
        scale=1.
        se=sqrt(variance_mu)
        critical=z
        ci_name="normal_inverse_variance"
    ci=[mu-critical*se,mu+critical*se]
    estimates=dict(pooled=dict(value=mu,ci=ci,ci_level=level,standard_error=se,
        interval_type="confidence_interval",method=ci_name,metric=rows[0]["metric"]),
        ratio=_ratio_transformation(rows[0]["metric"],mu,ci),prediction_interval=None,
        fixed_sensitivity=dict(value=fixed_mu,ci=[fixed_mu-z*sqrt(fixed_var),fixed_mu+z*sqrt(fixed_var)]))
    if method=="reml" and k>=3:
        tcrit=float(lib["stats"].t.ppf((1+level)/2,k-1))
        estimates["prediction_interval"]=dict(
            interval=[mu-tcrit*sqrt(tau2+se*se),mu+tcrit*sqrt(tau2+se*se)],
            coverage=level,df=k-1,method="approximate_t_k_minus_1",
            target="new_exchangeable_study_true_effect",metric=rows[0]["metric"])
    c=fsum(w_fixed)-fsum(x*x for x in w_fixed)/fsum(w_fixed)
    typical_variance=(k-1)/c
    heterogeneity=dict(q=q_fixed,df=k-1,
        q_p_value=float(lib["stats"].chi2.sf(q_fixed,k-1)) if lib else None,
        tau_squared=tau2,tau_squared_ci=_tau_profile_interval(y,v,level,lib["stats"],lib["optimize"]) if lib and method=="reml" else None,
        tau_ci_method="Q_profile" if lib and method=="reml" else None,
        i_squared_q_percent=max(0.,(q_fixed-(k-1))/q_fixed)*100 if q_fixed else 0.,
        i_squared_tau_percent=100*tau2/(tau2+typical_variance),
        hksj_scale_unmodified=raw_hksj,hksj_scale_used=scale)
    out=_result("meta_analysis",estimates,("cochrane10","metafor"),
                model=method,study_count=k,heterogeneity=heterogeneity,
                study_weights=[dict(study_id=r["study_id"],weight=wi/fsum(w))
                               for r,wi in zip(rows,w)],assumptions=dict(comparability))
    out["limitations"]=[
        "Pooling обусловлен сопоставимостью estimand/когорт; малое I² или большой p не доказывают сопоставимость.",
        "Нормальное приближение входных эффектов требует достаточной информации; редкие события и нулевые ячейки требуют других likelihood.",
        "Межисследовательский риск смещения, публикационное смещение и селективная отчётность не устраняются REML.",
        "Prediction interval приближённый и особенно нестабилен при малом числе исследований; это не вероятность успеха препарата."]
    if k==2:
        out["limitations"].append("Всего два исследования: гетерогенность плохо определена; prediction interval не выведен.")
    if method=="reml" and tau2>0 and k>2:
        out["diagnostics"]=dict(unmodified_hksj_ci=[mu-critical*sqrt(raw_hksj*variance_mu),
                                                  mu+critical*sqrt(raw_hksj*variance_mu)])
    return out


@_guarded("bayesian_meta_analysis")
def bayesian_meta_analysis(studies,*,comparability=None,mu_prior=None,tau_prior_scale=None,ci_level=.95):
    """NNHM with explicit normal mu / half-normal tau priors; deterministic quadrature.

    p(mu|tau,y) is analytic normal, leaving a one-dimensional posterior for tau.
    Posterior and predictive intervals integrate tau uncertainty, not plug-in tau.
    """
    rows=_study_rows(studies,comparability)
    _require(isinstance(mu_prior,dict) and tau_prior_scale is not None,
             "explicit_prior_required","Нужны явные mu_prior={mean,sd} и tau_prior_scale.")
    m0=_number(mu_prior.get("mean"),"mu_prior.mean",-1e6,1e6)
    s0=_number(mu_prior.get("sd"),"mu_prior.sd",1e-8,1e6)
    scale=_number(tau_prior_scale,"tau_prior_scale",1e-8,1e6)
    level,_=_level(ci_level)
    lib=_scipy()
    _require(lib is not None,"scipy_unavailable","Для иерархической квадратуры требуется optional SciPy.")
    np,stats,optimize,integrate=(lib[k] for k in ("np","stats","optimize","integrate"))
    y=np.array([r["effect"] for r in rows])
    v=np.array([r["standard_error"]**2 for r in rows])
    normal=NormalDist()
    @lru_cache(maxsize=20000)
    def conditional(tau):
        w=1/(v+tau*tau)
        variance=1/(1/(s0*s0)+float(w.sum()))
        mean=variance*(m0/(s0*s0)+float((w*y).sum()))
        q=float((w*(y-mean)**2).sum())+(mean-m0)**2/(s0*s0)
        lp=-.5*(float(np.log(v+tau*tau).sum())+log(s0*s0/variance)+q+(tau/scale)**2)
        return mean,variance,lp
    # Cover both the prior's tail and any data-driven heterogeneity mode. A
    # geometric grid supplies breakpoints around narrow mass close to zero.
    upper=max(12*scale,2*float(np.std(y)),2*sqrt(float(max(v))),2*float(max(abs(y-m0))),1e-6)
    smallest=max(min(scale,sqrt(float(min(v))))/100,1e-12)
    points=sorted(set([0.,scale,2*scale,4*scale,8*scale]+
                      [float(x) for x in np.geomspace(smallest,upper,80) if 0<x<upper]))
    fitted=optimize.minimize_scalar(lambda t:-conditional(t)[2],bounds=(0,upper),
                                    method="bounded",options={"xatol":1e-12*max(1.,scale)})
    candidates=points+[upper,float(fitted.x)]
    mode=max(candidates,key=lambda t:conditional(t)[2])
    peak=conditional(mode)[2]
    points=sorted(set(points+[mode]))
    points=[p for p in points if 0<p<upper]
    def density(tau):
        lp=conditional(tau)[2]-peak
        return exp(lp) if lp>-745 else 0.
    def integral(fn,end=upper):
        internal=[p for p in points if p<end]
        val,err=integrate.quad(lambda t:density(t)*fn(t),0,end,points=internal,
                               epsabs=1e-11,epsrel=2e-8,limit=400)
        return float(val),float(err)
    norm,normerr=integral(lambda t:1.)
    _require(norm>0 and isfinite(norm),"bayesian_quadrature_failed","Нулевой/нечисловой нормирующий интеграл.")
    tail,tailerr=integrate.quad(density,upper,float("inf"),epsabs=1e-12,epsrel=1e-8,limit=200)
    _require(tail/norm<1e-7,"posterior_tail_unresolved","Численная область не покрыла хвост posterior.")
    _require(normerr/norm<1e-5,"bayesian_quadrature_failed","Погрешность интегрирования слишком велика.")
    def expectation(fn):
        val,err=integral(fn)
        _require(err/max(norm,1e-300)<1e-4*max(1.,abs(val/norm)),
                 "bayesian_quadrature_failed","Недостаточная точность posterior moment.")
        return val/norm
    mu_mean=expectation(lambda t:conditional(t)[0])
    mu_second=expectation(lambda t:conditional(t)[1]+conditional(t)[0]**2)
    mu_sd=sqrt(max(0.,mu_second-mu_mean**2))
    tau_mean=expectation(lambda t:t)
    def marginal_cdf(x,predictive=False):
        def fn(t):
            mean,var,_=conditional(t)
            return normal.cdf((x-mean)/sqrt(var+(t*t if predictive else 0.)))
        return expectation(fn)
    alpha=(1-level)/2
    broad=max(s0,upper,max(abs(float(x)) for x in y)+abs(m0),1.)
    lower=min(float(min(y)),m0)-12*broad
    higher=max(float(max(y)),m0)+12*broad
    def quantile(p,predictive=False):
        return float(optimize.brentq(lambda x:marginal_cdf(x,predictive)-p,lower,higher,xtol=1e-8))
    mu_ci=[quantile(alpha),quantile(1-alpha)]
    predictive_ci=[quantile(alpha,True),quantile(1-alpha,True)]
    def tau_quantile(p):
        return float(optimize.brentq(lambda t:integral(lambda u:1.,t)[0]/norm-p,
                                    0,upper,xtol=max(1e-12,1e-9*scale)))
    out=_result("bayesian_meta_analysis",{},("bayesmeta",),
        model="normal_normal_hierarchical",study_count=len(rows),metric=rows[0]["metric"],
        prior=dict(mu={"distribution":"normal","mean":m0,"sd":s0},
                   tau={"distribution":"half_normal","scale":scale}),
        posterior=dict(mu_mean=mu_mean,mu_sd=mu_sd,mu_credible_interval=mu_ci,
                       tau_mean=tau_mean,tau_credible_interval=[tau_quantile(alpha),tau_quantile(1-alpha)],
                       probability_mu_below_zero=marginal_cdf(0),credible_level=level),
        predictive=dict(interval=predictive_ci,coverage=level,target="new_exchangeable_study_true_effect"),
        diagnostics=dict(relative_quadrature_error=normerr/norm,relative_tail_bound=(tail+tailerr)/norm,
                         numerical_method="analytic_mu_marginalization_adaptive_tau_quadrature"),
        assumptions=dict(comparability))
    out["estimates"]["ratio"]=_ratio_transformation(rows[0]["metric"],mu_mean,mu_ci)
    if out["estimates"]["ratio"] is not None:
        out["estimates"]["ratio"]["summary_type"]="exp_posterior_mean_log_effect"
        out["estimates"]["ratio"]["interval_type"]="credible_interval"
    out["limitations"]=[
        "Posterior зависит от явно заданных priors; их научная обоснованность должна проверяться отдельно и через sensitivity analysis.",
        "Нормальная likelihood агрегатных эффектов не подходит для редких/нулевых событий без надёжной SE.",
        "Вероятность mu<0 относится к указанной additive шкале и ориентации; это не вероятность успеха клинической разработки.",
        "Модель не включает publication bias, multiarm covariance, неизмеренные effect modifiers или переносимость на РФ."]
    return out


_SURVIVAL_GATES=("independent_censoring","common_time_origin","independent_observations")


def _survival_input(times,events,assumptions,competing=False):
    _gates(assumptions,_SURVIVAL_GATES)
    if competing:
        _gates(assumptions,("event_codes_complete",))
    _require(isinstance(times,list) and isinstance(events,list) and 1<=len(times)==len(events)<=100000,
             "invalid_survival_data","Нужны равные непустые массивы time/event не более 100000 наблюдений.")
    clean_times=[_number(x,"time",0,1e9) for x in times]
    clean_events=[_count(x,"event") for x in events]
    _require(all(x<=100 if competing else x in (0,1) for x in clean_events),
             "invalid_event_code","event: 0=цензурирование; 1=событие (или 1..100 для competing risks).")
    return clean_times,clean_events


def _horizons(horizons,last):
    _require(isinstance(horizons,list) and len(horizons)<=100,"invalid_horizons","horizons: список до 100 точек.")
    out=sorted(set(_number(x,"horizon",0,last) for x in horizons))
    return out


def _exp_minus_exp(value):
    if value>709:
        return 0.
    if value<-745:
        return 1.
    return exp(-exp(value))


def _greenwood_ci(s,g,z):
    # At boundaries the usual asymptotic interval degenerates. Return unknown
    # rather than present [1,1] / [0,0] as certainty about population survival.
    if not 0<s<1 or g<=0:
        return None
    transformed=log(-log(s))
    se=sqrt(g)/abs(log(s))
    return [_exp_minus_exp(transformed+z*se),_exp_minus_exp(transformed-z*se)]


def _km_curve(times,events,z):
    at=defaultdict(Counter)
    for t,e in zip(times,events):
        at[t][e]+=1
    risk=len(times)
    s=1.
    greenwood=0.
    curve=[]
    for t in sorted(at):
        death=at[t][1]
        censored=at[t][0]
        if death:
            s*=1-death/risk
            if death<risk:
                greenwood+=death/(risk*(risk-death))
        curve.append(dict(time=t,at_risk=risk,events=death,censored=censored,
                          survival=s,greenwood_sum=greenwood,
                          ci=_greenwood_ci(s,greenwood,z)))
        risk-=death+censored
    return curve


def _step_at(curve,time,field,default):
    result=default
    for row in curve:
        if row["time"]>time:
            break
        result=row[field]
    return result


def _rmst_area(curve,tau,start=0.):
    s=_step_at(curve,start,"survival",1.)
    left=start
    area=0.
    for row in curve:
        t=row["time"]
        if t<=start:
            continue
        if t>=tau:
            break
        area+=(t-left)*s
        s=row["survival"]
        left=t
    return area+max(0.,tau-left)*s


@_guarded("survival")
def survival(times,events,*,horizons=None,tau=None,assumptions=None,ci_level=.95):
    """Right-censored, independent one-event-per-person KM and optional RMST.

    No IPD reconstruction from medians/plots; no left truncation, competing
    event-as-censoring, covariate adjustment, or beyond-followup extrapolation.
    """
    times,events=_survival_input(times,events,assumptions)
    level,z=_level(ci_level)
    last=max(times)
    horizons=_horizons(horizons or [],last)
    if tau is not None:
        tau=_number(tau,"tau",0,last)
    curve=_km_curve(times,events,z)
    landmarks=[]
    for time in horizons:
        s=_step_at(curve,time,"survival",1.)
        ci=_step_at(curve,time,"ci",None)
        landmarks.append(dict(time=time,survival=s,ci=ci,ci_level=level if ci else None,
            risk=1-s,risk_ci=[1-ci[1],1-ci[0]] if ci else None,
            at_risk_before=sum(t>=time for t in times),method="KM_Greenwood_log_log"))
    median=next((r["time"] for r in curve if r["survival"]<=.5),None)
    reverse=_km_curve(times,[1-e for e in events],z)
    followup=next((r["time"] for r in reverse if r["survival"]<=.5),None)
    estimates=dict(landmarks=landmarks,
        median=dict(value=median,status="estimated" if median is not None else "not_reached",method="KM"),
        median_followup=dict(value=followup,status="estimated" if followup is not None else "not_reached",
                             method="reverse_KM"),rmst=None)
    if tau is not None:
        area=_rmst_area(curve,tau)
        variance=0.
        for row in curve:
            if row["time"]>=tau:
                break
            if row["events"] and row["events"]<row["at_risk"]:
                tail=_rmst_area(curve,tau,row["time"])
                variance+=tail*tail*row["events"]/(row["at_risk"]*(row["at_risk"]-row["events"]))
        ci=None
        if variance>0:
            ci=[max(0.,area-z*sqrt(variance)),min(tau,area+z*sqrt(variance))]
        estimates["rmst"]=dict(value=area,tau=tau,variance=variance,
            standard_error=sqrt(variance),ci=ci,ci_level=level if ci else None,
            method="KM_integral_Greenwood_functional_variance",
            interval_type="confidence_interval" if ci else None,
            reason_codes=[] if ci else ["degenerate_empirical_variance"])
    out=_result("survival",estimates,("km","rmst"),
                curve=curve,assumptions=dict(assumptions),
                observations=len(times),events=sum(events),censored=len(times)-sum(events))
    out["limitations"]=[
        "Right-censoring должен быть независимым от события; предпосылка не проверяется одними times/events.",
        "Точечные Greenwood log-log ДИ не являются одновременной доверительной полосой.",
        "На границах S=0 или S=1 обычный asymptotic ДИ вырождается и здесь не объявляется доказательством нулевой неопределённости.",
        "В момент tied events/censoring все наблюдения находятся в risk set; события учитываются до цензурирования.",
        "RMST относится только к явно заданному tau внутри наблюдаемого времени; HR из медиан не вычисляется.",
        "Нет левой усечённости, повторных событий, регрессии Cox, коррекции информативного цензурирования или восстановления IPD."]
    return out


def _aj_curve(times,codes):
    at=defaultdict(Counter)
    causes=sorted(set(codes)-{0})
    for t,e in zip(times,codes):
        at[t][e]+=1
    risk=len(times)
    s=1.
    cif={str(c):0. for c in causes}
    curve=[]
    for t in sorted(at):
        all_events=sum(count for cause,count in at[t].items() if cause)
        previous=s
        for cause in causes:
            cif[str(cause)]+=previous*at[t][cause]/risk
        s*=1-all_events/risk
        curve.append(dict(time=t,at_risk=risk,events=all_events,censored=at[t][0],
                          survival=s,cumulative_incidence=dict(cif)))
        risk-=sum(at[t].values())
    return curve


def _percentile(values,p):
    ordered=sorted(values)
    position=p*(len(ordered)-1)
    lo=int(position)
    hi=min(lo+1,len(ordered)-1)
    return ordered[lo]+(ordered[hi]-ordered[lo])*(position-lo)


@_guarded("competing_risks")
def competing_risks(times,event_codes,*,event_of_interest,horizons=None,
                    assumptions=None,ci_level=.95,bootstrap_samples=0,seed=1729):
    """Aalen-Johansen CIF. Other events leave the risk set as events, not censoring.

    Optional independent-subject percentile bootstrap is explicit and seeded.
    It targets supplied horizons; all-cause/competing-cause codes must be complete.
    """
    times,codes=_survival_input(times,event_codes,assumptions,competing=True)
    level,_=_level(ci_level)
    interest=_count(event_of_interest,"event_of_interest")
    _require(1<=interest<=100,"invalid_event_code","event_of_interest должен быть 1..100.")
    horizons=_horizons(horizons or [],max(times))
    _count(bootstrap_samples,"bootstrap_samples")
    _require(bootstrap_samples==0 or 200<=bootstrap_samples<=2000,
             "invalid_bootstrap_size","Задайте 0 или от 200 до 2000 bootstrap повторов.")
    _require(not bootstrap_samples or len(times)<=5000,
             "bootstrap_budget","Для более 5000 участников нужна отдельная оптимизированная обработка.")
    _count(seed,"seed")
    curve=_aj_curve(times,codes)
    points=[]
    for horizon in horizons:
        cif=_step_at(curve,horizon,"cumulative_incidence",{}).get(str(interest),0.)
        points.append(dict(time=horizon,cumulative_incidence=cif,ci=None,
                           at_risk_before=sum(t>=horizon for t in times),method="Aalen_Johansen"))
    bootstrap_info=None
    if bootstrap_samples and horizons:
        random_state=random.Random(seed)
        draws=[[] for _ in horizons]
        unsupported=0
        for _ in range(bootstrap_samples):
            idx=[random_state.randrange(len(times)) for _ in times]
            bt=[times[i] for i in idx]
            be=[codes[i] for i in idx]
            bc=_aj_curve(bt,be)
            # Do not silently extrapolate replicates whose followup ends early
            # while event-free survival remains positive.
            if max(bt)<max(horizons) and bc[-1]["survival"]>0:
                unsupported+=1
                continue
            for values,horizon in zip(draws,horizons):
                values.append(_step_at(bc,horizon,"cumulative_incidence",{}).get(str(interest),0.))
        accepted=bootstrap_samples-unsupported
        degenerate=0
        if unsupported==0:
            alpha=(1-level)/2
            for point,values in zip(points,draws):
                if max(values)-min(values)<1e-14:
                    degenerate+=1
                    point.update(ci_status="abstained",ci_reason_codes=["degenerate_empirical_variance"])
                else:
                    point.update(ci=[_percentile(values,alpha),_percentile(values,1-alpha)],
                                 ci_level=level,ci_method="independent_subject_percentile_bootstrap",
                                 ci_status="calculated")
        reasons=(["bootstrap_horizon_support_unstable"] if unsupported else
                 ["degenerate_empirical_variance"] if degenerate else [])
        status=("abstained" if unsupported or degenerate==len(points) else
                "partial" if degenerate else "calculated")
        bootstrap_info=dict(seed=seed,requested=bootstrap_samples,accepted=accepted,
                            unsupported_followup_replicates=unsupported,
                            degenerate_horizons=degenerate,status=status,reason_codes=reasons)
    out=_result("competing_risks",dict(landmarks=points),("aj","km"),
                event_of_interest=interest,curve=curve,bootstrap=bootstrap_info,assumptions=dict(assumptions))
    out["limitations"]=[
        "CIF требует полной классификации competing events и независимого right-censoring.",
        "Причинно-специфический hazard, Fine–Gray subdistribution hazard и абсолютная CIF являются разными estimand.",
        "По умолчанию вычисляется только CIF; ДИ не выдумывается при отсутствии выбранного метода неопределённости.",
        "Bootstrap требует независимых участников и стабильной поддержки горизонта; при обрыве поддержки хотя бы в одном повторе ДИ не выдаётся.",
        "Вырожденные bootstrap draws (включая отсутствие наблюдавшейся cause) не дают [0,0] / [1,1] как доказательство нулевой неопределённости.",
        "При tied causes используется дискретное обновление risk set без случайного jitter; регрессия и left truncation не поддержаны."]
    return out


@_guarded("network_meta_analysis")
def network_meta_analysis(contrasts,*,reference,assumptions=None,ci_level=.95):
    """Common-effect consistency NMA, independent TWO-arm normal contrasts only.

    No multi-arm covariance model, random-effects NMA, rankings, or automatic
    declaration of transitivity. Disconnected networks are rejected.
    """
    rows=_study_rows(contrasts,assumptions,network=True)
    _gates(assumptions,("transitivity_reviewed","effect_modifiers_comparable","common_effect_assumption"))
    reference=_text(reference,"reference")
    level,z=_level(ci_level)
    treatments=sorted({r[k] for r in rows for k in ("treatment","comparator")})
    _require(len(treatments)>=3,"not_a_network","Для этой NMA реализации требуется не менее трёх лечений.")
    _require(reference in treatments,"reference_missing","Reference отсутствует в сети.")
    adjacency=defaultdict(set)
    edges=set()
    for row in rows:
        a,b=row["treatment"],row["comparator"]
        adjacency[a].add(b)
        adjacency[b].add(a)
        edges.add(tuple(sorted((a,b))))
    reached={reference}
    frontier=[reference]
    while frontier:
        node=frontier.pop()
        for other in adjacency[node]-reached:
            reached.add(other)
            frontier.append(other)
    _require(reached==set(treatments),"disconnected_network","Сеть не связна с reference; косвенное сравнение не идентифицировано.")
    lib=_scipy()
    _require(lib is not None,"scipy_unavailable","Для WLS NMA требуется optional NumPy/SciPy.")
    np,stats=lib["np"],lib["stats"]
    nonref=[t for t in treatments if t!=reference]
    index={t:i for i,t in enumerate(nonref)}
    design=np.zeros((len(rows),len(nonref)))
    for i,row in enumerate(rows):
        if row["treatment"]!=reference:
            design[i,index[row["treatment"]]]=1
        if row["comparator"]!=reference:
            design[i,index[row["comparator"]]]=-1
    y=np.array([r["effect"] for r in rows])
    precision=1/np.array([r["standard_error"]**2 for r in rows])
    information=design.T@(precision[:,None]*design)
    _require(np.linalg.cond(information)<1e12,"unstable_network","Information matrix сети плохо обусловлена.")
    covariance=np.linalg.inv(information)
    effects=np.linalg.solve(information,design.T@(precision*y))
    def vector(t):
        result=np.zeros(len(nonref))
        if t!=reference:
            result[index[t]]=1.
        return result
    def contrast(t,c):
        x=vector(t)-vector(c)
        effect=float(x@effects)
        se=sqrt(max(0.,float(x@covariance@x)))
        ci=[effect-z*se,effect+z*se]
        return dict(treatment=t,comparator=c,value=effect,ci=ci,standard_error=se,
                    ci_level=level,metric=rows[0]["metric"],method="common_effect_consistency_WLS",
                    ratio=_ratio_transformation(rows[0]["metric"],effect,ci))
    residual=y-design@effects
    q=float((precision*residual*residual).sum())
    df=len(rows)-len(nonref)
    cycles=len(edges)-len(treatments)+1
    out=_result("network_meta_analysis",
        dict(vs_reference=[contrast(t,reference) for t in nonref],
             all_pairwise=[contrast(t,c) for i,t in enumerate(treatments) for c in treatments[i+1:]]),
        ("cochrane11","netmeta"),reference=reference,assumptions=dict(assumptions),
        diagnostics=dict(q_residual=q,df=df,q_p_value=float(stats.chi2.sf(q,df)) if df>0 else None,
                         closed_loop_available=cycles>0,independent_cycle_count=cycles,
                         direct_indirect_inconsistency_test="not_implemented"),
        covariance=dict(treatment_order=nonref,matrix=covariance.tolist()))
    out["limitations"]=[
        "Реализована только common-effect consistency WLS NMA независимых двухраменных контрастов на общей additive шкале.",
        "Transitivity требует содержательной проверки effect modifiers; большой p общего Q не подтверждает её.",
        "Общий Q смешивает неоднородность и несогласованность; node splitting/design-by-treatment и random-effects NMA не реализованы.",
        "Multiarm/shared comparator/повторные популяции отклоняются: нужна известная covariance и отдельная модель.",
        "Ранжирование, SUCRA/P-score и причинный перенос на другую популяцию здесь не вычисляются."]
    if cycles==0:
        out["limitations"].append("В сети нет замкнутого цикла: согласованность прямых и косвенных данных проверить нельзя.")
    return out
