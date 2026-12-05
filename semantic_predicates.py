"""Source-bound checks for typed clinical qualifiers and regulatory actions.

A retrieved mention is a scope predicate, never a product identity or causal
effect. Missing, negated and heterogeneous cohort evidence cannot satisfy it.
"""
from __future__ import annotations
from copy import deepcopy
import hashlib,json,re
from semantic_composition import QUALIFIERS

VERSION="semantic-source-predicates/1"
PATTERNS={(kind,value):re.compile(r"(?<!\w)(?:"+pattern+r")(?!\w)",re.I) for kind,value,pattern in QUALIFIERS}
OPPOSITE={
 ("population","hf_preserved_ef"):("population","hf_reduced_ef"),
 ("population","hf_reduced_ef"):("population","hf_preserved_ef"),
 ("sensitivity","platinum_sensitive"):("sensitivity","platinum_resistant"),
 ("sensitivity","platinum_resistant"):("sensitivity","platinum_sensitive"),
 ("cell_origin","autologous"):("cell_origin","allogeneic"),
 ("cell_origin","allogeneic"):("cell_origin","autologous"),
}
EXTRA_NEGATIVES={
 ("trial_design","randomized"):r"non[- ]randomi[sz]ed|нерандомиз\w*",
 ("trial_design","double_blind"):r"open[- ]label|открыт\w*",
 ("trial_design","placebo_controlled"):r"single[- ]arm|одногруппов\w*",
}
SUBTYPES={"car_t":"cell","car_nk":"cell","til":"cell","adc":"antibody","bispecific_antibody":"antibody"}
DISJOINT={"antibody":{"cell","car_t","car_nk","til","molecule"},
          "cell":{"antibody","adc","bispecific_antibody","molecule"},
          "molecule":{"antibody","adc","bispecific_antibody","cell","car_t","car_nk","til"},
          "adc":{"cell","car_t","car_nk","til","molecule"},
          "gene":{"molecule","antibody","adc","bispecific_antibody"}}


def _hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def explicit_country(compiled):
    return any(c["kind"]=="country" for c in compiled.get("constraints",[])) or any(
        x.get("status")=="inherited" and (x.get("constraint") or {}).get("kind")=="country"
        for x in compiled.get("inherited_constraints",[]))


def most_specific_modalities(values):
    result=list(dict.fromkeys(values))
    return [v for v in result if not any(SUBTYPES.get(other)==v for other in result)]


def disjoint_modality(excluded, positive):
    """Primary product types can disprove a class only along declared disjoint edges."""
    return bool(set(most_specific_modalities(positive)) & DISJOINT.get(excluded,set()))


def _flat(value):
    if isinstance(value,str):return value
    if isinstance(value,list):return " ".join(_flat(x) for x in value)
    if isinstance(value,dict):return " ".join(_flat(x) for x in value.values())
    return ""


def _fragments(record):
    result=[]
    for key in ("source_title","title","source_abstract","source_text"):
        value=record.get(key)
        if isinstance(value,str) and value.strip():result.append((key,value))
        elif isinstance(value,list):
            for i,part in enumerate(value):
                text=_flat(part)
                if text.strip():result.append((key+"["+str(i)+"]",text))
        elif isinstance(value,dict):
            for label,part in value.items():
                text=_flat(part)
                if text.strip():result.append((key+"."+str(label),text))
    eligibility=record.get("source_eligibility") or {}
    if isinstance(eligibility,dict) and isinstance(eligibility.get("eligibilityCriteria"),str):
        result.append(("source_eligibility.eligibilityCriteria",eligibility["eligibilityCriteria"]))
    for i,intervention in enumerate(record.get("source_intervention_records") or []):
        if isinstance(intervention,dict) and isinstance(intervention.get("description"),str):
            result.append(("source_intervention_records["+str(i)+"].description",intervention["description"]))
    return result


