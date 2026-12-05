"""Portfolio screening, evidence matrix and traceable report generation.
Existing clinical arm-scope, normalization, literature and economics components are reused.
Unresolved hypotheses are never called verified unique medicinal products.
"""
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone, date
import concurrent.futures as cf
import json,re,hashlib,unicodedata,math
from retrieval_coverage.transport import atomic_json
from query_indications import record_basis, indication_basis
from decision_context import distinct_condition, non_product
import decision_clinic, query_live, portfolio_market
from portfolio_registry import read_json, sha

STOP={"WITHDRAWN","TERMINATED","SUSPENDED"}
KINDS={"molecule":"Молекулярный продукт","cell":"Клеточный продукт","unknown":"Модальность не подтверждена"}
SEGMENT_PATTERNS={
 "nmCRPC":r"\b(?:nmcrpc|non[- ]metastatic (?:castration[- ]resistant|crpc)|nonmetastatic castration[- ]resistant)\b",
 "mCRPC":r"\b(?:mcrpc|metastatic castration[- ]resistant|castration[- ]resistant metastatic)\b",
 "mHSPC":r"\b(?:mhspc|mcspc|metastatic (?:hormone[- ]sensitive|castration[- ]sensitive))\b",
 "HRR":r"\b(?:hrr|homologous recombination repair|brca[12]?)\b",
 "PSMA":r"\b(?:psma[- ]positive|psma expressing|psma[- ]avid|psma expression|psma[- ]targeted|psma[- ]directed)\b",
 "post-taxane":r"\b(?:post[- ]docetaxel|after docetaxel|previously treated with docetaxel|prior taxane)\b",
 "Localized":r"\b(?:localized prostate cancer|localised prostate cancer|localized prostate adenocarcinoma)\b",
 "Biochemical recurrence":r"\b(?:biochemical recurrence|biochemically recurrent)\b"}
TARGET_PATTERNS={"PSMA":r"\b(?:psma|prostate[- ]specific membrane antigen)\b",
 "AR":r"\b(?:androgen receptor|ar[- ](?:inhibitor|antagonist|degrader))\b",
 "PARP":r"\bparp(?:1|2)?\b","STEAP1":r"\bsteap[- ]?1\b",
 "PSCA":r"\b(?:psca|prostate stem cell antigen)\b","PD-1/PD-L1":r"\b(?:pd[- ]?1|pd[- ]?l1|pdl1)\b",
 "B7-H3":r"\b(?:b7[- ]h3|cd276)\b","CD46":r"\bcd46\b","AKT":r"\bakt[123]?\b",
 "DLL3":r"\bdll3\b","TROP2":r"\btrop[- ]?2\b","HER2":r"\b(?:her[- ]?2|erbb2)\b",
 "DNA repair":r"\b(?:dna repair|homologous recombination)\b"}

def compact_name(value):
    return " ".join(unicodedata.normalize("NFKC",str(value or "")).strip().split())

def exact_key(value):
    return compact_name(value).casefold()

def finite(v):
    try:
        v=float(v); return v if math.isfinite(v) else None
    except (ValueError,TypeError):return None

def observed_ci(primary):
    """Only existing arm-scope admitted, explicitly interval-valid estimates."""
    out=[]
    for o in primary:
        for field in ("analyses","regimen_analyses"):
            for a in o.get(field,[]):
                b=a.get("binding",{})
                lo,hi,val=(finite(a.get(k)) for k in ("ciLowerLimit","ciUpperLimit","paramValue"))
                if not b.get("interval_valid") or None in (lo,hi,val) or not lo<=val<=hi: continue
                out.append({"endpoint":o.get("title"),"unit":o.get("unit"),"timeframe":o.get("timeframe"),
                   "type":a.get("paramType"),"estimate":val,"low":lo,"high":hi,"ci_level":finite(a.get("ciPctValue")),
                   "p":a.get("pValue"),"scope":b.get("scope"),"group_a":b.get("candidate_arm"),
                   "group_b":b.get("other_arm"),"source_path":b.get("source_path")})
    return out

