"""Public, bounded scientific MCP read models. No dossier summaries, contacts, or arbitrary artifact paths."""
from collections import Counter
from contextlib import closing
import hashlib
import json
import math
import re
import sqlite3

import protocol_space as protocol
import store
from catalog import CATALOG
from export_rights import denied_hashes


def _text(value, maximum):
    if not isinstance(value,str) or len(value)>maximum or any(not c.isprintable() for c in value):
        raise ValueError("Invalid search input")
    return value.strip().casefold()


def _capture_rows(db, cutoff):
    def table(name):
        return bool(db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?",(name,)).fetchone())
    seen=("COALESCE((SELECT MAX(v.at) FROM discovery_visit v WHERE v.observation_id=o.id AND v.at<=:cutoff),o.captured)"
          if table("discovery_visit") else "o.captured")
    state=("COALESCE((SELECT st.status FROM knowledge_source_state st WHERE st.observation=o.id AND st.at<=:cutoff ORDER BY st.at DESC LIMIT 1),'archived')"
           if table("knowledge_source_state") else "'archived'")
    # Select the most recently observed version before visibility or filtering. A withheld latest version cannot
    # silently revert to an earlier release of the same registry study. Only hashes of eligible rows reach the caller.
    return db.execute(f"""
        WITH ranked AS (
          SELECT o.id,o.asset,o.source,o.url,o.hash,o.captured,{seen} AS version_observed_at,
                 row_number() OVER (PARTITION BY o.url ORDER BY {seen} DESC,o.id DESC) AS position
          FROM observation o WHERE o.source=:source AND o.captured<=:cutoff
        )
        SELECT o.id,o.asset,o.source,o.url,o.hash,o.captured,o.version_observed_at,{state} AS source_state,s.mime,
               CASE WHEN length(s.body)<=8000000 THEN s.body END AS body
        FROM ranked o LEFT JOIN snapshot s ON s.hash=o.hash WHERE o.position=1 ORDER BY o.url
    """,{"source":protocol.SOURCE,"cutoff":cutoff})


def _labels(values):
    return sorted({label for v in protocol._array(values) if (label:=protocol._label(v,180,25))})


def archived_trials(query="",site_country="",phase="",as_of=None,limit=20):
    query,site,phase_id=_text(query,160),_text(site_country,90),_text(phase,24).upper()
    if phase_id and phase_id not in protocol.ENUM["phases"]:
        raise ValueError("Use a registered phase such as PHASE2 or EARLY_PHASE1")
    if type(limit) is not int or not 1<=limit<=50:
        raise ValueError("limit must be between 1 and 50")
    options={"as_of":as_of} if as_of is not None else {}
    cutoff=protocol._cutoff(options).isoformat(timespec="microseconds")
    blocked=denied_hashes()
    eligible=matched=0
    studies=[]
    path=(store.DATA/"radar.sqlite3").resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(path,uri=True,timeout=10)) as db:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        for row in _capture_rows(db,cutoff):
            if row["hash"] in blocked:continue
            nct=row["url"].removeprefix(protocol.PREFIX)
            if not protocol.NCT.fullmatch(nct) or (row["asset"]!=nct.lower() and row["asset"] not in CATALOG):continue
            status,validated=protocol._validated(row["asset"],{"as_of":cutoff,"study_id":nct},row)
            if status!="protocol_documented":continue
            source,p=validated
            ident=protocol._mapping(p.get("identificationModule"))
            title=protocol._label(ident.get("briefTitle"),350,55)
            phases=[v for v in protocol._array(protocol._mapping(p.get("designModule")).get("phases")) if protocol._enum(v,"phases")]
            conditions=_labels(protocol._mapping(p.get("conditionsModule")).get("conditions"))
            drugs=_labels([protocol._mapping(i).get("name") for i in protocol._array(protocol._mapping(p.get("armsInterventionsModule")).get("interventions"))])
            countries=_labels([protocol._mapping(s).get("country") for s in protocol._array(protocol._mapping(p.get("contactsLocationsModule")).get("locations"))])
            eligible+=1
            if phase_id and phase_id not in phases:continue
            if site and not any(site==v.casefold() for v in countries):continue
            if query and not any(query in v.casefold() for v in [nct,title or "",*conditions,*drugs]):continue
            matched+=1
            if len(studies)>=limit:continue
            metadata=protocol._mapping(p.get("statusModule"))
            studies.append(dict(study_id=nct,title=title,phases=phases,site_countries=countries,
                 registry_status=protocol._enum(metadata.get("overallStatus"),"overallStatus"),
                 registry_updated=protocol._mapping(metadata.get("lastUpdatePostDateStruct")).get("date"),
                 source=dict(provider=protocol.SOURCE,url=source["url"],snapshot_sha256=source["hash"],
                             captured_at=source["captured"],version_observed_at=source["version_observed_at"])))
    return dict(studies=studies,as_of=cutoff,coverage=dict(visible_archived_studies=eligible,matching_studies=matched,
                returned=len(studies),truncated=matched>len(studies),worldwide_denominator=None),
                order="study_id ascending",scope="Locally captured public ClinicalTrials.gov protocol metadata; country denotes a registered study site. Missing local records do not establish absence from the registry.")