def _negative(text,start,end):
    prefix=text[max(0,start-100):start]
    tail=text[end:end+60]
    clause=re.split(r"[.;\n]",prefix)[-1]
    direct=bool(re.search(r"\b(?:not|non|without|no|не|без)\s*(?:\w+[ -]){0,2}$",clause,re.I))
    excluded=bool(re.search(r"(?:excluded|ineligible|не\s+допуск\w*|исключ\w*)\s*(?:\w+[ -]){0,4}$",clause,re.I) or re.match(r"\s*(?:patients\s+)?(?:were\s+|are\s+)?excluded\b",tail,re.I))
    # Eligibility headings govern subsequent lines until a new explicit heading.
    headings=list(re.finditer(r"\b(inclusion criteria|exclusion criteria|критерии включения|критерии исключения)\b",text[:start],re.I))
    if headings and re.search(r"exclusion|исключения",headings[-1].group(),re.I):excluded=True
    return direct or excluded



def publication_cohort_fragments(record):
    """Native methods/title only; background text cannot create a cohort."""
    out=[]
    for key in ("source_title","title"):
        if isinstance(record.get(key),str) and record[key].strip():out.append((key,record[key]))
    sections=record.get("source_abstract_sections")
    if isinstance(sections,list) and any(isinstance(v,dict) and (v.get("label") or v.get("nlm_category")) for v in sections):
        for i,section in enumerate(sections):
            if not isinstance(section,dict):continue
            category=str(section.get("nlm_category") or section.get("label") or "").upper()
            label=str(section.get("label") or "").upper()
            if category!="METHODS" and not re.fullmatch(r"(?:PATIENTS|PARTICIPANTS|MATERIALS)(?: AND METHODS)?|METHODS|STUDY DESIGN",label):continue
            text=section.get("text")
            if isinstance(text,str) and text.strip():out.append(("source_abstract_sections["+str(i)+"].text",text))
        return out
    abstract=record.get("source_abstract")
    if not isinstance(abstract,str):return out
    headings=list(re.finditer(r"\b(BACKGROUND|INTRODUCTION|METHODS|MATERIALS AND METHODS|PATIENTS|RESULTS|FINDINGS|CONCLUSIONS?|INTERPRETATION|OBJECTIVES?|PURPOSE)\s*:",abstract,re.I))
    if headings:
        for i,m in enumerate(headings):
            if m.group(1).upper() not in ("METHODS","MATERIALS AND METHODS","PATIENTS"):continue
            end=headings[i+1].start() if i+1<len(headings) else len(abstract)
            out.append(("source_abstract:"+str(m.end())+"-"+str(end),abstract[m.end():end]))
        return out
    for m in re.finditer(r"[^.!?\n]+[.!?]?",abstract):
        clause=m.group()
        if re.search(r"\b(?:earlier|previous|prior|historical)\s+(?:studies|trials|research)|background|introduction",clause,re.I):continue
        cohort=bool(re.search(r"\b(?:patients|women|men|participants|subjects)\b.{0,220}\b(?:enrolled|included|eligible|recruited|assigned|randomi[sz]ed|received|treated)\b|\bwe\s+(?:enrolled|included|recruited|assigned|randomi[sz]ed)\b",clause,re.I))
        if cohort:out.append(("source_abstract:"+str(m.start())+"-"+str(m.end()),clause))
    return out


def publication_scope_text(record):
    text=" ".join(value for _,value in publication_cohort_fragments(record))
    proof=record.get("source_product_name_evidence") or {}
    if proof.get("basis")=="literal_article_abbreviation_and_own_randomized_assignment":
        from trial_publication_lanes import linked_alias
        check=linked_alias(record.get("name") or "",record.get("source_abstract_sections") or [])
        if check and check==proof:text+=" "+proof["definition"]+" "+proof["assignment"]
    return text


