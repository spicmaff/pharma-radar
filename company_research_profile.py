"""Prepared public company context, separate from medical evidence and query scope.

No model, network, scheduler, source admission, recommendation score or scientific
calculation is invoked here. Company statements retain their source and date;
analyst priorities and hypotheses never become manufacturer commitments.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import unicodedata

VERSION = "company-research-context/1"
PROFILE_SCHEMA = "company-research-profile/1"
ROOT = Path(__file__).parent
PROFILE_IDS = {"izvarino"}
MAX_BYTES = 262144
MATCH_FIELDS = {"disease":"conditions", "product":"products", "mechanism":"mechanisms",
                "target":"targets", "pharmacological_class":"classes",
                "modality":"modalities"}
FORBIDDEN_AUTHORITIES = {
    "clinical_evidence": False, "identity_equivalence": False,
    "commercial_input": False, "legal_rights": False, "manufacturing_readiness": False,
    "changes_query_constraints": False, "changes_decision": False,
}

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(",",":"),allow_nan=False).encode()).hexdigest()

def _read_json(path):
    raw=Path(path).read_bytes()
    if not 0<len(raw)<=MAX_BYTES:
        raise ValueError("company_profile_size")
    def invalid(value):
        raise ValueError("nonfinite_company_value")
    return json.loads(raw,parse_constant=invalid),hashlib.sha256(raw).hexdigest()

def validate_profile(profile):
    from jsonschema import Draft202012Validator, FormatChecker
    schema,_=_read_json(ROOT/"schemas/company-research-profile-v1.json")
    Draft202012Validator(schema,format_checker=FormatChecker()).validate(profile)
    if profile["id"] not in PROFILE_IDS:
        raise ValueError("company_profile_id")
    reviewed=date.fromisoformat(profile["reviewed_on"])
    sources={s["id"]:s for s in profile["sources"]}
    areas={a["id"]:a for a in profile["areas"]}
    products={p["id"]:p for p in profile["products"]}
    if len(sources)!=len(profile["sources"]) or len(areas)!=len(profile["areas"]) or len(products)!=len(profile["products"]):
        raise ValueError("company_profile_duplicate_id")
    for source in sources.values():
        checked=date.fromisoformat(source["checked_on"])
        published=date.fromisoformat(source["published_on"]) if source["published_on"] else None
        if checked>reviewed or (published and published>checked):
            raise ValueError("company_profile_source_date")
        if not source["url"].startswith("https://") or "@" in source["url"].split("/",3)[2]:
            raise ValueError("company_profile_source_url")
    for row in [*areas.values(),*products.values()]:
        if not set(row["source_ids"])<=sources.keys() or not row["source_ids"]:
            raise ValueError("company_profile_source_binding")
    for area in areas.values():
        if not set(area["product_ids"])<=products.keys():
            raise ValueError("company_profile_product_binding")
        if area["status"]=="analyst_hypothesis" and not area["rationale"]:
            raise ValueError("company_profile_hypothesis_without_rationale")
        if area["priority_basis"]!="analyst_research_priority_not_company_commitment":
            raise ValueError("company_profile_priority_authority")
    return profile

def load_profile(profile_id):
    if profile_id not in PROFILE_IDS:
        raise ValueError("company_profile_not_available")
    result,_=_read_json(ROOT/"fixtures/research_profiles"/(profile_id+".json"))
    return validate_profile(result)

def _normal(value):
    return unicodedata.normalize("NFKC",value).strip().casefold()

def _input(record):
    # IDs, run times and current results are not reusable question semantics.
    # The complete question and compiled contract, including all unresolved and
    # inherited constraints, remain in this binding without text truncation.
    return {k:deepcopy(record.get(k)) for k in ("question","semantic_query","params","speed","as_of","as_of_explicit")}

def _positive_terms(compiled):
    retrieval=compiled.get("retrieval") or {}
    terms=set()
    for kind,field in MATCH_FIELDS.items():
        values=retrieval.get(field) or []
        if not isinstance(values,list):
            raise ValueError("company_context_invalid_compiled_field")
        for value in values:
            if isinstance(value,str):
                terms.add((kind,_normal(value)))
    return terms

def _projection(record,profile,checked_on):
    compiled=record.get("semantic_query") or {}
    cutoff=(compiled.get("retrieval") or {}).get("end") or record.get("as_of")
    if cutoff is not None:
        date.fromisoformat(cutoff)
    reviewed=date.fromisoformat(profile["reviewed_on"])
    now=date.fromisoformat(checked_on)
    age=(now-reviewed).days
    future=bool(cutoff and cutoff<profile["reviewed_on"])
    status=("profile_newer_than_query" if future else
            "waiting_for_interpretation" if compiled.get("status")!="admitted" else
            "stale_profile" if age>profile["refresh_after_days"] or age<0 else "prepared")
    terms=_positive_terms(compiled) if compiled.get("status")=="admitted" and not future else set()
    matched=[]
    for area in profile["areas"]:
        hits=[deepcopy(t) for t in area["match_terms"] if (t["kind"],_normal(t["value"])) in terms]
        if hits:
            matched.append({"id":area["id"],"title":area["title"],"status":area["status"],
                "priority":area["priority"],"priority_basis":area["priority_basis"],
                "matched_terms":hits,"source_ids":list(area["source_ids"]),
                "product_ids":list(area["product_ids"]),"rationale":area["rationale"],
                "research_questions":list(area["research_questions"]),
                "required_checks":list(area["required_checks"]),"source_types":list(area["source_types"])})
    matched.sort(key=lambda a:(a["priority"],a["id"]))
    visible=matched[:6]
    source_ids=sorted({i for a in visible for i in a["source_ids"]})
    product_ids=sorted({i for a in visible for i in a["product_ids"]})
    products=[deepcopy(p) for p in profile["products"] if p["id"] in product_ids]
    source_ids=sorted(set(source_ids)|{i for p in products for i in p["source_ids"]})
    sources=[deepcopy(s) for s in profile["sources"] if s["id"] in source_ids]
    return {"schema":VERSION,"profile_id":profile["id"],"company":profile["company"],
        "reviewed_on":profile["reviewed_on"],"checked_on":checked_on,
        "query_cutoff":cutoff,"status":status,"freshness_days":age,
        "refresh_after_days":profile["refresh_after_days"],"matched_areas":visible,
        "remaining_area_ids":[a["id"] for a in matched[6:]],
        "products":products,"sources":sources,
        "knowledge_scope":"public_company_context_and_analyst_research_plan",
        "coverage":"selected_public_profile; not_full_portfolio_or_internal_strategy",
        "authority":deepcopy(FORBIDDEN_AUTHORITIES),
        "unknowns":(["Для исторического запроса требуется отдельный профиль компании на соответствующую дату."] if future else list(profile["unknowns"])),
        "scope_policy":"Exact user scope is retained; company context cannot add, remove, broaden or narrow predicates.",
        "historical_policy":"Current company profile is withheld when it postdates the query cutoff.",
        "input_sha256":digest(_input(record)),"profile_sha256":digest(profile)}


def _local_source_context(record, context):
    empty={"schema":"company-source-search/1","status":"not_configured","results":[],
           "clinical_authority":False,"network_calls":0,"model_calls":0,"fallback_search_performed":False}
    configured=os.environ.get("RADAR_COMPANY_KB_INDEX","").strip()
    if not configured:
        return empty
    if context["status"] not in {"prepared","stale_profile"} or not context["matched_areas"]:
        return dict(empty,status="not_applicable")
    compiled=record.get("semantic_query") or {}
    positives=_positive_terms(compiled)
    terms=[]
    # These are literal user terms and canonical names already retained by the
    # compiler. They are used only inside a bounded company-document subset.
    for row in compiled.get("constraints") or []:
        if (row.get("polarity")=="include" and row.get("kind") in MATCH_FIELDS
                and isinstance(row.get("value"),str)
                and (row["kind"],_normal(row["value"])) in positives):
            source=row.get("source") or {}
            text=source.get("text")
            if isinstance(text,str) and text.strip() and len(text)<=100:
                terms.append(text)
    for kind,term in sorted(positives):
        if 0<len(term)<=100:
            terms.append(term.replace("_","-") if kind=="modality" else term)
    terms=list(dict.fromkeys(terms))
    if not terms:
        return dict(empty,status="not_applicable")
    sources={s["id"]:s for s in context["sources"]}
    from source_company_kb import search
    result=search(configured,terms[:12],source_ids=sorted(sources),limit=4)
    if (result.get("clinical_authority") is not False or result.get("network_calls")!=0
            or result.get("model_calls")!=0 or result.get("fallback_search_performed") is not False
            or not isinstance(result.get("results"),list)):
        return dict(empty,status="unavailable",reason="company_reader_contract")
    for row in result["results"]:
        source=sources.get(row.get("source_id"))
        if source is None or row.get("url")!=source["url"] or row.get("clinical_authority") is not False:
            return dict(empty,status="unavailable",reason="company_source_profile_binding")
    result=deepcopy(result)
    for row in result["results"]:
        row["title"]=sources[row["source_id"]]["title"]
    result["remaining_literal_terms"]=terms[12:]
    result["scope_note"]="Local company-document context only; all medical query predicates remain mandatory elsewhere."
    return result

def method_manifest():
    names=("company_research_profile.py","source_company_kb.py","schemas/company-research-profile-v1.json")
    return {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in names}

def _atomic(path,value):
    raw=json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,indent=2).encode()
    fd,temp=tempfile.mkstemp(prefix=".profile-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)

def enrich_query(record, *, directory=None, profile=None, checked_on=None):
    """Attach the prepared company plan without changing any existing field.

    The prepared source context is reused from a private digest-keyed cache.
    Every reuse validates its complete context against the current strict
    profile and full query binding; the cache has no independent authority.
    """
    out=deepcopy(record)
    configured=os.environ.get("RADAR_RESEARCH_PROFILE","").strip()
    if profile is None and not configured:
        return out
    started=time.perf_counter()
    checked_on=checked_on or datetime.now(timezone.utc).date().isoformat()
    try:
        selected=validate_profile(deepcopy(profile)) if profile is not None else load_profile(configured)
        context=_projection(record,selected,checked_on)
        context["local_sources"]=_local_source_context(record,context)
        methods=method_manifest()
        key=digest({"input":context["input_sha256"],"profile":context["profile_sha256"],
                    "method":methods,"checked_on":checked_on,"local_sourcepack":digest(context["local_sources"])})
        if directory is None:
            import store
            directory=store.DATA
        base=Path(directory).resolve()
        parent=base/"company-context"
        root=parent/selected["id"]
        if parent.is_symlink() or root.is_symlink() or root.resolve()!=root:
            raise ValueError("company_cache_symlink")
        root.mkdir(parents=True,exist_ok=True,mode=0o700)
        if root.is_symlink():
            raise ValueError("company_cache_symlink")
        path=root/(key+".json")
        if path.is_symlink():
            raise ValueError("company_cache_symlink")
        expected={"schema":"company-context-cache/1","key":key,"methods":methods,"context":context}
        cache_hit=False;cache_rejected=False
        if path.is_file():
            try:
                cached,_=_read_json(path)
                cache_hit=cached==expected
                cache_rejected=not cache_hit
            except (ValueError,OSError,json.JSONDecodeError):
                cache_rejected=True
            if cache_hit:
                context=deepcopy(cached["context"])
        if not cache_hit:
            _atomic(path,expected)
        context["receipt"]={"tool":"company.profile.project","invoked":True,
            "cache_hit":cache_hit,"cache_rejected":cache_rejected,"cache_key":key,
            "input_sha256":context["input_sha256"],"profile_sha256":context["profile_sha256"],
            "methods":methods,"network_calls":0,"model_calls":0,"calculation_calls":0,
            "queue_jobs_created":0,"scope_unchanged":True,
            "elapsed_ms":round((time.perf_counter()-started)*1000,3)}
        out["company_context"]=context
    except Exception as error:
        # This optional context cannot break or expand medical source admission.
        out["company_context"]={"schema":VERSION,"profile_id":configured or "provided",
            "status":"unavailable","reason":type(error).__name__,
            "authority":deepcopy(FORBIDDEN_AUTHORITIES),
            "receipt":{"tool":"company.profile.project","invoked":True,
                "cache_hit":False,"network_calls":0,"model_calls":0,"calculation_calls":0,
                "queue_jobs_created":0,"scope_unchanged":True}}
    assert all(out.get(k)==v for k,v in record.items() if k!="company_context")
    return out
