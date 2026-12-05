"""Bounded second-pass evidence acquisition; proposals are executed, not facts.

The model selects from allowed gap keys; only whitelisted existing tools run.
A failure to close a criterion is a recorded result, never a favorable score.
"""
from collections import Counter
from copy import deepcopy
from universal_scope import digest
from universal_review import TOOL_GROUP,review

def execute(g,scope,proposal,*,network=False):
    from universal_recovery import recovery_calculations,build_ledger,regulatory_context
    from universal_commercial_recovery import context as commercial
    from universal_grls import query
    from universal_regulatory_context import context as international
    from universal_molecular import lookup_chembl,calculate
    from universal_structure_index import lookup
    from universal_publications import recover as primary
    before=deepcopy(g["metrics_v1"]["evidence_coverage"])
    before_inputs=(g.get("decision_review",{}).get("strict_checklist") or {}).get("documented_inputs")
    valid_keys={r["key"] for r in g["metrics_v1"]["rows"] if r["status"]=="unknown"}
    keys=[x["metric"] for x in proposal.get("tasks",[]) if x.get("metric") in valid_keys]
    basis="model_selected" if keys else "deterministic_gap_priority"
    if not keys:keys=[x["metric"] for x in g["decision_review"]["review_tasks"] if x["metric"] in valid_keys][:3]
    groups={}
    for k in keys[:3]:groups.setdefault(TOOL_GROUP[k],[]).append(k)
    actions=[]
    for group,metrics in groups.items():
        rec={"tool_group":group,"metrics":metrics,"status":"executed","new_verified_utility":False}
        try:
            if group=="registry_and_primary_publication":
                old=g["recovery"];new=recovery_calculations(g,limit=120)
                if len(new["calculations"])>=len(old["calculations"]):g["recovery"]=new
                prev=g.get("publication_recovery",{})
                if not prev.get("accepted_articles") and network:
                    result=primary(g,scope,network=True)
                    if result.get("accepted_articles",0)>0:g["publication_recovery"]=result
                    else:rec["publication_attempt"]=result["attempts"]
                rec["details"]={"registry_calculations_before":len(old["calculations"]),"registry_calculations_after":len(g["recovery"]["calculations"]),
                                "primary_articles":g.get("publication_recovery",{}).get("accepted_articles",0)}
            elif group=="russian_commercial_context":
                old=g.get("russian_registry_context",{})
                newer=query(g["name"],g.get("aliases",[]),scope["as_of"],limit=40)
                if newer.get("status")=="native_name_context":g["russian_registry_context"]=newer
                g["commercial_recovery"]=commercial(g,scope)
                rec["details"]={"price_rows_before":len(old.get("prices",{}).get("rows",[])),"price_rows_after":len(g["russian_registry_context"].get("prices",{}).get("rows",[])),
                                "procurement_leads":len(g["commercial_recovery"]["procurement_leads"]),"physical_quantities":len(g["commercial_recovery"]["physical_quantities"]),
                                "eligible_RU_population":None,"net_price":None}
            elif group=="regulatory_and_patent_context":
                g["international_regulatory_context"]=international(g["name"],g.get("aliases",[]),scope["as_of"])
                g["regulatory_context"]=regulatory_context(g,scope["as_of"])
                f=g["international_regulatory_context"]
                rec["details"]={"PMDA_rows":f["pmda_count"],"US_patent_rows":f["orange_patent_count"],"RF_FTO":None}
            elif group=="molecular_identity":
                chem=g["molecular_context"]
                if network and g["kind"]=="molecule" and chem.get("status")!="exact_name_context":
                    candidate=lookup_chembl(g["name"],scope["as_of"])
                    if candidate.get("status")=="exact_name_context":
                        entry=candidate["records"][0]
                        if entry.get("smiles"):
                            candidate["descriptors"]=calculate({"op":"describe","smiles":entry["smiles"]})
                            actual=(candidate["descriptors"].get("result") or {}).get("molecule",{}).get("inchi_key")
                            candidate["structure_key_agreement"]=bool(actual and actual==entry.get("inchi_key"))
                        candidate["local_structure_match"]=lookup(entry["chembl_id"],scope["as_of"])
                        g["molecular_context"]=candidate
                    else:rec["attempt_status"]=candidate.get("status")
                rec["details"]={"status":g["molecular_context"].get("status"),"structure_key_agreement":g["molecular_context"].get("structure_key_agreement")}
            else:raise ValueError("No tool for gap")
        except (ValueError,TypeError,KeyError,OSError,RuntimeError) as e:
            rec.update(status="tool_failed",error=type(e).__name__+": "+str(e)[:160])
        actions.append(rec)
    g["metrics_v1"]=build_ledger(g,scope,g["recovery"],g["regulatory_context"],g["molecular_context"])
    g["decision_review"]=review(g,scope,deep=True)
    after_inputs=g["decision_review"]["strict_checklist"]["documented_inputs"]
    for rec in actions:
        rec["remaining_criteria"]=[r["key"] for r in g["metrics_v1"]["rows"] if r["key"] in rec["metrics"] and r["score"] is None]
        rec["status"]="executed_remaining_unknown" if rec["status"]=="executed" and rec["remaining_criteria"] else rec["status"]
    result={"schema":"universal-gap-cycle/1","candidate_id":g["id"],"basis":basis,"actions":actions,"criteria_before":before,
            "criteria_after":g["metrics_v1"]["evidence_coverage"],"strict_inputs_before":before_inputs,"strict_inputs_after":after_inputs,
            "closed_utility_metrics":0,"limit":"Второй проход по существующим инструментам. Нет источника — нет факта; численные сценарии рассчитываются отдельно."}
    result["receipt_sha256"]=digest(result)
    g["gap_cycle"]=result
    return result
