"""Master research orchestrator: additive to legacy clinical and commercial engines."""
from collections import Counter
from pathlib import Path
import json,time,traceback,os
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from retrieval_coverage.transport import atomic_json
import portfolio_engine as pe
from universal_scope import validate_plan,digest
from universal_index import discover,index_status
from universal_national import national
from universal_warehouse import verify,receipt,stamp
from universal_recovery import recover,model_hypotheses

VERSION="universal-research/1"
LIMIT=2000
def validate(report):
 v=pe.validate(report);errors=list(v["errors"])
 from decision_policy_v2 import KEYS,PROFILES
 for g in report["cards"]:
  m=g.get("metrics_v1",{})
  if [r["key"] for r in m.get("rows",[])]!=list(KEYS):errors.append("metric_schema")
  if any(r["score"] is not None for r in m.get("rows",[])):errors.append("unqualified_score")
  publication=g.get("publication_recovery",{})
  for rec in publication.get("contracts",[]):
   from clinical_intelligence import validate_contract
   if rec.get("nct") not in {x["nct"] for x in g["protocols"]} or not validate_contract(rec["contract"]).get("valid"):errors.append("publication_contract_invalid")
  from universal_review import validate as review_validate
  if not review_validate(g.get("decision_review"),g,report["scope"]):errors.append("decision_review_invalid")
  commercial=g.get("commercial_recovery",{})
  if commercial and commercial.get("receipt_sha256")!=digest({k:x for k,x in commercial.items() if k!="receipt_sha256"}):errors.append("commercial_receipt_invalid")
  cycle=g.get("gap_cycle",{})
  if cycle and cycle.get("receipt_sha256")!=digest({k:x for k,x in cycle.items() if k!="receipt_sha256"}):errors.append("gap_cycle_receipt_invalid")
  p=m.get("strategic_policy",{})
  if len(p.get("scenarios",[]))!=len(PROFILES):errors.append("strategy_schema")
  for c in g.get("recovery",{}).get("calculations",[]):
   if c["receipt_sha256"]!=digest({k:x for k,x in c.items() if k!="receipt_sha256"}):errors.append("calculation_hash")
   if c["nct"] not in {x["nct"] for x in g["protocols"]}:errors.append("calculation_scope")
   if not c.get("source_record_hash") or not c.get("source",{}).get("source_sha256"):errors.append("calculation_provenance")
 n=report.get("national",{})
 if len({(e["source"],e["id"],e["type"],e["date"]) for e in n.get("events",[])})!=len(n.get("events",[])):errors.append("national_event_duplicate")
 if any(not report["scope"]["start"]<=e["date"]<=report["scope"]["end"] for e in n.get("events",[])):errors.append("national_event_date")
 a=report.get("asia_context",{})
 if any(x.get("source")!="ctgov_asia_context" or not x.get("archive_sha256") for x in a.get("records",[])):errors.append("asia_context_provenance")
 if any(x.get("source")=="ctgov_asia_context" for x in n.get("records",[])):errors.append("asia_context_mixed_into_native")
 return dict(v,valid=not errors,errors=sorted(set(errors)),metrics=12,strategies=8)

