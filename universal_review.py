"""Evidence acquisition review and conditional interval-MCDA, not a fitted utility model.

Keep the original 12 criteria and 8 route weights. Missing utility is [0,100],
not zero or 50. Pairwise bounds share the SAME unknown criterion between
routes, so a robust leader is never manufactured by independent extremes.
"""
from collections import Counter
import math
from universal_scope import digest
import decision_policy_v2 as policy
from clinical_criterion_requirements import requirements
from functools import lru_cache

@lru_cache(maxsize=1)
def catalogue():
    return requirements()["criteria"]

def intervals(context,values=None):
    vals=values or {}
    if not isinstance(vals,dict) or set(vals)-set(policy.KEYS):raise ValueError("Unknown metric")
    bounds={}
    for k in policy.KEYS:
        v=vals.get(k)
        if v is None:bounds[k]=[0.,100.]
        elif isinstance(v,list) and len(v)==2 and all(type(x) in (int,float) and math.isfinite(x) for x in v) and 0<=v[0]<=v[1]<=100:bounds[k]=list(map(float,v))
        else:raise ValueError("Metric bounds must be [low, high] within 0..100")
    base=policy.evaluate({k:None for k in policy.KEYS},context)
    rows=[]
    for r in base["scenarios"]:
        w=r["weights"]
        lo=sum(w[k]*bounds[k][0]/100 for k in policy.KEYS)
        hi=sum(w[k]*bounds[k][1]/100 for k in policy.KEYS)
        worst=[]
        for other in base["scenarios"]:
            if other["id"]==r["id"]:continue
            worst.append(sum((w[k]-other["weights"][k])*bounds[k][0 if w[k]>=other["weights"][k] else 1]/100 for k in policy.KEYS))
        rows.append({"id":r["id"],"title":r["title"],"low":lo,"high":hi,"worst_pairwise_gap":min(worst),
            "uncertainty_contributors":sorted([{"metric":k,"width":w[k]*(bounds[k][1]-bounds[k][0])/100} for k in policy.KEYS],key=lambda x:-x["width"])})
    leaders=[r["id"] for r in rows if r["worst_pairwise_gap"]>1e-8]
    allowed=not(context.get("stopped") or context.get("comparator"))
    return {"schema":"universal-interval-mcda/1","status":"operator_conditional_ranges" if vals else "unqualified_utility_ranges",
         "metrics":bounds,"routes":rows,"robust_conditional_leader":leaders[0] if len(leaders)==1 and allowed else None,
         "approval":False,"limit":"Интервалы — допустимые значения предпочтений, а не доверительные интервалы клинического эффекта. Неведомая полезность [0,100]; лидер даже при устойчивости условен, пока не проверены юридические, клинические и финансовые условия.",
         "assumed_keys":sorted(k for k in vals if vals[k] is not None)}

def evidence_checklist(g,scope):
    """Reuse the existing strict evidence requirement engine, bounded.
    Report the checklist, not an alternative strategic score.
    """
    import clinical_intelligence as ci
    from clinical_criterion_requirements import research_plan
    contract=ci._base(g["id"],scope["as_of"],{"studies":[]})
    available=0;limit=96;seen=set()
    # Candidate/regimen/comparator are retained, never combined into one effect.
    for study in g["clinical"]:
        for claim in study.get("scientific_projection",{}).get("claims",[]):
            source=claim.get("source",{})
            if not (claim.get("study")==study["nct"] and claim.get("population") and source.get("source_sha256") and ci._valid_source(source,scope["as_of"])):continue
            available+=1
            if len(contract["claims"])>=limit:continue
            c=ci._claim(g["id"],claim)
            if c["id"] not in seen:contract["claims"].append(c);seen.add(c["id"])
    for rec in g.get("publication_recovery",{}).get("contracts",[]):
        c=rec["contract"]
        if c.get("asset")!=g["id"] or not ci.validate_contract(c)["valid"]:continue
        for claim in c["claims"]:
            available+=1
            if len(contract["claims"])>=limit:continue
            if claim["id"] not in seen:contract["claims"].append(claim);seen.add(claim["id"])
    # The source-based calculations already exist separately. Check the exact
    # claims here; do not perform a second automatic cross-study inference.
    contract["evidence_validation"]=ci.validate_contract(contract,_building=True)
    plan=research_plan({"key":g["id"],"name":g["name"]},contract)
    rows=[]
    for c in plan["criteria"]:
        n=len(c["inputs"]); documented=n-len(c["missing_inputs"])
        rows.append({"key":c["key"],"label":c["label"],"documented_inputs":documented,"required_inputs":n,
                     "missing_inputs":c["missing_inputs"],"inputs":c["inputs"]})
    return {"status":"bounded_requirement_check","claims_checked":len(contract["claims"]),"eligible_claims":available,
            "projection_limit":limit,"criteria":rows,"tasks":[{k:t[k] for k in ("id","criterion","missing_input","endpoint","method","target_sources","public_query","acceptance")} for t in plan["tasks"]],
            "documented_inputs":sum(x["documented_inputs"] for x in rows),"required_inputs":sum(x["required_inputs"] for x in rows),
            "limit":"Строгий чек-лист типизированных утверждений из результатов и публикаций. Контекстные записи ГРЛС/патентов и отсутствие подтвержденных шкал не выдаются за закрытые входы. Полнота проверяемых утверждений не равна полезности."}

