"""Evidence-first missing-data recovery and original strategic-metric ledger.

A gap is a task, not permission to invent a value. Exact-arm observations and
deterministic calculations precede optional local-model hypothesis proposals.
The original decision policy is reused with unknown utility scales intact.
"""
from pathlib import Path
from collections import Counter
import threading,os,json,re,math
from datetime import date
import clinical_statistics as cs
import decision_policy_v2 as policy
from decision_metric_coverage import REQUIREMENT
from universal_scope import digest
from universal_identity import lookup
from universal_molecular import lookup_chembl,calculate

METHODS={
 "clinical":"Extract exact-population endpoint, comparator, horizon and source; compute admissible effect/CI.",
 "safety":"Recover event counts, denominator and exposure window; compute within-arm risk intervals.",
 "literature":"Search exact NCT, DOI, PMID and molecule; distinguish linked references from primary reports.",
 "need":"Find dated Russian guidelines and eligible-line epidemiology.",
 "market":"Measure Russian eligible population, access and treated cohort; do not use incidence as TAM.",
 "rights":"Verify Russian/Eurasian rights, claims, territory and licence availability.",
 "production":"Obtain documented process, dosage form, site capacity, CMC and transfer rights.",
 "competition":"Match Russian comparators by indication, line, modality and cohort.",
 "funding":"Find actual budget/contract/payer evidence and dates.",
 "economics":"Use verified quantity, net course price, variable/fixed costs, investment and horizon.",
 "regulatory":"Verify product, indication, formulation and jurisdiction; foreign approval is not RU approval.",
 "novelty":"Compare dated identity, clinical indications, mechanism and structural analogues."
}
def numeric(v):
    try:
        if isinstance(v,bool):return None
        x=float(v);return x if math.isfinite(x) else None
    except (ValueError,TypeError):return None
def source_links(rows):
    return list(dict.fromkeys(r.get("url") or r.get("source_url") for r in rows if isinstance(r,dict) and isinstance(r.get("url") or r.get("source_url"),str)))[:30]
def recovery_calculations(g,limit=60):
    out=[];gaps=[];eligible=0
    for study in g["clinical"]:
        proj=study.get("scientific_projection") or {}
        for gap in proj.get("gap_codes",[]):gaps.append({"nct":study["nct"],"reason":gap})
        if proj.get("omitted"):gaps.append({"nct":study["nct"],"reason":"scientific_projection_bound","omitted":proj["omitted"]})
        for claim in proj.get("claims",[]):
            v=claim["value"];kind=claim["kind"];scope=claim["scope"]
            if kind not in ("endpoint_proportion","safety_counts","contrast"):continue
            if scope not in ("candidate","regimen","comparator"):continue
            if kind=="contrast":
                measure=re.sub(r"\s*\((HR|RR|OR)\)\s*$","",str(v.get("measure") or "").upper()).strip()
                metric="HR" if measure in ("HR","HAZARD RATIO") else "RR" if measure in ("RR","RISK RATIO","RELATIVE RISK") else "OR" if measure in ("OR","ODDS RATIO") else None
                if not metric or not v.get("interval_valid"):continue
                vals=[numeric(v.get(k)) for k in ("estimate","ci_low","ci_high","ci_pct")]
                if None in vals:continue
                eligible+=1
                if len(out)>=limit:continue
                # CI construction must be explicitly declared before reconstructing SE.
                result=cs.published_ratio(*vals[:3],metric=metric,ci_level=vals[3]/100,ci_method="reported")
                task="verify_published_ratio"
            else:
                n,t=v.get("events"),v.get("total")
                if type(n)is not int or type(t)is not int or not 0<=n<=t or t<=0:continue
                eligible+=1
                if len(out)>=limit:continue
                result=cs.binary_single(n,t)
                task="recover_observed_proportion_and_ci"
            if result.get("status")!="calculated":gaps.append({"nct":study["nct"],"reason":result.get("reason_codes",["calculation_abstained"])})
            rec={"task":task,"kind":kind,"scope":scope,"nct":study["nct"],"endpoint":v.get("endpoint"),"arm":v.get("arm"),
                "population":claim.get("population",[]),"timeframe":v.get("timeframe"),"source":claim["source"],
                "source_record_hash":study["source_hash"],"input":v,"result":result,"status":result.get("status","abstained")}
            rec["receipt_sha256"]=digest(rec);out.append(rec)
    return {"calculations":out,"eligible":eligible,"omitted_by_calculation_budget":max(0,eligible-len(out)),"gaps":gaps[:100],
       "rule":"No comparative effect, NNT, efficacy or causality from a single-arm proportion. Do not equate regimen and candidate scopes."}