def bispecific_intervention_evidence(record):
    """Locate an affirmative intervention mention instead of counting prior exposure as treatment."""
    from semantic_enforcement import aliases
    from semantic_query import _pattern
    terms = aliases("modality", "bispecific_antibody")
    if record.get("event") == "publication":
        fragments = publication_cohort_fragments(record)
    else:
        interventions = record.get("source_intervention_records") or []
        title_fields = () if record.get("event") == "regulatory" and interventions else ("source_title", "title")
        fragments = [(key, record[key]) for key in title_fields if isinstance(record.get(key), str)]
        for i, row in enumerate(interventions):
            if isinstance(row, dict):
                fragments.extend((f"source_intervention_records[{i}].{key}", row[key])
                                 for key in ("name", "description") if isinstance(row.get(key), str))
        fragments.extend((f"source_interventions[{i}]", name)
                         for i, name in enumerate(record.get("source_interventions") or []) if isinstance(name, str))
    for locator, text in fragments:
        for term in terms:
            for match in re.finditer(_pattern(term), text, re.I):
                prefix = re.split(r"[.;!?\n]", text[:match.start()])[-1]
                # A subsequent explicit treatment assignment starts a new role.
                # "Previously assigned to" remains a historical exposure.
                prefix = re.split(r"\b(?:then|subsequently|now)\s+(?:(?:were|are)\s+)?"
                                  r"(?:randomi[sz]ed|assigned|allocated|treated|received)\b",prefix,flags=re.I)[-1]
                tail = text[match.end():].split(".", 1)[0]
                if _negative(text, match.start(), match.end()) or re.search(
                        r"\b(?:prior|previous(?:ly)?|historical|history of|pretreated|expos(?:ure|ed)|"
                        r"exclud\w*|excluding|ineligible|prohibit\w*|ранее|предшеств\w*|исключ\w*)\b",
                        prefix, re.I):
                    continue
                if re.match(r"[\s-]*(?:(?:use|exposure|therapy|treatment)\s+)?(?:(?:is|was|were|are)\s+)?"
                            r"(?:excluded|prohibited|not (?:permitted|allowed|administered)|na[iï]ve|исключ\w*)\b",tail,re.I):
                    continue
                return {"source_locator": locator, "quote": match.group(), "start": match.start(), "end": match.end()}
    return None


def _qualifier_fragments(record,kind,primary_products):
    if record.get("event")=="publication":
        return publication_cohort_fragments(record)
    if record.get("event")=="regulatory":
        if kind=="cell_origin":
            return [("source_intervention_records["+str(i)+"].description",row["description"])
                    for i,row in enumerate(record.get("source_intervention_records") or [])
                    if isinstance(row,dict) and isinstance(row.get("description"),str)]
        return _fragments(record) # Original indication only; prior therapy cannot supply product origin.
    from semantic_enforcement import _matches
    out=[]
    titles=[(key,record[key]) for key in ("source_title","title") if isinstance(record.get(key),str)]
    for key,text in titles:
        if kind in ("cell_origin","therapy_setting") and primary_products:
            # Candidate-specific treatment wording is checked below, not another arm's title.
            if not any(_matches("product",name,text) for name in primary_products):continue
        out.append((key,text))
    if kind not in ("cell_origin","therapy_setting"):
        if kind=="population":
            for i,value in enumerate(record.get("source_conditions") or []):
                if isinstance(value,str):
                    out.append(("source_conditions["+str(i)+"]",value))
        eligibility=record.get("source_eligibility") or {}
        if isinstance(eligibility,dict) and isinstance(eligibility.get("eligibilityCriteria"),str):
            out.append(("source_eligibility.eligibilityCriteria",eligibility["eligibilityCriteria"]))
    else:
        for i,row in enumerate(record.get("source_intervention_records") or []):
            if not isinstance(row,dict) or not isinstance(row.get("description"),str):continue
            names=_flat([row.get("name"),row.get("otherNames")])
            if primary_products and not any(_matches("product",name,names) for name in primary_products):continue
            # A multi-intervention description remains ambiguous until explicitly resolved.
            other=[r.get("name") for r in record.get("source_intervention_records") or [] if isinstance(r,dict) and r is not row and r.get("name")]
            if any(_matches("product",name,row["description"]) for name in other):continue
            out.append(("source_intervention_records["+str(i)+"].description",row["description"]))
    return out