def role_for(intervention,ai):
    labels=intervention.get("armGroupLabels",[])
    roles={a.get("type","UNKNOWN") for a in ai.get("armGroups",[]) if a.get("label") in labels}
    if not roles:
        name=exact_key(intervention.get("name"))
        for arm in ai.get("armGroups",[]):
            if any(exact_key(str(v).split(": ",1)[-1])==name for v in arm.get("interventionNames",[])):
                roles.add(arm.get("type","UNKNOWN"))
    if roles=={"EXPERIMENTAL"}:return "experimental"
    if "EXPERIMENTAL" in roles:return "shared"
    if roles and roles <= {"ACTIVE_COMPARATOR","PLACEBO_COMPARATOR","SHAM_COMPARATOR","NO_INTERVENTION"}:return "control"
    return "unresolved"

def classify(i,title):
    """Modality screen, not proof of chemical identity. Separate regimen/class labels."""
    name=compact_name(i.get("name")); typ=i.get("type")
    text=" ".join([name,*(i.get("otherNames") or []),i.get("description") or ""])
    if typ not in ("DRUG","BIOLOGICAL","GENETIC","COMBINATION_PRODUCT"):
        return None,"non_drug_registry_type"
    if re.search(r"\b(?:imaging agent|radiotracer|diagnostic tracer|contrast agent|imaging only)\b",name,re.I):
        return "excluded","diagnostic_label"
    # Explicit tracer labels and documented surgery-imaging studies are not therapeutic drug candidates.
    if re.search(r"\b(?:68\s*Ga[- ]PSMA|18\s*F[- ]DCFPyL|68\s*Ga[- ]PSMA[- ]HBED|Gallium\s+Ga\s+68\s+Gozetotide)\b",name,re.I):
        return "excluded","diagnostic_label"
    if re.search(r"\b(?:fluorescent contrast agent|intraoperative imaging|fluorescent imaging|diagnostic imaging)\b",title+" "+text,re.I) and re.search(r"\b(?:DGPR1008|ZOPOCIANINE|OTL78)\b",name,re.I):
        return "excluded","diagnostic_label"
    if re.fullmatch(r"(?:androgen deprivation therapy(?:\s*\(ADT\))?|antiandrogen therapy|androgen suppression therapy|androgen receptor (?:pathway|signaling) inhibitors?(?:\s*\(ARPIs?\))?|ARPI therapy|GnRH agonist/antagonist|cancer therapeutic procedure)",name,re.I):
        return "excluded","therapeutic_class_or_unspecified"
    if typ=="COMBINATION_PRODUCT" or re.search(r"\s(?:with|plus|and|&)\s|\s\+\s",name,re.I):
        return "regimen","combined_intervention_label"
    if re.search(r"^(?:ADT|ARPI[s]?|BAT|SOC|hormone therapy|androgen deprivation(?: therapy)?|androgen receptor (?:pathway )?inhibitors?|GnRH (?:agonist|antagonist)s?|LHRH (?:agonist|antagonist)s?|chemotherapy|radiotherapy|investigator.s choice|physician.s choice|standard therapy|antiandrogens?)$",name,re.I):
        return "excluded","therapeutic_class_or_unspecified"
    kind=query_live._kind(i,title)
    if kind=="cell" or re.search(r"\bsipuleucel[- ]t\b",name,re.I):
        return "cell","explicit_cell_or_existing_classifier"
    if re.search(r"\b(?:gene transfer|viral vector|oncolytic virus|gene therapy)\b",name,re.I):
        return "unknown","gene_modality_not_confirmed_molecular"
    if kind=="molecule":
        return "molecule","existing_modality_classifier"
    if typ=="DRUG":
        return "molecule","named_registry_DRUG_provisional"
    if re.search(r"\b(?:antibody|bispecific|monoclonal|ADC|fusion protein|peptide|radioligand|radiopharmaceutical|radionuclide)\b",text,re.I):
        return "molecule","explicit_molecular_description"
    return "unknown","modality_unresolved"

