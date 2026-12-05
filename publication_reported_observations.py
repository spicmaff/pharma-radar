"""Literal, bounded descriptive observations from admitted primary publications.

No drug, PMID, DOI or outcome value catalog. Finite labelled source patterns
produce source projections, never an inferential effect, fabricated precision,
clinical benefit, independence or market forecast.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import re

VERSION = "publication-reported-observations/1"
POLICY = "reported-descriptive/1"
MAX_OBSERVATIONS = 64
NUMBER = r"[+\-−]?(?:[0-9]+(?:[.·][0-9]+)?|[.·][0-9]+)"
UNSIGNED = r"(?:[0-9]+(?:[.·][0-9]+)?|[.·][0-9]+)"
DOSE_UNIT = r"(?:mg|mcg|µg|μg|g)"
METHOD_LABELS = {"methods", "materials and methods", "patients and methods"}
RESULT_LABELS = {"results", "findings"}
EXTERNAL = re.compile(r"\b(?:previous|prior|earlier|another|other)\s+(?:stud(?:y|ies)|trials?|reports?|analys(?:is|es))\b", re.I)
WEIGHT = re.compile(r"\b(?:body\s*weight|body weight|weight)\b", re.I)
WEIGHT_CHANGE = re.compile(r"\b(?:body\s*weight|body weight|weight)\s+(?:loss|reductions?|changes?)\b", re.I)
NEGATED = re.compile(r"\b(?:not|no|never|neither)\b", re.I)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def method_manifest():
    return {"version": VERSION, "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


def _number(text):
    value = float(Decimal(text.replace("·", ".").replace("−", "-")))
    if not math.isfinite(value):
        raise ValueError("nonfinite_reported_value")
    return int(value) if value.is_integer() else value


def _name_pattern(name):
    return r"(?<!\w)" + re.escape(name).replace(r"\ ", r"\s+") + r"(?!\w)"


def _sentences(paragraph):
    text = paragraph["text"]
    start = 0
    for cut in re.finditer(r"(?<=[.!?])\s+(?=[A-Z])", text):
        if cut.start() > start:
            yield text[start:cut.start()], start
        start = cut.end()
    if start < len(text):
        yield text[start:], start


def _evidence(paragraph, start, end, role):
    text = paragraph["text"]
    if not (0 <= start < end <= len(text)):
        raise ValueError("invalid_literal_span")
    return {"locator": paragraph["locator"], "span": [start, end],
            "source_quote": text[start:end], "role": role}


def _role_name(value, names):
    value = re.sub(r"\s+", " ", value).strip().rstrip(".").casefold()
    return next((name for name in names if value == name.casefold()), None)


def _paragraphs(paragraphs, labels):
    return [p for p in paragraphs if (p.get("nlm_category") or p.get("label") or "").casefold().strip() in labels]


def _randomized_total(sentence):
    """Accept an exact study total; never choose the last number of an arm/range."""
    pattern=(r"(?<![\w,.\-–−])(?P<n>[0-9]+)\s+(?:individuals|patients|participants|subjects)"
             r"\s+were\s+random(?:ly\s+assigned|i[sz]ed)\b")
    matches=list(re.finditer(pattern,sentence,re.I))
    if not matches:
        if (re.search(r"\b(?:patients|participants|subjects|individuals)\b.+\brandom",sentence,re.I)
                and re.search(r"\b[0-9]+\s*(?:to|and|[-–−])\s*[0-9]+\b",sentence,re.I)):
            return None,"randomized_population_range_not_total"
        return None,None
    if len(matches)!=1:
        return None,"multiple_randomized_counts_not_one_total"
    match=matches[0]
    prefix=sentence[:match.start()].rstrip()
    range_or_bound=re.search(
        r"(?:\bbetween\s+[0-9]+\s+and|\bfrom\s+[0-9]+\s+to|\b[0-9]+\s+(?:to|and)|"
        r"\bat\s+(?:least|most)|\bup\s+to|\bmore\s+than|\bless\s+than|\bapproximately|\babout|"
        r"\b[0-9]+|[<>≤≥±])\s*$",prefix,re.I)
    grouping=re.search(
        r"\b(?:per|each|for\s+each|in\s+each|within\s+each)\s*[- ]?\s*"
        r"(?:(?:treatment|study|dose|randomi[sz]ed)\s+)?(?:arm|group|cohort|cent(?:er|re)|site)s?\b|"
        r"\b(?:both|either)\s+(?:(?:treatment|study)\s+)?(?:groups?|arms?|cohorts?)\b|"
        r"\b(?:respectively|separately)\b|"
        r"\bin\s+the\s+(?:(?:active|control|experimental|intervention|placebo|treatment)\s+)(?:group|arm|cohort)\b",
        sentence,re.I)
    subgroup=re.search(r"\b(?:subgroups?|subsets?|strat(?:um|a))\b",prefix,re.I)
    if range_or_bound:
        return None,"randomized_population_range_or_bound_not_total"
    if grouping or subgroup:
        return None,"randomized_count_per_arm_or_subgroup_not_total"
    if int(match.group("n"))<=0:
        return None,"invalid_randomized_population_count"
    return match,None


def _role_clauses(sentence):
    """Finite top-level role clauses with exact original offsets."""
    level=0;outside=[]
    for char in sentence:
        outside.append(level==0)
        if char=="(":level+=1
        elif char==")":level=max(0,level-1)
    cuts={0,len(sentence)}
    for index,char in enumerate(sentence):
        if char==";" and outside[index]:
            cuts.add(index);cuts.add(index+1)
    ordered=sorted(cuts)
    for start,end in zip(ordered,ordered[1:]):
        if sentence[start:end].strip() not in {"",";"}:
            yield sentence[start:end],start


def _negated_or_external(text):
    return bool(EXTERNAL.search(text) or NEGATED.search(text))


def _frequency(text):
    out = set()
    for word, value in ((r"\bonce[- ]daily\b", "once_daily"), (r"\bonce[- ]weekly\b", "once_weekly")):
        if re.search(word, text, re.I):
            out.add(value)
    return next(iter(out)) if len(out) == 1 else None


def _route(text):
    found = {value for word, value in ((r"\bsubcutaneous(?:ly)?\b", "subcutaneous"),
             (r"\boral(?:ly)?\b", "oral"), (r"\bintravenous(?:ly)?\b", "intravenous"))
             if re.search(word, text, re.I)}
    return next(iter(found)) if len(found) == 1 else None


def _method_context(paragraphs, names):
    methods = _paragraphs(paragraphs, METHOD_LABELS)
    doses = {name: [] for name in names if name.casefold() != "placebo"}
    local = {name: [] for name in doses}
    global_administration = []
    horizons = []
    fallback_horizons = []
    analysis = []
    for p in methods:
        for sentence, offset in _sentences(p):
            if EXTERNAL.search(sentence):
                continue
            if re.search(r"\ball\s+treatment\s+doses\s+were\s+(?:delivered|administered)\b", sentence, re.I) and not NEGATED.search(sentence):
                frequency, route = _frequency(sentence), _route(sentence)
                if frequency:
                    global_administration.append((frequency, route, _evidence(p, offset, offset+len(sentence), "all_arm_administration")))
            for clause,clause_offset in _role_clauses(sentence):
                primary = re.search(r"\bprimary\s+(?:endpoint|outcome)\s+was\s+(.+?)\s+at\s+(?:week|weeks)\s+([0-9]+)\b", clause, re.I)
                roles={v.casefold() for v in re.findall(r"\b(primary|secondary|additional)\b",re.sub(r"\([^()]*\)","",clause),re.I)}
                if primary and roles=={"primary"} and WEIGHT.search(primary.group(1)):
                    horizons.append((int(primary.group(2)), _evidence(p, offset+clause_offset+primary.start(), offset+clause_offset+primary.end(), "primary_endpoint_horizon")))
            for match in re.finditer(r"\b([0-9]+)[\s−–-]*weeks?\s+(?:of\s+)?treatment(?:\s+period)?\b", sentence, re.I):
                fallback_horizons.append((int(match.group(1)), _evidence(p, offset+match.start(), offset+match.end(), "treatment_period")))
            if re.search(r"\bprimary\s+analysis\b", sentence, re.I):
                analysis.append((sentence, _evidence(p, offset, offset+len(sentence), "analysis_method")))
            for name in doses:
                for mention in re.finditer(_name_pattern(name), sentence, re.I):
                    bracket = re.match(r"\s*\[([^\[\]]{1,1000})\]", sentence[mention.end():])
                    if bracket:
                        target = bracket.group(1).split(";", 1)[0]
                        if re.search(r"(?:\bper\b|/\s*(?:kg|m2|m²))",target,re.I):
                            continue
                        origin = offset+mention.end()+bracket.start(1)
                        for match in re.finditer(r"(?P<value>"+UNSIGNED+r")\s*(?P<unit>"+DOSE_UNIT+r")(?!\w)", target, re.I):
                            doses[name].append((_number(match.group("value")), match.group("unit"),
                                _evidence(p, origin+match.start(), origin+match.end(), "own_arm_target_dose")))
                    # A local named dose-escalation target is distinct from an
                    # unbound starting dose or another arm's number.
                    tail = sentence[mention.end():]
                    target = re.match(r"\s*,?\s*dose[- ]escalated\s+to\s*("+UNSIGNED+r")\s*("+DOSE_UNIT+r")(?!\w)", tail, re.I)
                    if target and not re.match(r"\s*(?:per\b|/)",tail[target.end():],re.I):
                        origin=offset+mention.end()
                        doses[name].append((_number(target.group(1)), target.group(2),
                            _evidence(p, origin+target.start(1), origin+target.end(2), "own_arm_target_dose")))
                    prefix=sentence[max(0,mention.start()-100):mention.start()]
                    nearby=re.search(r"\b(once[- ](?:daily|weekly))\s+(?:(subcutaneous|oral|intravenous)\s+)?$",prefix,re.I)
                    if nearby:
                        local[name].append((_frequency(nearby.group()), _route(nearby.group()),
                            _evidence(p, offset+max(0,mention.start()-100)+nearby.start(), offset+mention.end(), "own_arm_administration")))
    all_admin={(f,r) for f,r,_ in global_administration}
    global_value=next(iter(all_admin)) if len(all_admin)==1 else None
    h=horizons or fallback_horizons
    hvalues={v for v,_ in h}
    horizon=next(iter(hvalues)) if len(hvalues)==1 else None
    analysis_value=analysis[0] if len(analysis)==1 else None
    regimens={}
    for name, entries in doses.items():
        local_values={(f,r) for f,r,_ in local[name]}
        own=next(iter(local_values)) if len(local_values)==1 else global_value if not local_values else None
        ambiguous_admin=len(local_values)>1 or len(all_admin)>1 or bool(local_values and global_value and any(v!=global_value for v in local_values))
        row=[]
        for value,unit,proof in entries:
            if value<=0:
                continue
            admin=own if not ambiguous_admin else None
            evidence=[proof,*[e for _,_,e in local[name]]]
            if not local[name]:
                evidence += [e for _,_,e in global_administration]
            record={"value": value, "unit": unit, "frequency": admin[0] if admin else None,
                    "route": admin[1] if admin else None, "evidence": evidence,
                    "status": "reported" if admin else "administration_not_uniquely_bound"}
            if not any((v["value"],v["unit"])==(value,unit) for v in row):
                row.append(record)
        regimens[name]=row
    endpoint_roles={};role_holds=[]
    patterns={"body_weight_change":r"(?:body\s*weight|body weight|weight)\s+(?:loss|change|reduction)",
              "clinical_benefit_rate_composite":r"rate of clinical benefit",
              "objective_response_rate":r"rate of (?:objective|overall) response",
              "progression_free_survival":r"progression[- ]free survival",
              "overall_survival":r"overall survival",
              "duration_of_response":r"duration of response"}
    for p in methods:
        for sentence,offset in _sentences(p):
            if EXTERNAL.search(sentence):continue
            for clause,clause_offset in _role_clauses(sentence):
                main=re.sub(r"\([^()]*\)","",clause)
                category=re.search(r"\b(primary|additional|secondary)\s+(?:end\s*points?|outcomes?)\s+(?:was|were|included)\b",main,re.I)
                if not category:continue
                categories={x.casefold() for x in re.findall(r"\b(primary|additional|secondary)\b",main,re.I)}
                ambiguous=len(categories)!=1
                if ambiguous:
                    role_holds.append({"locator":p["locator"],"span":[offset+clause_offset,offset+clause_offset+len(clause)],
                        "source_quote":clause,"reason":"endpoint_role_ambiguous_mixed_categories","method":VERSION})
                for endpoint,pattern in patterns.items():
                    if re.search(pattern,main,re.I):
                        role="not_established" if ambiguous else category.group(1).lower()
                        if endpoint not in endpoint_roles:
                            endpoint_roles[endpoint]={"role":role,"evidence":[]}
                        elif endpoint_roles[endpoint]["role"]!=role:
                            endpoint_roles[endpoint]["role"]="not_established"
                        endpoint_roles[endpoint]["evidence"].append(_evidence(
                            p,offset+clause_offset,offset+clause_offset+len(clause),"endpoint_role_definition"))
    return {"endpoint_roles":endpoint_roles,"role_holds":role_holds,"regimens": regimens, "horizon": horizon,
            "horizon_evidence": [e for v,e in h if v==horizon] if horizon else [],
            "analysis_set": analysis_value[0] if analysis_value else None,
            "analysis_evidence": [analysis_value[1]] if analysis_value else []}


def _bound_dose(context, name, value=None, unit=None):
    rows=context["regimens"].get(name,[])
    if value is not None:
        rows=[r for r in rows if r["value"]==value and r["unit"].casefold()==unit.casefold()]
    if len(rows)==1 and rows[0]["status"]=="reported":
        return deepcopy(rows[0])
    return None


def _scope_context(scope_verification, product, paragraphs):
    for check in (scope_verification or {}).get("checks",[]):
        if check.get("kind") != "regimen_components" or check.get("passed") is not True or check.get("status") != "verified":continue
        for evidence in check.get("evidence") or []:
            if (evidence.get("relation")=="backbone_with_optional_added_component"
                    and evidence.get("relation_method")=="own-cohort-optional-component/1"
                    and str(evidence.get("added_component","")).casefold()==product.casefold()
                    and evidence.get("with_added_component_explicit") is True
                    and evidence.get("without_added_component_explicit") is True):
                quote=evidence.get("source_quote")
                matches=[(p,p["text"].find(quote)) for p in _paragraphs(paragraphs,METHOD_LABELS)
                         if isinstance(quote,str) and quote and p["text"].count(quote)==1]
                backbone=evidence.get("backbone")
                if len(matches)!=1 or not isinstance(backbone,list) or not backbone:continue
                p,start=matches[0]
                if not all(re.search(_name_pattern(name),quote,re.I) for name in [product,*backbone]):continue
                return {"scope":"regimen","basis":"source_verified_added_component_regimen",
                        "description":quote,"source_locator":p["locator"],
                        "candidate_label":product+" + "+" / ".join(backbone),
                        "control_label":" / ".join(backbone),
                        "evidence":[_evidence(p,start,start+len(quote),"assigned_backbone_with_or_without_added_component")],
                        "clinical_effect_admission":False,"effect_transfer_allowed":False}
    requested_regimen=any(c.get("kind")=="regimen_components" and c.get("value")
                         for c in (scope_verification or {}).get("checks",[]))
    possible_regimen=bool(requested_regimen) or any(
        re.search(r"\bwith\s+or\s+without\s+"+_name_pattern(product),p["text"],re.I)
        or re.search(_name_pattern(product)+r"\s+(?:(?:in\s+)?combination\s+with|combined\s+with|plus)\b",p["text"],re.I)
        or re.search(r"\b(?:plus|combined\s+with)\s+"+_name_pattern(product),p["text"],re.I)
        for p in _paragraphs(paragraphs,METHOD_LABELS))
    return {"scope":"unknown" if possible_regimen else "candidate",
            "basis":"regimen_assignment_not_verified" if possible_regimen else "literal_named_source_arm_not_clinical_benefit",
            "description":None,"source_locator":None,"candidate_label":product,"control_label":None,"evidence":[],
            "clinical_effect_admission":False,"effect_transfer_allowed":False}


def _value(metric, endpoint, statistic, value, unit, arm, context, *, dose=None,
           denominator=None, percent=None, direction="as_reported"):
    return {"schema":VERSION, "metric":metric, "endpoint":endpoint, "statistic":statistic,
        "value":value, "unit":unit, "arm":arm, "dose":dose,
        "endpoint_role":context.get("endpoint_roles",{}).get(endpoint,{}).get("role","not_established"),
        "timepoint":{"value":context["horizon"],"unit":"weeks"} if context["horizon"] is not None else None,
        "timeframe":str(context["horizon"])+" weeks" if context["horizon"] is not None else None,
        "analysis_set":context["analysis_set"] if endpoint=="body_weight_change" and context.get("endpoint_roles",{}).get(endpoint,{}).get("role")=="primary" else None, "denominator":denominator,
        "reported_percent":percent, "standard_deviation":None, "standard_error":None,
        "ci95":None, "benefit":None, "direction":direction,
        "comparison":{"status":"not_performed","reason":"descriptive_source_projection; compatible_precision_and_analysis_required"},
        "qualifiers":["Сообщено авторами; не вычисленный сравнительный эффект.",
          "SD, SE и доверительный интервал этой оценки не установлены адаптером.",
          "Клиническая польза, причинность и долгосрочная безопасность отдельно не установлены."]}


def _observation(p, start, end, value, scope, context, *, extra_evidence=()):
    evidence=[_evidence(p,start,end,"own_reported_result"),*deepcopy(context["horizon_evidence"]),
              *(deepcopy(context["analysis_evidence"]) if value.get("analysis_set") else []),*deepcopy(list(extra_evidence)),
              *deepcopy(context.get("endpoint_roles",{}).get(value["endpoint"],{}).get("evidence",[]))]
    attribution=context.get("attribution") or {}
    if scope=="regimen":
        value["arm"]=attribution["candidate_label"]
        evidence+=deepcopy(attribution.get("evidence") or [])
        value["qualifiers"].append("Результат комбинационной схемы; отдельная эффективность монотерапии не установлена.")
    elif scope=="comparator" and attribution.get("scope")=="regimen" and value["arm"]==attribution.get("control_label"):
        evidence+=deepcopy(attribution.get("evidence") or [])
    if value.get("dose"):
        evidence += deepcopy(value["dose"]["evidence"])
        dose=value["dose"]
        value["qualifiers"].append("Доза в источнике: "+str(dose["value"])+" "+dose["unit"]+
            "; "+str(dose["frequency"])+"; "+str(dose["route"] or "путь введения не установлен")+".")
    kind="study_population" if value["metric"] in {"reported_followup_availability","reported_trial_population"} else "published_endpoint"
    row={"kind":kind,"scope":scope,"value":value,
         "extraction":{"method":VERSION,"locator":p["locator"],"span":[start,end],
                       "source_quote":p["text"][start:end],"evidence":evidence,
                       "independent_review":False,"clinical_effect_estimated":False}}
    row["observation_id"]=digest(row)
    return row


def extract_reported_observations(paragraphs, product, comparators=(), *, scope_verification=None):
    """Project finite labelled source patterns; no network, model or inference."""
    if not isinstance(paragraphs,list) or not isinstance(product,str) or not product.strip():
        raise ValueError("reported_projection_input")
    names=list(dict.fromkeys([product,*[str(x) for x in comparators if x],"placebo"]))
    if len(names)>10 or any(len(n)>200 for n in names):
        raise ValueError("reported_projection_name_bounds")
    for p in paragraphs:
        if not isinstance(p,dict) or not all(isinstance(p.get(k),str) for k in ("locator","text")):
            raise ValueError("reported_projection_paragraph")
    context=_method_context(paragraphs,names)
    attribution=_scope_context(scope_verification,product,paragraphs)
    context["attribution"]=attribution
    observations=[];held=deepcopy(context.get("role_holds") or [])
    def hold(p,text,offset,reason):
        held.append({"locator":p["locator"],"span":[offset,offset+len(text)],"reason":reason,
                     "source_quote":text,"method":VERSION})
    def add(row):
        if row["scope"]=="unknown":
            ex=row["extraction"]
            held.append({"locator":ex["locator"],"span":ex["span"],"reason":"own_regimen_attribution_not_verified",
                         "source_quote":ex["source_quote"],"method":VERSION})
            return
        if len(observations)>=MAX_OBSERVATIONS:
            raise ValueError("reported_projection_observation_bound")
        if not any(x["observation_id"]==row["observation_id"] for x in observations):
            observations.append(row)
    results=_paragraphs(paragraphs,RESULT_LABELS)
    for p in results:
        for sentence, offset in _sentences(p):
            if EXTERNAL.search(sentence):
                if WEIGHT_CHANGE.search(sentence):hold(p,sentence,offset,"prior_or_other_study_not_admitted")
                continue
            # Explicit, parallel dose-specific means. A range is never a CI.
            prefix=re.search(r"\b(?P<stat>estimated\s+mean|mean)\s+(?:body\s*weight|body weight|weight)\s+(?:loss|reductions?|changes?)\s+(?:was|were)\s+(?P<body>.+)",sentence,re.I)
            if prefix:
                body=prefix.group("body").rstrip(".")
                halves=list(re.finditer(r"\s+(?:versus|vs\.?)\s+",body,re.I))
                if len(halves)==1 and not NEGATED.search(sentence[:prefix.end("stat")]):
                    split=halves[0];left=body[:split.start()];right=body[split.end():]
                    lm=re.fullmatch(r"\s*(?P<value>"+NUMBER+r")\s*%\s+for\s+(?:the\s+)?(?P<arm>.+?)\s+group\s*",left,re.I)
                    rm=re.fullmatch(r"\s*(?P<values>.+?)\s+for\s+(?:the\s+)?(?P<arm>.+?)\s+groups?\s*",right,re.I)
                    left_name=_role_name(lm.group("arm"),names) if lm else None
                    right_name=_role_name(rm.group("arm"),names) if rm else None
                    pairs=list(re.finditer(r"(?P<value>"+NUMBER+r")\s*%\s*\(\s*(?P<dose>"+UNSIGNED+r")\s*(?P<unit>"+DOSE_UNIT+r")\s*\)",rm.group("values"),re.I)) if rm else []
                    residues=rm.group("values") if rm else ""
                    for match in reversed(pairs):
                        residues=residues[:match.start()]+residues[match.end():]
                    valid_vector=bool(pairs) and re.fullmatch(r"[\s,]*(?:and[\s,]*)?",residues,re.I) is not None
                    if left_name and right_name==product and valid_vector and left_name!=product:
                        targets=[(_number(m.group("dose")),m.group("unit")) for m in pairs]
                        if len(set(targets))!=len(targets):
                            hold(p,sentence,offset,"duplicate_or_ambiguous_dose_arm");continue
                        if set(targets)!={(x["value"],x["unit"]) for x in context["regimens"].get(product,[])}:
                            hold(p,sentence,offset,"reported_doses_not_equal_own_methods_groups");continue
                        all_doses=[_bound_dose(context,product,d,u) for d,u in targets]
                        if not all(all_doses):
                            hold(p,sentence,offset,"dose_frequency_or_route_not_bound_to_own_arm");continue
                        statistic="estimated_arm_mean_change" if prefix.group("stat").casefold().startswith("estimated") else "reported_arm_mean_change"
                        val=_value("continuous_change","body_weight_change",statistic,_number(lm.group("value")),
                                   "percent_baseline_weight",left_name,context,
                                   dose=_bound_dose(context,left_name) if left_name.casefold()!="placebo" else None)
                        add(_observation(p,offset,offset+len(sentence),val,"comparator",context))
                        for m,dose in zip(pairs,all_doses):
                            val=_value("continuous_change","body_weight_change",statistic,_number(m.group("value")),
                                       "percent_baseline_weight",product,context,dose=dose)
                            add(_observation(p,offset,offset+len(sentence),val,attribution["scope"],context))
                    else:
                        hold(p,sentence,offset,"labelled_mean_groups_not_unambiguously_bound")
            # A separately reported comparator point in a named comparison:
            # the active dose range stays a range, never a new active estimate.
            for comparator in names:
                if comparator in (product,"placebo"):continue
                comparison=re.search(r"\bmean\s+(?:body\s*weight|body weight|weight)\s+reductions?\s+.+?"+
                    _name_pattern(product)+r"\s+(?:versus|vs\.?)\s+"+_name_pattern(comparator)+
                    r".*?\(\s*(?P<range>"+NUMBER+r"\s*%?\s+to\s+"+NUMBER+r")\s*%\s+(?:versus|vs\.?)\s*(?P<value>"+NUMBER+r")\s*%\s*\)",sentence,re.I)
                if comparison and not NEGATED.search(sentence[:comparison.start("range")]):
                    dose=_bound_dose(context,comparator)
                    if dose is None:
                        hold(p,sentence,offset,"comparator_dose_not_unique_in_own_methods");continue
                    val=_value("continuous_change","body_weight_change","reported_arm_mean_change",
                               _number(comparison.group("value")),"percent_baseline_weight",comparator,context,dose=dose)
                    add(_observation(p,offset,offset+len(sentence),val,"comparator",context))
            # Explicit single-arm reduction magnitude, with a uniquely named
            # target regimen. Never silently change a positive magnitude to -x.
            single=re.search(_name_pattern(product)+r"\s+led\s+to\s+a\s+reduction\s+from\s+baseline\s+in\s+mean\s+body\s*weight\s+of\s+(?P<value>"+UNSIGNED+r")\s*(?P<unit>kg)\b",sentence,re.I)
            if single:
                dose=_bound_dose(context,product)
                if dose and not _negated_or_external(sentence[:single.end()]):
                    val=_value("continuous_change","body_weight_change","reported_mean_reduction_magnitude",
                        _number(single.group("value")),single.group("unit"),product,context,dose=dose,direction="decrease_magnitude")
                    add(_observation(p,offset,offset+len(sentence),val,attribution["scope"],context))
                else:hold(p,sentence,offset,"single_arm_dose_or_direction_not_unambiguous")
            # Completeness is study-level availability, never treatment
            # adherence, an arm-specific denominator or a binary benefit count.
            follow=re.search(r"\b(?:body\s*weight|body weight|weight)\s+data\s+were\s+available\s+for\s+(?P<n>[0-9]+)\s*\(\s*(?P<p>"+UNSIGNED+r")\s*%\s*\)\s+of\s+(?P<total>[0-9]+)\s+participants\s+at\s+week\s+(?P<week>[0-9]+)\b",sentence,re.I)
            if follow and not _negated_or_external(sentence[:follow.end()]):
                n,total=int(follow.group("n")),int(follow.group("total"));percent=_number(follow.group("p"))
                if not 0<=n<=total or total<=0 or not 0<=percent<=100:
                    hold(p,sentence,offset,"invalid_reported_followup_count");continue
                own=deepcopy(context);own["horizon"]=int(follow.group("week"));own["horizon_evidence"]=[]
                val=_value("reported_followup_availability","body_weight_followup","reported_available_followup_count",
                           n,"participants","study_population",own,denominator=total,percent=percent)
                val["qualifiers"].append("Наличие измерения; не завершение терапии и не приверженность. Числа по отдельным группам не выведены.")
                add(_observation(p,offset,offset+len(sentence),val,"study",own))
            # A source-supported optional-component assignment gives exact
            # experimental and control regimen labels. "From x to y" here is
            # copied to two arm observations, never subtracted or converted
            # into response counts using overall study enrollment.
            addition=re.search(r"\bthe\s+addition\s+of\s+"+_name_pattern(product)+r"\b",sentence,re.I)
            if addition and attribution["scope"]=="regimen" and not NEGATED.search(sentence):
                pairs=[("clinical_benefit_rate_composite",r"rate of clinical benefit"),
                       ("objective_response_rate",r"rate of (?:overall|objective) response")]
                for endpoint,pattern in pairs:
                    pair=re.search(pattern+r"\s+from\s+(?P<control>"+UNSIGNED+r")\s*%\s+to\s+(?P<active>"+UNSIGNED+r")\s*%",sentence,re.I)
                    if not pair:continue
                    values=[_number(pair.group("control")),_number(pair.group("active"))]
                    if not all(0<=v<=100 for v in values):
                        hold(p,sentence,offset,"invalid_reported_response_percent");continue
                    for number,label,scope in [(values[0],attribution["control_label"],"comparator"),
                                                (values[1],product,"regimen")]:
                        val=_value("reported_response_proportion",endpoint,"reported_arm_response_percent",
                                   number,"percent_participants",label,context)
                        val["qualifiers"].append("Знаменатели по группам неизвестны; число ответивших из округлённого процента не вычислено.")
                        add(_observation(p,offset,offset+len(sentence),val,scope,context))
                for label,endpoint in [(r"progression[- ]free survival","progression_free_survival"),
                                       (r"overall survival","overall_survival"),
                                       (r"duration of response","duration_of_response")]:
                    pair=re.search(r"median\s+"+label+r"\s+from\s+(?P<control>"+UNSIGNED+r")\s*(?P<u1>months?|weeks?)\s+to\s+(?P<active>"+UNSIGNED+r")\s*(?P<u2>months?|weeks?)\b",sentence,re.I)
                    if not pair:continue
                    u1,u2=pair.group("u1").rstrip("s").lower(),pair.group("u2").rstrip("s").lower()
                    if u1!=u2:
                        hold(p,sentence,offset,"incompatible_reported_duration_units");continue
                    for number,arm_name,scope in [(_number(pair.group("control")),attribution["control_label"],"comparator"),
                                                  (_number(pair.group("active")),product,"regimen")]:
                        val=_value("reported_time_to_event_median",endpoint,"reported_arm_median",number,
                                   u1+"s",arm_name,context)
                        val["timepoint"]=None;val["timeframe"]=None
                        val["qualifiers"].append("Сообщённая медиана исхода; не медиана наблюдения, не HR и не оценка причинного вклада компонента.")
                        add(_observation(p,offset,offset+len(sentence),val,scope,context))
            # An explicitly labelled total, not a number parsed from doses,
            # dates, screening counts or a range of per-arm allocations.
            enrolled,enrollment_hold=_randomized_total(sentence)
            if enrollment_hold:
                hold(p,sentence,offset,enrollment_hold)
            if enrolled and not _negated_or_external(sentence[:enrolled.end()]):
                val=_value("reported_trial_population","randomized_population","reported_randomized_count",
                           int(enrolled.group("n")),"participants","study_population",context)
                val["timepoint"]=None;val["timeframe"]=None
                add(_observation(p,offset,offset+len(sentence),val,"study",context))
    for p in _paragraphs(paragraphs,METHOD_LABELS):
        for sentence,offset in _sentences(p):
            enrolled,enrollment_hold=_randomized_total(sentence)
            if enrollment_hold:
                hold(p,sentence,offset,enrollment_hold)
            if enrolled and not _negated_or_external(sentence[:enrolled.end()]):
                val=_value("reported_trial_population","randomized_population","reported_randomized_count",
                           int(enrolled.group("n")),"participants","study_population",context)
                val["timepoint"]=None;val["timeframe"]=None
                add(_observation(p,offset,offset+len(sentence),val,"study",context))
    result={"schema":VERSION,"observations":observations,"held":held,"attribution":attribution,
            "analysis_status":{"status":"partial_descriptive" if observations else "not_answered",
              "source_projection":True,"computed_effect":False,"comparison_performed":False,
              "clinical_benefit_established":False,"causality_established":False,
              "long_term_safety_established":False,"full_question_completed":False,
              "unresolved":["comparative_estimand_and_compatible_precision","clinical_relevance_and_bias",
                            "long_term_safety","market_inputs_and_strategy"]}}
    validate_result(result,paragraphs)
    result["execution_receipt"]={"tool":"publication.reported_observations","status":"invoked",
      "outcome":"source_projection","invoked":True,"input_sha256":digest({"paragraphs":paragraphs,
        "product":product,"comparators":list(comparators),"scope_verification":scope_verification}),
      "result_sha256":digest(result),"method_manifest_sha256":digest(method_manifest()),
      "method_manifest":method_manifest(),"reported_observations":len(observations),
      "held_fragments":len(held),"calculations_performed":0,"model_calls":0,"network_calls":0}
    return result


def validate_result(result,paragraphs):
    """Finite typed contract and exact source spans; hashes alone are insufficient."""
    def fail(reason):
        raise ValueError(reason)
    def literal(proof):
        if not isinstance(proof,dict) or set(proof)!={"locator","span","source_quote","role"}:
            fail("reported_evidence_schema")
        text=source.get(proof["locator"]);span=proof["span"]
        if (text is None or not isinstance(proof["role"],str) or not proof["role"]
                or not isinstance(span,list) or len(span)!=2 or not all(type(v) is int for v in span)
                or not 0<=span[0]<span[1]<=len(text) or text[span[0]:span[1]]!=proof["source_quote"]):
            fail("reported_evidence_not_literal")
    if not isinstance(result,dict) or set(result)!={"schema","observations","held","attribution","analysis_status"} or result.get("schema")!=VERSION:
        fail("reported_result_schema")
    if not isinstance(result["observations"],list) or len(result["observations"])>MAX_OBSERVATIONS:
        fail("reported_result_bound")
    source={p["locator"]:p["text"] for p in paragraphs}
    if len(source)!=len(paragraphs):fail("duplicate_source_locator")
    attribution=result["attribution"]
    if (not isinstance(attribution,dict) or set(attribution)!={"scope","basis","description","source_locator","candidate_label","control_label","evidence","clinical_effect_admission","effect_transfer_allowed"}
            or attribution["scope"] not in {"candidate","regimen","unknown"}
            or attribution["clinical_effect_admission"] is not False or attribution["effect_transfer_allowed"] is not False
            or not isinstance(attribution["candidate_label"],str) or not attribution["candidate_label"]):
        fail("reported_attribution_schema")
    for proof in attribution["evidence"]:literal(proof)
    if attribution["scope"]=="regimen" and (not attribution["evidence"] or not attribution["control_label"]):
        fail("reported_regimen_assignment_missing")
    analysis=result["analysis_status"]
    keys={"status","source_projection","computed_effect","comparison_performed","clinical_benefit_established",
          "causality_established","long_term_safety_established","full_question_completed","unresolved"}
    if (not isinstance(analysis,dict) or set(analysis)!=keys or analysis["status"] not in {"partial_descriptive","not_answered"}
            or analysis["source_projection"] is not True
            or any(analysis[k] is not False for k in keys-{"status","source_projection","unresolved"})
            or not isinstance(analysis["unresolved"],list) or not analysis["unresolved"]
            or not all(isinstance(v,str) and v for v in analysis["unresolved"])):
        fail("reported_analysis_status")
    seen=set()
    rules={
      "continuous_change":({"body_weight_change"},{"estimated_arm_mean_change","reported_arm_mean_change","reported_mean_reduction_magnitude"},{"percent_baseline_weight","kg"}),
      "reported_followup_availability":({"body_weight_followup"},{"reported_available_followup_count"},{"participants"}),
      "reported_trial_population":({"randomized_population"},{"reported_randomized_count"},{"participants"}),
      "reported_response_proportion":({"clinical_benefit_rate_composite","objective_response_rate"},{"reported_arm_response_percent"},{"percent_participants"}),
      "reported_time_to_event_median":({"progression_free_survival","overall_survival","duration_of_response"},{"reported_arm_median"},{"weeks","months"}),
    }
    for row in result["observations"]:
        if not isinstance(row,dict) or set(row)!={"kind","scope","value","extraction","observation_id"} or row["kind"] not in {"published_endpoint","study_population"} or row["scope"] not in {"candidate","comparator","regimen","study"}:
            fail("reported_observation_schema")
        if row["observation_id"] in seen or row["observation_id"]!=digest({k:v for k,v in row.items() if k!="observation_id"}):
            fail("reported_observation_hash")
        seen.add(row["observation_id"])
        value=row["value"]
        expected={"schema","metric","endpoint","statistic","value","unit","arm","dose","endpoint_role","timepoint","timeframe",
                  "analysis_set","denominator","reported_percent","standard_deviation","standard_error",
                  "ci95","benefit","direction","comparison","qualifiers"}
        if not isinstance(value,dict) or set(value)!=expected or value["schema"]!=VERSION or value["metric"] not in rules:
            fail("reported_value_schema")
        endpoints,statistics,units=rules[value["metric"]]
        if (value["endpoint"] not in endpoints or value["statistic"] not in statistics or value["unit"] not in units
                or value["endpoint_role"] not in {"primary","additional","secondary","not_established"}
                or not isinstance(value["arm"],str) or not value["arm"]
                or not isinstance(value["qualifiers"],list) or not all(isinstance(v,str) and v for v in value["qualifiers"])
                or value["analysis_set"] is not None and not isinstance(value["analysis_set"],str)
                or value["direction"] not in {"as_reported","decrease_magnitude"}):
            fail("reported_value_semantics")
        if type(value["value"]) not in (int,float) or not math.isfinite(value["value"]):
            fail("reported_value_number")
        if value["direction"]=="decrease_magnitude" and (value["statistic"]!="reported_mean_reduction_magnitude" or value["value"]<0):
            fail("reported_direction")
        study=value["metric"] in {"reported_followup_availability","reported_trial_population"}
        if study != (row["kind"]=="study_population") or study != (row["scope"]=="study"):
            fail("reported_population_is_not_arm_effect")
        if study and (type(value["value"]) is not int or value["value"]<0 or value["arm"]!="study_population"):
            fail("reported_population_count")
        if value["metric"]=="reported_response_proportion" and not 0<=value["value"]<=100:
            fail("reported_response_percent")
        if value["metric"]=="reported_time_to_event_median" and (value["value"]<0 or value["timepoint"] is not None):
            fail("reported_duration")
        follow=value["metric"]=="reported_followup_availability"
        if follow:
            if (type(value["denominator"]) is not int or value["denominator"]<=0 or value["value"]>value["denominator"]
                    or type(value["reported_percent"]) not in (int,float) or not 0<=value["reported_percent"]<=100):
                fail("reported_followup_denominator")
        elif value["denominator"] is not None or value["reported_percent"] is not None:
            fail("unreported_arm_denominator")
        if any(value[k] is not None for k in ("standard_deviation","standard_error","ci95","benefit")):
            fail("unsupported_precision_or_benefit")
        if value["comparison"]!={"status":"not_performed","reason":"descriptive_source_projection; compatible_precision_and_analysis_required"}:
            fail("reported_comparison_not_authorized")
        point=value["timepoint"]
        if point is not None:
            if (not isinstance(point,dict) or set(point)!={"value","unit"} or type(point["value"]) is not int
                    or point["value"]<=0 or point["unit"]!="weeks" or value["timeframe"]!=str(point["value"])+" weeks"):
                fail("reported_horizon")
        elif value["timeframe"] is not None:
            fail("reported_horizon")
        dose=value["dose"]
        if dose is not None:
            if (not isinstance(dose,dict) or set(dose)!={"value","unit","frequency","route","evidence","status"}
                    or dose["status"]!="reported" or type(dose["value"]) not in (int,float) or not math.isfinite(dose["value"])
                    or dose["value"]<=0 or dose["unit"] not in {"mg","mcg","µg","μg","g"}
                    or dose["frequency"] not in {"once_daily","once_weekly"}
                    or dose["route"] not in {None,"subcutaneous","oral","intravenous"}
                    or not isinstance(dose["evidence"],list) or not dose["evidence"]):
                fail("reported_dose_schema")
            for proof in dose["evidence"]:literal(proof)
        extraction=row["extraction"]
        if not isinstance(extraction,dict) or set(extraction)!={"method","locator","span","source_quote","evidence","independent_review","clinical_effect_estimated"} or extraction["method"]!=VERSION or extraction["independent_review"] is not False or extraction["clinical_effect_estimated"] is not False:
            fail("reported_extraction_schema")
        if not isinstance(extraction["evidence"],list) or not extraction["evidence"]:
            fail("reported_extraction_evidence")
        for proof in [{"locator":extraction["locator"],"span":extraction["span"],"source_quote":extraction["source_quote"],"role":"own_reported_result"},*extraction["evidence"]]:
            literal(proof)
        if row["scope"]=="regimen" and (attribution["scope"]!="regimen" or value["arm"]!=attribution["candidate_label"]):
            fail("reported_regimen_attribution")
    if not isinstance(result["held"],list):fail("reported_held_schema")
    for held in result["held"]:
        if not isinstance(held,dict) or set(held)!={"locator","span","reason","source_quote","method"} or held["method"]!=VERSION or not isinstance(held["reason"],str) or not held["reason"]:
            fail("reported_held_schema")
        literal({k:held[k] for k in ("locator","span","source_quote")}|{"role":"held_fragment"})
    return {"valid":True,"observations":len(result["observations"]),"computed_effect":False}