def _match(record,pattern,kind,primary_products=()):
    matches=[]
    for locator,text in _qualifier_fragments(record,kind,primary_products):
        for m in pattern.finditer(text.replace("ё","е")):
            # Background paragraphs alone cannot establish the recruited cohort.
            if locator.endswith("source_text") and record.get("event")=="publication":
                surrounding=text[max(0,m.start()-220):m.end()+220]
                if not re.search(r"patients|women|men|participants|enroll|eligib|random|study|trial|пациент|больн|исследован",surrounding,re.I):continue
            if kind in ("cell_origin","therapy_setting") and primary_products and locator in ("title","source_title"):
                from semantic_enforcement import aliases
                from semantic_query import _pattern
                linked=False
                for name in primary_products:
                    for alias in aliases("product",name):
                        for named in re.finditer(_pattern(alias),text,re.I):
                            lo=min(m.end(),named.end());hi=max(m.start(),named.start())
                            between=text[lo:hi] if hi>=lo else ""
                            if len(between)<=90 and not re.search(r"\b(?:versus|vs|control|comparator|placebo|prior|previously|historical|induction|and|or|plus|и|или|плюс)\b|[,;]",between,re.I):
                                linked=True
                if not linked:continue
            clause_start=max(text.rfind(".",0,m.start()),text.rfind(";",0,m.start()),text.rfind("\n",0,m.start()))+1
            clause_end=re.search(r"[.;\n]",text[m.end():])
            clause=text[clause_start:m.end()+clause_end.start() if clause_end else len(text)]
            if re.search(r"\b(?:earlier|previous|prior|historical)\s+(?:studies|trials|research)\b|\b(?:control|comparator|placebo)\s+(?:arm|group)\b",clause,re.I):continue
            negative=_negative(text,m.start(),m.end())
            lo=max(0,m.start()-70);hi=min(len(text),m.end()+100)
            matches.append({"source_locator":locator+":"+str(m.start())+"-"+str(m.end()),
                            "source_quote":text[lo:hi],"matched_text":text[m.start():m.end()],
                            "negative":negative})
    return matches


def qualifier_verdict(record,qualifier,primary_products=()):
    kind,value=qualifier["kind"],qualifier["value"]
    polarity=qualifier["polarity"]
    pattern=PATTERNS.get((kind,value))
    if pattern is None:
        return {"kind":kind,"value":value,"polarity":polarity,"passed":False,"status":"unknown","basis":"unsupported_qualifier_value"}
    matches=_match(record,pattern,kind,primary_products)
    positive=[x for x in matches if not x["negative"]]
    negative=[x for x in matches if x["negative"]]
    other=[]
    opposite=OPPOSITE.get((kind,value))
    if opposite:other=[x for x in _match(record,PATTERNS[opposite],kind,primary_products) if not x["negative"]]
    if (kind,value) in EXTRA_NEGATIVES:
        other.extend(x for x in _match(record,re.compile(EXTRA_NEGATIVES[(kind,value)],re.I),kind,primary_products) if not x["negative"])
    design=record.get("source_design") or {}
    info=design.get("designInfo") or {} if isinstance(design,dict) else {}
    if kind=="trial_design" and value=="randomized" and info.get("allocation")=="RANDOMIZED":
        positive.append({"source_locator":"source_design.designInfo.allocation","source_quote":"RANDOMIZED","negative":False})
    if kind=="trial_design" and value=="randomized" and info.get("allocation")=="NON_RANDOMIZED":
        other.append({"source_locator":"source_design.designInfo.allocation","source_quote":"NON_RANDOMIZED","negative":False})
    if kind=="trial_design" and value=="double_blind":
        masking=(info.get("maskingInfo") or {}).get("masking")
        if masking=="DOUBLE":positive.append({"source_locator":"source_design.designInfo.maskingInfo.masking","source_quote":"DOUBLE","negative":False})
        if masking=="NONE":other.append({"source_locator":"source_design.designInfo.maskingInfo.masking","source_quote":"NONE","negative":False})
    if polarity=="include":
        passed=bool(positive) and not negative and not other
        status="verified" if passed else "rejected" if (negative or other) and not positive else "unknown"
    else:
        # Absence of a term is not a verified exclusion.
        passed=not positive and bool(negative or other)
        status="verified" if passed else "rejected" if positive and not (negative or other) else "unknown"
    return {"kind":kind,"value":value,"polarity":polarity,"passed":passed,"status":status,
            "basis":"source_cohort_predicate","evidence":positive,"negative_evidence":negative,"conflicting_evidence":other}