def aliases(as_of):
    # Reuse the repository's existing dated authoritative alias catalog.
    import normalization_runtime as nr
    catalog,_=nr._curated_catalog()
    from biomedical_normalization.service import NormalizationService
    return NormalizationService(catalog)

def normalize_product(service,name,kind,as_of):
    try:
        r=service.resolve({"text":name,"kind":"molecule" if kind=="molecule" else "product","attributes":{}},as_of=as_of)
        eid=r.get("canonical_id")
        if eid:
            return eid,service.entities[eid]["label"],r.get("status"),r
    except (ValueError,TypeError,KeyError):pass
    return None,name,"provisional_label",None

def cohort_tags(p):
    ident=p.get("identificationModule",{})
    text=" ".join([ident.get("briefTitle",""),ident.get("officialTitle",""),
         *p.get("conditionsModule",{}).get("conditions",[])])
    return [k for k,pat in SEGMENT_PATTERNS.items() if re.search(pat,text,re.I)]

def target_tags(i):
    # Interventions only, never infer target from a different arm/title.
    text=" ".join([i.get("name",""),i.get("description","") or "",*i.get("otherNames",[])])
    return [{"target":k,"basis":m.group(),"field":"intervention name/description/aliases"}
            for k,pat in TARGET_PATTERNS.items() if (m:=re.search(pat,text,re.I))]

