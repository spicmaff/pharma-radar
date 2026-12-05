"""Admit verified source regulatory events without turning them into clinical outcomes."""
from copy import deepcopy
from pathlib import Path
import hashlib,json,re

from retrieval_coverage.fda_events import verify_saved_proof
from retrieval_coverage.models import SourceError,digest

SCHEMA="retrieval-regulatory-admission/1"

def _property_values(properties,name):
    values=properties.get(name,[])
    if not isinstance(values,list):values=[values]
    return [v.get("value") for v in values if isinstance(v,dict) and v.get("status")=="verified"]

def event_from_proof(proof,reconstructed):
    """Only deterministic fields reconstructed from primary FDA artifacts enter."""
    if not reconstructed.get("verified") or reconstructed["proof_sha256"]!=proof["proof_sha256"]:
        raise ValueError("Verified FDA proof reconstruction required")
    event=reconstructed["event"];props=deepcopy(reconstructed["source_properties"])
    original=next(x for x in proof["artifacts"] if x["role"]=="original_approval")
    own=event["description_evidence"];indication=event["indication_evidence"]
    description="\n\n".join(dict.fromkeys(x["text"] for x in own))
    source_text="\n\n".join(dict.fromkeys(x["text"] for x in [event["action_evidence"],*own,*indication]))
    names=[event["proper_name"],event["trade_name"]]
    action=event["action_evidence"]
    source_documents=[dict(role=x["role"],url=x["url"],sha256=x["sha256"],
                           fetched_at=x["receipt"].get("fetched_at"),http_status=x["receipt"].get("status"),
                           scope="original_dated_artifact" if x["role"] in {"original_approval","original_review"} else "current_discovery_index_only")
                      for x in proof["artifacts"]]
    modalities=_property_values(props,"modalities")
    return dict(name=event["proper_name"],product_names=[event["proper_name"]],interventions=[event["proper_name"]],
                source_interventions=names,source_intervention_records=[dict(
                    name=event["proper_name"],otherNames=[event["trade_name"]],description=description,
                    description_evidence=deepcopy(own),description_sha256=hashlib.sha256(description.encode()).hexdigest(),
                    source_record_id="BLA"+event["bla"],scope="exact original-approval product only")],
                brand=event["trade_name"],bla=event["bla"],nct="",kind="cell" if "cell" in modalities else "unknown",
                countries=["US"],geo_role="regulator",event="regulatory",event_type="original_marketing_approval",
                regulatory_class="marketing_authorization",date=event["approval_date"],date_basis="original_approval_letter",
                effective_date=event["approval_date"],source="FDA CBER original approval",
                source_record_id=f"BLA{event['bla']}/ORIG/{event['approval_date']}",
                source_version=proof["proof_sha256"],source_snapshot_sha256=original["sha256"],
                source_snapshot_hash_kind="full_raw_source_document",url=original["url"],
                source_regulatory_action="initial_approval",source_text=source_text,
                source_title=event["trade_name"]+" ("+event["proper_name"]+")",
                source_conditions=[x["text"] for x in indication],source_keywords=[],
                source_properties=props,source_documents=source_documents,
                source_action_evidence=dict(source_quote=action["text"],source_locator=action["locator"],
                                            source_sha256=action["source_sha256"],verified=True),
                source_regulatory_proof=deepcopy(proof),source_associated_ncts=deepcopy(event["associated_ncts"]),
                clinical_claims_admitted=False,effect_transfer_allowed=False,
                phase="",status="AP",asset_id="",priority=1,
                reason="Verified original FDA BLA approval; clinical, territorial and economic applicability require separate evidence.",
                title=event["trade_name"]+" · BLA "+event["bla"]+" · original approval "+event["approval_date"])