def _regimen_name_spans(text,name):
    """Literal query aliases locate names; this does not assert product identity."""
    from semantic_enforcement import aliases
    from semantic_query import _pattern
    spans=set()
    for alias in aliases("product",name):
        spans.update((m.start(),m.end()) for m in re.finditer(_pattern(alias),text,re.I))
    return sorted(spans,key=lambda x:(x[0],-x[1]))


def _regimen_backbone(text,end,components):
    """A contiguous named list, not co-occurrence across treatment arms."""
    nodes=sorted({(i,a,b) for i,name in enumerate(components)
                  for a,b in _regimen_name_spans(text,name) if b<=end},key=lambda x:(x[1],x[2],x[0]))
    if not nodes or len(nodes)>96:return None
    # One physical name cannot stand in for two asserted regimen components.
    if any(len({n[0] for n in nodes if n[1:]==node[1:]})>1 for node in nodes):return None
    separator=re.compile(r"\s*(?:,\s*(?:and\s+)?|and\s+|/\s*|\+\s*|(?:plus|combined with|in combination with|плюс|в комбинации с)\s+)",re.I)
    budget=[128]
    def walk(node,used,path):
        budget[0]-=1
        if budget[0]<0:return None
        if len(used)==len(components):return list(reversed(path))
        for previous in reversed(nodes):
            if previous[0] in used or previous[2]>node[1]:continue
            if not separator.fullmatch(text[previous[2]:node[1]]):continue
            found=walk(previous,used|{previous[0]},path+[previous])
            if found:return found
        return None
    for node in reversed(nodes):
        if text[node[2]:end].strip():continue
        found=walk(node,{node[0]},[node])
        if found:return found
    return None


def _regimen_assignment_reason(fragment,first_name):
    """Explain why a sentence cannot establish current assigned treatment."""
    prefix=fragment[:first_name]
    if re.search(r"\b(?:prior|previous(?:ly)?|earlier|historical|pretreated|pretreatment|excluded|exclusion|ineligible|prohibited|neither)\b",fragment,re.I):
        return "prior_or_excluded_treatment_clause"
    if re.search(r"\bwho\b|\bhad\s+(?:received|been\s+treated)\b",prefix,re.I):
        return "exposure_relative_clause_not_current_assignment"
    verbs=r"(?:assign(?:ed)?|randomi[sz](?:e|ed)|allocat(?:e|ed)|receiv(?:e|ed)|treat(?:ed)?|conduct(?:ed)?|perform(?:ed)?|undert(?:ake|ook)|compar(?:e|ed)|evaluat(?:e|ed)|assess(?:ed)?|test(?:ed)?)"
    # Negation must attach to treatment/assignment, not another clinical concept
    # such as 'patients without brain metastases were assigned ...'.
    negative=(r"\b(?:not|never)\s+(?:(?:randomly|actually|formally|initially|subsequently|routinely)\s+){0,2}"+verbs+r"\b"
              r"|\b(?:cannot|could not|failed to|didn['’]t|weren['’]t|wasn['’]t)\s+(?:be\s+)?"+verbs+r"\b"
              r"|\bno\s+(?:patients|participants|subjects|women|men)\s+(?:were\s+)?"+verbs+r"\b")
    if re.search(negative,prefix,re.I):return "negated_assignment_or_treatment"
    assignment=(
        r"\bwe\s+(?:conducted|performed|undertook)\b.{0,100}\b(?:study|trial)\b.{0,120}\b(?:compare|evaluate|assess|test)\b"
        r"|\b(?:patients|participants|subjects|women|men)\b.{0,120}\b(?:assigned|randomi[sz]ed|allocated|received|treated)\b"
        r"|\bwe\s+(?:randomly\s+)?(?:assigned|randomi[sz]ed|allocated|treated|administered|compared|evaluated|assessed|tested)\b"
        r"|\b(?:this|the|our)\s+(?:study|trial)\s+(?:compared|evaluated|assessed|tested)\b")
    if not re.search(assignment,prefix,re.I):return "own_current_assignment_not_established"
    return None