def project(discovery):
    scope=discovery["scope"]; universal=scope.get("schema")=="universal-research-plan/1"; end=scope.get("as_of",scope["end"]) if universal else scope["end"]
    if universal:import universal_projection as up
    service=aliases(end)
    groups={}; protocols=[]; excluded=[]; occurrences=[]; issues=[]
    event_map=defaultdict(list)
    for e in discovery["events"]:event_map[e["id"]].append(e)
    for nct in sorted(discovery["records"]):
        source=discovery["records"][nct]
        p=source["raw"]["protocolSection"]; idn=p["identificationModule"]
        title=idn.get("briefTitle",""); cond=p.get("conditionsModule",{}).get("conditions",[])
        d=p.get("designModule",{}); ai=p.get("armsInterventionsModule",{})
        updated=p["statusModule"].get("lastUpdatePostDateStruct",{}).get("date","")
        basis=record_basis(scope["condition"],cond,title)
        purpose=d.get("designInfo",{}).get("primaryPurpose")
        if source.get("conflict"):reason="version_conflict"
        elif not updated or updated>end:reason="version_after_cutoff_or_unknown"
        elif not basis:reason="condition_not_confirmed"
        elif purpose!="TREATMENT" and not (universal and scope.get("subject_type")=="study"):reason="not_explicit_treatment"
        else:reason=None
        if reason:
            excluded.append({"nct":nct,"title":title,"reason":reason,"purpose":purpose,"url":"https://clinicaltrials.gov/study/"+nct})
            continue
        mixed=any(distinct_condition(v,scope["condition"]) for v in cond) if scope["condition"] else len(set(cond))>1
        try:
            study=decision_clinic._parse(source["raw"],nct,end)
            if universal and study and not study.get("error"):study["source_sha256"]=source["raw_page_sha256"]
        except Exception as exc:
            issues.append({"nct":nct,"stage":"clinical_parse","type":type(exc).__name__});study=None
        if study and study.get("error"):
            issues.append({"nct":nct,"stage":"clinical_parse","type":study["error"]});study=None
        phases=d.get("phases") or ["NA"]; seg=cohort_tags(p) if not universal or scope["condition"]=="Prostate Cancer" else []
        pr={"nct":nct,"title":title,"phase":" / ".join(phases),"phases":phases,"segments":seg,
            "sponsor":p.get("sponsorCollaboratorsModule",{}).get("leadSponsor",{}).get("name",""),
            "status":p["statusModule"].get("overallStatus"),"enrollment":d.get("enrollmentInfo",{}),
            "countries":sorted({v["country"] for v in p.get("contactsLocationsModule",{}).get("locations",[]) if v.get("country")}),
            "purpose":purpose,"condition_basis":basis,"mixed":mixed,"conditions":cond,"events":event_map[nct],
            "updated":updated,"url":"https://clinicaltrials.gov/study/"+nct,
            "source_hash":source["record_sha256"],"raw_page_sha256":source["raw_page_sha256"],
            "retrieved_at":source["retrieved_at"],"has_results":bool(source["raw"].get("resultsSection"))}
        if universal:
            pr["archive_member"]=source.get("archive_member")
            pr["arm_groups"]=[{"label":x.get("label"),"type":x.get("type"),"interventionNames":x.get("interventionNames",[])} for x in ai.get("armGroups",[])]
            if scope.get("subject_type")=="study" and study:
                pr["registry_observations"]=decision_clinic.registry_observations(study)
        protocols.append(pr)
        for pos,i in enumerate(ai.get("interventions",[])):
            name=compact_name(i.get("name")); typ=i.get("type"); role=role_for(i,ai)
            kind,modality_basis=classify(i,title); clinical_role=query_live.intervention_role(i)
            if not name or kind is None:status="non_product_type"
            elif clinical_role:status=clinical_role
            elif kind in ("excluded","regimen"):status=modality_basis
            elif non_product(name) or re.match(r"^(?:placebo|sham|saline|vehicle|standard of care|best supportive care)\b",name,re.I):status="non_product_label"
            elif role in ("control","shared"):status="control_or_shared"
            elif role!="experimental":status="role_unresolved"
            elif kind=="unknown":status="modality_unresolved"
            elif kind not in scope["modalities"]:status="outside_requested_modality"
            else:status="candidate"
            checks=[]
            if universal and status in ("candidate","modality_unresolved") and re.fullmatch(r"(?:brachytherapy|external beam radiation therapy|radiation therapy|radical prostatectomy|prostatectomy|stereotactic body radiation therapy|surgery|active surveillance|observation|watchful waiting|standard of care|best supportive care|exercise|physical therapy)",name,re.I):
                status="non_medicinal_procedure"
            if universal and status in ("candidate","modality_unresolved"):
                passed,checks=up.candidate_check(scope,i,kind,ai,pr,pos,source)
                if not passed:status="candidate_predicate_unresolved"
            item={"nct":nct,"position":pos,"name":name,"type":typ,"kind":kind,"modality_basis":modality_basis,"role":role,"status":status,
                  "sponsor":pr["sponsor"],"url":pr["url"],"source_path":f"protocolSection.armsInterventionsModule.interventions[{pos}]",
                  "source_hash":source["record_sha256"]}
            if universal and checks:item["scope_checks"]=checks
            occurrences.append(item)
            if status not in ("candidate","modality_unresolved"):continue
            eid,label,identity,resolution=normalize_product(service,name,kind,end)
            if universal and not eid:
                native=up.identity(name,kind,end)
                if native.get("canonical_id"):
                    eid,label,identity,resolution=native["canonical_id"],native["label"],native["status"],native
                    if native["status"]=="resolved_native_brand_to_ingredient":
                        curated,clabel,cstatus,cev=normalize_product(service,label,kind,end)
                        if curated:eid,label,identity,resolution=curated,clabel,cstatus,{"status":"native_brand_then_curated_ingredient","native":native,"curated":cev}
                elif native.get("evidence_count"):resolution={"status":"context_only","source_matches":native}
            # Cell products must not be joined across sponsors/protocols by an
            # unverified label. Molecular labels are *hypothesis* groups only.
            grouping=[kind,eid] if eid else [kind,exact_key(name),nct if kind in ("cell","unknown") else "label_group"]
            key=sha(json.dumps(grouping,ensure_ascii=False).encode())[:18]
            g=groups.setdefault(key,{"id":key,"name":label,"kind":kind,"canonical_id":eid,"identity_status":identity,
                  "aliases":[],"modality_bases":[],"protocols":[],"segments":[],"targets":[],"clinical":[],"publications":[],
                  "sources":[],"occurrences":[],"clinical_errors":[],"identity_evidence":resolution})
            item["candidate_id"]=key
            g["occurrences"].append(item)
            if modality_basis not in g["modality_bases"]:g["modality_bases"].append(modality_basis)
            if name not in g["aliases"]:g["aliases"].append(name)
            if nct in [r["nct"] for r in g["protocols"]]:continue
            g["protocols"].append(pr);g["segments"]=sorted(set(g["segments"]+seg))
            for t in target_tags(i):
                g["targets"].append(dict(t,nct=nct,url=pr["url"],source_path=item["source_path"]))
            g["sources"].append({"url":pr["url"],"type":"registry","nct":nct,"record_sha256":source["record_sha256"]})
            # Registry links are evidence of bibliography, not automatic primary effect.
            for ref in p.get("referencesModule",{}).get("references",[]):
                pmid=str(ref.get("pmid",""))
                if re.fullmatch(r"\d{4,10}",pmid):
                    v={"pmid":pmid,"url":"https://pubmed.ncbi.nlm.nih.gov/"+pmid+"/","type":ref.get("type"),
                       "citation":ref.get("citation",""),"nct":nct,"status":"registry_link_not_publication_verified"}
                    if v not in g["publications"]:g["publications"].append(v)
            if not study or (mixed and not (universal and not scope["condition"])):
                if mixed:g["clinical_errors"].append({"nct":nct,"reason":"mixed_indications; no indication-specific candidate effect assigned"})
                continue
            try:
                c=decision_clinic.summarize(study,name)
                cis=observed_ci(c.get("primary",[]))
                g["clinical"].append({"nct":nct,"name":name,"text":c["text"],"review":c["review"],
                   "metrics":c.get("metrics",{}),"effects":cis,"primary":c.get("primary",[]),
                   "safety":c.get("safety",{}),"cohort":c.get("cohort",{}),"limitations":c.get("limitations",[]),
                   "sources":c.get("sources",[]),"phase":pr["phase"],"status":pr["status"],
                   "source_hash":source["record_sha256"]})
                if universal and pr["has_results"]:
                    g["clinical"][-1]["scientific_projection"]=up.clinical_claims(study,name)
                    g["clinical"][-1]["conditions"]=cond
            except Exception as exc:
                g["clinical_errors"].append({"nct":nct,"reason":type(exc).__name__})
    cards=[]
    for g in groups.values():
        ps=g["protocols"]; cs=g["clinical"]
        g["phases"]=sorted({p for r in ps for p in r["phases"]})
        g["stopped_all"]=all(r["status"] in STOP for r in ps)
        g["signals"]={"trials":len(ps),"first_posted":sum(any(e["type"]=="first_posted" for e in p["events"]) for p in ps),
           "results_posted":sum(any(e["type"]=="results_posted" for e in p["events"]) for p in ps),
           "published_registry":sum(p["has_results"] for p in ps),"numeric_primary":sum(bool(c["metrics"].get("primary_numeric")) for c in cs),
           "candidate_ci":sum(sum(a["scope"]!="regimen" for a in c["effects"]) for c in cs),
           "regimen_ci":sum(sum(a["scope"]=="regimen" for a in c["effects"]) for c in cs),
           "safety":sum(bool(c["metrics"].get("safety_reported")) for c in cs),
           "mixed_trials":sum(p["mixed"] for p in ps),"source_links":len(g["publications"])}
        g["market"]=up.market_evaluate(g,scope) if universal else portfolio_market.evaluate(g,end)
        cards.append(g)
    # This order is *research readiness*, NOT a commercial attractiveness score.
    def key(g):
        s=g["signals"]
        return (g["kind"]=="unknown",g["stopped_all"],-bool(s["results_posted"]),-bool(s["candidate_ci"]),
                -bool(s["numeric_primary"]),-bool(s["regimen_ci"]),-s["first_posted"],-s["trials"],g["name"].casefold(),g["id"])
    cards.sort(key=key)
    # Ensure scientific diversity: results-first list and up to 3 cell hypotheses.
    mol=[g for g in cards if g["kind"]=="molecule" and not g["stopped_all"]]
    cells=[g for g in cards if g["kind"]=="cell" and not g["stopped_all"]]
    bench=[g for g in mol if g["market"]["guideline_mentions"]][:2]
    leads=[g for g in mol if not g["market"]["guideline_mentions"]][:5-len(bench)]
    shortlist=leads+bench+cells[:3]
    accepted=[r for r in cards if r["kind"]!="unknown"]
    eligible_protocols={p["nct"] for g in accepted for p in g["protocols"]}
    events=[e for e in discovery["events"] if e["id"] in eligible_protocols]
    count=lambda seq:dict(Counter(seq))
    phase=count(p["phase"] for p in protocols if p["nct"] in eligible_protocols)
    target=count(t for g in accepted for t in sorted({v["target"] for v in g["targets"]}) or ["not_established"])
    summary={"raw_protocols":len(discovery["records"]),"raw_events":len(discovery["events"]),
       "treatment_protocols":len(protocols),"candidate_protocols":len(eligible_protocols),
       "candidate_label_groups":len(accepted),"identity_verified_groups":sum(bool(g["canonical_id"]) for g in accepted),
       "unresolved_modality_groups":sum(g["kind"]=="unknown" for g in cards),
       "regimen_occurrences":sum(r["status"]=="combined_intervention_label" for r in occurrences),
       "clinical_results_groups":sum(bool(g["signals"]["published_registry"]) for g in accepted),
       "candidate_ci_groups":sum(bool(g["signals"]["candidate_ci"]) for g in accepted),
       "market_verified_groups":0,"shortlist":len(shortlist),
       "event_types":count(e["type"] for e in discovery["events"]),
       "candidate_event_types":count(e["type"] for e in events),
       "phases":phase,"modalities":count(g["kind"] for g in accepted),
       "segments":count(s for p in protocols if p["nct"] in eligible_protocols for s in p["segments"] or ["not_established"]),
       "target_mentions":target,
       "event_timeline":{m:count(e["type"] for e in discovery["events"] if e["date"][:7]==m) for m in sorted({e["date"][:7] for e in discovery["events"]})},
       "protocol_exclusions":count(r["reason"] for r in excluded),"occurrence_status":count(r["status"] for r in occurrences),
       "data_coverage":{"protocol":len(accepted),"numerical":sum(bool(g["signals"]["numeric_primary"]) for g in accepted),
                        "comparative_ci":sum(bool(g["signals"]["candidate_ci"]) for g in accepted),
                        "safety":sum(bool(g["signals"]["safety"]) for g in accepted),
                        "target":sum(bool(g["targets"]) for g in accepted),
                        "canonical_identity":sum(bool(g["canonical_id"]) for g in accepted),
                        "rf_market":0,"rf_fto":0}}
    return {"schema":"expert-portfolio/1","screening_version":"1.1","scope":scope,"summary":summary,"cards":cards,
      "shortlist":[g["id"] for g in shortlist],"protocols":protocols,"excluded_protocols":excluded,
      "occurrences":occurrences,"clinical_issues":issues,"source_coverage":discovery["coverage"],
      "raw_events":discovery["events"],"market_context":up.market_context(scope["condition"]) if universal else portfolio_market.context(),
      "status":"screening_complete_market_partial" if all(c["status"]=="complete" for c in discovery["coverage"]) and not issues else "partial",
      "limits":["Названия без подтвержденной идентичности — гипотезы, не число уникальных действующих веществ.",
          "События обновления могут быть административными. Данные результатов могут относиться к более ранним публикациям.",
          "Клеточные продукты без подтвержденной идентичности разделены по NCT.",
          "Группы DRUG по метке включают предварительную модальность; комбинации и неопределенные классы вынесены в журнал.",
          "Мишени — явные упоминания в поле вмешательства, не независимо подтвержденный механизм.",
          "Полнота источника относится к конкретному запросу и текущим версиям.",
          "Список приоритетов отражает доступность научной проверки, не прогноз успеха или инвестиционный рейтинг."]}