def run(plan,root,*,network=True,neural=True,progress=None,max_protocols=LIMIT,frozen_selection=None,offset=0):
 validate_plan(plan)
 root=Path(root);root.mkdir(mode=0o700,parents=True,exist_ok=True)
 if not 1<=max_protocols<=LIMIT:raise ValueError("Projection budget")
 start=time.monotonic();stages=[]
 def step(stage,detail=""):
  stages.append({"stage":stage,"time":stamp(),"detail":detail})
  atomic_json(root/"progress.json",{"status":"running","stage":stage,"detail":detail,"stages":stages,"seconds":round(time.monotonic()-start,1)})
  if progress:progress(stage,detail)
 atomic_json(root/"plan.json",plan)
 step("selection","Полный поиск в локальном индексе; клиническая проекция до "+str(max_protocols)+" протоколов.")
 if "US" in plan["registries"]:
  if frozen_selection:
   from universal_index import continuation
   d=continuation(plan,root/"retrieval",frozen_selection,offset,max_protocols)
  else:d=discover(plan,root/"retrieval",max_protocols=max_protocols)
 else:
  d={"scope":plan,"records":{},"events":[],"coverage":[],"warnings":[],"conflicts":[],"selection_counts":{"examined":0,"selected":0,"projected":0,"later_version_excluded":0}}
 counts=d["selection_counts"]
 step("clinical_projection",f"Отобрано {counts['selected']}, проекция {counts['projected']}")
 try:r=pe.project(d)
 finally:
  if hasattr(d["records"],"close"):d["records"].close()
 r["schema"]=VERSION;r["plan"]=plan;r["selection"]=counts
 r["created_at"]=stamp()
 r["limits"]+=d["warnings"]+["Восстановление исходов — проверяемые расчеты; оценка полезности, прогноз и допущение не смешиваются."]
 step("national","Отдельная проверка национальных экспортов")
 n=national(plan);r["national"]=n;r["source_coverage"]+=n["coverage"];r["limits"]+=n["limits"]
 r["national_export_records"]=n["records"]
 from universal_asia_links import select as asia_select
 r["asia_context"]=asia_select(plan)
 r["summary"]["asia_reference_context_protocols"]=r["asia_context"].get("counts",{}).get("ctgov_context_protocols",0)
 r["summary"]["asia_explicit_native_id_protocols"]=r["asia_context"].get("counts",{}).get("explicit_native_id_protocols",0)
 r["summary"]["national_metadata_records"]=len(n["records"])
 r["summary"]["national_metadata_events"]=len(n["events"])
 r["status"]="screening_complete_market_partial" if r["source_coverage"] and all(c["status"] in ("complete_snapshot_selection","complete_metadata_selection") for c in r["source_coverage"]) and not r["clinical_issues"] else "partial_evidence"
 # Local official FDA archive, never repeat a bulk network request for every report.
 if plan["as_of"]>=receipt("fda").get("captured_at","9999")[:10]:
  try:
   from portfolio_fda import apply
   p,m=verify("fda")
   m=dict(m,documentation="https://www.fda.gov/drugs/drug-approvals-and-databases/drugsfda-data-files",retrieved_at=m["captured_at"])
   try:m["last_modified"]=parsedate_to_datetime(m["last_modified"]).date().isoformat()
   except (TypeError,ValueError):m["last_modified"]=None
   apply(r,p.read_bytes(),m)
  except (ValueError,OSError,KeyError) as e:r["fda_context"]={"status":"unavailable","reason":type(e).__name__}
 else:r["fda_context"]={"status":"not_admitted_after_cutoff"}
 step("evidence_recovery","Сопоставление архивных доказательств, PubMed и отраслевых источников для приоритетных групп.")
 # Do not use newly captured regulatory/catalogue context for an earlier knowledge date.
 allow_network=network and plan["as_of"]>=receipt("ctgov_full").get("captured_at","9999")[:10]
 pe.enrich(r,archive=root.parent.parent/"archive",network=allow_network)
 step("calculations","Научные расчеты, 12 критериев, 8 сценариев; неизвестные значения остаются неизвестными.")
 chosen=set(r["shortlist"])
 # Every card gets deterministic evidence ledger. Live ChEMBL is bounded to shortlist.
 for i,g in enumerate(r["cards"]):
  recover(g,r["scope"],deep=g["id"] in chosen,network=allow_network and g["id"] in chosen)
  if (i+1)%100==0:step("calculations",f"Готово досье: {i+1}/{len(r['cards'])}")
 step("model_review","Локальный Qwen: проверяемые гипотезы о дальнейших действиях, не численные факты.")
 r["neural_recovery"]=model_hypotheses(r) if neural else {"status":"disabled"}
 step("gap_cycle","Исполнение выбранных задач восполнения существующими инструментами.")
 from universal_gap_cycle import execute
 target=next((g for g in r["cards"] if g["id"] in chosen),None)
 r["gap_cycle"]=execute(target,r["scope"],r["neural_recovery"],network=allow_network) if target else {"status":"not_applicable"}
 r["summary"]["recovered_calculations"]=sum(sum(c["status"]=="calculated" for c in g["recovery"]["calculations"]) for g in r["cards"])
 r["summary"]["primary_articles_recovered"]=sum(g.get("publication_recovery",{}).get("accepted_articles",0) for g in r["cards"])
 r["summary"]["publication_calculations"]=sum(g.get("publication_recovery",{}).get("calculations",0) for g in r["cards"])
 r["summary"]["pmda_review_context_groups"]=sum(g.get("international_regulatory_context",{}).get("pmda_count",0)>0 for g in r["cards"])
 r["summary"]["orange_patent_context_groups"]=sum(g.get("international_regulatory_context",{}).get("orange_patent_count",0)>0 for g in r["cards"])
 r["summary"]["reviewed_commercial_context_groups"]=sum(bool(g.get("commercial_recovery",{}).get("reviewed_context")) for g in r["cards"])
 r["summary"]["price_benchmark_groups"]=sum(bool(g.get("commercial_recovery",{}).get("price_benchmarks")) for g in r["cards"])
 r["summary"]["procurement_lead_groups"]=sum(bool(g.get("commercial_recovery",{}).get("procurement_leads")) for g in r["cards"])
 r["summary"]["strict_requirement_check_groups"]=sum(bool(g.get("decision_review",{}).get("strict_checklist")) for g in r["cards"])
 r["summary"]["metric_evidence_status"]=dict(Counter(x["status"] for g in r["cards"] for x in g["metrics_v1"]["rows"]))
 r["summary"]["deep_candidates"]=sum("enrichment" in g for g in r["cards"])
 r["summary"]["strategy_utility_known"]=sum(g["metrics_v1"]["known_utility_count"] for g in r["cards"])
 r["summary"]["russian_registration_context_groups"]=sum(g.get("russian_registry_context",{}).get("drugs",{}).get("count",0)>0 for g in r["cards"])
 r["summary"]["russian_price_context_groups"]=sum(g.get("russian_registry_context",{}).get("prices",{}).get("count",0)>0 for g in r["cards"])
 from universal_forecast import activity
 r["activity_forecast"]=activity(plan,root/"retrieval"/"selection.json")
 r["summary"]["validated_structures"]=sum(g.get("molecular_context",{}).get("structure_key_agreement") is True for g in r["cards"])
 r["execution"]={"mode":"local_warehouse","clinical_projection_limit":max_protocols,"network_enrichment":allow_network,
   "deep_candidate_limit":len(chosen),"no_model_fabricated_metrics":True,"version":VERSION,
   "modules":["semantic_query","universal_scope","universal_index","universal_identity","portfolio_engine","clinical_registry_results","clinical_statistics","decision_policy_v2","decision_papers","decision_industry","universal_molecular"]}
 step("validation","Проверка учета, привязки расчетов, дат, 12 критериев и 8 сценариев.")
 r["validation"]=validate(r)
 if not r["validation"]["valid"]:raise ValueError("Validation: "+str(r["validation"]["errors"]))
 r["execution"]["seconds"]=round(time.monotonic()-start,2)
 r["execution"]["stages"]=stages
 atomic_json(root/"report.json",r)
 atomic_json(root/"progress.json",{"status":"complete","stage":"ready","detail":"Отчет сохранен; ограничения источников и шкал сохранены.","seconds":r["execution"]["seconds"],"report_sha256":digest(r)})
 return r

if __name__=="__main__":
 import argparse
 from universal_scope import compile_plan
 p=argparse.ArgumentParser();p.add_argument("query");p.add_argument("root");p.add_argument("--offline",action="store_true");p.add_argument("--no-model",action="store_true");p.add_argument("--limit",type=int,default=LIMIT)
 a=p.parse_args()
 plan=compile_plan(a.query,use_model=False)
 if plan["status"]!="admitted":print(json.dumps(plan["issues"],ensure_ascii=False));raise SystemExit(2)
 r=run(plan,a.root,network=not a.offline,neural=not a.no_model,max_protocols=a.limit,progress=lambda s,d:print(s,d,flush=True))
 print(json.dumps({"summary":r["summary"],"validation":r["validation"],"seconds":r["execution"]["seconds"],"neural":r["neural_recovery"]["status"]},ensure_ascii=False),flush=True)