def regulatory_context(g,cutoff):
    rows={}
    for name in [g["name"],*g.get("aliases",[])][:12]:
        for r in lookup(name,cutoff):
            if r["source"] in ("fda","ema"):
                rows[(r["source"],r["entity_id"])]=r
    return {"status":"exact_name_context" if rows else "no_exact_name_match","matched_records":len(rows),
       "by_source":dict(Counter(r["source"] for r in rows.values())),"rows":list(rows.values())[:30],
       "limit":"US/EU product archive labels only; not confirmation of current sale, Russian approval, same product or freedom to operate."}

def build_ledger(g,scope,recovery,regulatory,chem):
    calculations=recovery["calculations"]
    c=[r for r in calculations if r["kind"] in ("contrast","endpoint_proportion") and r["scope"]=="candidate" and r["status"]=="calculated"]
    sr=[r for r in calculations if r["kind"]=="safety_counts" and r["scope"]=="candidate" and r["status"]=="calculated"]
    regimens=[r for r in calculations if r["scope"]=="regimen"]
    papers=g.get("enrichment",{}).get("papers",{})
    linked=[p for p in papers.get("papers",[]) if p.get("matched_ncts")]
    guidelines=g["market"].get("guideline_mentions",[])
    prices=g["market"].get("retail_references",[])
    rows={k:{"key":k,"label":policy.LABELS[k],"status":"unknown","score":None,
       "required":REQUIREMENT[k],"next_action":METHODS[k],"evidence":[],"attempts":[]} for k in policy.KEYS}
    def setrow(k,status,value,evidence,attempt):
        rows[k].update(status=status,observation=value,evidence=evidence[:20])
        rows[k]["attempts"].append(attempt)
    setrow("clinical","observed" if c else "context" if g["signals"]["published_registry"] else "unknown",
       {"protocols":g["signals"]["trials"],"registry_results":g["signals"]["published_registry"],"candidate_calculations":len(c),"regimen_calculations":len(regimens)},
       [r["source"] for r in c] or g["sources"][:10],"registry_arm_binding_then_scientific_operator")
    setrow("safety","derived" if sr else "context" if any(r["kind"]=="safety_counts" for r in calculations) else "unknown",
       {"candidate_single_arm_calculations":len(sr),"other_scope_calculations":sum(r["kind"]=="safety_counts" and r["scope"]!="candidate" for r in calculations)},
       [r["source"] for r in sr],"single_arm_wilson_or_exact_CI; no causal claim")
    setrow("literature","context" if linked or g["publications"] or papers.get("papers") else "unknown",
       {"registry_bibliographic_links":len(g["publications"]),"linked_pubmed":len(linked),"search_status":papers.get("status","not_selected_for_network")},
       linked or g["publications"][:10],"registry_bibliography_and_bounded_PubMed_search")
    if guidelines:
        setrow("need","context",{"guideline_segments":guidelines},[{"url":g["market"]["clinical_segment_context"][0].get("url") or "https://cr.minzdrav.gov.ru/view-cr/12_4"}] if g["market"]["clinical_segment_context"] else [{"url":"https://cr.minzdrav.gov.ru/view-cr/12_4"}],"Russian_guideline_context_only")
    else:rows["need"]["attempts"].append("local_indication_context_checked")
    rows["market"]["attempts"].append("Russian_market_context_checked; no eligible population evidence")
    ru=g.get("russian_registry_context",{})
    ru_drugs=ru.get("drugs",{}).get("rows",[])
    ru_prices=ru.get("prices",{}).get("rows",[])
    if g["market"].get("clinical_segment_context"):
        setrow("competition","context",g["market"]["clinical_segment_context"],[{"url":"https://cr.minzdrav.gov.ru/view-cr/12_4"}],"local_reviewed_guideline_context")
    international=g.get("international_regulatory_context",{})
    publication=g.get("publication_recovery",{})
    industry=g.get("enrichment",{}).get("industry",{})
    for k,field in (("rights","rights"),("production","production")):
        v=industry.get(field,{})
        if v:
            setrow(k,"context",v.get("metrics",{}),v.get("sources",[]),"foreign_regulatory_context; Russian rights/site unverified")
        else:rows[k]["attempts"].append("local identity and source availability checked")
    if international.get("orange_patent_count"):
        setrow("rights","context",{"US_listing_rows":international["orange_patent_count"],"US_exclusivity_rows":international["orange_exclusivity_count"],"RF_FTO":None},international["orange_patents"],"local Orange Book product and patent table join; US leads only")
    if prices:setrow("economics","context",prices,prices,"dated retail price only; no net revenue")
    else:rows["economics"]["attempts"].append("prior dated price archive checked")
    if ru_prices:
        setrow("economics","context",{"registered_ceiling_price_records":ru["prices"]["count"],"snapshot_date":ru["snapshot_date"],"net_price":None,"limit":ru["limit"]},ru_prices,"GRLS official registered packaging price, not net price or sales")
    com=g.get("commercial_recovery",{})
    if com.get("procurement_leads"):
        setrow("funding","context",{"tender_ceiling_leads":len(com["procurement_leads"]),"executed_payment_verified":False},
               [{"url":p["url"],"title":"НМЦК "+p["number"],"date":p["date"]} for p in com["procurement_leads"]],"dated procurement lead; not verified payer budget")
    rows["funding"]["attempts"].append("no qualified payer/budget inputs")
    if com.get("physical_quantities"):
        rows["economics"]["attempts"].append("source-bound conditional physical course quantities; not commercial revenue")
    if com.get("reviewed_context"):
        rows["competition"]["attempts"].append("reviewed Russian product/indication artifacts attached separately")
    setrow("regulatory","context" if regulatory["matched_records"] else "unknown",
       {"matched_records":regulatory["matched_records"],"by_source":regulatory["by_source"]},regulatory["rows"],"exact local FDA/EMA label lookup; no RU decision")
    if ru_drugs:
        setrow("regulatory","context",{"russian_native_label_records":ru["drugs"]["count"],"snapshot_date":ru["snapshot_date"],"matched_records":regulatory["matched_records"],"indication_and_identity_verified":False},ru_drugs+regulatory["rows"],"GRLS national exact name context; check RУ, formulation and indication")
    if international.get("pmda_count"):
        rows["regulatory"]["attempts"].append("local PMDA selected review reports; not Russian registration")
        if rows["regulatory"]["status"]=="unknown":rows["regulatory"]["status"]="context"
        rows["regulatory"]["evidence"]+=international["pmda_review_rows"][:10]
        rows["regulatory"]["observation"]["PMDA_review_rows"]=international["pmda_count"]
    if publication.get("accepted_articles"):
        rows["literature"]["status"]="context"
        rows["literature"]["observation"]["verified_primary_articles"]=publication["accepted_articles"]
        rows["literature"]["observation"]["publication_calculations"]=publication["calculations"]
        rows["literature"]["attempts"].append("exact NCT and exact product primary-publication parser; no cohort or independence inference")
        rows["literature"]["evidence"] += [{"url":"https://pubmed.ncbi.nlm.nih.gov/"+pmid+"/","nct":c["nct"],"snapshot_sha256":c["snapshot_sha256"]} for c in publication["contracts"] for pmid in c["pmids"]]
    if chem.get("status")=="exact_name_context":
        setrow("novelty","context",{"structures":[{"chembl_id":x["chembl_id"],"inchi_key":x["inchi_key"]} for x in chem["records"]]},
            [{"url":x["source_url"]} for x in chem["records"]],"ChEMBL exact preferred-name context; no novelty/FTO claim")
    else:rows["novelty"]["attempts"].append("local identity and structure availability checked")
    context={"kind":g["kind"],"phase":" / ".join(g["phases"]),"stopped":bool(g["stopped_all"])}
    result=policy.evaluate({k:None for k in policy.KEYS},context)
    # Readiness is counted separately; never coerce evidence availability to favorable utility.
    counts=Counter(r["status"] for r in rows.values())
    return {"schema":"universal-metric-ledger/1","rows":[rows[k] for k in policy.KEYS],
       "evidence_coverage":dict(counts),"known_utility_count":0,"strategic_policy":result,
       "action":g["market"]["recommendation"],
       "status":"insufficient_verified_utility_scales",
       "limit":"12 исходных критериев и 8 профилей сохранены. Наличие источника не является благоприятным баллом. Для рейтинга нужны проверенные шкалы и входы."}