def enrich(report,archive=None,network=False):
    """Reuse exact archived evidence as explicitly dated context; run existing live
    literature and industry functions only for bounded, selected candidates."""
    old={}
    if archive:
        root=Path(archive)
        for f in (root/"dossiers").glob("*.json"):
            if not re.fullmatch(r"[a-f0-9]{18}\.json",f.name):continue
            a=read_json(f)
            old.setdefault(exact_key(a.get("name")),[]).append(a)
    for g in report["cards"]:
        g["archived_context"]=[]
        if g["id"] not in report["shortlist"]:continue
        ncts={p["nct"] for p in g["protocols"]}
        for a in old.get(exact_key(g["name"]),[]):
            if not ncts.intersection(a.get("ncts",[])):continue
            if report["scope"].get("schema")=="universal-research-plan/1" and (not a.get("economics",{}).get("as_of") or a["economics"]["as_of"]>report["scope"]["as_of"]):continue
            g["archived_context"].append({"card_key":a["key"],"as_of":a.get("economics",{}).get("as_of"),
              "matched_ncts":sorted(ncts.intersection(a.get("ncts",[]))),"papers":a.get("papers",{}),
              "industry":a.get("industry",{}),"note":"Сохраненный контекст. Не заменяет новый поиск и не переносит эффект между когортами."})
    def one(g):
        import decision_papers, decision_industry, quality_literature
        name=g["name"]; ncts=[p["nct"] for p in g["protocols"]]
        end=report["scope"].get("as_of",report["scope"]["end"]); conditions=[report["scope"]["condition"]] if report["scope"]["condition"] else sorted({c for p in g["protocols"] for c in p["conditions"]})[:12]
        results={}
        try:results["papers"]=decision_papers.analyze(name,ncts,conditions,end)
        except Exception as exc:results["papers"]={"status":"unavailable","reason":type(exc).__name__}
        try:results["industry"]=decision_industry.analyze(name,g["kind"],conditions,[],end)
        except Exception as exc:results["industry"]={"status":"unavailable","reason":type(exc).__name__}
        chosen=[p["nct"] for p in g["protocols"] if p["has_results"]] or ncts
        results["nct_bibliography"]=[quality_literature.lookup(n,end) for n in chosen[:3]]
        return g["id"],results
    if network:
        with cf.ThreadPoolExecutor(max_workers=2) as pool:
            jobs={pool.submit(one,g):g for g in report["cards"] if g["id"] in report["shortlist"]}
            for future in cf.as_completed(jobs):
                g=jobs[future]
                _,result=future.result()
                g["enrichment"]=result
                print("enriched",g["name"],result["papers"].get("status"),flush=True)
    return report