def _optional_component_regimen(record,primary,components):
    """Verify an own-cohort backbone with an optional added component.

    Only primary-publication METHODS or independently identified own-cohort
    sentences are read. The relation admits source scope, never an effect,
    denominator, named arm identifier, or a chemical identity assertion.
    """
    if (record.get("event")!="publication" or record.get("source_is_primary") is not True
            or len(primary)!=1 or not 1<=len(components)<=8):return []
    proofs=[]
    for locator,text in publication_cohort_fragments(record):
        if not locator.startswith("source_abstract"):continue
        for sentence in re.finditer(r"[^.!?\n]+[.!?]?",text):
            fragment=sentence.group()
            if len(fragment)>1400:continue
            for optional in re.finditer(r"\bwith\s*(?:or\s+|/\s*)without\b",fragment,re.I):
                added=[(a,b) for a,b in _regimen_name_spans(fragment,primary[0])
                       if a>=optional.end() and not fragment[optional.end():a].strip()]
                if len(added)!=1:continue
                backbone=_regimen_backbone(fragment,optional.start(),components)
                if not backbone:continue
                start=backbone[0][1]
                if _regimen_assignment_reason(fragment,start):continue
                # Mask only this positive optional-arm operator before applying
                # the existing exclusion/negation logic to the named drugs.
                lo=sentence.start()+optional.start();hi=sentence.start()+optional.end()
                masked=text[:lo]+" "*(hi-lo)+text[hi:]
                named=[(a,b) for _,a,b in backbone]+added
                if any(_negative(masked,sentence.start()+a,sentence.start()+b) for a,b in named):continue
                proofs.append({"source_locator":locator+":"+str(sentence.start())+"-"+str(sentence.end()),
                    "source_quote":fragment,"relation":"backbone_with_optional_added_component",
                    "backbone":[components[i] for i,_,_ in backbone],"added_component":primary[0],
                    "with_added_component_explicit":True,"without_added_component_explicit":True,
                    "source_name_spans":[{"name":components[i],"start":sentence.start()+a,"end":sentence.start()+b}
                                         for i,a,b in backbone]+[
                                        {"name":primary[0],"start":sentence.start()+added[0][0],"end":sentence.start()+added[0][1]}],
                    "relation_method":"own-cohort-optional-component/1",
                    "identity_assertion":False,"clinical_effect_admission":False,"effect_transfer_allowed":False})
    return proofs