def recover(g,scope,*,deep=False,network=False):
    rec=recovery_calculations(g,limit=60 if deep else 12)
    reg=regulatory_context(g,scope["as_of"])
    chem={"status":"not_selected_for_network"}
    if deep and network and g["kind"]=="molecule":
        chem=lookup_chembl(g["name"],scope["as_of"])
        if chem.get("status")=="exact_name_context" and chem["records"][0].get("smiles"):
            chem["descriptors"]=calculate({"op":"describe","smiles":chem["records"][0]["smiles"]})
            got=(chem["descriptors"].get("result") or {}).get("molecule",{}).get("inchi_key")
            chem["structure_key_agreement"]=bool(got and got==chem["records"][0].get("inchi_key"))
    from universal_grls import query
    from universal_structure_index import lookup as local_structure
    g["russian_registry_context"]=query(g["name"],g.get("aliases",[]),scope["as_of"],limit=12)
    if chem.get("status")=="exact_name_context" and chem["records"]:
        chem["local_structure_match"]=local_structure(chem["records"][0]["chembl_id"],scope["as_of"])
    from universal_regulatory_context import context as foreign_context
    g["international_regulatory_context"]=foreign_context(g["name"],g.get("aliases",[]),scope["as_of"])
    if deep:
        from universal_publications import recover as primary
        g["publication_recovery"]=primary(g,scope,network=network)
    else:g["publication_recovery"]={"status":"not_selected_for_network","attempts":[],"contracts":[],"accepted_articles":0,"calculations":0}
    from universal_commercial_recovery import context as commercial_context
    g["commercial_recovery"]=commercial_context(g,scope)
    g["recovery"]=rec;g["regulatory_context"]=reg;g["molecular_context"]=chem
    g["metrics_v1"]=build_ledger(g,scope,rec,reg,chem)
    from universal_review import review
    g["decision_review"]=review(g,scope,deep=deep)
    return g