TOOL_GROUP={
 "clinical":"registry_and_primary_publication","safety":"registry_and_primary_publication","literature":"registry_and_primary_publication",
 "need":"russian_commercial_context","market":"russian_commercial_context","competition":"russian_commercial_context","funding":"russian_commercial_context","economics":"russian_commercial_context",
 "rights":"regulatory_and_patent_context","regulatory":"regulatory_and_patent_context","production":"regulatory_and_patent_context","novelty":"molecular_identity"}
def review(g,scope,deep=False):
    m=g["metrics_v1"];context=m["strategic_policy"]["context"]
    b=intervals(context)
    rows=m["rows"];status_by={r["key"]:r["status"] for r in rows}
    check=evidence_checklist(g,scope) if deep else None
    by={r["key"]:r for r in check["criteria"]} if check else {}
    weights={k:max(s["weights"][k] for s in m["strategic_policy"]["scenarios"]) for k in policy.KEYS}
    actions=[]
    for spec in catalogue():
        k=spec["key"];checked=by.get(k)
        missing=checked["missing_inputs"] if checked else [x["id"] for x in spec["required_inputs"]]
        actions.append({"metric":k,"label":policy.LABELS[k],"status":status_by[k],
            "required":len(spec["required_inputs"]),"remaining_inputs":missing,
            "utility_uncertainty_max_points":round(weights[k],3),
            "tool_group":TOOL_GROUP[k],"sources":spec["target_sources"],
            "review_next":spec["required_inputs"][0]["method"]})
    actions.sort(key=lambda x:(x["status"]!="unknown",-x["utility_uncertainty_max_points"],x["metric"]))
    return {"schema":"universal-decision-review/1","candidate_id":g["id"],"as_of":scope["as_of"],"scope_status":"research_only",
         "criteria_count":12,"covered_criteria":sum(r["status"]!="unknown" for r in rows),
         "strict_checklist":check,"utility_ranges":b,"review_tasks":actions,"measurements":measurements(g),
         "priority":"Сначала разобраться с остановкой программы." if g["stopped_all"] else "Следующая проверка: "+actions[0]["label"]+". "+actions[0]["review_next"],
         "limit":"Приоритет задания учитывает максимальный вклад отсутствующего критерия по исходным весам; это не вероятность успеха и не оценка привлекательности."}

def measurements(g):
    """Eligible quantitative observations, not clinical or commercial utilities."""
    out=[]
    for c in g["recovery"]["calculations"]:
        if c.get("scope")!="candidate" or c.get("status")!="calculated":continue
        if c["kind"]=="contrast":key="clinical";est=c["result"].get("estimates",{}).get("ratio")
        elif c["kind"]=="endpoint_proportion":key="clinical";est=c["result"].get("estimates",{}).get("proportion")
        elif c["kind"]=="safety_counts":key="safety";est=c["result"].get("estimates",{}).get("proportion")
        else:continue
        if not est:continue
        x=est.get("value");ci=est.get("ci")
        if type(x) not in (int,float) or not isinstance(ci,list) or len(ci)!=2 or not all(type(v) in (int,float) and math.isfinite(v) for v in [x,*ci]) or not ci[0]<=x<=ci[1]:continue
        out.append({"id":c["receipt_sha256"],"metric":key,"nct":c["nct"],"endpoint":c.get("endpoint"),"arm":c.get("arm"),"population":c.get("population"),
            "timeframe":c.get("timeframe"),"value":x,"interval":ci,"unit":est.get("metric","proportion"),"source":c["source"],
            "direction":"requires_operator_confirmation", "scope":c["scope"]})
    return out[:60]

def calibrated(g,bounds,curves):
    if not isinstance(curves,dict) or set(curves)-{"clinical","safety"}:raise ValueError("Calibration supported for source-bound clinical/safety observations")
    if not isinstance(bounds,dict):raise ValueError("Bounds object required")
    values=dict(bounds);receipts=[]
    available={x["id"]:x for x in measurements(g)}
    for k,c in curves.items():
        if not isinstance(c,dict) or set(c)!={"measurement_id","bad","good","orientation_confirmed"} or c["orientation_confirmed"] is not True:raise ValueError("Explicit clinical orientation and anchors required")
        x=available.get(c["measurement_id"])
        if not x or x["metric"]!=k:raise ValueError("Measurement does not belong to this candidate and criterion")
        bad,good=c["bad"],c["good"]
        if not all(type(v) in (int,float) and math.isfinite(v) and abs(v)<=1e9 for v in (bad,good)) or bad==good:raise ValueError("Distinct finite thresholds required")
        if x["unit"]=="proportion" and not (0<=bad<=1 and 0<=good<=1):raise ValueError("Proportion thresholds must be 0..1")
        if x["unit"] in ("HR","RR","OR") and min(bad,good)<=0:raise ValueError("Ratio anchors must be positive")
        def transform(v):return max(0.,min(100.,100*(v-bad)/(good-bad)))
        values[k]=sorted(transform(v) for v in x["interval"])
        receipts.append({"metric":k,"observation":x,"anchors":{"utility_0":bad,"utility_100":good},
                         "conditional_point":transform(x["value"]),"conditional_interval":values[k],
                         "method":"operator_declared_clipped_linear_value_function","validated_preference_scale":False})
    out=intervals(g["metrics_v1"]["strategic_policy"]["context"],values)
    out["calibrations"]=receipts
    return out


def validate(review_record,g,scope):
    if not review_record:return True # legacy stored dossier
    return (review_record.get("candidate_id")==g["id"] and review_record.get("as_of")==scope["as_of"] and
            len(review_record.get("review_tasks",[]))==12 and
            review_record.get("utility_ranges")==intervals(g["metrics_v1"]["strategic_policy"]["context"]))
