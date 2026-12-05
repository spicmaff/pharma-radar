"""Public human trial registration descriptors with immutable source and time-qualified JSON pointers.

This projection has no result-to-outcome, protocol-to-estimand or protocol-to-clinical population binding.
Eligibility free text is never returned wholesale. A small positive grammar permits short administrative
excerpts alongside explicit registry fields, preserving source wording and polarity.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import unicodedata

from run_evidence import stamp
from store import dump, now

VERSION = "ctgov.protocol-space/1"
SOURCE = "ClinicalTrials.gov"
NCT = re.compile(r"NCT[0-9]{8}")
PREFIX = "https://clinicaltrials.gov/study/"
PROTO = "/protocolSection/"
# Accepted with HTTP 200 on the provider's specific-record API; includes no descriptions or eligibility prose.
REGISTRY_METADATA_FIELDS = (
    "NCTId,BriefTitle,OverallStatus,StudyType,Phase,DesignAllocation,DesignInterventionModel,DesignPrimaryPurpose,"
    "DesignMasking,DesignWhoMasked,EnrollmentCount,EnrollmentType,ArmGroupLabel,ArmGroupType,"
    "ArmGroupInterventionName,InterventionType,InterventionName,Condition,PrimaryOutcomeMeasure,"
    "PrimaryOutcomeTimeFrame,SecondaryOutcomeMeasure,SecondaryOutcomeTimeFrame,MinimumAge,MaximumAge,"
    "Sex,HealthyVolunteers,StdAge,LastUpdatePostDate,ResultsFirstPostDate,LocationCountry,StartDate,CompletionDate"
)
ENUM = {
    "studyType": {"INTERVENTIONAL","OBSERVATIONAL","EXPANDED_ACCESS"},
    "phases": {"EARLY_PHASE1","PHASE1","PHASE2","PHASE3","PHASE4","NA"},
    "overallStatus": {"ACTIVE_NOT_RECRUITING","COMPLETED","ENROLLING_BY_INVITATION","NOT_YET_RECRUITING",
                      "RECRUITING","SUSPENDED","TERMINATED","WITHDRAWN","UNKNOWN","AVAILABLE",
                      "NO_LONGER_AVAILABLE","TEMPORARILY_NOT_AVAILABLE","APPROVED_FOR_MARKETING","WITHHELD"},
    "allocation": {"RANDOMIZED","NON_RANDOMIZED","NA"},
    "interventionModel": {"SINGLE_GROUP","PARALLEL","CROSSOVER","FACTORIAL","SEQUENTIAL"},
    "primaryPurpose": {"TREATMENT","PREVENTION","DIAGNOSTIC","SUPPORTIVE_CARE","SCREENING","HEALTH_SERVICES_RESEARCH",
                       "BASIC_SCIENCE","DEVICE_FEASIBILITY","OTHER"},
    "observationalModel": {"COHORT","CASE_CONTROL","CASE_ONLY","CASE_CROSSOVER","ECOLOGIC_OR_COMMUNITY","FAMILY_BASED","OTHER"},
    "timePerspective": {"RETROSPECTIVE","PROSPECTIVE","CROSS_SECTIONAL","OTHER"},
    "masking": {"NONE","SINGLE","DOUBLE","TRIPLE","QUADRUPLE"},
    "whoMasked": {"PARTICIPANT","CARE_PROVIDER","INVESTIGATOR","OUTCOMES_ASSESSOR"},
    "armType": {"EXPERIMENTAL","ACTIVE_COMPARATOR","PLACEBO_COMPARATOR","SHAM_COMPARATOR","NO_INTERVENTION","OTHER"},
    "interventionType": {"DRUG","BIOLOGICAL","DEVICE","PROCEDURE","RADIATION","BEHAVIORAL","GENETIC",
                         "DIETARY_SUPPLEMENT","COMBINATION_PRODUCT","DIAGNOSTIC_TEST","OTHER"},
    "sex": {"FEMALE","MALE","ALL"},
    "stdAges": {"CHILD","ADULT","OLDER_ADULT"},
    "enrollmentType": {"ACTUAL","ESTIMATED"},
}
# Only short names or administrative descriptors may pass from label fields. Any uncertainty omits the label.
# Descriptions, contact/site people, treatment schedules, free narratives and results values are never projected.
UNSAFE = re.compile(r"https?://|www\.|@|[<>{}=;\\]|\b(?:administer|add|mix|incubate|incubation|culture|cultivate|"
                    r"transfer|dilute|dilution|inject|inoculat\w*|centrifug\w*|transfect\w*|transduc\w*|"
                    r"passag\w*|propagat\w*|synthesi[sz]\w*|assemble|plasmid|cloning|vector|viral titer|"
                    r"sequence of steps|then|pipett\w*|stir|purif\w*|reconstitut\w*|buffer|supernatant|"
                    r"engineer(?:ed|ing)?|amplif\w*|protocol instructions|patient name|mrn|address|phone)\b|"
                    r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|μg|µg|ng|g/kg|mg/kg|mol|mmol|ml|μl|µl|pfu|cfu|rpm|°c)\b|[ACGT]{10,}",re.I)
LABEL_CHAR=re.compile(r"[\w\s()\[\]–—−+\-,.:/%'’&\u2264\u2265]+")
AGE=re.compile(r"(?:0|[1-9]\d{0,3})(?:\.\d{1,2})? (?:Years?|Months?|Weeks?|Days?|Hours?|Minutes?)",re.I)
AGE_PHRASE=r"(?:aged?\s*)?\d{1,3}(?:\s*[-–]\s*\d{1,3})?\s*(?:years?|months?)(?:\s+(?:of age|and (?:over|older)|or (?:over|older)))?"
CRITERIA=re.compile(r"(?:Written informed consent(?: (?:provided|obtained))?|Willing(?:ness)? to (?:sign|provide) (?:written )?informed consent|"
                    r"Ability to provide (?:written )?informed consent|(?:Male or female|Men and women|Adults?|Participants?|Patients?)"
                    r"(?: participants?| patients?)?\s+"+AGE_PHRASE+r"|"+AGE_PHRASE+r"|"
                    r"(?:ECOG|Eastern Cooperative Oncology Group(?: \(ECOG\))?) performance status (?:of )?(?:[0-4]|[0-4]\s*[-–]\s*[0-4]|[0-4] (?:or|to) [0-4]))[.]?",re.I)
STOP_REASONS={
    "futility":"futility_reported", "lack of efficacy":"lack_of_efficacy_reported",
    "lack of efficacy.":"lack_of_efficacy_reported","lack of enrollment":"recruitment_difficulty_reported",
    "low enrollment":"recruitment_difficulty_reported","poor recruitment":"recruitment_difficulty_reported",
    "slow recruitment":"recruitment_difficulty_reported","safety concerns":"safety_concern_reported",
}

# Response shape permitted for the optional, single-record metadata acquisition.
# These are leaf keys, so an excluded sibling cannot piggyback on an otherwise allowed module.
_REQUEST_LEAVES={
    "identificationModule":{"nctId","briefTitle"},
    "statusModule":{"overallStatus","lastUpdatePostDateStruct.date","lastUpdatePostDateStruct.type",
                    "resultsFirstPostDateStruct.date","resultsFirstPostDateStruct.type","startDateStruct.date","startDateStruct.type",
                    "completionDateStruct.date","completionDateStruct.type"},
    "conditionsModule":{"conditions.*"},
    "designModule":{"studyType","phases.*","designInfo.allocation","designInfo.interventionModel",
                    "designInfo.primaryPurpose","designInfo.maskingInfo.masking","designInfo.maskingInfo.whoMasked.*",
                    "enrollmentInfo.count","enrollmentInfo.type"},
    "armsInterventionsModule":{"armGroups.*.label","armGroups.*.type","armGroups.*.interventionNames.*","interventions.*.type","interventions.*.name"},
    "outcomesModule":{"primaryOutcomes.*.measure","primaryOutcomes.*.timeFrame","secondaryOutcomes.*.measure","secondaryOutcomes.*.timeFrame"},
    "eligibilityModule":{"minimumAge","maximumAge","sex","healthyVolunteers","stdAges.*"},
    "contactsLocationsModule":{"locations.*.country"},
}
_METADATA_LEAVES={tuple(("protocolSection."+mod+"."+field).split(".")) for mod,fields in _REQUEST_LEAVES.items() for field in fields}|{("hasResults",)}
_METADATA_BRANCHES={key[:i] for key in _METADATA_LEAVES for i in range(len(key))}


def validate_requested_metadata(doc):
    """Reject the entire wire artifact before storing any bytes if its fields exceed the selected contract."""
    def check(obj,path):
        if path in _METADATA_LEAVES:
            if path in (("hasResults",),("protocolSection","eligibilityModule","healthyVolunteers")):
                valid=type(obj) is bool
            elif path==("protocolSection","designModule","enrollmentInfo","count"):
                valid=type(obj) is int and 0<=obj<=1_000_000_000
            else:
                valid=isinstance(obj,str) and 0<len(obj)<=480 and not any(unicodedata.category(x).startswith("C") for x in obj)
                if valid:
                    value=unicodedata.normalize("NFKC",obj)
                    valid=not UNSAFE.search(value) and not re.search(r"[<>]|\b(?:telephone|email|identifier of patient)\b",value,re.I)
            if not valid:raise ValueError("unexpected_registry_metadata_value")
        elif path not in _METADATA_BRANCHES:
            raise ValueError("unexpected_registry_metadata_field")
        elif isinstance(obj,dict):
            if path+("*",) in _METADATA_BRANCHES or path+("*",) in _METADATA_LEAVES:
                raise ValueError("unexpected_registry_metadata_shape")
            for key,child in obj.items():check(child,(*path,key))
        elif isinstance(obj,list) and (path+("*",) in _METADATA_BRANCHES or path+("*",) in _METADATA_LEAVES):
            for child in obj:check(child,(*path,"*"))
        else:
            raise ValueError("unexpected_registry_metadata_shape")
    check(doc,())


def _mapping(value):
    return value if isinstance(value,dict) else {}


def _array(value):
    return value if isinstance(value,list) else []


def _enum(value,key):
    return value if isinstance(value,str) and value in ENUM[key] else None


def _label(value,maximum=160,words=24):
    if not isinstance(value,str) or not value.strip() or len(value)>maximum or len(value.split())>words:
        return None
    if any(unicodedata.category(x).startswith("C") for x in value) or UNSAFE.search(unicodedata.normalize("NFKC",value)):
        return None
    if not LABEL_CHAR.fullmatch(value) or re.search(r"[.!?]\s+[A-Z]",value):
        return None
    return value.strip()


def _cutoff(opts):
    if not isinstance(opts,dict) or set(opts)-{"as_of","study_id"}:
        raise ValueError("Неизвестный параметр зарегистрированного протокола")
    if opts.get("study_id") is not None and (not isinstance(opts["study_id"],str) or not NCT.fullmatch(opts["study_id"])):
        raise ValueError("Некорректный номер исследования")
    return stamp(opts["as_of"],day_end=True) if opts.get("as_of") else stamp(now())


def _empty(aid,opts,status):
    return dict(schema=VERSION,asset_id=aid,name=aid,study_id=opts.get("study_id"),as_of=opts.get("as_of"),kind="registry_protocol",
                status=status,evidence_clock="local_capture",scope={},observations=[],bindings=[],protocol_facts=[],planned_outcomes=[],
                arms=[],interventions=[],registry_signals=[],eligibility={"original_excerpts":[],"structured_rules":[],"complete":False},
                graph={"nodes":[],"edges":[]},unknowns=[],provenance=[],archived_sources=[],available_studies=[],replay_eligible=False,
                semantic_binding=dict(status="abstained",estimand=None,treatment_effect=None,population_transfer=None,
                                      line_of_therapy=None,comparative_ranking=None),
                approval_status="unknown_from_registry_protocol",regulatory_action_date=None)


def _pointer(src,path):
    return dict(src,locator=path)


def _validated(aid,opts,row):
    cutoff=_cutoff(opts)
    if row is None:return "source_unavailable",None
    row=dict(row)
    if not isinstance(aid,str) or row.get("asset")!=aid or row.get("source")!=SOURCE or row.get("mime")!="application/json" or not row.get("id"):
        return "source_linkage_mismatch",None
    if row.get("source_state","archived")!="archived":return "source_inactive_at_cutoff",None
    try:
        captured=stamp(row["captured"])
        seen=stamp(row["version_observed_at"])
    except (KeyError,ValueError,TypeError):
        return "source_time_unverified",None
    if captured>seen or seen>cutoff or captured>cutoff:return "unavailable_as_of",None
    body=row.get("body")
    if not isinstance(body,bytes) or not body or len(body)>8_000_000 or hashlib.sha256(body).hexdigest()!=row.get("hash"):
        return "source_hash_mismatch",None
    try:
        raw=json.loads(body)
        if dump(raw).encode()!=body:return "noncanonical_snapshot",None
    except (ValueError,UnicodeError,TypeError,RecursionError):
        return "invalid_snapshot",None
    p=_mapping(_mapping(raw).get("protocolSection"))
    nct=_mapping(p.get("identificationModule")).get("nctId")
    if not isinstance(nct,str) or not NCT.fullmatch(nct) or row.get("url")!=PREFIX+nct:
        return "source_linkage_mismatch",None
    if opts.get("study_id",nct)!=nct or (NCT.fullmatch(aid.upper()) and aid.upper()!=nct):
        return "source_linkage_mismatch",None
    status_dates=_mapping(p.get("statusModule"))
    for field in ("lastUpdatePostDateStruct","resultsFirstPostDateStruct"):
        version_date=_mapping(status_dates.get(field)).get("date")
        if version_date is None:continue
        try:
            if dt.date.fromisoformat(version_date)>captured.date():return "source_time_unverified",None
        except (ValueError,TypeError):
            return "source_time_unverified",None
    src=dict(id=row["id"],hash=row["hash"],url=row["url"],captured=row["captured"],version_observed_at=row["version_observed_at"],
             source=SOURCE,study=nct)
    return "protocol_documented",(src,p)


def _add(facts,src,path,role,label,value,unit=None,**extra):
    if value is not None:
        facts.append(dict(id=path,role=role,label=label,value=value,unit=unit,source=_pointer(src,path),**extra))


def _population(p,src):
    path=PROTO+"eligibilityModule/"
    el=_mapping(p.get("eligibilityModule"))
    rules=[]
    for field in ("minimumAge","maximumAge","sex","healthyVolunteers","stdAges"):
        value=el.get(field)
        if field in ("minimumAge","maximumAge"):value=value if isinstance(value,str) and AGE.fullmatch(value) else None
        elif field=="sex":value=_enum(value,"sex")
        elif field=="healthyVolunteers":value=value if type(value) is bool else None
        else:value=[x for x in _array(value) if _enum(x,"stdAges")] or None
        if value is not None:rules.append(dict(field=field,value=value,source=_pointer(src,path+field)))
    criteria=el.get("eligibilityCriteria")
    excerpts=[]
    if isinstance(criteria,str):
        section=None
        for line_num,raw in enumerate(criteria[:36_000].splitlines()):
            simple=raw.strip().rstrip(":").casefold()
            if simple in {"inclusion criteria","exclusion criteria"}:
                section="inclusion" if simple=="inclusion criteria" else "exclusion"
                continue
            # A free-text line can qualify or negate the following bullet. Renew only at an explicit heading.
            if simple.endswith("criteria") or raw.strip().endswith(":"):
                section=None
                continue
            if len(excerpts)>=3:break
            # Only autonomous top-level bullets under an explicit heading are eligible.
            bullet=re.fullmatch(r"(?:\* |- |• )(.{1,140})",raw.strip())
            if not bullet and raw.strip():
                section=None
                continue
            if not section or not bullet or not CRITERIA.fullmatch(bullet[1]):continue
            if raw[:1].isspace():continue
            excerpts.append(dict(section=section,text=bullet[1],line=line_num+1,source=_pointer(src,path+"eligibilityCriteria")))
    return dict(original_excerpts=excerpts,structured_rules=rules,complete=False,source_text_present=isinstance(criteria,str),
                interpretation="limited_registry_fields_and_selected_original_bullets",patient_eligibility="unassessed")


def _arm_info(p,src,facts):
    mod=_mapping(p.get("armsInterventionsModule"))
    base=PROTO+"armsInterventionsModule/"
    interventions=[];arms=[]
    for i,element in enumerate(_array(mod.get("interventions"))[:512]):
        entry=_mapping(element);name=_label(entry.get("name"),100);typ=_enum(entry.get("type"),"interventionType")
        if not name:continue
        ptr=base+f"interventions/{i}"
        interventions.append(dict(name=name,type=typ,source=_pointer(src,ptr+"/name"),
                                  type_source=_pointer(src,ptr+"/type") if typ else None))
        _add(facts,src,ptr+"/name","intervention_label","Зарегистрированное вмешательство",name)
    for i,element in enumerate(_array(mod.get("armGroups"))[:512]):
        if not isinstance(element,dict):continue
        ptr=base+f"armGroups/{i}"
        typ=_enum(element.get("type"),"armType")
        label=_label(element.get("label"),120)
        refs=[]
        for j,item in enumerate(_array(element.get("interventionNames"))[:64]):
            name=_label(item,130)
            if name:
                refs.append(dict(label=name,source=_pointer(src,ptr+f"/interventionNames/{j}")))
        if not any((label,typ,refs)):continue
        role={"ACTIVE_COMPARATOR":"active_comparator","PLACEBO_COMPARATOR":"placebo_comparator","SHAM_COMPARATOR":"sham_comparator",
              "NO_INTERVENTION":"no_intervention","EXPERIMENTAL":"experimental"}.get(typ,"unknown")
        arms.append(dict(label=label,type=typ,role=role,intervention_names=[r["label"] for r in refs],intervention_refs=refs,
                         source=_pointer(src,ptr),type_source=_pointer(src,ptr+"/type") if typ else None))
    return arms,interventions


def _outcomes(p,src):
    measure=_mapping(p.get("outcomesModule"));out=[]
    for coll,category in (("primaryOutcomes","primary"),("secondaryOutcomes","secondary"),("otherOutcomes","other")):
        for i,raw in enumerate(_array(measure.get(coll))[:256]):
            e=_mapping(raw);raw_name=e.get("measure");name=_label(raw_name)
            if not name and isinstance(raw_name,str) and re.match(
                r"^(?:number of (?:participants|patients)|incidence (?:and|of)|the primary end ?point is|assess cognitive efficacy)\b",
                raw_name,re.I):
                name=_label(raw_name,210,30)
            if not name:continue
            frame=_label(e.get("timeFrame"),120)
            ptr=PROTO+"outcomesModule/"+coll+f"/{i}"
            out.append(dict(category=category,measure=name,time_frame=frame,role="planned_measure",value=None,
                            source=_pointer(src,ptr+"/measure"),time_frame_source=_pointer(src,ptr+"/timeFrame") if frame else None))
    return out


def _design(p,src,facts):
    dsg=_mapping(p.get("designModule"));info=_mapping(dsg.get("designInfo"));mask=_mapping(info.get("maskingInfo"))
    root=PROTO+"designModule/"
    for key,label in (("studyType","Тип исследования"),("phases","Зарегистрированная фаза")):
        value=([v for v in _array(dsg.get(key)) if _enum(v,key)] or None) if key=="phases" else _enum(dsg.get(key),key)
        _add(facts,src,root+key,"registered_design",label,value)
    for key,label in (("allocation","Распределение"),("interventionModel","Модель исследования"),
                      ("primaryPurpose","Цель исследования"),("observationalModel","Наблюдательная модель"),
                      ("timePerspective","Временная перспектива")):
        _add(facts,src,root+"designInfo/"+key,"registered_design",label,_enum(info.get(key),key))
    for key,label in (("masking","Маскирование"),("whoMasked","Участники маскирования")):
        value=([v for v in _array(mask.get(key)) if _enum(v,key)] or None) if key=="whoMasked" else _enum(mask.get(key),key)
        _add(facts,src,root+"designInfo/maskingInfo/"+key,"registered_design",label,value)
    enr=_mapping(dsg.get("enrollmentInfo"));count=enr.get("count");typ=_enum(enr.get("type"),"enrollmentType")
    if type(count) is int and 0<=count<=1_000_000_000:
        _add(facts,src,root+"enrollmentInfo/count","enrollment_count","Число участников по реестру",count,"participants",
             enrollment_type=typ,type_source=_pointer(src,root+"enrollmentInfo/type") if typ else None)


def _admin(p,src,facts):
    section=_mapping(p.get("statusModule"));base=PROTO+"statusModule/"
    status=_enum(section.get("overallStatus"),"overallStatus")
    _add(facts,src,base+"overallStatus","registry_admin","Статус исследования",status)
    signals=[]
    if status in {"SUSPENDED","TERMINATED","WITHDRAWN"}:
        signals.append(dict(code=status.lower(),label=status,source=_pointer(src,base+"overallStatus"),scope="study_status"))
        reason=section.get("whyStopped")
        if isinstance(reason,str) and reason.strip().casefold() in STOP_REASONS:
            signals.append(dict(code=STOP_REASONS[reason.strip().casefold()],label=reason.strip(),source=_pointer(src,base+"whyStopped"),
                                scope="registry_reported_stopping_reason"))
    for field,label in (("resultsFirstPostDateStruct","Дата первой публикации результатов в реестре"),
                        ("lastUpdatePostDateStruct","Дата публикации версии записи")):
        date=_mapping(section.get(field)).get("date")
        if isinstance(date,str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}",date):
            try:dt.date.fromisoformat(date)
            except ValueError:continue
            _add(facts,src,base+field+"/date","registry_admin",label,date)
    return signals


def profile(aid,opts,row):
    opts=opts or {}
    status,data=_validated(aid,opts,row)
    out=_empty(aid,opts,status)
    if not data:
        out["unknowns"]=["Допустимая версия протокола на дату среза отсутствует."]
        return out
    src,p=data; facts=out["protocol_facts"]
    nct=src["study"];prov=_pointer(src,PROTO+"identificationModule/nctId")
    out.update(study_id=nct,name=nct,provenance=[prov],archived_sources=[prov],available_studies=[nct])
    conditions=[]
    for i,raw in enumerate(_array(_mapping(p.get("conditionsModule")).get("conditions"))[:128]):
        value=_label(raw)
        if value:
            conditions.append(value)
            _add(facts,src,PROTO+f"conditionsModule/conditions/{i}","registered_condition","Зарегистрированное заболевание",value)
    out["registry_signals"]=_admin(p,src,facts)
    _design(p,src,facts)
    out["eligibility"]=_population(p,src)
    out["arms"],out["interventions"]=_arm_info(p,src,facts)
    out["planned_outcomes"]=_outcomes(p,src)
    out["scope"]=dict(study_family=nct,conditions=conditions,population_basis="registered criteria only",
                      comparison_basis="registry design",knowledge_basis="archived_protocol")
    out["unknowns"]=["По регистрационной записи не установлены эффект терапии, межисследовательское сравнение и переносимость популяции."]
    for missing,present in (("Численность набора неизвестна в этом срезе.",any(x["role"]=="enrollment_count" for x in facts)),
                            ("Плечи не указаны в доступных полях.",out["arms"]),
                            ("Сроки зарегистрированных исходов неизвестны.",any(x["time_frame"] for x in out["planned_outcomes"])),
                            ("Формальные критерии в доступных полях отсутствуют.",out["eligibility"]["structured_rules"] or out["eligibility"]["original_excerpts"])):
        if not present:out["unknowns"].append(missing)
    nodes=[dict(id="trial",label=nct,kind="trial"),dict(id="source",label=SOURCE,kind="source")]
    edges=[dict(source="source",target="trial",relation="архивная регистрация")]
    for i,measure in enumerate(out["planned_outcomes"][:12]):
        key="measure-"+str(i);nodes.append(dict(id=key,label=measure["measure"],kind="planned_measure"))
        edges.append(dict(source="trial",target=key,relation="плановый показатель"))
    out["graph"]=dict(nodes=nodes,edges=edges)
    return out


def protocol_profile(c,aid,opts=None):
    """The caller owns one read transaction. Select the most recently observed version per canonical study URL."""
    opts=opts or {};cutoff=_cutoff(opts).isoformat(timespec="microseconds")
    requested=opts.get("study_id")
    visits=c.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_visit'").fetchone()
    seen="COALESCE((SELECT MAX(v.at) FROM discovery_visit v WHERE v.observation_id=o.id AND v.at<=?),o.captured)" if visits else "o.captured"
    params=(cutoff,aid,cutoff) if visits else (aid,cutoff)
    latest={}
    for r in c.execute(f"SELECT o.id,o.url,o.hash,{seen} seen FROM observation o WHERE o.asset=? AND o.captured<=? AND o.source='ClinicalTrials.gov' ORDER BY seen,o.id",params):
        url=r["url"]
        if not isinstance(url,str) or not url.startswith(PREFIX):continue
        nct=url[len(PREFIX):]
        if NCT.fullmatch(nct) and (not NCT.fullmatch(aid.upper()) or nct==aid.upper()):
            latest[nct]=dict(r)
    if not requested and len(latest)>1:
        out=_empty(aid,opts,"study_selection_required")
        out["available_studies"]=sorted(latest);out["unknowns"]=["Для профиля выберите отдельный протокол."]
        return out
    if not latest or (requested is not None and requested not in latest):return profile(aid,opts,None)
    entry=latest[requested] if requested else next(iter(latest.values()))
    row=c.execute("SELECT o.*,s.body,s.mime FROM observation o JOIN snapshot s USING(hash) WHERE o.id=?",(entry["id"],)).fetchone()
    if row is None:return profile(aid,opts,None)
    state="archived"
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='knowledge_source_state'").fetchone():
        state_row=c.execute("SELECT status FROM knowledge_source_state WHERE observation=? AND at<=? ORDER BY at DESC LIMIT 1",(entry["id"],cutoff)).fetchone()
        if state_row:state=state_row[0]
    return profile(aid,opts,dict(row,version_observed_at=entry["seen"],source_state=state))
