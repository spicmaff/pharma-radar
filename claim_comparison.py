"""Read-only comparison of admitted claim versions and their pinned primary source atoms."""
import hashlib
import json
import re
from datetime import date

import clinical_papers
import clinical_space
import evidence_chain as chain
from discovery_ext import PIVOTAL, _upper_date
from store import db, dump, now

DIMENSIONS = ("population","intervention","comparator","endpoint","estimand","time_origin","time",
              "unit","model","analysis_set","intercurrent_strategy","uncertainty_kind","biomarker","line")
NA = "not_applicable"
REGISTRY_STATES = {"NOT_YET_RECRUITING","RECRUITING","ENROLLING_BY_INVITATION","ACTIVE_NOT_RECRUITING",
                   "SUSPENDED","TERMINATED","COMPLETED","WITHDRAWN","AVAILABLE","NO_LONGER_AVAILABLE",
                   "TEMPORARILY_NOT_AVAILABLE","APPROVED_FOR_MARKETING"}
FDA_HASH = {asset:source["label_sha"] for asset,source in PIVOTAL.items()}
INACTIVE = {"stale","withdrawn","superseded","rejected"}


def _args(p,required=(),optional=()):
    if not isinstance(p,dict) or set(p)-set(required)-set(optional) or set(required)-set(p):
        raise ValueError("Неизвестный или неполный набор параметров")


def _cut(p):
    ceiling=chain.iso(now())
    return min(chain.iso(p["as_of"]),ceiling) if "as_of" in p else ceiling


def _exists(c):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='knowledge_node'").fetchone())

def _fact(data):
    fact=data.get("fact")
    return fact if isinstance(fact,dict) else {}

def _links(data):
    links=data.get("links")
    return [l for l in links if isinstance(l,dict)] if isinstance(links,list) else []


def _summary(c,row,at):
    data=json.loads(row["body"])
    fact=_fact(data)
    return dict(id=row["id"],asset_id=row["asset"],version=row["version"],recorded=row["recorded"],
                logical_key=row["logical_key"],label=row["label"],state=chain.state_of(c,row["id"],at),
                metric=fact.get("metric"),unit=fact.get("unit"))


def _edges(c,cid,at):
    return c.execute("""SELECT o.id,o.asset,o.source,o.url,o.hash,o.captured,e.relation,s.mime
        FROM knowledge_edge e JOIN observation o ON e.parent='s:'||o.id JOIN snapshot s ON o.hash=s.hash
        WHERE e.child=? AND e.created<=? AND o.captured<=? AND e.relation IN ('support','refute')
        ORDER BY o.id,e.relation""",(cid,at,at)).fetchall()


def candidates(c,p):
    _args(p,optional=("asset_id","as_of","include_registry","limit","offset"))
    limit,offset=p.get("limit",75),p.get("offset",0)
    if type(limit) is not int or not 1<=limit<=300 or type(offset) is not int or offset<0:
        raise ValueError("Предел выдачи 1–300; смещение неотрицательно")
    if type(p.get("include_registry",False)) is not bool:
        raise ValueError("include_registry должен быть логическим")
    at=_cut(p)
    rows=[]
    if _exists(c):
        args=[at]
        query="SELECT * FROM knowledge_node WHERE kind='ClaimVersion' AND recorded<=?"
        if "asset_id" in p:
            if not isinstance(p["asset_id"],str) or not p["asset_id"]:raise ValueError("Некорректное досье")
            query+=" AND asset=?";args.append(p["asset_id"])
        if not p.get("include_registry"):
            query+=" AND COALESCE(json_extract(body,'$.fact.metric'),'')!='recruitment_status'"
        total=c.execute("SELECT COUNT(*) FROM ("+query+")",args).fetchone()[0]
        for row in c.execute(query+" ORDER BY asset,logical_key,version,id LIMIT ? OFFSET ?",(*args,limit,offset)):
            out=_summary(c,row,at)
            data=json.loads(row["body"])
            out["source_refs"]=[]
            for e in _edges(c,row["id"],at):
                locators=([data.get("locator")] if data.get("source_id")==e["id"] else
                          [q.get("locator") for q in _links(data) if q.get("observation_id")==e["id"]
                           and q.get("relation")==e["relation"]])
                out["source_refs"].append(dict(observation_id=e["id"],sha256=e["hash"],url=e["url"],
                    provider=e["source"],captured=e["captured"],relation=e["relation"],
                    locators=[l for l in locators if l],verification="not_rechecked_in_list"))
            rows.append(out)
    else:
        total=0
    return dict(as_of=at,total=total,candidates=rows,limit=limit,offset=offset,
                unit="stored_claim_version",time_basis="local_claim_admission_and_source_capture")