def validate(report):
    """Release checks on accounting, scopes and numerical integrity."""
    s=report["summary"]; cards=report["cards"]; source=report["scope"]
    errors=[]
    if s["raw_protocols"]!=len(report["protocols"])+len(report["excluded_protocols"]):errors.append("protocol accounting")
    if s["raw_events"]!=len(report["raw_events"]):errors.append("event accounting")
    if len({(e["id"],e["type"],e["date"]) for e in report["raw_events"]})!=s["raw_events"]:errors.append("duplicate events")
    if any(not source["start"]<=e["date"]<=source["end"] for e in report["raw_events"]):errors.append("event date scope")
    ids={g["id"] for g in cards}
    if len(ids)!=len(cards) or not set(report["shortlist"])<=ids:errors.append("candidate id")
    if s["candidate_label_groups"]!=sum(g["kind"]!="unknown" for g in cards):errors.append("candidate accounting")
    if sum(s["modalities"].values())!=s["candidate_label_groups"]:errors.append("modality accounting")
    if sum(s["protocol_exclusions"].values())!=len(report["excluded_protocols"]):errors.append("exclusion accounting")
    if sum(s["occurrence_status"].values())!=len(report["occurrences"]):errors.append("occurrence accounting")
    if any(g["market"]["overall_score"] is not None or g["market"]["market"]["revenue_rub"] is not None for g in cards):errors.append("unverified commercial estimate")
    for g in cards:
        pids={p["nct"] for p in g["protocols"]}
        if not all(c["nct"] in pids for c in g["clinical"]):errors.append("clinical scope")
        for c in g["clinical"]:
            if any(not a["low"]<=a["estimate"]<=a["high"] or not a["source_path"] for a in c["effects"]):errors.append("interval integrity")
        if g["kind"]=="cell" and not g["canonical_id"] and len(pids)>1:errors.append("unverified cell merge")
    return {"valid":not errors,"errors":sorted(set(errors)),"counts":{"protocols":s["raw_protocols"],"events":s["raw_events"],"cards":len(cards)}}