def _regimen(record,compiled):
    roles=(compiled.get("analysis") or {}).get("asset_roles") or []
    components=list(dict.fromkeys(r["canonical"] for r in roles if r["role"]=="regimen_component"))
    if not components:return []
    primary=list(dict.fromkeys(r["canonical"] for r in roles if r["role"]=="primary"))
    from semantic_enforcement import _matches
    records=record.get("source_intervention_records") or []
    linked=[]
    for name in primary+components:
        labels=set()
        for row in records:
            if isinstance(row,dict) and _matches("product",name,_flat([row.get("name"),row.get("otherNames")])):
                labels.update(row.get("armGroupLabels") or [])
        linked.append(labels)
    shared=set.intersection(*linked) if linked and all(linked) else set()
    quotes=[];held=[]
    if not shared:
        fragments=_fragments(record)
        if record.get("event")=="publication":
            fragments=[(loc,text) for loc,text in publication_cohort_fragments(record) if loc.startswith("source_abstract")]
        for loc,text in fragments:
            for m in re.finditer(r"[^.!?\n]+[.!?]?",text):
                fragment=m.group()
                if len(fragment)>1400:continue
                combination=r"\b(?:plus|combined with|in combination with|плюс|в комбинации с)\b"
                if re.search(combination,fragment,re.I) and all(_matches("product",name,fragment) for name in primary+components):
                    proof={"source_locator":loc+":"+str(m.start())+"-"+str(m.end()),"source_quote":fragment}
                    names=primary+components
                    endpoints=sorted({b for name in names for a,b in _regimen_name_spans(fragment,name)})
                    chain=None
                    for end in endpoints:
                        candidate=_regimen_backbone(fragment,end,names)
                        if candidate and re.search(combination,fragment[candidate[0][1]:candidate[-1][2]],re.I):
                            chain=candidate;break
                    if chain is None:
                        held.append(dict(proof,reason="requested_regimen_not_a_single_named_combination_chain"));continue
                    spans=[(a,b) for _,a,b in chain]
                    reason=_regimen_assignment_reason(fragment,chain[0][1])
                    # Registry arm linkage above remains authoritative; this
                    # textual fallback cannot admit a prior or excluded regimen.
                    if reason=="own_current_assignment_not_established" and record.get("event")!="publication":reason=None
                    if not reason and any(_negative(text,m.start()+a,m.start()+b) for a,b in spans):reason="negated_name_or_exclusion_heading"
                    if reason:held.append(dict(proof,reason=reason));continue
                    quotes.append(proof)
    optional=[] if shared or quotes else _optional_component_regimen(record,primary,components)
    passed=bool(shared or quotes or optional)
    return [{"kind":"regimen_components","value":components,"passed":passed,"status":"verified" if passed else "unknown",
              "basis":"own_cohort_optional_component_assignment" if optional else "same_source_arm_or_explicit_combination_clause",
              "source_arm_labels":sorted(shared),"evidence":quotes+optional,**({"held_evidence":held} if held else {})}]


def target_property_verdict(record,label):
    """Only explicit own-product targeting language can establish a target."""
    from semantic_query import _pattern
    target=_pattern(label)
    positives=[]
    for i,row in enumerate(record.get("source_intervention_records") or []):
        if not isinstance(row,dict):continue
        for key,text in [("name",row.get("name") or ""),("description",row.get("description") or "")]:
            if not isinstance(text,str):continue
            for m in re.finditer(target,text,re.I):
                if _negative(text,m.start(),m.end()):continue
                prefix=text[max(0,m.start()-90):m.start()]
                suffix=text[m.end():m.end()+70]
                if re.search(r"\b(?:prior|previous|previously|historical)\b",re.split(r"[.;]",prefix)[-1],re.I):continue
                if re.match(r"[- ]?(?:negative|loss|deficien)",suffix,re.I):continue
                explicit=(key=="name" or bool(re.search(r"(?:anti[- ]|(?:targets?|targeting|binds?|binding to|specific for|directed against|recognizes?|recognises?)\s+(?:the\s+)?)$",prefix,re.I))
                          or bool(re.match(r"[- ]+(?:directed|targeted|specific|binding|CAR\b|chimeric)",suffix,re.I)))
                if explicit:positives.append({"source_locator":"source_intervention_records["+str(i)+"]."+key+":"+str(m.start())+"-"+str(m.end()),
                                             "source_quote":text[max(0,m.start()-80):min(len(text),m.end()+100)]})
    return {"passed":bool(positives),"status":"verified" if positives else "unknown","basis":"candidate_linked_explicit_target",
            "value":label,"evidence":positives}