def _atom_source(c,e,at,cache):
    """Stored state, canonical bytes, provider identity and primary extractor must all agree."""
    key=e["id"]
    if key in cache:return cache[key]
    r=dict(e)
    r["state"]=chain.source_status(c,key,at)
    try:
        captured=chain.iso(r["captured"])
        if captured>at:
            r["state"]="source_unavailable_at_cutoff"
    except (TypeError,ValueError):
        r["state"]="invalid_source_capture_date"
    if r["state"]!="archived":
        cache[key]=([],r)
        return cache[key]
    row=c.execute("SELECT body FROM snapshot WHERE hash=?",(e["hash"],)).fetchone()
    body=row[0] if row else None
    if not isinstance(body,bytes) or hashlib.sha256(body).hexdigest()!=r["hash"]:
        r["state"]="source_integrity_failed"
        cache[key]=([],r)
        return cache[key]
    atoms=[]
    if r["source"]=="FDA" and r["hash"]==FDA_HASH.get(r["asset"]) and body.startswith(b"%PDF-"):
        profile=clinical_space.clinical_profile(r["asset"],{"as_of":at[:10]})
        expected={o["source"]["url"] for o in profile["observations"]}
        if r["url"] in expected and profile.get("regulatory_action_date") and profile["regulatory_action_date"]<=captured[:10]:
            atoms=chain.trusted_facts(dict(r,body=body))
    elif r["source"]=="ClinicalTrials.gov" and re.fullmatch(r"https://clinicaltrials\.gov/study/NCT[0-9]{8}",r["url"]):
        try:
            status=json.loads(body)["protocolSection"]["statusModule"]
            posting=status["lastUpdatePostDateStruct"]
            stamp=posting["date"]
            if not isinstance(stamp,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",stamp):
                raise ValueError("Incomplete registry posting day")
            day=date.fromisoformat(stamp)
            if day>date.fromisoformat(captured[:10]) or posting.get("type") not in (None,"ACTUAL"):
                raise ValueError("Registry posting is later than capture or is prospective")
            if status.get("overallStatus") not in REGISTRY_STATES:
                r["state"]="unverified_registry_status"
            else:
                atoms=chain.trusted_facts(dict(r,body=body))
                atoms=[a for a in atoms if r["url"].endswith("/"+str(a["fact"]["scope"].get("study","")))]
        except (ValueError,KeyError,TypeError,AttributeError):
            r["state"]="unverified_registry_post_chronology"
            atoms=[]
    elif r["source"]=="PubMed":
        state,_=clinical_papers._check_row(r["asset"],dict(r,body=body),at)
        if state=="documented":
            try:
                # The issue date of a print edition can legitimately follow an online publication.
                indexed=_upper_date(json.loads(body).get("indexed_date"))
                if indexed and indexed>date.fromisoformat(captured[:10]):
                    raise ValueError("PubMed indexing occurs after the purported archive capture")
                atoms=chain.trusted_facts(dict(r,body=body))
            except (TypeError,ValueError):
                r["state"]="unverified_pubmed_index_chronology"
    if not atoms and r["state"]=="archived":r["state"]="unverified_source_projection"
    cache[key]=(atoms,r)
    return cache[key]


def _semantics(aid,fact,provider,at):
    sc,metric=fact["scope"],fact["metric"]
    dims=dict.fromkeys(DIMENSIONS)
    dims.update(population=sc.get("population"),unit=fact["unit"])
    kind="unsupported"
    if provider=="ClinicalTrials.gov" and metric=="recruitment_status":
        dims=dict.fromkeys(DIMENSIONS,NA)
        dims.update(population=sc.get("study"),endpoint="registry_overall_status",estimand="one_registered_category",
                    unit="category",analysis_set="one_registry_protocol",time=sc.get("as_reported"),
                    time_origin="source_posted_version")
        kind="exclusive_registry_category"
    elif provider=="FDA":
        profile=clinical_space.clinical_profile(aid,{"as_of":at[:10]})
        scope=profile["scope"]
        dims.update(intervention=scope.get("intervention"),comparator=scope.get("comparator"),
                    endpoint=sc.get("outcome"),time_origin=scope.get("time_zero"),
                    time=sc.get("time") or scope.get("horizon"),intercurrent_strategy=scope.get("intercurrent_strategy"),
                    biomarker=scope.get("biomarker"),line=scope.get("treatment_history"),
                    uncertainty_kind="reported_point_estimate")
        if metric.startswith("pfs_"):
            entry=next(o for o in profile["observations"] if o["id"]==("pfs-hr" if metric=="pfs_hr" else "pfs-median"))
            dims.update(analysis_set=entry["population"],estimand=clinical_space._endpoint_type(metric)
                        if metric=="pfs_hr" else "single_arm_median_time_to_event")
            if metric=="pfs_hr":dims["model"]="stratified Cox" if "stratified Cox" in entry["source"]["locator"] else None
            else:
                dims.update(intervention=entry["arms"][0 if metric.endswith("active") else 1],comparator=NA)
        elif metric=="cdr_sb_difference":
            entry=next(o for o in profile["observations"] if o["id"]=="cdr-difference")
            dims.update(analysis_set=entry["population"],estimand=sc.get("estimand"))
        kind="clinical_estimate"
    elif provider=="PubMed" and aid in clinical_papers.PAPERS:
        paper=clinical_papers.PAPERS[aid]
        stat=sc["statistic"]
        arm=sc.get("intervention")
        endpoint=metric
        if metric.startswith(("contrast-","score-","weight-")):
            endpoint=paper["endpoint"]
        elif metric.startswith("responders-"):
            threshold="10" if aid=="nct05051579" else metric.rsplit("-",1)[-1]
            endpoint="participants_with_baseline_weight_reduction_at_least_"+threshold+"_percent"
        elif metric.startswith("randomized-"):endpoint="randomized_participant_count"
        elif metric=="trial-n":
            endpoint="randomized_participant_count" if aid=="nct05051579" else "enrolled_participant_count"
        comparator=sc.get("comparator")
        dims.update(intervention=(arm if arm in ("placebo","all") else paper["name"]+" / "+arm) if arm else None,
                    comparator=comparator if comparator else NA if stat in
                    {"arm_change","arm_proportion","range_of_arm_proportions","range_of_arm_means",
                     "least_squares_arm_mean","arm_mean","count"} else None,
                    endpoint=endpoint,estimand=stat,time_origin="study_baseline" if sc.get("horizon_weeks") else None,
                    time=dict(weeks=sc["horizon_weeks"]) if sc.get("horizon_weeks") else None,
                    uncertainty_kind="across_dose_range" if sc.get("range_type")=="across_doses" else
                    "reported_point_estimate" if stat not in ("count","reported_event_categories","reported_event_category","trial_conduct")
                    else NA)
        if stat=="count":
            # Enrollment/treatment assignment counts belong to the single report, not a population treatment effect.
            dims.update(model=NA,intercurrent_strategy=NA,time_origin="trial_population_accounting",
                        time="at_randomization" if endpoint=="randomized_participant_count" else "at_enrollment",analysis_set=endpoint,
                        estimand="reported_exact_count",uncertainty_kind=NA,biomarker=NA,line=NA)
            kind="exact_reported_count"
        else:
            kind="descriptive_report" if stat in ("reported_event_category","reported_event_categories","trial_conduct") else "clinical_estimate"
    return dict(dimensions=dims,kind=kind,study_id=sc.get("study"),doi=sc.get("doi"),
                role=sc.get("role"),reported_ci95=sc.get("ci95"))


def _claim(c,cid,at,cache):
    if not isinstance(cid,str) or not 1<=len(cid)<=120:raise ValueError("Некорректный ID версии")
    row=c.execute("SELECT * FROM knowledge_node WHERE id=? AND kind='ClaimVersion' AND recorded<=?",(cid,at)).fetchone() if _exists(c) else None
    if not row:raise KeyError("Версия утверждения недоступна на срезе")
    result=_summary(c,row,at)
    data=json.loads(row["body"])
    fact=_fact(data)
    result.update(value=fact.get("value"),source_refs=[],support=[],refute=[],semantics=None,eligible=False)
    inactive=result["state"] in INACTIVE
    try:
        if data.get("valid_from") and chain.iso(data["valid_from"])>at:inactive=True
        if data.get("valid_to") and at>=chain.iso(data["valid_to"]):inactive=True
    except (TypeError,ValueError):
        inactive=True
    for edge in _edges(c,cid,at):
        atoms,source=_atom_source(c,edge,at,cache)
        relation=edge["relation"]
        if data.get("source_id"):
            links=[data] if relation=="support" and data["source_id"]==edge["id"] and data.get("source_hash")==edge["hash"] else []
        else:
            links=[l for l in _links(data) if l.get("observation_id")==edge["id"] and l.get("relation")==relation]
        ref=dict(observation_id=edge["id"],sha256=edge["hash"],url=edge["url"],provider=edge["source"],captured=edge["captured"],
                 relation=relation,source_state=source["state"],locators=[],verified=False)
        ref["source_role"]={"FDA":"regulatory_summary_of_trial","PubMed":"primary_report_abstract_projection",
                            "ClinicalTrials.gov":"posted_registry_record"}.get(edge["source"],"unclassified")
        for link in links:
            for atom in atoms:
                f=atom["fact"]
                if ("value" not in fact or link.get("quote")!=atom["quote"] or link.get("locator")!=atom["locator"] or
                    any(f.get(k)!=fact.get(k) for k in ("metric","unit","scope")) or data.get("scope")!=f["scope"]):
                    continue
                same=dump(f["value"])==dump(fact["value"])
                if relation=="support" and (not same or data.get("text")!=atom["text"]):continue
                if relation=="refute" and same:continue
                sem=_semantics(source["asset"],f,edge["source"],at)
                result["semantics"]=sem
                pin=dict(snapshot=edge["hash"],locator=atom["locator"],metric=f["metric"],value=f["value"],study=sem["study_id"])
                result[relation].append(pin)
                ref["verified"]=True
                ref["locators"].append(atom["locator"])
                if edge["source"]=="PubMed":
                    paper=clinical_papers.PAPERS[source["asset"]]
                    ref["primary_sections_sha256"]={k:paper[k] for k in ("methods","results")}
        result["source_refs"].append(ref)
    result["eligible"]=not inactive and bool(result["support"] or result["refute"]) and result["state"] in ("accepted","conditional","conflict","contested")
    return result


def _dependency(left,right):
    l,r=left["semantics"] or {},right["semantics"] or {}
    common=sorted({p["snapshot"] for p in left["support"]+left["refute"]} &
                  {p["snapshot"] for p in right["support"]+right["refute"]})
    same_trial=bool(l.get("study_id") and l["study_id"]==r.get("study_id"))
    same_doi=bool(l.get("doi") and l["doi"]==r.get("doi"))
    status=("same_snapshot" if common else "shared_trial_family" if same_trial else
            "shared_report_identifier" if same_doi else
            "different_trial_ids_overlap_unassessed" if l.get("study_id") and r.get("study_id") else "unknown")
    return dict(status=status,shared_snapshots=common,same_trial_family=same_trial,
                independence="shared_source" if common or same_trial or same_doi else "not_established",
                doi_only_establishes_independence=False)


def _literal_conflict(left,right):
    """A refuting edge must point to the opponent's verified source, exact cell and mutually exclusive atom."""
    if left["semantics"]["kind"]!=right["semantics"]["kind"]:return []
    kind=left["semantics"]["kind"]
    if kind=="exclusive_registry_category":
        if not all(isinstance(s["value"],str) and s["value"] in REGISTRY_STATES for s in (left,right)):return []
    elif kind=="exact_reported_count":
        if not all(type(side["value"]) is int and side["value"]>=0 for side in (left,right)):return []
    else:return []
    if left["value"]==right["value"]:return []
    return [dict(refuted_claim=one["id"],supported_claim=other["id"],evidence=refutation)
            for one,other in ((left,right),(right,left)) for refutation in one["refute"]
            if refutation in other["support"]]


def classify(left,right):
    a,b=left["semantics"] or {},right["semantics"] or {}
    dims={}
    for k in DIMENSIONS:
        v=(a.get("dimensions") or {}).get(k)
        w=(b.get("dimensions") or {}).get(k)
        state="unknown" if v is None or w is None else "same" if v==w else "different"
        dims[k]=dict(left=v,right=w,state=state)
    mismatch=[k for k,x in dims.items() if x["state"]=="different"]
    unknown=[k for k,x in dims.items() if x["state"]=="unknown"]
    active=left["eligible"] and right["eligible"]
    dependency=_dependency(left,right)
    proof=[]
    if not active:
        typ,reason="insufficient","inactive_or_unverified_claim_or_source"
    elif mismatch:
        typ,reason="incomparable","different_source_scopes"
    elif unknown:
        typ,reason="insufficient","source_scope_incomplete"
    else:
        proof=_literal_conflict(left,right)
        if proof:
            typ,reason="dispute","pinned_source_explicitly_refutes_exclusive_same_scope_assertion"
        elif not left["support"] or not right["support"]:
            typ,reason="insufficient","no_verified_opposing_exclusive_assertion"
        elif dependency["same_trial_family"] and any(p in right["support"] for p in left["support"]):
            typ,reason="same_reported_fact","same_immutable_source_cell"
        else:
            typ,reason="comparable_descriptions","matched_recorded_dimensions_without_confirmed_refutation"
    return dict(classification=typ,reason=reason,dimensions=dims,mismatches=mismatch,unknowns=unknown,
                dependency=dependency,refutation_proof=proof,head_to_head=False,pooled_effect=None,
                numeric_difference=None,clinical_ranking=None,
                assertion_target="stored_structured_fact_only",
                interpretation="Сопоставление сообщённых утверждений по первоисточникам. Вывод о превосходстве лечения не рассчитывается.")


def compare(c,p):
    _args(p,("left_id","right_id"),("as_of",))
    if p["left_id"]==p["right_id"]:raise ValueError("Укажите две различные сохранённые версии")
    at=_cut(p)
    cache={}
    left,right=(_claim(c,p[k],at,cache) for k in ("left_id","right_id"))
    return dict(schema="clinical.claim-comparison.v1",as_of=at,left=left,right=right,**classify(left,right))


def dispatch(op,p):
    with db() as c:
        c.execute("BEGIN")
        if op in ("list","candidates"):return candidates(c,p)
        if op=="compare":return compare(c,p)
        raise KeyError("Неизвестная операция сопоставления версий")
