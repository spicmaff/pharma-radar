"""Observe actual Python computation in an explicitly isolated product process.

Module presence and imports do not count as tool usage.  This observer records
calls/returns made during a query, with output hashes, and distinguishes that
evidence from network activity or clinical validity.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import re
import sys
import threading
import time

SCHEMA="integration-runtime-usage/1"
PREFIXES={
 "compiler":("semantic_query",),
 "semantic_scope":("semantic_candidate_scope","semantic_source_verification","semantic_enforcement","semantic_predicates"),
 "model_bridge":("semantic_models",),
 "retrieval":("retrieval_coverage.",),
 "normalization":("biomedical_normalization.",),
 "clinical":("clinical_intelligence","clinical_registry_results","clinical_statistics","clinical_criterion_requirements"),
 "commercial":("commercial_intelligence","commercial_methods","commercial_portfolio","commercial_bridge","commercial_context"),
 "orchestra":("pharma_orchestra.",),
 "integration_dispatch":("science_runtime","normalization_runtime","integration_research","native_research","publication_evidence_runtime","publication_reported_observations","company_research_profile","source_company_kb","regulatory_admission","source_snapshot_store"),
 "decision":("decision_hub","decision_policy","decision_depth","decision_quantitative","decision_econ","integrated_decision","scientific_pipeline","unified_decision"),
}

def digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def family_for(module):
    for family,prefixes in PREFIXES.items():
        if any(module==p or module.startswith(p if p.endswith(".") else p+".") for p in prefixes):
            return family
    return None

class ExecutionObserver:
    def __init__(self,product_root,max_functions=3000):
        self.root=Path(product_root).resolve()
        self.rows={}
        self.pending={}
        self.lock=threading.RLock()
        self.max_functions=max_functions
        self.dropped=0
        self.started_at=None
        self.finished_at=None
        self.previous=None
        self.previous_thread=None
        # A profiler sees every Python event. Cache both matching and unrelated
        # modules; path validation depends on a code object's immutable filename.
        self.module_families={}
        self.code_locations={}
    def _profile(self,frame,event,arg):
        if event not in {"call","return"}:return
        module=frame.f_globals.get("__name__","")
        if module not in self.module_families:
            self.module_families[module]=family_for(module)
        family=self.module_families[module]
        if not family:return
        code=frame.f_code
        # Class bodies have no CO_NEWLOCALS; defining a tool class is not invoking it.
        if not (code.co_flags & 0x02):return
        name=code.co_name
        if name.startswith("_") or name in {"<module>","<listcomp>","<dictcomp>","<genexpr>","<setcomp>"}:return
        if code not in self.code_locations:
            path=Path(code.co_filename)
            try: rel=str(path.resolve().relative_to(self.root))
            except (ValueError,OSError):self.code_locations[code]=None
            else:self.code_locations[code]=(path,rel)
        location=self.code_locations[code]
        if location is None:return
        path,rel=location
        key=f"{module}.{name}@{code.co_firstlineno}"
        thread=threading.get_ident()
        with self.lock:
            if key not in self.rows:
                if len(self.rows)>=self.max_functions:self.dropped+=1;return
                try:code_sha=sha256(path.read_bytes()).hexdigest()
                except OSError:code_sha=None
                self.rows[key]={"family":family,"module":module,"function":name,"line":frame.f_code.co_firstlineno,
                    "source_file":rel,"source_sha256":code_sha,"calls":0,"returns":0,"elapsed_inclusive_seconds":0.0,
                    "observed_schemas":[],"observed_statuses":[],"output_hashes":[],"output_hashes_truncated":False}
            row=self.rows[key]
            token=(thread,id(frame))
            if event=="call":
                row["calls"]+=1
                self.pending[token]=time.perf_counter()
            else:
                row["returns"]+=1
                start=self.pending.pop(token,None)
                if start is not None:row["elapsed_inclusive_seconds"]+=max(0,time.perf_counter()-start)
                if isinstance(arg,(dict,list)):
                    try:
                        # Bound serialization cost, especially for full source catalogs.
                        if isinstance(arg,dict):
                            small={k:v for k,v in arg.items() if k in {"schema","status","state","executed","reason","version","method","hash"}}
                            if isinstance(arg.get("schema"),str) and arg["schema"] not in row["observed_schemas"]:
                                row["observed_schemas"].append(arg["schema"])
                            for k in ("status","state"):
                                if isinstance(arg.get(k),str) and arg[k] not in row["observed_statuses"]:row["observed_statuses"].append(arg[k])
                            proof={"type":"dict","keys":sorted(str(k) for k in arg),"declared":small}
                        else:proof={"type":"list","length":len(arg)}
                        h=digest(proof)
                        if h not in row["output_hashes"]:
                            if len(row["output_hashes"])<12:row["output_hashes"].append(h)
                            else:row["output_hashes_truncated"]=True
                    except (ValueError,TypeError,OverflowError):pass
    def __enter__(self):
        self.started_at=datetime.now(timezone.utc).isoformat()
        self.previous=sys.getprofile()
        self.previous_thread=threading.getprofile()
        if self.previous or self.previous_thread:raise RuntimeError("an existing profiler is active; use a fresh isolated process")
        threading.setprofile(self._profile)
        sys.setprofile(self._profile)
        return self
    def __exit__(self,exc_type,exc,tb):
        sys.setprofile(self.previous)
        threading.setprofile(self.previous_thread)
        self.finished_at=datetime.now(timezone.utc).isoformat()
        return False
    def report(self,required_families=()):
        with self.lock:
            rows=[dict(v,elapsed_inclusive_seconds=round(v["elapsed_inclusive_seconds"],6)) for v in self.rows.values()]
        rows.sort(key=lambda r:(r["family"],r["module"],r["line"]))
        families={}
        for family in PREFIXES:
            subset=[r for r in rows if r["family"]==family]
            families[family]={"observed":any(r["calls"]>0 and r["returns"]>0 for r in subset),
                "calls":sum(r["calls"] for r in subset),"functions":len(subset),
                "returned_functions":sum(r["returns"]>0 for r in subset)}
        missing=[f for f in required_families if not families.get(f,{}).get("observed")]
        return {"schema":SCHEMA,"started_at":self.started_at,"finished_at":self.finished_at,
            "families":families,"functions":rows,"required_families":list(required_families),"missing":missing,
            "dropped_functions":self.dropped,"valid":not missing and not self.dropped,
            "measurement":"Python function entry/return in the actual query process; no module import or registration counts as execution.",
            "limitations":["Calls may legitimately return unavailable, unknown or cached; inspect output status and stored scientific evidence.",
                "Inclusive function durations overlap and must not be summed as CPU/GPU time.",
                "Network requests, model tokens and medical correctness are not inferred from Python call counts.",
                "Hashes describe returned result shape/declared status; the separately captured raw artifacts contain scientific values."]}

def walk(value,path=""):
    yield path,value
    if isinstance(value,dict):
        for k,v in value.items():yield from walk(v,path+"/"+str(k).replace("~","~0").replace("/","~1"))
    elif isinstance(value,list):
        for i,v in enumerate(value):yield from walk(v,path+"/"+str(i))

def model_observations(value,path="",cached=False):
    """Retain raw accounting levels; aggregate receipts are never new calls."""
    if isinstance(value,dict):
        cached=cached or value.get("cached") is True or value.get("delivery")=="disk_cache" or value.get("status")=="cached" or value.get("invocation")=="cached_prior"
        if value.get("invocation_model_calls")==0:cached=True
        if "input_tokens" in value or "output_tokens" in value:
            level=value.get("measurement_level","legacy_unscoped_receipt")
            aggregate=level in {"run_aggregate","query_budget_aggregate"}
            not_executed=value.get("inference_performed") is False and value.get("reply_received") is False
            yield {"pointer":path,**{k:value.get(k) for k in
                ("stage","status","loaded_model","model","input_tokens","output_tokens","elapsed_ms","artifact_hash",
                 "measurement_id","accounting","backend_identity","invocation","inference_performed","reply_received")},
                "measurement_level":level,"aggregate":aggregate,"counted":not aggregate,
                "cached":cached,"current_input_tokens":None if aggregate else 0 if cached or not_executed else value.get("input_tokens"),
                "current_output_tokens":None if aggregate else 0 if cached or not_executed else value.get("output_tokens")}
        for key,row in value.items():
            yield from model_observations(row,path+"/"+str(key).replace("~","~0").replace("/","~1"),cached)
    elif isinstance(value,list):
        for i,row in enumerate(value):yield from model_observations(row,path+"/"+str(i),cached)

def measured_calls(observations):
    """Deduplicate declared call IDs; missing/conflicting measurements stay unknown."""
    rows=[];by_id={};errors=[]
    for row in observations:
        if row.get("aggregate"):
            rows.append(row);continue
        if row.get("measurement_level")=="model_call":
            mid=row.get("measurement_id")
            if not isinstance(mid,str) or not mid:
                errors.append("model_call receipt lacks measurement_id")
                row=dict(row,counted=False,measurement_error="missing_measurement_id");rows.append(row);continue
            if mid in by_id:
                previous=by_id[mid]
                fields=("input_tokens","output_tokens")
                if any(previous.get(k)!=row.get(k) for k in fields):
                    errors.append("conflicting duplicate model_call measurement "+mid)
                # A current observation supersedes its retained cached copy.
                if previous.get("cached") and not row.get("cached"):
                    previous.update(counted=False,duplicate_of=row["pointer"])
                    by_id[mid]=row;rows.append(row)
                else:rows.append(dict(row,counted=False,duplicate_of=previous["pointer"]))
                continue
            by_id[mid]=row
        rows.append(row)
    return rows,errors

def _full_hash(value):
    return isinstance(value,str) and re.fullmatch(r"[a-fA-F0-9]{64}",value) is not None

def publication_checks(card):
    """Reparse original bytes through the source verifier and cross-check document identity."""
    envelope=card.get("publication_evidence")
    claims=[c for c in (card.get("clinical_intelligence") or {}).get("claims",[])
            if isinstance(c,dict) and (c.get("publication_binding") or (c.get("source") or {}).get("source_type")=="primary_publication")]
    if not envelope and not claims:return None,[]
    errors=[]
    if not isinstance(envelope,dict) or envelope.get("schema")!="card-primary-publication-evidence/1":
        return {"source_bytes_replayed":False},["publication claims lack typed source envelope"]
    accepted={str(a.get("pmid")):a for a in envelope.get("accepted",[]) if isinstance(a,dict)}
    for claim in claims:
        binding=claim.get("publication_binding") or {};source=claim.get("source") or {}
        pmid=str(binding.get("pmid") or "")
        if not re.fullmatch(r"[0-9]+",pmid) or claim.get("study")!="PMID:"+pmid:
            errors.append("publication document identity changed or relabelled as trial")
        article=accepted.get(pmid,{})
        if binding.get("schema")!="publication-claim-binding/1":
            errors.append("publication claim binding schema mismatch")
        for field in ("article_sha256","snapshot_sha256"):
            if not _full_hash(binding.get(field)) or binding.get(field)!=article.get(field):
                errors.append("publication claim/source hash binding mismatch: "+field)
        if source.get("source_sha256")!=binding.get("snapshot_sha256") or source.get("normalized_sha256")!=binding.get("article_sha256"):
            errors.append("publication claim primary/parsed source hashes differ")
        if not _full_hash(source.get("extraction_sha256")) or not source.get("locator") or not source.get("extraction"):
            errors.append("publication claim lacks literal extraction binding")
        if binding.get("interpretation_hash")!=envelope.get("interpretation_hash"):
            errors.append("publication claim interpretation binding differs")
    try:
        from publication_evidence_runtime import verify_attached
        replay=verify_attached(card)
    except (ImportError,ValueError,TypeError,KeyError) as error:
        replay={"valid":False,"errors":[type(error).__name__],"source_bytes_replayed":False}
    if not replay.get("valid") or not replay.get("source_bytes_replayed"):
        errors.append("publication original-byte reconstruction failed")
    return replay,errors

def candidate_scope_errors(semantic,card):
    """Check declared per-candidate predicate coverage, without trusting imports."""
    if semantic.get("status")!="admitted":return []
    proof=card.get("semantic_candidate_scope");errors=[]
    if not isinstance(proof,dict):return ["candidate scope proof absent"]
    if proof.get("schema")!="semantic-candidate-scope/1":errors.append("candidate scope schema mismatch")
    if proof.get("interpretation_hash")!=semantic.get("interpretation_hash"):
        errors.append("candidate scope interpretation binding mismatch")
    if proof.get("status")!="verified":errors.append("unverified candidate admitted to dossier")
    for flag in ("trial_topic_transferred_to_candidate","identity_assertion","clinical_claim_admission","effect_transfer_allowed"):
        if proof.get(flag) is not False:errors.append("candidate scope overclaims "+flag)
    retrieval=semantic.get("retrieval",{})
    expected=[(kind,value,"include") for kind,field in
        (("product","products"),("mechanism","mechanisms"),("pharmacological_class","classes"),("target","targets"))
        for value in retrieval.get(field,[])]
    if retrieval.get("product_logic")=="any" and retrieval.get("products"):
        expected=[x for x in expected if x[0]!="product"]+[("product_any",retrieval["products"],"include")]
    if retrieval.get("modalities"):
        # Independent declared subtype contract, not a call into the producer's filter.
        parents={"car_t":"cell","car_nk":"cell","til":"cell","adc":"antibody","bispecific_antibody":"antibody"}
        values=list(dict.fromkeys(retrieval["modalities"]))
        specific=[v for v in values if not any(parents.get(other)==v for other in values)]
        expected.append(("modality",specific,"include"))
    expected.extend((q.get("kind"),q.get("value"),q.get("polarity")) for q in retrieval.get("clinical_qualifiers",[])
                    if isinstance(q,dict) and q.get("kind") in {"cell_origin","therapy_setting"})
    expected.extend((e.get("kind"),e.get("value"),"exclude") for e in retrieval.get("exclusions",[])
        if isinstance(e,dict) and e.get("kind") in {"product","mechanism","pharmacological_class","modality"})
    def signature(kind,value,polarity):
        return json.dumps([kind,value,polarity],sort_keys=True,ensure_ascii=False,allow_nan=False)
    required={signature(*predicate) for predicate in expected}
    checks=proof.get("checks")
    if not isinstance(checks,list):return errors+["candidate scope checks must be a list"]
    views={}
    for check in checks:
        if not isinstance(check,dict):errors.append("invalid candidate scope check");continue
        if check.get("passed") is not True or check.get("status")!="verified":
            errors.append("candidate predicate not verified")
        if not check.get("source_path") or check.get("index") is None or not check.get("evidence"):
            errors.append("candidate predicate lacks linked source evidence")
        view=signature("source",check.get("index"),check.get("source_path"))
        views.setdefault(view,[]).append(signature(check.get("kind"),check.get("value"),check.get("polarity")))
    count=proof.get("source_views")
    if not isinstance(count,int) or isinstance(count,bool) or count<0:
        errors.append("candidate source view count invalid")
    if required:
        if not views or count!=len(views):errors.append("candidate source views missing or inconsistent")
        if any(set(actual)!=required or len(actual)!=len(required) for actual in views.values()):
            errors.append("candidate predicate coverage incomplete or duplicated")
    elif checks or count!=0:
        errors.append("unrequested candidate predicates cannot restrict the result")
    return errors

def regulatory_projection_checks(card,question):
    """Check display facts against admitted original-event proof, without I/O."""
    envelope=card.get("regulatory_evidence")
    if envelope is None:return []
    errors=[]
    if not isinstance(envelope,dict) or envelope.get("schema")!="card-regulatory-evidence/1":
        return ["regulatory projection schema mismatch"]
    for flag in ("clinical_effect_inferred","manufacturing_equivalence","rights_inferred","historical_web_version_established"):
        if envelope.get(flag) is not False:errors.append("regulatory projection overclaims "+flag)
    originals={x.get("event_id"):x for x in question.get("items",[]) if isinstance(x,dict) and x.get("event")=="regulatory"}
    for record in envelope.get("records",[]):
        source=originals.get(record.get("source_event_id"))
        if source is None:
            errors.append("regulatory display has no original admitted event");continue
        proof=source.get("source_regulatory_proof") or {};event=proof.get("event") or {}
        if (not _full_hash(proof.get("proof_sha256")) or proof.get("proof_sha256")!=record.get("proof_sha256")
                or proof.get("proof_sha256")!=digest({k:v for k,v in proof.items() if k!="proof_sha256"})):
            errors.append("regulatory display/source proof hash mismatch")
        if record.get("event_sha256")!=digest(source):errors.append("regulatory display event digest mismatch")
        for field,key in (("proper_name","proper_name"),("brand","trade_name"),("bla","bla"),("original_approval_date","approval_date")):
            if record.get(field)!=event.get(key):errors.append("regulatory displayed original fact changed: "+field)
        expected="\n\n".join(x["text"] for x in event.get("indication_evidence",[]))
        if (record.get("original_indication") or {}).get("text")!=expected:
            errors.append("regulatory original indication differs from source proof")
        bound=[event.get("action_evidence") or {},*event.get("description_evidence",[]),*event.get("indication_evidence",[])]
        expected_cites={(x.get("text"),x.get("locator"),x.get("source_sha256"),x.get("source_url")) for x in bound}
        citations=[record.get("original_action") or {},*(record.get("original_indication") or {}).get("evidence",[]),*record.get("own_product_descriptions",[])]
        for cite in citations:
            actual=(cite.get("source_quote"),cite.get("source_locator"),cite.get("source_sha256"),cite.get("source_url"))
            if not _full_hash(cite.get("source_sha256")) or actual not in expected_cites:
                errors.append("regulatory display literal source citation changed")
        if any(x.get("clinical_effect_attribution") is not False for x in record.get("associated_ncts",[])):
            errors.append("regulatory trial link overclaims clinical effect attribution")
    return errors

def audit_artifacts(question,report,usage=None,*,expected_as_of=None):
    """Conservative archive audit; no access to the evaluator reference pool."""
    errors=[];notes=[];sources=[];model_calls=[];declared_tools=[];scientific=[];orchestras=[];publications=[]
    cards=report.get("cards",[]) if isinstance(report,dict) else []
    qid=question.get("id")
    if report.get("status",{}).get("id") not in {None,qid}:errors.append("report/query identity mismatch")
    semantic=question.get("semantic_query") or {}
    if expected_as_of is not None:
        if question.get("as_of")!=expected_as_of:errors.append("persisted query cutoff differs from public task as_of")
        if semantic.get("as_of")!=expected_as_of:errors.append("compiled cutoff differs from public task as_of")
    if semantic and semantic.get("status")!="admitted":
        if cards or question.get("items"):errors.append("non-admitted semantic request produced search results")
        if usage and usage.get("families",{}).get("retrieval",{}).get("observed"):
            errors.append("non-admitted semantic request invoked retrieval")
    if cards and semantic.get("status")=="admitted" and usage and not usage.get("families",{}).get("semantic_scope",{}).get("observed"):
        errors.append("candidate scope proof lacks observed scope execution")
    candidate_keys=[c.get("key") for c in cards]
    if len(candidate_keys)!=len(set(candidate_keys)):errors.append("duplicate dossier keys")
    for ci,card in enumerate(cards):
        errors.extend(f"/cards/{ci}: "+e for e in candidate_scope_errors(semantic,card))
        for path,row in walk(card,f"/cards/{ci}"):
            if not isinstance(row,dict):continue
            if isinstance(row.get("url"),str) and row["url"].startswith(("https://","http://")):
                sources.append({"pointer":path,"url":row["url"],
                    "source_sha256":row.get("source_sha256",row.get("snapshot_sha256")),
                    "version":row.get("version",row.get("source_version")),
                    "locator":row.get("locator")})
            if "tool" in row and ("executed" in row or "status" in row):
                declared_tools.append({"pointer":path,"tool":row.get("tool"),"executed":row.get("executed"),
                                       "status":row.get("status"),"elapsed_ms":row.get("elapsed_ms")})
            if row.get("unit") and ("at_risk" in row or "affected" in row):
                n=row.get("at_risk");k=row.get("affected")
                if isinstance(n,(int,float)) and isinstance(k,(int,float)) and not 0<=k<=n:
                    errors.append(path+": invalid event denominator")
        runtime=card.get("science_runtime",{})
        if isinstance(runtime,dict):
            for field in ("executions","availability"):
                declared=runtime.get(field,[])
                if isinstance(declared,dict):declared=list(declared.values())
                for row in declared if isinstance(declared,list) else []:
                    if not isinstance(row,dict):continue
                    entry={"card":card.get("key"),"record_kind":field,**row}
                    scientific.append(entry)
                    if row.get("invoked") is True and field=="availability":
                        errors.append(f"/cards/{ci}: availability incorrectly claims execution")
                    requires_binding=row.get("invoked") is True or (field=="executions" and row.get("status")=="cached")
                    if requires_binding:
                        invalid=[key for key in ("input_sha256","result_sha256","method_manifest_sha256")
                                 if not isinstance(row.get(key),str) or not re.fullmatch(r"[0-9a-fA-F]{64}",row[key])]
                        if invalid:
                            errors.append(f"/cards/{ci}: invoked/cached scientific tool lacks full binding hashes: {invalid}")
                    if row.get("invoked") is True:
                        family=str(row.get("tool","")).split(".")[0]
                        if usage and family in {"clinical","commercial"} and not usage.get("families",{}).get(family,{}).get("observed"):
                            errors.append(f"/cards/{ci}: declared {family} invocation lacks observed family execution")
        errors.extend(f"/cards/{ci}: "+e for e in regulatory_projection_checks(card,question))
        publication,publication_errors=publication_checks(card)
        if publication is not None:
            publications.append({"card":card.get("key"),"validation_source_replay":publication,
                                 "document_identity_is_trial_independence":False})
            errors.extend(f"/cards/{ci}: "+e for e in publication_errors)
        native=(card.get("integration_research") or {}).get("native") or {}
        if native.get("schema")=="native-deep-continuation/1" and native.get("run_id"):
            if native.get("event_chain_valid") is not True:
                errors.append(f"/cards/{ci}: native orchestra event chain is unverified")
            for key in ("full_contract_hash","events_hash"):
                if not _full_hash(native.get(key)):errors.append(f"/cards/{ci}: native orchestra lacks "+key)
            if native.get("full_question_completed") is not False:
                errors.append(f"/cards/{ci}: scoped native continuation overclaims full question completion")
            for row in native.get("scientific_tool_receipts",[]):
                receipt=row.get("scientific_receipt") if isinstance(row,dict) else None
                if not isinstance(receipt,dict):continue
                scientific.append({"card":card.get("key"),"record_kind":"native_tool_receipt",**receipt})
                if receipt.get("invoked") is True or receipt.get("status")=="cached":
                    if not all(_full_hash(receipt.get(k)) for k in ("input_sha256","result_sha256","method_manifest_sha256")):
                        errors.append(f"/cards/{ci}: native invoked/cached scientific tool lacks full binding hashes")
        orchestra=card.get("orchestra")
        if isinstance(orchestra,dict):
            integration=card.get("integration_research",{})
            orchestras.append({"card":card.get("key"),"requested_mode":question.get("speed"),
              "orchestra_execution_mode":orchestra.get("mode",integration.get("orchestra_execution_mode")),
              "usage":orchestra.get("usage"),"integration_trace":integration.get("trace"),
              "model_review":integration.get("model_review"),"native":native or None,
              "interpretation":"Bounded native continuation; individual source/tool receipts and unresolved analysis obligations determine its actual scope." if native.get("run_id") else "Frozen-dossier evidence audit does not establish primary-source retrieval or a full multi-role autonomous loop."})
        evidence=card.get("evidence",{})
        if evidence.get("research_trace_binding") and not card.get("research_trace"):
            errors.append(f"/cards/{ci}: bound research trace absent")
        policy=card.get("policy",{})
        if policy.get("implementation",{}).get("allowed") is True:
            unknown=[k for k,v in policy.get("evidence_gates",{}).items() if v.get("status") in {"unknown","missing","unavailable"}]
            if unknown:errors.append(f"/cards/{ci}: implementation allowed while gates unknown: {unknown}")
    if not cards:notes.append("No dossiers: scientific tool coverage cannot be established from this artifact.")
    if not usage:notes.append("No observer receipt: presence of modules or output blocks is not proof of actual execution.")
    model_calls,measurement_errors=measured_calls(list(model_observations({"query_semantic":semantic,"cards":cards})))
    errors.extend(measurement_errors)
    counted=[x for x in model_calls if x.get("counted")]
    aggregates=[x for x in model_calls if x.get("aggregate")]
    total_input=sum(x["current_input_tokens"] for x in counted if isinstance(x.get("current_input_tokens"),int))
    total_output=sum(x["current_output_tokens"] for x in counted if isinstance(x.get("current_output_tokens"),int))
    unknown_native=False
    for card in cards:
        native=(card.get("integration_research") or {}).get("native") or {}
        expected_ids=native.get("native_model_measurement_ids") or []
        present={x.get("measurement_id") for x in counted if x.get("measurement_level")=="model_call"}
        if any(mid not in present for mid in expected_ids):unknown_native=True
        if type(native.get("model_calls")) is int and native["model_calls"]>len(expected_ids):unknown_native=True
    all_tokens=bool(counted) and not measurement_errors and not unknown_native and all(
        type(x.get("current_input_tokens")) is int and type(x.get("current_output_tokens")) is int for x in counted)
    if aggregates:notes.append("Run/query-budget aggregate token rows are retained separately and are not added to individual call rows.")
    if unknown_native:notes.append("Native call IDs exist without persisted per-call token rows in this artifact; total current-query consumption is unknown.")
    return {"schema":"integration-artifact-audit/1","query_id":qid,"cards":len(cards),"errors":errors,"notes":notes,
       "sources":sources,"declared_tool_steps":declared_tools,"model_calls":model_calls,
       "semantic_model_usage":semantic.get("model_usage"),
       "as_of_checks":{"expected":expected_as_of,"persisted":question.get("as_of"),"compiled":semantic.get("as_of")},
       "token_scope":"Persisted token receipts adjusted for cache delivery; not an OS-wide inference meter.",
       "candidate_scope_proofs":[{"card":c.get("key"),"proof":c.get("semantic_candidate_scope")} for c in cards],
       "scientific_tool_inventory":scientific,"orchestra_executions":orchestras,"publication_source_replays":publications,"aggregate_token_receipts":aggregates,
       "tokens":{"input":total_input if all_tokens else None,"output":total_output if all_tokens else None,
                 "scope":"sum of measured persisted call rows; missing measurement remains null"},
       "execution_evidence":usage,"valid":not errors and (usage is None or usage.get("valid") is True),
       "scientific_quality":"not established by structural and execution audit"}