def cohort_ambiguity(record):
    fragments=publication_cohort_fragments(record) if record.get("event")=="publication" else _fragments(record)
    found=[]
    for locator,text in fragments:
        pattern=r"\b(?:cohorts?|когорт\w*)\s*(?:[A-D1-9](?![A-Za-z0-9])|[А-Г1-9](?![А-Яа-я0-9]))|\b(?:two|three|four|multiple|several|different|[2-9])\s+(?:expansion\s+|treatment\s+)?cohorts?\b"
        for m in re.finditer(pattern,text,re.I):
            found.append({"source_locator":locator+":"+str(m.start())+"-"+str(m.end()),
                          "source_quote":text[max(0,m.start()-80):min(len(text),m.end()+140)]})
    return found


def verify_record_scope(record,compiled):
    from semantic_enforcement import _basic_record_verdict
    base=_basic_record_verdict(record,compiled)
    checks=deepcopy(base["checks"])
    for row in checks:row.setdefault("status","verified" if row["passed"] else "unknown")
    r=compiled["retrieval"]
    ambiguous=cohort_ambiguity(record)
    if ambiguous:
        checks.append({"kind":"cohort_binding","value":"single_verified_requested_cohort","passed":False,"status":"unknown",
                       "basis":"labelled_or_multiple_cohorts_require_explicit_product_to_cohort_mapping","evidence":ambiguous})
    for qualifier in r.get("clinical_qualifiers",[]):
        checks.append(qualifier_verdict(record,qualifier,r.get('products') or (record.get('product_names') or [])))
    if r.get("regulatory_action")=="initial_approval":
        evidence=record.get("source_action_evidence") or {}
        if isinstance(evidence,list):evidence=next((v for v in evidence if v.get("verified")), {})
        quote=evidence.get("source_quote") or ""
        bound=bool(quote and any(quote in text for _,text in _fragments(record)))
        documents=record.get("source_documents") or []
        hashes={v.get("sha256") or v.get("source_sha256") for v in documents if isinstance(v,dict)}
        hashes.update([record.get("source_snapshot_sha256"),record.get("source_sha256")])
        passed=bool(record.get("event")=="regulatory" and record.get("source_regulatory_action")=="initial_approval"
                    and evidence.get("verified") is True and bound and isinstance(evidence.get("source_sha256"),str) and re.fullmatch(r"[0-9a-f]{64}",evidence["source_sha256"]) and evidence["source_sha256"] in hashes
                    and re.search(r"\bBLA\s+APPROVAL\b|\boriginal\s+approval\b",quote,re.I))
        checks.append({"kind":"regulatory_action","value":"initial_approval","passed":passed,"status":"verified" if passed else "unknown",
                       "basis":"original_approval_document_not_catalogue_date","evidence":deepcopy(evidence)})
    for compound in r.get("compound_exclusions",[]):
        from semantic_enforcement import _matches,product_property_text
        found=[v for v in compound["except_values"] if
               (bispecific_intervention_evidence(record) if v=="bispecific_antibody" else
                _matches("modality",v,product_property_text(record)))]
        passed=bool(found)
        checks.append({"kind":"compound_exclusion","value":deepcopy(compound),"passed":passed,"status":"verified" if passed else "unknown",
                       "basis":"explicit_requested_subtype_required","matched_subtypes":found})
    checks.extend(_regimen(record,compiled))
    passed=all(v["passed"] for v in checks)
    result={"passed":passed,"status":"verified" if passed else "rejected" if any(v["status"]=="rejected" for v in checks) else "unknown",
            "checks":checks,"interpretation_hash":compiled["interpretation_hash"],
            "source_record_sha256":_hash({k:v for k,v in record.items() if k!="semantic_scope"}),"method":VERSION,"identity_assertion":False,"clinical_effect_admission":False}
    if base.get('pending_obligations'):
        result.update(pending_obligations=deepcopy(base['pending_obligations']),
                      verification_scope='clinical_publication_admission',
                      all_user_obligations_resolved=False,commercial_obligations_closed=False)
    return result
