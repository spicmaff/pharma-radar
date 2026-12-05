"""Additive candidate admission and disease-specific commercial context.
The old portfolio workflow is retained. The new path never borrows a different
disease's incidence, a comparator's mechanism, or a foreign regulatory decision.
"""
from functools import lru_cache
import re, json
from collections import Counter
import portfolio_market
import semantic_candidate_scope as sc
import query_indications as qi
from universal_scope import digest

@lru_cache(maxsize=16384)
def identity(name,kind,cutoff):
    from universal_identity import resolve
    return resolve(name,kind,cutoff)

def candidate_check(scope,i,kind,ai,pr,pos,source):
    from universal_index import product_match
    if not product_match(i,scope.get("product_labels",{})):
        return False,[{"kind":"product","passed":False,"reason":"own_named_intervention_not_matched"}]
    predicates=[(k,v) for k,field in (("mechanism","mechanisms"),("pharmacological_class","classes"),("target","targets")) for v in scope.get(field,[])]
    specific=scope.get("specific_modalities",[])
    # Broad cellular requests already use the native type/classification screen.
    if specific and not (specific==["cell"] and kind=="cell"):predicates.append(("modality",specific))
    if not predicates:return True,[]
    names=[v for v in [i.get("name"),*(i.get("otherNames") or [])] if isinstance(v,str) and v]
    description=i.get("description") or ""
    if not isinstance(description,str):description=""
    own={qi.norm(v) for v in names}
    other=[a.get("name","") for a in ai.get("interventions",[]) if qi.norm(a.get("name","")) not in own]
    contaminated=any(len(v)>3 and re.search(r"(?<!\w)"+re.escape(v)+r"(?!\w)",description,re.I) for v in other)
    if contaminated:description=""
    source_path=f"protocolSection.armsInterventionsModule.interventions[{pos}]"
    view={"source_intervention":i,"names":names,"description":description,"source_path":source_path,
          "source_record_sha256":source["record_sha256"],"view":{"interventions":names,"title":description,
          "nct":pr["nct"],"url":pr["url"],"source":"ClinicalTrials.gov","date":pr["updated"],
          "source_snapshot_sha256":source["record_sha256"],"source_version":pr["updated"]}}
    checks=[]
    for pred,value in predicates:
        if pred=="modality" and "cell" in value and kind=="cell":
            passed,evidence=True,{"basis":"existing_native_cell_classifier"}
        else:
            passed,evidence=sc._positive(view,pred,value)
        checks.append({"kind":pred,"value":value,"passed":bool(passed),"evidence":evidence,"description_held":contaminated})
    return all(x["passed"] for x in checks),checks

def market_context(condition):
    if condition=="Prostate Cancer":
        return portfolio_market.context()
    return {"incidence":None,"share":None,"segments":[],"guideline":None,"guideline_text":None,
       "source_status":"indication_specific_context_not_captured","gaps":portfolio_market.SOURCE_GAPS,
       "limitations":["Нет независимо проверенной российской эпидемиологии и доступной когорты по этому показанию.",
       "Контекст другого заболевания не переносится. Для рыночного расчета нужны локальные данные."]}

def market_evaluate(g,scope):
    if scope["condition"]=="Prostate Cancer":return portfolio_market.evaluate(g,scope["as_of"])
    signals=g["signals"]
    if g["stopped_all"]:action="Проверить причины прекращения программы и актуальные действия спонсора."
    elif signals["candidate_ci"]:action="Сопоставить клинический результат с конкретным показанием, исходом, рисками и российским стандартом."
    elif signals["regimen_ci"]:action="Разделить доказательства режима и вклада препарата. Найти первичные публикации."
    elif signals["published_registry"]:action="Изучить численные результаты и безопасность на уровне групп."
    else:action="Мониторинг программы. Первичные результаты и доступность на рынке не установлены."
    return {"readiness":[{"criterion":k,"status":"gap","basis":b} for k,b in [
        ("Российская популяция","Нет проверенной когорты."),("Конкуренты","Нужны действующие рекомендации по конкретному показанию."),
        ("Экономика","Нет исходных данных нетто-цены и доступности."),("Права","Нужна проверка FTO и территории.")]],
        "retail_references":portfolio_market.reused_price_context(g["name"],scope["as_of"]),
        "clinical_segment_context":[],"guideline_mentions":[],
        "clinical":{"status":"documented" if g["clinical"] else "unknown","basis":"Раздельные исходы и когорты протоколов."},
        "competition":{"status":"unknown"},"market":{"status":"unknown","eligible_patients":None,"net_course_price_rub":None,"revenue_rub":None},
        "rights":{"status":"unknown","rf_fto":None,"license_available":None},"cmc":{"status":"research_required"},
        "funding":{"status":"unknown"},"recommendation":action,"overall_score":None,"decision_status":"research_priority_only",
        "next_steps":[x["label"] for x in portfolio_market.SOURCE_GAPS]}

def clinical_claims(study,name):
    """Call existing arm-aware scientific result projection; preserve typed evidence."""
    from clinical_registry_results import project
    r=project(study,name)
    claims=r.get("claims",[])
    # Summaries first; granular AE tables retained in immutable source ZIP.
    priority=lambda c:(c["kind"] not in ("contrast","endpoint_proportion"),c.get("value",{}).get("endpoint_type")!="PRIMARY",
                         c["kind"]=="safety_counts" and c.get("value",{}).get("endpoint") not in ("serious_adverse_event","deaths","other_adverse_event"))
    ordered=sorted(claims,key=priority)
    limit=80
    return {"claims":ordered[:limit],"claim_total":len(claims),"omitted":max(0,len(claims)-limit),"gap_codes":r.get("gap_codes",[]),
            "method":"clinical_registry_results.project"}