def run(scope, root, *, national_manifest=None, archive=None, enrich_network=False, discovery=None):
    from portfolio_registry import ctgov,national_sources
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    frozen=discovery is not None
    if "US" not in scope["registries"]:
        discovery={"scope":scope,"coverage":[],"records":{},"events":[],"warnings":[],"conflicts":[]}
    elif discovery is None:discovery=ctgov(scope,root/"retrieval")
    elif {k:discovery["scope"][k] for k in ("condition","start","end","events","sites","phases")} != {k:scope[k] for k in ("condition","start","end","events","sites","phases")}:
        raise ValueError("Frozen retrieval scope differs from request")
    discovery=dict(discovery,scope=scope)
    cov,external=national_sources(scope,root/"national",national_manifest)
    report=project(discovery)
    report["source_coverage"]+=cov
    report["national_export_records"]=external
    if cov:report["status"]="partial_national"
    if external:report["limits"].append("Национальные экспортные записи показаны отдельно; их клиническая атрибуция еще не квалифицирована.")
    report["created_at"]=datetime.now(timezone.utc).isoformat()
    report["execution"]={"mode":"replay_live_capture" if frozen else "live_capture" if discovery["records"] else "no_ctgov_capture",
       "modules":["retrieval_coverage","normalization_runtime","decision_clinic","clinical_registry_results","portfolio_market"],
       "selected_enrichment":"bounded decision_papers, decision_industry, quality_literature and Drugs@FDA lookup" if enrich_network else "archive context only",
       "no_model_fabricated_metrics":True}
    report["validation"]=validate(report)
    if not report["validation"]["valid"]:raise ValueError(str(report["validation"]))
    atomic_json(root/"report.json",report)
    if enrich_network:
        enrich(report,archive,True)
        try:
            from portfolio_fda import capture,apply
            data,meta=capture(root/"fda")
            apply(report,data,meta)
        except Exception as exc:
            report["fda_context"]={"status":"unavailable","reason":type(exc).__name__}
        atomic_json(root/"report.json",report)
    else:
        enrich(report,archive,False)
        atomic_json(root/"report.json",report)
    return report
