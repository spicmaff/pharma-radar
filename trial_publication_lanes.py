"""Read separately named trial reports without transferring effects across studies."""
import re

def pairs(compiled, *, literal_only=False):
    if (compiled.get("analysis") or {}).get("intent")!="comparison":return {}
    retrieval=compiled.get("retrieval") or {}
    trials=retrieval.get("trial_names") or []
    if not 2<=len(trials)<=4:return {}
    from semantic_composition import trial_product_mentions
    found={v:[] for v in trials}
    for name,source in trial_product_mentions(compiled.get("question","")):
        drug=source.get("text") or ""
        if name in found and re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{1,100}",drug):
            found[name].append(drug)
    if all(found.values()):return found
    if literal_only or any(found.values()) or retrieval.get("product_logic")!="any":return {}
    # The question names both drugs and both trials without supplying a pairing.
    # Each trial may search every literal drug. Only an article can bind one.
    alternatives=[v for v in retrieval.get("products") or [] if isinstance(v,str) and
                  re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{1,100}",v)]
    return {name:list(alternatives) for name in trials} if len(alternatives)==len(trials) else {}


def discovery(source, bindings, outcome):
    def field(value, key):
        return '"'+value+'"['+key+']' if source=="pubmed" else {
            "Title/Abstract":"TITLE_ABS","Title":"TITLE","Abstract":"ABSTRACT","Publication Type":"PUB_TYPE"
        }[key]+':"'+value+'"'
    picks=[]
    for name,drugs in bindings.items():
        subjects=' OR '.join(field(v,'Title/Abstract') for v in drugs)
        titles=' OR '.join(field(v,'Title') for v in drugs)
        picks.append('('+field(name,'Title/Abstract')+' AND ('+subjects+') AND ('+titles+
                     ' OR '+field('final results','Title')+'))')
    text=('('+' OR '.join(picks)+') AND ('+field('Randomized Controlled Trial','Publication Type')+
          ' OR '+field('Clinical Trial, Phase III','Publication Type')+')')
    if outcome:text+=' AND '+field(outcome,'Title/Abstract')
    return text


def match_trial(name,title,abstract):
    token=r'(?<![\w-])'+re.escape(name)+r'(?![\w-])'
    if re.search(token,title):return True
    return bool(re.search(r'(?:^|[;(]\s*)'+token+r'\s+ClinicalTrials[.]gov (?:number|identifier)\s*[:,]?\s*NCT\d{8}\b',abstract,re.I))


def linked_alias(product,paragraphs):
    """Literal source definition plus assignment in the same article."""
    for part in paragraphs:
        text=part["text"]
        definition=re.search(r'(?<!\w)'+re.escape(product)+r'\s+\(([A-Z][A-Z0-9-]{1,7})\)',text,re.I)
        if not definition:continue
        alias=definition[1]
        if not alias.isupper():continue
        assign=re.search(r'\b[Pp]atients were randomly assigned\b[^.;!?]{0,65}\bto receive '+re.escape(alias)+r'\s+or\s+([A-Z][A-Z0-9-]{1,7})\b',text)
        if assign:
            return dict(quote=definition.group()[:len(product)],locator=part['locator'],span=[definition.start(),definition.start()+len(product)],
                        basis="literal_article_abbreviation_and_own_randomized_assignment",
                        definition=definition.group(),assignment=assign.group(),alias=alias,control=assign[1])
    return None


def reading_rank(candidate, bindings):
    title=candidate.get("title") or "";abstract=candidate.get("abstract") or ""
    matches=[name for name,drugs in bindings.items() if match_trial(name,title,abstract)]
    if len(matches)!=1:return (0,0,0)
    own=matches[0]
    named=any(re.search(r'(?<!\w)'+re.escape(v)+r'(?!\w)',title,re.I) for v in bindings[own])
    secondary=bool(re.search(r'\b(?:biomarker|subgroup|pooled|quality of life|exposure.response|post.hoc|analysis of patients|baseline)\b',title,re.I))
    final=bool(re.match(r'final results? (?:from|of)\b',title,re.I))
    return (int(final or (named and not secondary)),int(final),int(named))


def overall_survival(article):
    """Keep a reported arm median only when its two source arm labels are explicit."""
    row=article["record"]
    product=row["name"]
    proof=row.get("source_product_name_evidence") or {}
    a=re.escape(product)
    n=r"([0-9]+(?:[.·][0-9]+)?)"
    reports=[]
    texts=row.get("source_abstract_sections") or []
    methods=" ".join(p["text"] for p in texts if (p.get("nlm_category") or p.get("label") or "").upper()=="METHODS")
    if not (proof.get("basis")=="literal_article_abbreviation_and_own_randomized_assignment" or
            (re.search(r"\brandom(?:i[sz]ed|ly (?:assigned|allocated))\b",methods,re.I)
             and re.search(r"(?<!\w)"+a+r"(?!\w)",methods,re.I))):return []
    for p in texts:
        category=(p.get("nlm_category") or p.get("label") or "").upper()
        if category not in {"RESULTS","FINDINGS",""}:continue
        body=p["text"]
        found=re.search(r"\boverall survival was [^.;]{0,95}\bassigned to "+a+
              r"\s*\(median "+n+r" months,[^)]{1,75}\) compared with ([A-Z][A-Z0-9-]{1,7}) \("+n+r" months",body,re.I)
        counts=[]
        if found:
            value,control,other=found.groups()
            totals=re.search(r"\((\d+) "+a+r",\s*(\d+) "+re.escape(control)+r"\)",body,re.I)
            if totals:counts=list(map(int,totals.groups()))
        else:
            found=re.search(r"\bmedian overall survival was "+n+r" months \([^)]{1,85}\) with "+a+
                            r" and "+n+r" months \([^)]{1,85}\) with (chemotherapy|placebo)\b",body,re.I)
            if found:
                value,other,control=found.groups()
                totals=re.search(a+r" \((\d+) patients\) or "+re.escape(control)+r" \((\d+) patients\)",body,re.I)
                if totals:counts=list(map(int,totals.groups()))
            else:
                alias,control=proof.get("alias"),proof.get("control")
                if not alias or not control:continue
                found=re.search(r"\b[Ii]n this final analysis, "+re.escape(alias)+r" \(n\s*=\s*(\d+)\)"
                    r"[^.!?]{0,50}(?:\([^)]*(?:\([^()]*\)[^)]*)?\)[^.!?]{0,55})?"
                    r"\s*and median overall survival \(OS;\s*"+n+r" v(?:s[.]?)? "+n+
                    r" months;[^)]{0,100}\) over "+re.escape(control)+r" \(n\s*=\s*(\d+)\)",body)
                if not found:continue
                ng,value,other,nc=found.groups();counts=[int(ng),int(nc)]
        context=""
        if methods:
            sentences=re.split(r"(?<=[.])\s+(?=[A-Z])",methods)
            context=next((v for v in sentences if re.search(r"\b(?:women|patients|participants)\b",v,re.I)
                          and re.search(r"\b(?:random|evaluated)\w*",v,re.I)),"")
        elif proof.get("assignment"):
            context=proof["assignment"]
        analysis=next((v.group() for v in re.finditer(r"\b(?:intention-to-treat population|patients without brain metastases)\b",methods+" "+body,re.I)),"")
        if not analysis and proof.get("assignment") and re.search(r"\bin this final analysis\b",found.group(),re.I):
            analysis="final analysis"
        population=re.search(r"\b(?:women|patients) with (?:locally recurrent|relapsed|refractory|advanced|metastatic|previously treated)\b[^.;!?]{1,140}?(?= were |[.]|$)",methods,re.I)
        if not population and not methods:
            population=re.search(r"\b(?:patients )?with (?:locally recurrent|relapsed|refractory|advanced|metastatic)\b[^.,;()!?]{1,120}",body,re.I)
        source_text=methods+" "+body
        control_definition=""
        if control.upper()=="TPC" and re.search(r"treatment of (?:the )?physician['’]s choice\s*[\[(]TPC[\])]",source_text,re.I):
            control_definition="лечение по выбору врача (TPC)"
        elif control.lower()=="chemotherapy" and re.search(r"single-agent chemotherapy of the physician['’]s choice",methods,re.I):
            control_definition="монохимиотерапия по выбору врача"
        reports.append(dict(population_quote=population.group().strip() if population else "",control_definition=control_definition,pmid=article["pmid"],nct=row["source_ncts"][0],product=product,control=control,
             endpoint="overall_survival",unit="months",active_median=float(value.replace("·",".")),
             control_median=float(other.replace("·",".")),reported_arm_sizes=counts,analysis_population=analysis,
             population_context=context,source_quote=found.group(),source_locator=p["locator"],source_sha256=article["snapshot_sha256"]))
    return reports if len(reports)==1 else []


def linked_reports(protocol, products, cutoff):
    """Prioritise registry citations for discovery. Each original article must still be read."""
    if not products:return []
    finish=(protocol.get("statusModule",{}).get("primaryCompletionDateStruct") or {})
    completion=str(finish.get("date") or "")[:4]
    if finish.get("type")!="ACTUAL" or not completion.isdigit():return []
    options={}
    for ref in (protocol.get("referencesModule") or {}).get("references",[])[:300]:
        pmid=ref.get("pmid") or ""
        if not re.fullmatch(r"[1-9][0-9]{0,9}",pmid) or ref.get("type") not in {"RESULT","DERIVED"}:continue
        citation=ref.get("citation") or ""
        parts=citation.split(". ",2)
        if len(parts)!=3:continue
        title=parts[1];published=re.search(r"\b(?:19|20)\d{2}\b",parts[2])
        if not published or published[0]>cutoff[:4]:continue
        if not any(re.search(r"(?<!\w)"+re.escape(v)+r"(?!\w)",title,re.I) for v in products):continue
        if re.search(r"\b(?:subgroup|post.hoc|rationale|design|baseline|protocol|according to|insights from|meta.analysis|review)\b",title,re.I):continue
        rank=(int(published[0])<int(completion),abs(int(published[0])-int(completion)),int(pmid))
        options[pmid]=dict(pmid=pmid,title=title,registry_relation=ref["type"],rank=rank)
    return [options[k] for k in sorted(options,key=lambda k:options[k]["rank"])[:4]]


def reserved_registry_read(record, ranked):
    """Reserve one read of an original article from a single eligible protocol."""
    compiled = record.get("semantic_query") or {}
    if not any(v.get("kind") == "primary_sources" for v in compiled.get("analysis", {}).get("obligations", [])):
        return None
    retrieval = compiled.get("retrieval") or {}
    requested = retrieval.get("identifiers") or []
    if not requested:
        names = retrieval.get("trial_names") or []
        lanes = [r for r in (record.get("trial_name_lookup") or {}).get("lanes", []) if
                 len(names) == 1 and r.get("trial_name") == names[0] and r.get("source") == "ClinicalTrials.gov"
                 and r.get("scientific_admission") is False and r.get("status") in
                 {"single_exact_trial_name_and_intervention", "single_exact_registry_acronym"}]
        requested = lanes[0].get("identifiers") or [] if len(lanes) == 1 else []
    direct = record.get("direct_registry") or {}
    if len(requested) != 1 or direct.get("requested") != requested:
        return None
    nct = requested[0]
    verified = {v.get("updated") for v in direct.get("records", []) if v.get("nct") == nct}
    conflicts = {p for v in (record.get("retrieval_evidence") or {}).get("candidates", []) if v.get("identifier_conflicts")
                 for p in (v.get("identifiers") or {}).get("pmid", [])}
    for hint in direct.get("reference_hints", [])[:4]:
        pmid = hint.get("pmid")
        if (pmid in ranked and pmid not in conflicts and hint.get("nct") == nct and hint.get("protocol_version") in verified
                and hint.get("source") == "ClinicalTrials.gov" and hint.get("registry_relation") in {"DERIVED", "RESULT"}
                and hint.get("scientific_admission") is False and re.fullmatch(r"[0-9a-f]{64}",hint.get("reference_module_sha256") or "")):
            return dict(pmid=pmid,nct=nct,previous_reading_rank=ranked.index(pmid)+1,source=hint["source"],
                        registry_relation=hint["registry_relation"],reference_module_sha256=hint["reference_module_sha256"],
                        selection_is_admission=False)
    return None


def primary_report(article, nct=None, enrollment=None):
    """Require a verified within-trial outcome, not just an RCT publication-type tag."""
    row=article["record"]
    ids=row.get("source_ncts") or []
    if (len(ids)!=1 or (nct and ids[0]!=nct) or not row.get("source_paired_trial")
            or not article.get("scope_verification",{}).get("passed")):return False
    for observation in article.get("observations",[]):
        if observation.get("kind")!="contrast" or not (observation.get("extraction") or {}).get("endpoint_definition_source"):continue
        arms=observation.get("value",{}).get("source_reported_arm_counts") or {}
        sizes=[(arms.get(arm) or {}).get("total") for arm in ("candidate","comparator")]
        if all(type(v) is int and v>0 for v in sizes) and (not enrollment or sum(sizes)==enrollment):
            return True
    return bool(overall_survival(article))


def registry_lanes(record):
    """A unique name lookup can locate articles even if the full protocol is unavailable."""
    bindings = pairs(record.get("semantic_query") or {})
    if not bindings:
        return {}
    locators = {row["nct"]: row for row in (record.get("direct_registry") or {}).get("publication_locators") or []
                if row.get("scientific_admission") is False and re.fullmatch(r"NCT[0-9]{8}", row.get("nct", ""))}
    lanes = {}
    for lane in (record.get("trial_name_lookup") or {}).get("lanes") or []:
        name = lane.get("trial_name")
        ids = lane.get("identifiers") or []
        if (name in bindings and lane.get("source") == "ClinicalTrials.gov"
                and lane.get("scientific_admission") is False and lane.get("status") in
                {"single_exact_registry_acronym", "single_exact_trial_name_and_intervention"}
                and len(ids) == 1 and isinstance(ids[0], str) and re.fullmatch(r"NCT[0-9]{8}", ids[0])):
            lanes[name] = locators.get(ids[0], {"nct": ids[0], "scientific_admission": False})
    return lanes


def registration_discovery(source, trial_ids, bindings):
    """Search exact registrations and authors' own assignment in both publication indexes."""
    products = list(dict.fromkeys(product for drugs in bindings.values() for product in drugs))
    if (not 2 <= len(trial_ids) <= 4 or len(set(trial_ids)) != len(trial_ids)
            or not all(re.fullmatch(r"NCT[0-9]{8}", nct) for nct in trial_ids) or not products
            or not all(re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{1,100}", drug) for drug in products)):
        raise ValueError("Unbounded or invalid registered trial literature scope")
    if source == "pubmed":
        ids = " OR ".join('"'+nct+'"[si]' for nct in trial_ids)
        titles = " OR ".join('"'+drug+'"[Title]' for drug in products)
        return "("+ids+") AND ("+titles+') AND "Randomized Controlled Trial"[Publication Type]'
    if source != "europe_pmc":
        raise ValueError("Unsupported registration index")
    ids = " OR ".join('"'+nct+'"' for nct in trial_ids)
    titles = " OR ".join('TITLE:"'+drug+'"' for drug in products)
    return ("("+ids+") AND ("+titles+') AND PUB_TYPE:"Randomized Controlled Trial"'
            ' AND (ABSTRACT:"we randomly assigned" OR ABSTRACT:"we randomly allocated")')