def admit_regulatory_events(record,*,directory=None,cancelled=None):
    """Source bytes and scope are checked before ordinary queue conversion."""
    result=deepcopy(record);compiled=result.get("semantic_query")
    if not compiled or compiled.get("status")!="admitted":return result
    if "regulatory" not in compiled["retrieval"].get("event_classes",[]):return result
    if directory is None:
        import store
        directory=store.DATA
    cache=Path(directory).resolve()/"integrated-research"/"http-cache"
    receipt=dict(schema=SCHEMA,examined=0,added_events=0,verified_proofs=[],held=[],raw_sources_reconstructed=True,
                 clinical_outcomes_created=False,trial_associations_auto_admitted=False)
    seen=set();rows=[]
    for candidate in (result.get("retrieval_evidence") or {}).get("candidates",[]):
        if candidate.get("record_type")=="regulatory_document_hold":
            source_holds=[deepcopy((p.get("metadata") or {}).get("regulatory_hold"))
                for p in candidate.get("provenance",[]) if (p.get("metadata") or {}).get("regulatory_hold")]
            receipt["held"].append(dict(candidate_id=candidate.get("candidate_id"),
                reason="unverified_regulatory_document",source_holds=source_holds,
                approval_event_created=False,clinical_outcomes_created=False))
            continue
        if candidate.get("record_type")!="regulatory_approval":continue
        if candidate.get("identifier_conflicts"):
            receipt["held"].append(dict(candidate_id=candidate.get("candidate_id"),reason="retrieval_identifier_conflicts"));continue
        for provenance in candidate.get("provenance",[]):
            proof=(provenance.get("metadata") or {}).get("regulatory_event")
            if not isinstance(proof,dict):continue
            key=proof.get("proof_sha256")
            if not key or key in seen:continue
            seen.add(key);receipt["examined"]+=1
            if cancelled and cancelled():
                import research_jobs
                raise research_jobs.Cancelled("Cancelled before regulatory source verification")
            try:
                reconstructed=verify_saved_proof(proof,cache)
                row=event_from_proof(proof,reconstructed)
                import semantic_enforcement
                verdict=semantic_enforcement.record_verdict(row,compiled)
                if not verdict.get("passed"):
                    receipt["held"].append(dict(candidate_id=candidate.get("candidate_id"),proof_sha256=key,
                                               reason="source_scope_not_verified",verdict=verdict));continue
                row["semantic_scope"]=verdict;rows.append(row);receipt["verified_proofs"].append(key)
            except (SourceError,ValueError,KeyError,TypeError) as error:
                receipt["held"].append(dict(candidate_id=candidate.get("candidate_id"),proof_sha256=key,
                                           reason="regulatory_source_reconstruction_failed",
                                           error=error.to_dict() if hasattr(error,"to_dict") else type(error).__name__))
    if rows:
        import query_engine,query_events
        spec=result.get("query_spec") or query_events.scope(result["question"],compiled["retrieval"]["phases"],result["params"])
        queued=query_engine._queue_rows(rows,spec,{})
        existing={v.get("event_id") for v in result.get("items",[])}
        added=[v for v in queued if v["event_id"] not in existing]
        result.setdefault("items",[]).extend(added)
        fields=("event_id","event","event_type","regulatory_class","date","date_basis","effective_date","source",
                "source_record_id","source_version","url","geo_role","countries","source_snapshot_sha256")
        result.setdefault("event_ledger",[]).extend({k:row.get(k) for k in fields} for row in added)
        receipt["added_events"]=len(added)
    receipt["interpretation_hash"]=compiled["interpretation_hash"]
    receipt["result_sha256"]=digest({"added":receipt["added_events"],"verified":receipt["verified_proofs"],"held":receipt["held"]})
    result["regulatory_retrieval_admission"]=receipt
    from ema_regulatory_context import attach as attach_ema
    attach_ema(result,directory,cancelled=cancelled)
    from fda_cder_letters import attach as attach_cder
    attach_cder(result,directory,cancelled=cancelled)
    if receipt["held"]:result.setdefault("notes",[]).append("Some regulator candidates remain unadmitted because original source identity, date or requested scope is not verified; raw candidates are retained.")
    return result

def append_regulatory_summary(record):
    """Summarise verified ordinary rows and the requested territorial evidence gaps."""
    if record.get("state")!="done" or not record.get("regulatory_retrieval_admission"):
        return
    scope=record["semantic_query"]["retrieval"]
    summaries=[]
    seen=set()
    for row in record.get("items") or []:
        proof=row.get("source_regulatory_proof") or {}
        event=proof.get("event") or {}
        key=proof.get("proof_sha256")
        if not key or key in seen or (row.get("semantic_scope") or {}).get("passed") is not True:
            continue
        seen.add(key)
        text=event["trade_name"]+" · FDA · "+event["approval_date"]+" · первоначальное одобрение BLA "+event["bla"]+"."
        for passage in event.get("indication_evidence") or []:
            compact=" ".join(passage["text"].split())
            match=re.search(r"\bindicated for\s+(.{5,450}?[.!?])(?=\s|$)",compact,re.I)
            if match:
                text+=" Показание в исходном письме FDA (дословно): «"+match.group(0)+"»"
                break
        summaries.append(text)
    cder=record.get("cder_historical_evidence") or {}
    summaries.extend(cder.get("summaries",[]))
    within_cder=any(v.get("source")=="FDA Drugs@FDA" and v.get("fda_application") for v in record.get("items") or [])
    if cder.get("eligible_rows") and not cder.get("events") and not record.get("physical_course_note"):
        summaries.append("Даты решений FDA подтверждены по реестру. Вид одобрения по подписанным документам не установлен.")
    if not (seen or within_cder or record.get("physical_course_note")) and scope.get("event_classes")==["regulatory"] and len(scope.get("products") or [])==1 and "US" in (scope.get("countries") or []):
        lane=next((v for v in (record.get("integration_research") or {}).get("coverage",[]) if v.get("source")=="fda_cber"),{})
        held=record["regulatory_retrieval_admission"].get("held") or []
        reasons=[e.get("category") for e in lane.get("errors",[]) if e.get("category")]
        for h in held:
            reasons.extend((v.get("error") or {}).get("category") for v in h.get("source_holds",[]) if v)
        reasons=list(dict.fromkeys(v for v in reasons if v))
        detail=(" Причина проверки: "+", ".join(reasons)+".") if reasons else ""
        summaries.append("Первоначальное одобрение FDA по этому запросу не подтверждено проверенным письмом из выборки CBER."+detail+" Статус других решений FDA остаётся открытым.")
    question=record.get("question","")
    market=scope.get("market_countries") or []
    if "RU" in market:
        gaps={}
        if re.search(r"патент|свобод\w*\s+действи|freedom.to.operate|\bFTO\b|patent",question,re.I):
            gaps["patent_rights"]="Патентная свобода действий в России не установлена. Нужны действующие на дату оценки российские и евразийские патентные притязания, их сопоставление с конкретным продуктом и процессом, а также сведения о лицензиях и их территории."
        if re.search(r"готовност\w*\s+к.{0,40}производств|локальн\w*\s+производств|manufacturing readiness|local manufactur",question,re.I):
            gaps["manufacturing"]="Готовность локальной площадки не установлена. Нужны подтверждения прав на технологию, трансфера, квалификации площадки, воспроизводимости процесса и контроля качества."
        if gaps:
            record["territorial_assessment"]={"country":"RU","status":"independent_evidence_required","gaps":gaps,"regulatory_approval_establishes_rights":False}
            summaries.extend(gaps.values())
    summary=record.get("summary") or ""
    if summaries or (record.get("eu_regulatory_context") or {}).get("summary"):
        summary=summary.removeprefix("Портфельный разбор по каждому найденному вмешательству.").lstrip()
    for statement in summaries:
        if statement not in summary:
            summary=(summary+" "+statement).strip()
    record["summary"]=summary
    from ema_regulatory_context import append_summary
    append_summary(record)