def _record(name):
    item=(store.BASE/"cycle_results"/name).read_bytes()
    return json.loads(item),hashlib.sha256(item).hexdigest()


def validation_results(criterion_id=None):
    if criterion_id is not None and (not isinstance(criterion_id,str) or not re.fullmatch(r"AT-[A-Z0-9-]{1,64}",criterion_id)):
        raise ValueError("Expected a registered AT- criterion identifier")
    coverage,coverage_sha=_record("IMPLEMENTATION_COVERAGE.json")
    checks,benchmark_sha=_record("BENCHMARK_RESULTS.json")
    states={"pass","partial","not_verified","externally_blocked","failed"}
    rows=coverage["acceptance"]
    counts=Counter(row["full_status"] for row in rows)
    if set(counts)-states or len({r["id"] for r in rows})!=len(rows) or dict(counts)!=dict(Counter({k:v for k,v in coverage["acceptance_counts"].items() if v})):
        raise ValueError("Published acceptance totals do not reconcile")
    selected=None
    if criterion_id:
        row=next((r for r in rows if r["id"]==criterion_id),None)
        if row:
            selected=dict(id=criterion_id,status=row["full_status"],fully_qualified=row.get("full_qualification") is True)
    def status_counts(key):
        section=checks[key]
        allowed={"pass","passed","fail","failed","partial","blocked","skipped","not_verified"}
        result=Counter(r["status"] for r in section)
        if set(result)-allowed:raise ValueError("Unknown benchmark status")
        return dict(total=len(section),by_status=dict(result))
    sample={}
    for month in ("january","july"):
        entry=checks["cases"]["A"][month]
        sample[month]={}
        for key in ("packs_y1","revenue_y1_rub"):
            number=entry[key]
            if type(number) not in (int,float) or not math.isfinite(number) or number<0:
                raise ValueError("Invalid published calendar benchmark")
            sample[month][key]=number
    return dict(calendar_benchmark={"case":"A","basis":"frozen illustrative example","results":sample},
                criterion=selected,requested_criterion_found=bool(selected) if criterion_id else None,
                acceptance=dict(total=len(rows),by_status=dict(counts)),operator_actions=status_counts("operator_actions"),
                acceptance_exercises=status_counts("user_acceptance"),
                artifacts={"IMPLEMENTATION_COVERAGE.json":coverage_sha,"BENCHMARK_RESULTS.json":benchmark_sha},
                scope="Counts in the published installation artifacts. Operator exercises, normative criteria and external expert sign-off have different denominators. Partial and externally blocked criteria remain open.")


def price_calendar(register,scenario,sku,use_constant_price=False):
    from price_projection import project
    if not isinstance(register,dict) or not isinstance(register.get("price"),dict) or register["price"].get("basis")!="scenario_manufacturer_gross":
        raise ValueError("Supply an explicit manufacturer gross price record. Stored market observations are outside this profile.")
    if not isinstance(scenario,dict) or type(use_constant_price) is not bool:
        raise ValueError("Supply a calendar scenario and explicit boolean transfer flag")
    # The calendar backend ignores unrelated scenario keys when a price transfer is blocked; reject any request
    # for stored entity identifiers regardless of the price year or availability of a numeric price.
    for body in (scenario,register,register["price"]):
        if {"asset_id","observation_id","company_id","binding_ids","calculation_id","company"} & body.keys():
            raise ValueError("Only explicit records supplied with this request are supported")
    result=project(dict(register=register,scenario=scenario,sku=sku,use_constant_price=use_constant_price))
    return {k:v for k,v in result.items() if k!="inputs"}