MODEL_LOCK=threading.RLock()
ALLOWED_METHODS={"search_source","verify_identity","calculate_if_inputs_found","compare_cohort","check_legal_document","check_manufacturing_evidence","check_market_inputs"}
def model_hypotheses(report):
    """Bounded local Qwen priority proposal. Outputs are never numerical facts."""
    import ask_runtime
    chosen=next((g for g in report["cards"] if g["id"] in report["shortlist"]),None)
    if not chosen:return {"status":"not_applicable"}
    gap_keys=[x["key"] for x in chosen["metrics_v1"]["rows"] if x["status"]=="unknown"]
    if not gap_keys:return {"status":"not_applicable"}
    runtime=Path(os.environ.get("RADAR_LOCAL_DIR",str(Path(__file__).parent.parent/"runtime/radar-local")))
    record={}
    @ask_runtime.tracked
    def invoke(record):
        return ask_runtime.infer(
            "You are a research planning tool. No invented measurements, forecasts, drug claims, dates, links or legal conclusions. Return ONLY compact JSON: {\"tasks\":[{\"metric\":\"allowed gap key\",\"method\":\"allowed method\"}]}. Choose at most three tasks, no extra fields.",
            json.dumps({"candidate":chosen["name"][:120],"condition":report["scope"]["condition"] or "multiple or study-specific",
                "available_observations":chosen["signals"],"gaps":gap_keys,"methods":sorted(ALLOWED_METHODS)},ensure_ascii=False),
            240,stage="universal_missing_evidence_priority",directory=runtime,script=Path(__file__).with_name("universal_model.mjs"),lock=MODEL_LOCK)
    try:raw=invoke(record)
    except (RuntimeError,OSError,ValueError,TypeError) as e:
        result={"status":"model_unavailable","reason":type(e).__name__,"candidate_id":chosen["id"],"runtime":record.get("runtime")}
        chosen["neural_recovery"]=result
        return result
    try:
        value=json.loads(raw)
        tasks=value["tasks"]
        if set(value)!={"tasks"} or not isinstance(tasks,list) or not 1<=len(tasks)<=3:raise ValueError("schema")
        if any(not isinstance(t,dict) or set(t)!={"metric","method"} or t["metric"] not in gap_keys or t["method"] not in ALLOWED_METHODS for t in tasks):raise ValueError("schema")
        tasks=list({t["metric"]:t for t in reversed(tasks)}.values())
        result={"status":"hypothesis_tasks","tasks":[dict(t,required_evidence=METHODS[t["metric"]]) for t in tasks],"candidate_id":chosen["id"],"runtime":record.get("runtime"),
            "limit":"Local neural model suggests which gap to investigate; no factual or numerical score admitted."}
    except (ValueError,TypeError,KeyError):
        result={"status":"model_output_not_admitted","runtime":record.get("runtime"),"candidate_id":chosen["id"],"reason":"no valid bounded research-task JSON"}
    chosen["neural_recovery"]=result
    return result