def project_regulatory_events(events, *, coverage=None):
    """Display only already admitted original-event facts; performs no I/O.

    Raw-byte/source reconstruction belongs to admit_regulatory_events. This
    projection preserves its proof binding and does not assert WHO INN status,
    clinical efficacy, territorial rights or cell-manufacturing equivalence.
    """
    if not isinstance(events,list):raise ValueError("Regulatory projection expects original accepted event rows")
    records=[];held=[];seen=set()
    for row in events:
        if not isinstance(row,dict) or row.get("event")!="regulatory":continue
        proof=row.get("source_regulatory_proof") or {}
        event=proof.get("event") or {};key=proof.get("proof_sha256")
        if not key or key in seen:continue
        seen.add(key)
        integrity=(proof.get("schema")=="fda-original-approval-proof/1" and proof.get("status")=="verified"
                   and key==digest({k:v for k,v in proof.items() if k!="proof_sha256"})
                   and row.get("source_version")==key and (row.get("semantic_scope") or {}).get("passed") is True
                   and row.get("source_regulatory_action")=="initial_approval"
                   and all(row.get(source)==event.get(target) for source,target in
                           (("name","proper_name"),("brand","trade_name"),("bla","bla"),("date","approval_date"))))
        if not integrity:
            held.append(dict(event_id=row.get("event_id"),reason="regulatory_projection_binding_unverified"));continue
        def cite(item):
            return dict(source_quote=item["text"],source_locator=item["locator"],
                        source_sha256=item["source_sha256"],source_url=item["source_url"])
        indication=event.get("indication_evidence") or []
        if not indication:
            held.append(dict(event_id=row.get("event_id"),reason="original_indication_absent"));continue
        records.append(dict(
            source_event_id=row.get("event_id"),source_record_id=row.get("source_record_id"),
            proper_name=event["proper_name"],name_basis="FDA proper name; WHO INN status not independently verified",
            brand=event["trade_name"],bla=event["bla"],original_approval_date=event["approval_date"],
            regulatory_action="initial_approval",regulatory_jurisdiction="US",
            original_indication=dict(text="\n\n".join(x["text"] for x in indication),evidence=[cite(x) for x in indication]),
            original_action=cite(event["action_evidence"]),
            own_product_descriptions=[cite(x) for x in event.get("description_evidence",[])],
            source_properties=deepcopy(proof.get("source_properties") or {}),
            source_documents=deepcopy(row.get("source_documents") or []),
            associated_ncts=[dict(nct=nct,relation="original_review_associated_trial_link",
                                 clinical_effect_attribution=False) for nct in event.get("associated_ncts",[])],
            index_date_conflict=deepcopy(proof.get("index_date_conflict")),
            proof_sha256=key,event_sha256=digest(row),source_snapshot_sha256=row.get("source_snapshot_sha256"),
            clinical_effect_inferred=False,historical_web_version_established=False))
    return dict(schema="card-regulatory-evidence/1",records=records,held=held,
        coverage=deepcopy(coverage) if coverage is not None else {"status":"not_supplied","world_recall":None},
        coverage_basis="Caller-supplied query coverage; current FDA OTP catalogue is a bounded discovery frame",
        clinical_effect_inferred=False,manufacturing_equivalence=False,rights_inferred=False,
        historical_web_version_established=False,
        receipt=dict(input_events=len(events),projected_records=len(records),held_records=len(held),
                     source_bytes_replayed_now=False,source_verification_stage="ordinary admission",
                     result_sha256=digest(records)))
