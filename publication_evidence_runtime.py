"""Bounded admission of explicitly retrieved, dated primary PubMed articles.

This module copies literal reported ratios from source XML. It does not infer a
drug's effect direction, causal effect, denominators, IPD, study independence,
rights, CMC readiness, or economic feasibility. Current bibliographic capture
and the article's publication date are deliberately different fields.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timezone
from functools import lru_cache
import base64
import calendar
import hashlib
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
import time
from threading import local
from urllib.parse import urlencode
import xml.etree.ElementTree as ET

from biomedical_normalization.contract import digest

SCHEMA = "primary-publication-evidence/1"
SNAPSHOT = "pubmed-xml-http-snapshot/1"
CARD_SCHEMA = "card-primary-publication-evidence/1"
LEGACY_OBSERVATION_POLICY = "reported-ratio/1"
OBSERVATION_POLICY = "reported-descriptive/1"


def _observation_policy(value):
    if value not in {LEGACY_OBSERVATION_POLICY, OBSERVATION_POLICY}:
        raise ValueError("publication_observation_policy_unknown")
    return value


def parser_manifest(policy=OBSERVATION_POLICY):
    files = {"publication_evidence_runtime.py": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    if policy == OBSERVATION_POLICY:
        files["trial_publication_lanes.py"]=hashlib.sha256(Path(__file__).with_name("trial_publication_lanes.py").read_bytes()).hexdigest()
        from publication_reported_observations import method_manifest
        files["publication_reported_observations.py"] = method_manifest()["source_sha256"]
    return {"observation_policy": _observation_policy(policy), "files": files}

MAX_PMIDS = 8
MAX_BYTES = 2 * 1024 * 1024
MAX_SNAPSHOTS = 2
MAX_ABSTRACT = 80000
_FETCH_ACTIVITY = local()
PMID = re.compile(r"[1-9][0-9]{0,9}\Z")
NCT = re.compile(r"\bNCT[0-9]{8}\b", re.I)
PRIMARY_TYPES = {
    "Clinical Trial", "Randomized Controlled Trial", "Controlled Clinical Trial",
    "Clinical Trial, Phase I", "Clinical Trial, Phase II",
    "Clinical Trial, Phase III", "Clinical Trial, Phase IV",
    "Pragmatic Clinical Trial", "Equivalence Trial",
}
EXCLUDED_TYPES = {
    "Review", "Systematic Review", "Meta-Analysis", "Preprint", "Editorial",
    "Comment", "Retracted Publication", "Retraction of Publication",
    "Expression of Concern", "Published Erratum", "Clinical Trial Protocol",
}
PHASE_TYPES = {"Clinical Trial, Phase I": "PHASE1", "Clinical Trial, Phase II": "PHASE2",
               "Clinical Trial, Phase III": "PHASE3", "Clinical Trial, Phase IV": "PHASE4"}
ENDPOINTS = {
    "PFS": (r"progression[- ]free survival", r"progression or death"),
    "OS": (r"overall survival", r"death from any cause", r"all[- ]cause mortality"),
    "DFS": (r"disease[- ]free survival",),
    "IDFS": (r"invasive disease[- ]free survival",),
    "DDFS": (r"distant disease[- ]free survival",),
    "RFS": (r"recurrence[- ]free survival", r"relapse[- ]free survival"),
    "EFS": (r"event[- ]free survival",),
    "ORR": (r"objective response", r"overall response rate"),
    "DOR": (r"duration of response",),
    "disability_progression": (r"sustained progression of disability",),
    "myocardial_infarction": (r"myocardial infarction",),
    "clinical_upper_gastrointestinal_events": (r"(?:confirmed )?(?:clinical )?(?:upper )?gastrointestinal events",),
    "hypoglycemia_events": (r"(?:overall )?hypoglyc[ae]mia",),
    "glycemic_target": (r"HbA1c\s*<\s*[0-9.]+\s*%",),
}
_NUMBER = r"(?:[0-9]+(?:[.·][0-9]+)?|[.·][0-9]+)"
_RATIO = re.compile(
    r"(?<!\w)(?P<metric>hazard ratio|risk ratio|relative risk|odds ratio|(?-i:HR|RR|OR))(?!\w)"
    r"(?P<label>[^0-9.;:\n]{0,110}?)\s*(?:[:=,]\s*)?(?P<estimate>" + _NUMBER + r")"
    r"(?P<middle>[^0-9\n]{0,70})(?P<level>" + _NUMBER + r")\s*(?:%|percent)"
    r"\s*(?:confidence\s+interval(?:\s*[\[(]CI[\])])?|CI)"
    r"\s*[\[(:,=]?\s*(?P<low>" + _NUMBER + r")\s*"
    r"(?:to|and|[-–—,])\s*(?P<high>" + _NUMBER + r")", re.I)
# Hyphenation marks the same source role in "primary-outcome event".
_PRIMARY_ENDPOINT = r"\bprimary[ -](?:(?:cardiovascular|composite)[ -])?(?:outcome|end[ -]?point)\b"
_PRIMARY_EVENT = _PRIMARY_ENDPOINT + r"(?:[ -]event)?"
_MONTHS = {v.casefold(): i for i, v in enumerate(calendar.month_abbr) if v}


def _checkpoint(cancelled=None):
    import research_jobs
    research_jobs.checkpoint()
    if cancelled and cancelled():
        raise research_jobs.Cancelled("Cancelled before publication source admission")


def _text(node):
    return "".join(node.itertext()).strip() if node is not None else ""


def _date_bounds(node):
    """Partial dates use their upper bound; an undated year is never January 1."""
    if node is None:
        return None
    y, m, d = (node.findtext(key, "").strip() for key in ("Year", "Month", "Day"))
    if not re.fullmatch(r"[0-9]{4}", y):
        return None
    try:
        year = int(y)
        month = int(m) if m.isdecimal() else _MONTHS.get(m[:3].casefold()) if m else None
        if m and month is None:
            return None
        if month is None:
            return (date(year, 1, 1).isoformat(), date(year, 12, 31).isoformat())
        if not d:
            return (date(year, month, 1).isoformat(),
                    date(year, month, calendar.monthrange(year, month)[1]).isoformat())
        actual = date(year, month, int(d)).isoformat()
        return (actual, actual)
    except (ValueError, TypeError):
        return None


def _url(pmids):
    return "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?" + urlencode(
        {"db": "pubmed", "retmode": "xml", "id": ",".join(pmids)}, safe=",")


def snapshot(body, pmids, *, captured_at=None):
    """Bound original HTTP bytes, without accepting headers or operator secrets."""
    if not isinstance(body, bytes) or not 0 < len(body) <= MAX_BYTES:
        raise ValueError("publication_snapshot_size")
    if (not isinstance(pmids, (tuple, list)) or not 0 < len(pmids) <= MAX_PMIDS
            or len(set(pmids)) != len(pmids) or not all(isinstance(p, str) and PMID.fullmatch(p) for p in pmids)):
        raise ValueError("publication_snapshot_ids")
    captured_at = captured_at or datetime.now(timezone.utc).isoformat()
    value = {"schema": SNAPSHOT, "requested_pmids": list(pmids), "source_url": _url(pmids),
             "sha256": hashlib.sha256(body).hexdigest(), "byte_length": len(body),
             "raw_base64": base64.b64encode(body).decode("ascii"), "captured_at": captured_at,
             "capture_kind": "current_pubmed_http_response", "historical_snapshot": False,
             "hash_basis": "original_http_response_bytes"}
    _load(value)
    return value


def _load(value):
    required = {"schema", "requested_pmids", "source_url", "sha256", "byte_length", "raw_base64",
                "captured_at", "capture_kind", "historical_snapshot", "hash_basis"}
    if not isinstance(value, dict) or set(value) - {"read_pmids"} != required or value["schema"] != SNAPSHOT:
        raise ValueError("publication_snapshot_schema")
    pmids = value["requested_pmids"]
    if (not isinstance(pmids, list) or not 0 < len(pmids) <= MAX_PMIDS or len(pmids) != len(set(pmids))
            or not all(isinstance(p, str) and PMID.fullmatch(p) for p in pmids)
            or value["source_url"] != _url(pmids)):
        raise ValueError("publication_snapshot_origin")
    if "read_pmids" in value:
        selected = value["read_pmids"]
        if (not isinstance(selected, list) or not selected or any(not isinstance(p, str) for p in selected)
                or len(set(selected)) != len(selected) or not set(selected) <= set(pmids)):
            raise ValueError("invalid_archived_read_selection")
    if (type(value["byte_length"]) is not int or not 0 < value["byte_length"] <= MAX_BYTES
            or not isinstance(value["raw_base64"], str)
            or len(value["raw_base64"]) > 4 * ((MAX_BYTES + 2) // 3)):
        raise ValueError("publication_snapshot_bounds")
    try:
        captured = datetime.fromisoformat(value["captured_at"])
        if captured.tzinfo is None:
            raise ValueError("capture requires timezone")
        if captured > datetime.now(timezone.utc):
            raise ValueError("capture cannot be in the future")
        body = base64.b64decode(value["raw_base64"], validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError("publication_snapshot_encoding") from error
    if (len(body) != value["byte_length"] or hashlib.sha256(body).hexdigest() != value["sha256"]
            or value["historical_snapshot"] is not False
            or value["capture_kind"] != "current_pubmed_http_response"
            or value["hash_basis"] != "original_http_response_bytes"):
        raise ValueError("publication_snapshot_hash_or_semantics")
    # PubMed uses an external PUBLIC DTD, which ElementTree does not fetch.
    # Internal entity declarations are unnecessary and are refused.
    if b"<!ENTITY" in body.upper() or b"<!DOCTYPE" in body.upper() and b"[" in body.split(b">", 1)[0]:
        raise ValueError("publication_xml_entities")
    return body


@lru_cache(maxsize=24)
def _fetch(root_scope, pmids, bucket):
    import quality_literature as source
    _checkpoint()
    _FETCH_ACTIVITY.calls = getattr(_FETCH_ACTIVITY, "calls", 0) + 1
    body = source._ncbi("efetch", {"db": "pubmed", "retmode": "xml", "id": ",".join(pmids)},
                        timeout=5.0, max_bytes=MAX_BYTES, deadline=time.monotonic() + 8.0)
    return snapshot(body, pmids)


def _verifier(callback=None):
    if callback is not None:
        return callback
    from semantic_predicates import verify_record_scope
    return verify_record_scope


def _matches(kind, value, text):
    from semantic_enforcement import _matches as exact_match
    return exact_match(kind, value, text)


def _named_product(product, text):
    """Literal complete names/controlled aliases are selectors, not identity proof."""
    from semantic_enforcement import aliases
    from semantic_query import _pattern, _entities
    patterns = [re.compile(_pattern(name), re.I) for name in aliases("product", product)]
    # A complete qualified product occupies its whole source span. A naked
    # antibody token inside that span cannot select a different intervention.
    # This uses only the existing controlled entity names, not inferred chemistry.
    foreign_spans = [(entity['source']['start'], entity['source']['end'])
                     for entity in _entities(text) if entity['kind'] == 'product'
                     and not any(pattern.fullmatch(entity['term']) for pattern in patterns)]
    found = [match for pattern in patterns for match in pattern.finditer(text)
             if not any(start <= match.start() and match.end() <= end for start,end in foreign_spans)]
    return max(found, key=lambda m: m.end()-m.start(), default=None)


def _product_proof(product, title, paragraphs, locator):
    found = _named_product(product, title)
    if found:
        # A product used only before this trial is not its intervention.
        prefix=title[:found.start()]
        if (re.search(r'\b(?:after|following)\b.{0,100}\b(?:failure|exposure|treatment|therapy|progression)\b.{0,40}$',prefix,re.I)
                or re.search(r'\b(?:resistant|refractory)\s+to\s*$',prefix,re.I)
                or re.match(r'[- ](?:resistant|refractory|pretreated)\b',title[found.end():],re.I)):
            return None
        return {"quote": found.group(), "locator": locator + "/ArticleTitle",
                "span": list(found.span()), "basis": "literal_complete_name_or_controlled_alias; not chemical_identity"}
    # Older primary articles often put a descriptive mechanism in their title
    # and the development code in METHODS. An explicit intervention statement
    # can establish the named source, while a different named title cannot.
    from publication_observations import foreign_products
    if foreign_products(product, title):
        return None
    for paragraph in paragraphs:
        category = str(paragraph.get("nlm_category") or paragraph.get("label") or "").casefold()
        if category and not re.search(r"methods|patients|participants|materials", category):
            continue
        text = paragraph["text"]
        found = _named_product(product, text)
        if not found:
            continue
        boundary=text.rfind(". ", 0, found.start())
        lo = boundary + 2 if boundary >= 0 else 0
        hi = text.find(". ", found.end())
        clause = text[lo:hi if hi >= 0 else len(text)]
        if not re.search(r"\b(?:trial|patients|participants|subjects)\b", clause, re.I):
            continue
        if not re.search(r"\b(?:conducted|administered|received|assigned|treated|evaluated)\b", clause, re.I):
            continue
        if re.search(r"\b(?:previous|earlier|prior|not|without|ineligible|excluded)\b", clause, re.I):
            continue
        return {"quote": found.group(), "locator": paragraph["locator"],
                "span": list(found.span()), "context_quote": clause,
                "basis": "literal_named_primary_intervention; not chemical_identity"}
    return None


def _endpoint(segment, prefix):
    def found(text):
        result = []
        for label, patterns in ENDPOINTS.items():
            for pattern in patterns:
                result.extend((m.start(), m.end(), label, m.group()) for m in re.finditer(pattern, text, re.I))
        # Prefer the longer qualifier over the generic suffix (IDFS versus DFS).
        return [r for r in result if not any(o[0] <= r[0] and o[1] >= r[1] and o[1]-o[0] > r[1]-r[0] for o in result)]
    in_label = found(segment)
    found_values = in_label or found(prefix)
    labels = {row[2] for row in found_values}
    if len(labels) != 1:
        return None
    row = found_values[-1]
    return {"endpoint": row[2], "source_quote": row[3]}


def _primary_arm_counts(prefix, product, previous_sentence=""):
    """Preserve literal counts for two explicitly named arms of this outcome."""
    number = r"([0-9]+) (?:out of|of) (?:the )?([0-9]+) (?:patients|participants|subjects)"
    pct = r"(?:\s*\([0-9]+(?:[.][0-9]+)?%\))?"
    pair = re.search(_PRIMARY_EVENT + r" occurred in " + number + pct +
                     r" in the (?P<pooled>pooled )?" + re.escape(product) + r" (?:group|arm) and (?:in )?" + number + pct +
                     r" in the placebo (?:group|arm)\s*\($", prefix, re.I)
    if not pair:
        return None
    events, total, other_events, other_total = map(int, (pair[1],pair[2],pair[4],pair[5]))
    if not (0 <= events <= total and 0 <= other_events <= other_total and total and other_total):
        return None
    counts = {"candidate": {"arm": ("pooled "+product if pair["pooled"] else product), "events": events, "total": total},
              "comparator": {"arm": "placebo", "events": other_events, "total": other_total},
              "source_quote": pair.group(), "relative_effect_calculated_from_counts": False}
    followup = re.search(r"\b(?:over|during) a median of ([0-9]+(?:[.][0-9]+)?) (days|weeks|months|years)\s*,\s*(?:(?:the|a) )?$",
                         prefix[:pair.start()], re.I)
    if followup:
        counts["reported_follow_up"] = {"summary": "median", "value": float(followup[1]),
                                        "unit": followup[2].casefold(), "source_quote": followup.group()}
    if not followup:
        observed=re.fullmatch(r"\s*(?:a total of )?([0-9,]+) (?:patients|participants) were (treated|enrolled|followed) "
             r"\(median (?:observation|follow-up) time,\s*([0-9]+(?:[.][0-9]+)?) (days|weeks|months|years)\)[.]\s*",
             previous_sentence,re.I)
        if observed and int(observed[1].replace(",",""))==total+other_total:
            counts["reported_follow_up"]={"summary":"median","value":float(observed[3]),"unit":observed[4].casefold(),
                                          "source_quote":observed.group().strip()}
            counts["source_cohort"]={"status":observed[2].casefold(),"total":total+other_total,"source_quote":observed.group().strip()}
    return counts


def _ratios(paragraphs, product):
    accepted, held = [], []
    # A primary METHODS paragraph may establish that the current trial has a
    # comparison when RESULTS uses a short sentence. It never orients the HR.
    method_comparisons = [v for v in paragraphs
                          if re.search(r"methods|patients|participants", str(v.get("nlm_category") or v.get("label") or ""), re.I)
                          and _named_product(product, v["text"])
                          and re.search(r"\b(?:placebo|versus|compared|comparison)\b", v["text"], re.I)
                          and not re.search(r"\b(?:earlier|previous|prior)\s+(?:study|studies|trial|trials)\b", v["text"], re.I)]
    definitions = []
    for part in method_comparisons:
        for definition in re.finditer(_PRIMARY_ENDPOINT + r" was (?!assessed|measured|evaluated)((?:[^.!?]|(?<=\d)[.](?=\d)){10,450})(?=[.!?](?!\d)|$)",
                                     part["text"], re.I):
            definitions.append((part, definition))
    for paragraph in paragraphs:
        category = (paragraph.get("nlm_category") or paragraph.get("label") or "").casefold()
        if category and not re.search(r"^(results|findings)(?:\b|$)", category):
            continue
        text = paragraph["text"]
        for match in _RATIO.finditer(text):
            from publication_observations import factuality_problem, foreign_products, _sentence
            ratio_sentence=_sentence(text,*match.span())[2]
            problem=factuality_problem(ratio_sentence)
            if problem:
                held.append({'locator':paragraph['locator'],'reason':problem,'quote':match.group(),'span':list(match.span())})
                continue
            if re.search(r"\b(?:reduction|difference)\b", match["label"], re.I) or "%" in match["middle"]:
                held.append({"locator": paragraph["locator"], "reason": "ratio_scale_or_estimand_not_literal"})
                continue
            value = {k: float(match[k].replace("·", ".")) for k in ("estimate", "level", "low", "high")}
            if (not all(math.isfinite(v) for v in value.values()) or not 0 < value["level"] < 100
                    or not 0 < value["low"] <= value["estimate"] <= value["high"]):
                held.append({"locator": paragraph["locator"], "reason": "reported_ratio_interval_invalid"})
                continue
            # One local sentence plus its immediately preceding sentence can
            # bind product and comparison, but cannot establish orientation.
            boundary = text.rfind(". ", 0, match.start())
            start = boundary + 2 if boundary >= 0 else 0
            before_boundary = text.rfind(". ", 0, max(0, boundary))
            previous = before_boundary + 2 if before_boundary >= 0 else 0
            stop = text.find(". ", match.end())
            stop = len(text) if stop < 0 else stop + 1
            local = text[max(previous, match.start()-650):min(stop, match.end()+300)]
            before = text[max(start, match.start()-400):match.start()]
            endpoint = _endpoint(match["label"], before)
            definition_source = None
            # A primary endpoint may be defined in METHODS and referred to
            # explicitly by role in the result sentence. Never borrow the
            # definition for another endpoint or a secondary/subgroup analysis.
            if (not endpoint and len(definitions) == 1 and
                    re.search(_PRIMARY_EVENT + r" (?:occurred|was observed|was reported)\b", before, re.I) and
                    not re.search(r"\b(?:secondary|subgroup|post[ -]hoc)\b", before, re.I)):
                part, definition = definitions[0]
                endpoint = {"endpoint": definition.group(1).strip(), "source_quote": definition.group()}
                definition_source = {"locator": part["locator"], "span": list(definition.span()),
                                     "paragraph_sha256": digest(part["text"])}

            if re.search(r"\b(?:subgroups?|subpopulations?|interaction|post[- ]hoc)\b", local, re.I):
                held.append({"locator": paragraph["locator"], "reason": "subgroup_estimand_mapping_not_established",
                             "quote": match.group(), "comparison_context": local,
                             "span": [match.start(), match.end()]})
                continue
            if (not endpoint or not _named_product(product, local)
                    or (foreign_products(product, ratio_sentence) and not _named_product(product, ratio_sentence))
                    or re.search(r"\b(?:earlier|previous|prior|other)\s+(?:studies|trials|study|trial)\b", local, re.I)
                    or not (re.search(r"\b(?:versus|vs\.?|compared|comparison|placebo)\b", local, re.I) or method_comparisons)):
                held.append({"locator": paragraph["locator"], "reason": "endpoint_or_local_product_comparison_ambiguous",
                             "quote": match.group(), "span": [match.start(), match.end()]})
                continue
            counts = _primary_arm_counts(before, product, text[previous:start]) if definition_source else None
            metric = match["metric"].casefold()
            metric = "HR" if metric in {"hazard ratio", "hr"} else "OR" if metric in {"odds ratio", "or"} else "RR"
            row = {
                "kind": "contrast", "value": {
                    "measure": metric, "endpoint": endpoint["endpoint"],
                    "estimate": value["estimate"], "ci_low": value["low"], "ci_high": value["high"],
                    **({"source_reported_arm_counts": counts} if counts else {}),
                    "ci_pct": value["level"], "interval_valid": True, "orientation": "not_verified",
                    "benefit": None, "ci_method": "not_reported_by_adapter",
                    "comparison": {"source_reported": True, "orientation_verified": False,
                                   "independent_review": False},
                    "analysis_set": "source_reported_cohort; not inferred", "timeframe": None,
                },
                "extraction": {"locator": paragraph["locator"], "paragraph_sha256": digest(text),
                               "span": [match.start(), match.end()], "quote": match.group(),
                               "endpoint_quote": endpoint["source_quote"], "comparison_context": local,
                               **({"endpoint_definition_source": definition_source} if definition_source else {}),
                               "method": "literal_reported_ratio_and_CI/1", "independent_review": False}}
            if not re.search(r"\b(?:versus|vs\.?|compared|comparison|placebo)\b", local, re.I):
                row["extraction"]["comparison_methods"] = [
                    {"locator": v["locator"], "paragraph_sha256": digest(v["text"]), "quote": v["text"]}
                    for v in method_comparisons]
            row["observation_id"] = "publication-observation:" + digest(row)
            accepted.append(row)
    # Repeated identical abstract clauses are one source observation.
    seen, unique = set(), []
    for row in accepted:
        key = digest([row["value"], row["extraction"]["quote"]])
        if key not in seen:
            unique.append(row)
            seen.add(key)
    return unique, held


def _randomized_placebo_subject(products, paragraphs):
    """Disambiguate indexed title substances using the trial's literal assignment."""
    matches = []
    for part in paragraphs:
        if (part.get("nlm_category") or part.get("label") or "").casefold() != "methods":
            continue
        text = part["text"]
        for product in products:
            literal = re.escape(product).replace(r"\ ", r"\s+")
            assignment = (r"(?:^|(?<=[.!?])\s+)(?:we (?:randomly assigned|randomi[sz]ed) |"
                          r"(?:patients|participants|subjects) were (?:randomly assigned|randomi[sz]ed) )"
                          r"[^;.!?]{0,550}?\bto receive (?:either )?(?P<product>" + literal + r")"
                          r"(?:\s*\((?P<dose>[^()]{1,170})\))? or (?:matching )?placebo"
                          r"(?=\s*[,.;]|\s*$)")
            for match in re.finditer(assignment, text, re.I):
                if re.search(r"\b(?:prior|previously|previous|not|never|excluded|excluding|historical|another study)\b",
                             match.group(), re.I):
                    continue
                dose = (match['dose'] or '').casefold()
                dose_words = set(re.findall(r"[a-z]+", dose))
                if dose and (not re.search(r"\d", dose) or not dose_words <= {
                        "using","pharmacokinetic","guided","at","a","dose","doses","of","or","and",
                        "mg","mcg","g","kg","once","twice","daily","weekly","every","hours","per","day"}):
                    continue
                matches.append((product, {"quote": match["product"], "span": list(match.span("product")),
                    "locator": part["locator"], "assignment_quote": match.group().strip(),
                    "basis": "single_literal_randomized_placebo_assignment_in_labeled_methods"}))
    return matches[0] if len(matches) == 1 else (None, None)


def _source_subject(title, compiled, observation_policy):
    """Select one literal own primary subject; never prove alias equivalence."""
    products=(compiled.get("retrieval") or {}).get("products") or []
    if len(products)==1:
        selected=products[0]
        match=re.search(r"(?<!\w)"+re.escape(selected).replace(r"\ ",r"\s+")+r"(?!\w)",title,re.I)
        return (selected,match,None,None) if match else (None,None,None,"complete_named_molecule_not_explicit_in_primary_title")
    retrieval=compiled.get("retrieval") or {}
    if observation_policy!=OBSERVATION_POLICY or retrieval.get("product_logic")!="any" or not 2<=len(products)<=3:
        return None,None,None,"one_exact_named_molecule_and_indication_required"
    try:
        from integration_research import _identity_obligation_allows_disjunction
        allowed=_identity_obligation_allows_disjunction(compiled,retrieval)
    except ImportError:
        allowed=False
    if not allowed:
        return None,None,None,"identity_subject_disjunction_not_source_bound"
    matches=[(name,re.search(r"(?<!\w)"+re.escape(name).replace(r"\ ",r"\s+")+r"(?!\w)",title,re.I))
             for name in products]
    matches=[row for row in matches if row[1] is not None]
    if len(matches)!=1:
        return None,None,None,"primary_title_identity_subject_ambiguous_or_absent"
    name,match=matches[0]
    selection={"schema":"publication-source-subject/1","requested_products":list(products),
               "selected_source_name":name,"literal_title_name":match.group(),
               "title_span":[match.start(),match.end()],
               "basis":"one_literal_primary_title_subject_with_bound_identity_obligation",
               "identity_equivalence_established":False,"effect_transfer_allowed":False,
               "unresolved_identity_subjects":list(products),"compiled_scope_preserved":True}
    return name,match,selection,None


def _article(article, envelope, compiled, callback, observation_policy=OBSERVATION_POLICY):
    citation = article.find("MedlineCitation")
    pmid = citation.findtext("PMID", "").strip() if citation is not None else ""
    if not PMID.fullmatch(pmid) or pmid not in envelope["requested_pmids"]:
        return None, {"pmid": pmid, "reason": "unrequested_or_invalid_pmid"}
    native = citation.find("Article")
    if native is None:
        return None, {"pmid": pmid, "reason": "article_missing"}
    locator = 'PubmedArticle[MedlineCitation/PMID="' + pmid + '"]/MedlineCitation/Article'
    title = _text(native.find("ArticleTitle"))
    paragraphs = [{"locator": locator + "/Abstract/AbstractText[" + str(i+1) + "]",
                   "label": p.get("Label") or "", "nlm_category": p.get("NlmCategory") or "", "text": _text(p)}
                  for i, p in enumerate(native.findall("Abstract/AbstractText"))]
    abstract = "\n".join(p["text"] for p in paragraphs)
    if not title or not abstract or len(title)+len(abstract) > MAX_ABSTRACT:
        return None, {"pmid": pmid, "reason": "abstract_missing_or_oversize"}
    types = sorted({_text(n) for n in native.findall("PublicationTypeList/PublicationType")})
    notices = []
    for i, notice in enumerate(citation.findall("CommentsCorrectionsList/CommentsCorrections"), 1):
        relation = notice.get("RefType") or "unknown"
        notices.append({"relation": relation, "raw_relation": notice.get("RefType") or "", "pmid": _text(notice.find("PMID")) or None,
                        "reference_source": _text(notice.find("RefSource")),
                        "note": _text(notice.find("Note")),
                        "locator": locator.rsplit("/Article", 1)[0] + "/CommentsCorrectionsList/CommentsCorrections[" + str(i) + "]",
                        "source_snapshot_sha256": envelope["sha256"], "captured_at": envelope["captured_at"],
                        "content_status": "not_acquired", "clinical_implications": "not_assessed",
                        "historical_availability": "not_established",
                        "blocks_primary_admission": relation not in {"CommentIn", "CommentOn"}})
    # Preserve the qualified reader's projection from the same raw links.
    related = [{"reference_type": n["raw_relation"], "pmid": n["pmid"] or "",
                "source_ref": n["reference_source"], "note": n["note"], "locator": n["locator"]}
               for n in notices]
    # NLM RefType distinguishes a link to a comment from an erratum,
    # retraction, expression of concern or revision. Preserve every link;
    # ordinary CommentIn/CommentOn links are nonblocking; their content is unknown.
    if (not PRIMARY_TYPES.intersection(types) or EXCLUDED_TYPES.intersection(types)
            or re.search(r"\b(?:study protocol|trial protocol|systematic review|meta-analysis)\b", title, re.I)
            or any(n["blocks_primary_admission"] for n in notices)):
        held = {"pmid": pmid, "reason": "primary_uncorrected_trial_not_established", "publication_types": types}
        if notices:
            held["source_notices"] = notices
        held["blocking_related_notices"] = [row for row, notice in zip(related, notices) if notice["blocks_primary_admission"]]
        return None, held
    dates = []
    for n in [*native.findall("ArticleDate"), native.find("Journal/JournalIssue/PubDate")]:
        bounds = _date_bounds(n)
        if bounds:
            dates.append(bounds)
    if not dates:
        return None, {"pmid": pmid, "reason": "publication_date_unknown"}
    pub_lower, pub_upper = min(dates, key=lambda d: d[1])
    retrieval = compiled.get("retrieval") or {}
    start, end = retrieval.get("start"), retrieval.get("end")
    if not end or pub_upper > end or start and pub_lower < start:
        return None, {"pmid": pmid, "reason": "publication_date_outside_or_ambiguous",
                      "publication_date_bounds": [pub_lower, pub_upper]}
    products, conditions = retrieval.get("products") or [], retrieval.get("conditions") or []
    if set(retrieval.get("modalities") or []) & {"cell", "car_t", "car_nk", "til", "gene"}:
        return None, {"pmid": pmid, "reason": "molecular_publication_adapter_not_cell_identity"}
    # An exact-trial query can recover a single named drug directly from the
    # preserved article, without rewriting the requested indication or scope.
    wanted=set(retrieval.get("identifiers") or [])
    stated={v.upper() for v in NCT.findall(title+"\n"+abstract)}
    structured={n.text.upper() for bank in native.findall("DataBankList/DataBank")
                if bank.findtext("DataBankName","").lower()=="clinicaltrials.gov"
                for n in bank.findall("AccessionNumberList/AccessionNumber") if n.text and NCT.fullmatch(n.text)}
    exact_nct=len(wanted)==1 and all(isinstance(value,str) and NCT.fullmatch(value) for value in wanted)
    exact_randomized_proof = None
    if exact_nct:
        if stated and structured and stated!=structured:
            return None,{"pmid":pmid,"reason":"conflicting_article_trial_registrations"}
        if (stated or structured)!=wanted or len(stated|structured)!=1:
            return None,{"pmid":pmid,"reason":"article_registration_mismatch","article_ncts":sorted(stated|structured)}
        if not products:
            substances = {_text(n) for n in citation.findall("ChemicalList/Chemical/NameOfSubstance")}
            products = sorted(name for name in substances if name and _named_product(name, title))
            if len(products) > 1 and observation_policy == OBSERVATION_POLICY:
                randomized, exact_randomized_proof = _randomized_placebo_subject(products, paragraphs)
                if randomized:
                    products = [randomized]
    from trial_publication_lanes import pairs, match_trial, linked_alias
    paired=pairs(compiled)
    own_trial=[name for name in paired if match_trial(name,title,abstract)]
    paired_proof=None
    literal_pairs=pairs(compiled,literal_only=True)
    if len(own_trial)==1:
        supported=[]
        for candidate_name in paired[own_trial[0]]:
            if not literal_pairs and not _named_product(candidate_name,title):continue
            proof=linked_alias(candidate_name,paragraphs) or _product_proof(candidate_name,title,paragraphs,locator)
            if proof:supported.append((candidate_name,proof))
        if len(supported)==1:
            products=[supported[0][0]]
            paired_proof=supported[0][1]
    if len(conditions) > 1 or (len(products) != 1 and len(conditions) != 1):
        return None, {"pmid": pmid, "reason": "one_exact_named_molecule_and_indication_required"}
    subject_selection = None
    if len(products) == 1:
        product = products[0]
    else:
        product, _, subject_selection, subject_error = _source_subject(title, compiled, observation_policy)
        if subject_error:
            return None, {"pmid": pmid, "reason": subject_error}
    full = title + "\n" + abstract
    product_proof = paired_proof or _product_proof(product, title, paragraphs, locator)
    if not product_proof:
        return None, {"pmid": pmid, "reason": "complete_named_molecule_not_explicit_in_primary_title"}
    if conditions and not _matches("disease", conditions[0], full):
        return None, {"pmid": pmid, "reason": "indication_not_explicit"}
    observations, held_observations = _ratios(paragraphs, product)
    from publication_observations import extract_counts
    counts, held_counts = extract_counts(paragraphs, product=product, own_intervention_verified=True)
    observations.extend(counts)
    held_observations.extend(held_counts)
    # Phase information is primary publication metadata, not inferred from size.
    phases = sorted({PHASE_TYPES[t] for t in types if t in PHASE_TYPES})
    ncts=sorted(stated)
    if (paired_proof or retrieval.get("trial_names") or exact_nct) and structured:
        if ncts and set(ncts)!=structured:return None,{"pmid":pmid,"reason":"conflicting_article_trial_registrations"}
        ncts=sorted(structured)
    article_ids = {n.get("IdType"): _text(n) for n in article.findall("PubmedData/ArticleIdList/ArticleId")}
    revised = _date_bounds(citation.find("DateRevised"))
    record = {
        # Preserve the literal intervention name across normalization. A modern
        # search alias is not a chemical identity assertion or effect transfer.
        "event": "publication", "name": product_proof['quote'], "title": title, "kind": "molecule",
        "date": pub_upper, "date_basis": "primary_article_publication_date_upper_bound",
        "publication_date_bounds": [pub_lower, pub_upper], "phase": " / ".join(phases),
        "nct": "", "source_ncts": ncts, "countries": [], "geo_role": "study_sites_not_reported",
        "source": "PubMed", "url": "https://pubmed.ncbi.nlm.nih.gov/" + pmid + "/",
        "source_record_id": "PMID:" + pmid, "source_title": title,
        "source_abstract": abstract, "source_abstract_sections": deepcopy(paragraphs),
        "source_text": full, "source_conditions": list(conditions),
        "source_condition_basis": "exact_source_text_match_not_structured_registry_diagnosis",
        "conditions": list(conditions), "source_publication_types": types,
        "source_related_notices": related,
        "related_notice_policy": "CommentIn/CommentOn are commentary only; corrective/retraction/unknown links held",
        "source_publication_date": pub_upper, "source_has_results": bool(observations)
            or any((p["nlm_category"] or p["label"]).casefold() in {"results", "findings"} for p in paragraphs),
        "source_snapshot_sha256": envelope["sha256"],
        "source_snapshot_hash_kind": "original_http_response_bytes",
        "source_version": pub_upper, "source_available_at": pub_upper,
        "source_version_basis": "article_publication_date; not PubMed_record_revision_or_historical_HTTP_version",
        "source_locator": locator, "captured_at": envelope["captured_at"],
        "historical_snapshot": False, "record_revision_date_bounds": list(revised) if revised else None,
        "product_names": [product_proof["quote"]], "interventions": [product_proof["quote"]],
        "source_interventions": [product_proof["quote"]], "source_is_primary": True,
        "source_product_name_evidence": product_proof,
    }
    if exact_randomized_proof:
        record["source_randomized_assignment_evidence"] = exact_randomized_proof
    # The article itself must pair its trial name with its own registration.
    # An external registry lookup changes only which articles are read.
    registration = []
    for name in retrieval.get("trial_names") or []:
        pattern = r"(?:^|[;(]\s*)"+re.escape(name)+r"\s+ClinicalTrials[.]gov (?:number|identifier|registration)(?:\s*[:,]\s*|\s+)(NCT[0-9]{8})\b"
        for part in paragraphs:
            for found in re.finditer(pattern, part["text"], re.I):
                registration.append(dict(name=name,nct=found[1].upper(),quote=found.group(),
                                         locator=part["locator"],span=list(found.span())))
    if len({(v["name"],v["nct"]) for v in registration})==1 and set(ncts)=={registration[0]["nct"]}:
        record["source_acronym"]=registration[0]["name"]
        record["source_registration_evidence"]=registration
    # Store the literal assigned dose, when present in this trial's METHODS.
    # It is used only for matching the explicit intervention-dose predicate.
    assigned=[]
    for part in paragraphs:
        if (part["nlm_category"] or part["label"]).casefold()!="methods":continue
        pattern=(r"\b(?:randomly assigned|randomized|randomised)\b[^.;!?]{0,190}?\bto receive\s+"
                 r"(?:[a-z-]+\s+){0,4}?"+re.escape(product)+r"(?:\s+at a dose of\s+|\s*\()"
                 r"([0-9]+(?:[.,][0-9]+)?)\s*(mg|mcg|g)(?=\s|\))")
        for found in re.finditer(pattern,part["text"],re.I):
            if re.search(r"\b(?:prior|previous|other trial|not|never)\b",found.group(),re.I):continue
            assigned.append(dict(name=product+" "+found[1]+" "+found[2],source_quote=found.group(),
                                 locator=part["locator"],span=list(found.span())))
    if len(assigned)==1:record["source_intervention_records"]=assigned
    if paired_proof and len(ncts)==1:
        record["source_intervention_records"]=assigned or [dict(name=product,locator=paired_proof["locator"])]
        record["source_paired_trial"]=own_trial[0]
    if notices:
        record["source_notices"] = deepcopy(notices)
    if subject_selection is not None:
        record["source_subject_selection"] = deepcopy(subject_selection)
    verdict = callback(deepcopy(record), deepcopy(compiled))
    if (not isinstance(verdict, dict) or verdict.get("passed") is not True
            or verdict.get("status") != "verified"
            or verdict.get("interpretation_hash") != compiled.get("interpretation_hash")):
        return None, {"pmid": pmid, "reason": "explicit_scope_not_verified", "record": record, "verdict": verdict}
    descriptive = None
    if observation_policy == OBSERVATION_POLICY:
        from publication_reported_observations import extract_reported_observations
        comparators = [r["canonical"] for r in (compiled.get("analysis") or {}).get("asset_roles", [])
                       if r.get("role") == "comparator" and r.get("canonical")]
        descriptive = extract_reported_observations(paragraphs, product, comparators,
                                                    scope_verification=verdict)
        observations.extend(descriptive["observations"])
        held_observations.extend(descriptive["held"])
        if descriptive["attribution"]["scope"] == "regimen":
            # A source-supported added-component comparison remains a regimen
            # result; neither the ratio nor prose establishes monotherapy.
            for observation in observations:
                if observation.get("scope", "candidate") == "candidate":
                    observation["scope"] = "regimen"
                    observation["observation_id"] = digest({k:v for k,v in observation.items()
                                                            if k != "observation_id"})
    population = {"source_title": title, "source_abstract": abstract,
                  "requested_indication": conditions[0] if conditions else None,
                  "indication_scope": "explicit_single_indication" if conditions else "unspecified; source cohorts remain separate",
                  "requested_qualifiers": deepcopy(retrieval.get("clinical_qualifiers") or []),
                  "transportability": "not_established"}
    result = {"pmid": pmid, "doi": article_ids.get("doi"), "pmcid": article_ids.get("pmc"),
              "record": record, "population": population, "observations": observations,
              "held_observations": held_observations, "scope_verification": verdict,
              "snapshot_sha256": envelope["sha256"],
              "limitations": ["Current bibliographic XML is a replayable representation of a dated publication; "
                             "the bytes are not asserted to be the historical web version.",
                             "Reported contrast orientation, risk of bias, study independence and clinical benefit "
                             "have not been independently established.",
                             "Only explicit same-clause participant counts are used; rounded percentages never create denominators. "
                             "No IPD, NNT, causal estimate or forecast is inferred."]}
    if notices:
        result["limitations"].append("Linked bibliographic comments remain unreviewed; current link metadata does not establish their historical availability or validate the original findings.")
    if descriptive is not None:
        result["descriptive_analysis"] = deepcopy(descriptive["analysis_status"])
        result["reported_projection_receipt"] = deepcopy(descriptive["execution_receipt"])
        result["source_arm_attribution"] = deepcopy(descriptive["attribution"])
    result["article_sha256"] = digest(result)
    record["publication_article_sha256"] = result["article_sha256"]
    record["semantic_scope"] = deepcopy(verdict)
    record["event_id"] = "publication:" + digest([pmid, result["article_sha256"], compiled["interpretation_hash"]])
    return result, None


def extract_publications(snapshots, compiled, *, scope_verifier=None, observation_policy=OBSERVATION_POLICY, required_nct=None):
    if (not isinstance(compiled, dict) or compiled.get("status") != "admitted"
            or not compiled.get("interpretation_hash")):
        raise ValueError("publication_query_not_admitted")
    if not isinstance(snapshots, list) or len(snapshots) > MAX_SNAPSHOTS:
        raise ValueError("publication_snapshot_budget")
    if required_nct is not None and (not isinstance(required_nct,str) or not NCT.fullmatch(required_nct)
            or len((compiled.get("retrieval") or {}).get("trial_names") or [])!=1):
        raise ValueError("publication_registry_locator_invalid")
    observation_policy = _observation_policy(observation_policy)
    callback = _verifier(scope_verifier)
    accepted, held, seen = [], [], set()
    for envelope in snapshots:
        _checkpoint()
        body = _load(envelope)
        root = ET.fromstring(body)
        if root.tag != "PubmedArticleSet":
            raise ValueError("publication_xml_root")
        articles = root.findall("PubmedArticle")
        if len(articles) > MAX_PMIDS or len(list(root)) != len(articles):
            raise ValueError("publication_article_budget_or_type")
        returned = []
        for article in articles:
            pmid = article.findtext("MedlineCitation/PMID", "").strip()
            if "read_pmids" in envelope and pmid not in envelope["read_pmids"]:
                continue
            row, rejection = _article(article, envelope, compiled, callback, observation_policy)
            returned.append(pmid)
            if pmid in seen:
                held.append({"pmid": pmid, "reason": "duplicate_source_identity"})
                continue
            seen.add(pmid)
            if row and required_nct and row["record"].get("source_ncts")!=[required_nct]:
                held.append(dict(pmid=pmid,reason="article_registration_mismatch",required_nct=required_nct,
                                 article_ncts=row["record"].get("source_ncts") or []))
                continue
            if row:
                accepted.append(row)
            else:
                held.append(rejection)
        for missing in set(envelope.get("read_pmids", envelope["requested_pmids"])) - set(returned):
            held.append({"pmid": missing, "reason": "requested_article_not_returned"})
    events = [deepcopy(row["record"]) for row in accepted]
    return {"schema": SCHEMA, "interpretation_hash": compiled["interpretation_hash"],
            "observation_policy": observation_policy, **({"required_nct":required_nct} if required_nct else {}),
            "events": events, "accepted": accepted, "held": held,
            "receipt": {"schema": "primary-publication-admission/1", "source_parser_invoked": True,
                        "snapshot_count": len(snapshots), "snapshot_sha256": [s["sha256"] for s in snapshots],
                        "accepted_articles": len(accepted), "held_articles": len(held),
                        "reported_ratio_observations": sum(o["kind"] == "contrast" for a in accepted for o in a["observations"]),
                        "explicit_count_observations": sum(o["kind"] == "endpoint_proportion" for a in accepted for o in a["observations"]),
                        "source_reported_descriptive_observations": sum(o["kind"] != "contrast" for a in accepted for o in a["observations"]),
                        "descriptive_projection_receipts": [deepcopy(a["reported_projection_receipt"]) for a in accepted if a.get("reported_projection_receipt")],
                        "held_observations": sum(len(a["held_observations"]) for a in accepted),
                        "clinical_effect_estimated": False, "model_calls": 0,
                        "methods_sha256": digest(parser_manifest(observation_policy)),
                        "parser_manifest": parser_manifest(observation_policy)}}


def _paired_mean_durations(sections, counts, product):
    """Read the two distinct means beside this trial's own reported primary contrast."""
    event_quote = counts.get("source_quote")
    if not event_quote or not product:
        return None
    amount = r"([0-9]+(?:[.][0-9]+)?)(?:\s*±\s*[0-9]+(?:[.][0-9]+)?)?\s+(days|weeks|months|years)"
    pattern = (r"(?:^|[.]\s+)The mean(?:\s+\(±SD\))? duration of exposure to "
               + re.escape(product) + r" or placebo was " + amount
               + r",\s*and the mean duration of follow-up was " + amount + r"[.]\s*(?:a\s+|the\s+)?$")
    for section in sections:
        if (section.get("nlm_category") or section.get("label") or "").casefold() != "results":
            continue
        text = section.get("text", "")
        if text.count(event_quote) != 1:
            continue
        match = re.search(pattern, text.partition(event_quote)[0], re.I)
        if match:
            return match.groups()
    return None


def _reported_hazard_reduction(source, observation):
    """Explain a reported primary HR only when the article establishes its direction."""
    value = observation["value"]
    counts = value.get("source_reported_arm_counts") or {}
    active = counts.get("candidate") or {}
    control = counts.get("comparator") or {}
    arm = active.get("arm") or ""
    if (value["measure"] != "HR" or not 0 < value["ci_low"] <= value["estimate"] <= value["ci_high"] < 1
            or not arm or arm.casefold() != source["name"].casefold() or control.get("arm") != "placebo"):
        return ""
    endpoint = re.fullmatch(r"a composite of (.+?) in a time-to-first-event analysis", value["endpoint"], re.I)
    if not endpoint or not (observation.get("extraction") or {}).get("endpoint_definition_source"):
        return ""
    sections = source.get("source_abstract_sections") or []
    # Match the saved observation back to its primary result and methods. This also
    # verifies its literal counts, their order, the interval and its source spans.
    if observation not in _ratios(sections, arm)[0]:
        return ""
    # The local parenthesis must contain the unqualified HR for the two arms.
    # Qualifiers can reverse the ratio, refer to a subgroup or change the estimand.
    quote = observation["extraction"]["quote"]
    if not re.match(r"^(?:hazard ratio|HR)\s*[,=:]?\s*[0-9.]", quote, re.I):
        return ""
    by_role = {}
    for part in sections:
        role = (part.get("nlm_category") or part.get("label") or "").casefold()
        by_role.setdefault(role, []).append(part.get("text", ""))
    if any(len(by_role.get(role, [])) != 1 for role in ("methods", "results", "conclusions")):
        return ""
    result = by_role["results"][0]
    assignment = (rf"\b{active['total']} were assigned to receive {re.escape(arm)} and "
                  rf"{control['total']} to receive placebo[.]")
    if (counts["source_quote"] + quote not in result
            or not re.search(assignment, result.partition(counts["source_quote"])[0], re.I)
            or active["events"] * control["total"] >= control["events"] * active["total"]):
        return ""
    conclusion = by_role["conclusions"][0].split(". ", 1)[0].rstrip(".")
    if re.search(r"\b(?:subgroups?|post.hoc|only|prior|previous|earlier|secondary|exploratory)\b",
                 conclusion, re.I):
        return ""
    population = r"(?:In (?:patients|participants) with (?P<cohort>[\w -]{2,220}),\s*)?"
    treatment = r"(?:(?:weekly|daily|subcutaneous|oral|intravenous) )*"
    dose = r"(?: at a dose of [0-9]+(?:[.][0-9]+)? (?:mg|g|mcg))?"
    followup = r"(?: at a (?:mean|median) follow-up of [0-9]+(?:[.][0-9]+)? (?:days|weeks|months|years))?"
    explicit = (population + treatment + re.escape(arm) + dose
                + r" was superior to placebo in reducing the incidence of " + re.escape(endpoint[1]) + followup)
    authors = re.fullmatch(explicit, conclusion, re.I)
    if not authors:
        return ""
    if authors["cohort"]:
        methods = re.sub(r"\b(?:no history of|the absence of)\b", "without", by_role["methods"][0].casefold())
        trial_context = methods + " " + source.get("source_title", "").casefold() + " " + " ".join(
            part for part in by_role.get("background", []) if "whether" in part.casefold()).casefold()
        for condition in re.split(r"\s+(?:and|but)\s+", authors["cohort"].casefold()):
            # Preserve explicitly excluded populations, including diabetes in
            # a prevention trial. A new diagnosis or subgroup cannot orient the primary HR.
            if condition.startswith("without "):
                if condition not in methods:
                    return ""
            elif (condition not in trial_context and condition.replace(" or ", " and ") not in trial_context
                  or ("without " + condition) in methods):
                return ""
    percent = f"{100 * (1 - value['estimate']):.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return ("В группе исследуемого препарата интенсивность возникновения первого события составной конечной точки "
            f"была примерно на {percent}% ниже, чем в группе плацебо.")


def reported_primary_summary(record):
    """Summarize source-reported, scope-admitted contrasts from this query only."""
    data=record.get('publication_evidence') or {}
    scope=record.get('semantic_query') or {}
    if scope.get('status')!='admitted' or not data.get('interpretation_hash') or data['interpretation_hash']!=scope.get('interpretation_hash'):
        return ''
    admitted={r.get('event_id'):r for r in record.get('items',[]) if r.get('event')=='publication'}
    summaries=[]
    def number(value):
        return str(value).replace('.',',')
    for article in data.get('accepted',[]):
        source=article['record']
        if source.get('event_id') not in admitted or not article.get('scope_verification',{}).get('passed'):
            continue
        for observation in article.get('observations',[]):
            v=observation.get('value') or {}
            if observation.get('kind')!='contrast' or not v.get('interval_valid') or not v.get('endpoint'):
                continue
            if any(v.get(k) is None for k in ('estimate','ci_low','ci_high','ci_pct','measure')):
                continue
            level=float(v['ci_pct'])
            ncts=source.get('source_ncts') or []
            reference=(ncts[0]+', ') if len(ncts)==1 else ''
            text=(f"{source['name']} ({reference}PMID {article['pmid']}). Исход в публикации — {v['endpoint']}. "
                  f"{v['measure']} {number(v['estimate'])}, {number(f'{level:g}')}% ДИ {number(v['ci_low'])}–{number(v['ci_high'])}.")
            counts=v.get('source_reported_arm_counts') or {}
            if counts.get('candidate') and counts.get('comparator'):
                arms=[counts[k] for k in ('candidate','comparator')]
                text+=' События по группам: '+', '.join(f"{arm['arm']} {arm['events']}/{arm['total']}" for arm in arms)+'.'
                follow=counts.get('reported_follow_up') or {}
                units={'months':'мес.','weeks':'нед.','years':'г.','days':'дн.'}
                if follow.get('unit') in units and follow.get('summary')=='median':
                    text+=f" Медиана наблюдения {number(follow['value'])} {units[follow['unit']]}"
            durations = _paired_mean_durations(source.get("source_abstract_sections") or [], counts, source["name"])
            if durations:
                exposure, exposure_unit, observation_time, observation_unit = durations
                units = {"months": "мес.", "weeks": "нед.", "years": "г.", "days": "дн."}
                text += (f" Средняя длительность наблюдения — {number(observation_time)} {units[observation_unit.lower()]} "
                         f"Средняя длительность лечения — {number(exposure)} {units[exposure_unit.lower()]}")
            direction = _reported_hazard_reduction(source, observation)
            if direction:
                text += " " + direction
            elif (v.get('comparison') or {}).get('orientation_verified') is not True:
                text+=' Направление сравнения требует отдельной проверки.'
            target=scope.get("retrieval") or {}
            single_trial=len(target.get("trial_names") or target.get("identifiers") or [])==1
            if single_trial and (observation.get("extraction") or {}).get("endpoint_definition_source"):
                for section in source.get("source_abstract_sections") or []:
                    if (section.get("nlm_category") or section.get("label") or "").casefold()!="methods":continue
                    found=re.search(r"\b(?:we enrolled|we randomly assigned)\s+(.{5,550}?)(?=\.\s|[.]$|$)",
                                    section["text"],re.I)
                    if not found:continue
                    text+=" Критерии набора в оригинале — «"+found[0]+"»."
                    if "to receive" not in found[0].casefold():
                        for sentence in re.split(r"(?<=[.])\s+(?=[A-Z])",section["text"]):
                            if (re.search(r"\bwere randomly assigned\b",sentence,re.I) and
                                    "to receive" in sentence.casefold() and _named_product(source["name"],sentence)):
                                text+=" Назначение по протоколу — «"+sentence.rstrip(".")+"»."
                                break
                    if any(v.get("kind")=="evidence_gaps" and re.search(r"распростран|перенос|generaliz|transportab",v.get("text",""),re.I)
                           for v in (scope.get("analysis") or {}).get("obligations") or []):
                        text+=" Прямой перенос оценки на популяцию за пределами критериев набора в этой публикации не установлен."
                    break
            summaries.append(text)
            if len(summaries)>=2:
                return ' '.join(summaries)
    return ' '.join(summaries)


def prioritize_candidate_pmids(candidates, compiled, trial_enrollment=None, enrollment_by_nct=None):
    """Prioritize bounded acquisition from found titles; never admit evidence.

    Hash ordering is a stable storage order, not relevance. All unselected PMIDs
    remain deferred. Exact source words change acquisition priority only; full
    dates, source identity, METHODS/cohort and numeric gates run after XML load.
    """
    from semantic_predicates import PATTERNS, _negative
    retrieval = compiled.get("retrieval") or {}
    products, conditions = retrieval.get("products") or [], retrieval.get("conditions") or []
    qualifiers = retrieval.get("clinical_qualifiers") or []
    from trial_publication_lanes import pairs, reading_rank
    paired=pairs(compiled)
    protocol_products = set()
    enrollments = set()
    wanted_ids = set((compiled.get("retrieval") or {}).get("identifiers") or [])
    for trial in candidates:
        if len(wanted_ids) != 1 or trial.get("record_type") != "trial" or trial.get("identifier_conflicts"):
            continue
        if set((trial.get("identifiers") or {}).get("nct", [])) != wanted_ids:
            continue
        for provenance in trial.get("provenance") or []:
            if provenance.get("source") != "ctgov" or provenance.get("source_id") not in wanted_ids:
                continue
            metadata = provenance.get("metadata") or {}
            enrollment = metadata.get("enrollment") or {}
            if enrollment.get("type") == "ACTUAL" and type(enrollment.get("count")) is int and enrollment["count"] > 0:
                enrollments.add(enrollment["count"])
            experimental = {a.get("label") for a in metadata.get("arms", []) if a.get("type") == "EXPERIMENTAL"}
            for substance in metadata.get("interventions") or []:
                assignments = set(substance.get("armGroupLabels") or [])
                if (substance.get("type") in {"DRUG", "BIOLOGICAL"} and substance.get("name")
                        and assignments and assignments <= experimental):
                    protocol_products.add(substance["name"])
    trial_enrollment = next(iter(enrollments)) if len(enrollments) == 1 else trial_enrollment
    ranked, conflicts = {}, []
    for candidate in candidates:
        if not isinstance(candidate, dict) or candidate.get("record_type") != "publication":
            continue
        if candidate.get("identifier_conflicts"):
            conflicts.append(candidate.get("candidate_id"))
            continue
        title = candidate.get("title") if isinstance(candidate.get("title"), str) else ""
        product_hits = [p for p in products if _matches("product", p, title)]
        condition_hits = [c for c in conditions if _matches("disease", c, title)]
        matched, opposed = [], []
        for qualifier in qualifiers:
            key = (qualifier.get("kind"), qualifier.get("value"))
            pattern = PATTERNS.get(key)
            if pattern is None:
                continue
            hits = list(pattern.finditer(title))
            if not hits:
                continue
            positive = any(not _negative(title, hit.start(), hit.end()) for hit in hits)
            negative = any(_negative(title, hit.start(), hit.end()) for hit in hits)
            wanted = qualifier.get("polarity") != "exclude"
            detail = {"kind": key[0], "value": key[1], "polarity": qualifier.get("polarity")}
            if (wanted and positive and not negative) or (not wanted and negative and not positive):
                matched.append(detail)
            else:
                opposed.append(detail)
        hint=trial_enrollment
        if paired and enrollment_by_nct:
            linked=[enrollment_by_nct[n] for n in (candidate.get("identifiers") or {}).get("nct",[]) if n in enrollment_by_nct]
            if len(linked)==1:hint=linked[0]
        primary_rank, reading_hint = _reading_priority(candidate, compiled, protocol_products, hint,
                                                      restrict_to_title=bool(paired))
        # Keep explicit polarity ahead of bibliographic ranking hints. A hint
        # only chooses which raw XML to read; it never admits evidence.
        rank = (int(bool(products) and len(product_hits) == len(products)), len(product_hits),
                -len(opposed), *primary_rank[:5], len(condition_hits), len(matched))
        if paired:rank=(*reading_rank(candidate,paired),*rank)
        for namespace, values in (candidate.get("identifiers") or {}).items():
            if namespace.casefold() != "pmid" or not isinstance(values, list):
                continue
            for pmid in values:
                if not isinstance(pmid, str) or not PMID.fullmatch(pmid):
                    continue
                row = {"pmid": pmid, "candidate_id": candidate.get("candidate_id"),
                       "source_title": title, "source_title_sha256": digest(title),
                       "rank": list(rank), "reading_hint": deepcopy(reading_hint), "basis": {"products_in_title": product_hits,
                           "conditions_in_title": condition_hits,
                           "qualifiers_in_title": matched, "opposed_title_qualifiers": opposed},
                       "source_fields": ["retrieval_evidence.candidates[].title"],
                       "candidate_provenance_sha256": digest(candidate.get("provenance") or []),
                       "admission": "not established; source XML and complete scope still required"}
                prior = ranked.get(pmid)
                if prior is None or tuple(row["rank"]) > tuple(prior["rank"]):
                    ranked[pmid] = row
    ordered = sorted(ranked.values(), key=lambda row: (tuple(-v for v in row["rank"]), row["pmid"]))
    return {"pmids": [row["pmid"] for row in ordered], "ranked": ordered,
            "conflicting_candidates": conflicts, "selection_method": "explicit-query-title-priority/1",
            "selection_is_admission": False, "interpretation_hash": compiled.get("interpretation_hash")}


def _reading_priority(candidate, compiled, protocol_products=(), trial_enrollment=None, restrict_to_title=False):
    """Discovery metadata orders bounded source reading; it never admits a claim."""
    retrieval = compiled.get("retrieval") or {}
    title = candidate.get("title") or ""
    abstract = candidate.get("abstract") or ""
    text = title + "\n" + (abstract if isinstance(abstract, str) else "")
    provenance = candidate.get("provenance") or []
    if isinstance(provenance, dict):
        provenance = [provenance]
    types = {t for row in provenance if isinstance(row, dict)
             for t in (row.get("metadata") or {}).get("publication_types", []) if isinstance(t, str)}
    products = retrieval.get("products") or []
    names_for_ordering = products or protocol_products
    exact_product = bool(names_for_ordering) and all(re.search(r"(?<!\w)" + re.escape(v).replace(r"\ ", r"\s+") + r"(?!\w)", title, re.I) for v in names_for_ordering)
    if restrict_to_title:exact_product=any(_named_product(v,title) for v in names_for_ordering)
    primary_hint = bool(PRIMARY_TYPES.intersection(types))
    indication_hint = any(_matches("disease", v, text) for v in retrieval.get("conditions") or [])
    from semantic_predicates import PATTERNS
    qualifier_hints = []
    for qualifier in retrieval.get("clinical_qualifiers") or []:
        pattern = PATTERNS.get((qualifier.get("kind"), qualifier.get("value")))
        if qualifier.get("polarity", "include") == "include" and pattern and pattern.search(text):
            qualifier_hints.append([qualifier["kind"], qualifier["value"]])
    # Exact title and primary-type hints identify material the adapter can
    # actually verify. Source metadata, including negative notices, is intact.
    # Secondary analyses can also carry the trial's RCT publication type.
    secondary = re.search(r"\b(?:post[ -]hoc|subgroup|secondary analysis|study design|rationale|protocol|systematic review|meta-analysis)\b", title, re.I)
    reports_primary = bool(re.search(_PRIMARY_ENDPOINT, abstract if isinstance(abstract, str) else "", re.I))
    enrollment_match = False
    if trial_enrollment:
        for match in re.finditer(r"\b(?:randomly assigned|randomi[sz]ed|randomly allocated) (?:a total of )?([0-9][0-9,]*) (?:patients|participants|adults)\b", text, re.I):
            enrollment_match |= int(match.group(1).replace(",", "")) == trial_enrollment
        enrolled = re.search(r"\b(?:a total of )?([0-9][0-9,]*) (?:patients|participants|adults) were (?:enrolled|randomi[sz]ed)\b",text,re.I)
        enrollment_match |= bool(enrolled and int(enrolled[1].replace(",",""))==trial_enrollment)
    # In an ID-only request the first-pass registry row can be unavailable.
    # An explicitly defined own primary outcome, random assignment and a result
    # referring to that outcome prioritize the full report without equating
    # registry enrollment with the analyzed or treated population.
    exact_ids=set(retrieval.get("identifiers") or [])
    own_abstract=(len(exact_ids)==1 and set(NCT.findall(text.upper()))==exact_ids and primary_hint
                  and not secondary and
                  re.search(r"\bwe randomly (?:assigned|allocated)\b",abstract or "",re.I) and
                  re.search(_PRIMARY_ENDPOINT + r" was\b",abstract or "",re.I) and
                  re.search(_PRIMARY_EVENT + r" occurred in\b",abstract or "",re.I))
    priority = (int(bool(own_abstract) or exact_product and primary_hint and enrollment_match and reports_primary and not secondary),
                int(exact_product and primary_hint and reports_primary and not secondary),
                int(exact_product and primary_hint), int(exact_product), int(primary_hint),
                int(indication_hint), len(qualifier_hints))
    return priority, {"candidate_id": candidate.get("candidate_id"), "title": title,
                      "priority": list(priority), "primary_type_hint": primary_hint,
                      "matches_actual_randomized_enrollment_hint": enrollment_match,
                      "publication_types": sorted(types), "exact_product_title_hint": exact_product,
                      "indication_hint": indication_hint, "qualifier_hints": qualifier_hints,
                      "admission_evidence": False}


def _archived_publication(ids, trial, discarded, limit=MAX_PMIDS):
    """Select one original response from the site's pre-indexed public-source archive."""
    plan = os.environ.get("RADAR_PLAN")
    if not plan:
        return None
    archive = Path(plan) / "public-pubmed"
    try:
        index = json.loads((archive / "index.json").read_bytes())
        trial_ids = index.get("registrations", {}).get(trial, []) if trial else []
        wanted = list(dict.fromkeys([*ids, *trial_ids]))[:MAX_PMIDS]
        for pmid in wanted:
            if not PMID.fullmatch(pmid) or pmid in discarded:
                continue
            for sha in index["pmids"].get(pmid, []):
                if not re.fullmatch(r"[a-f0-9]{64}", sha):
                    continue
                path = archive / (sha + ".json")
                if path.stat().st_size > 2 * MAX_BYTES:
                    continue
                envelope = json.loads(path.read_bytes())
                raw = _load(envelope)
                if envelope["sha256"] != sha:
                    continue
                selected = []
                for article in ET.fromstring(raw).findall("PubmedArticle"):
                    ident = article.findtext("MedlineCitation/PMID", "").strip()
                    if ident not in wanted or ident in discarded or ident not in envelope["requested_pmids"]:
                        continue
                    if ident not in ids:
                        cited = set(NCT.findall(_text(article.find("MedlineCitation/Article/Abstract")).upper()))
                        indexed = {item.text for b in article.findall(".//DataBank") if b.findtext("DataBankName", "").lower()=="clinicaltrials.gov"
                                   for item in b.findall("AccessionNumberList/AccessionNumber") if item.text}
                        if not trial or (cited | indexed) != {trial}:
                            continue
                    selected.append(ident)
                if pmid in selected:
                    selected = [pmid] + [value for value in selected if value != pmid]
                    return dict(envelope, read_pmids=selected[:limit])
    except (OSError, KeyError, TypeError, ValueError, ET.ParseError):
        return None
    return None


def enrich_query_record(record, *, scope_verifier=None, cancelled=None, acquire=None, network=None):
    """Normal-query hook after retrieval: acquire only explicitly found PMIDs."""
    out = deepcopy(record)
    compiled = out.get("semantic_query") or {}
    if compiled.get("status") != "admitted":
        return out
    previous = out.get("publication_evidence") or {}
    previous_ids = {row.get("event_id") for row in previous.get("events", []) if row.get("event_id")}
    replaced = [deepcopy(row) for row in out.get("items", []) if row.get("event_id") in previous_ids]
    if previous_ids:
        out["items"] = [row for row in out.get("items", []) if row.get("event_id") not in previous_ids]
        out["event_ledger"] = [row for row in out.get("event_ledger", []) if row.get("event_id") not in previous_ids]
        out["prior_publication_context"] = {"context_only": True, "not_current_query_evidence": True,
                                            "events": replaced, "evidence": deepcopy(previous)}
    enrollment_hints={row["enrollment"] for projection in (out.get("integration_research") or {}).get("source_query_projections") or []
                      if projection.get("schema")=="trial-literature-locator/1"
                      for row in projection.get("trial_locators") or []}
    selection = prioritize_candidate_pmids(
        (out.get("retrieval_evidence") or {}).get("candidates", []), compiled,
        next(iter(enrollment_hints)) if len(enrollment_hints)==1 else None,
        {row["nct"]:row["enrollment"] for projection in (out.get("integration_research") or {}).get("source_query_projections") or []
         if projection.get("schema")=="trial-literature-locator/1" for row in projection.get("trial_locators") or []})
    found, conflicts = selection["pmids"], selection["conflicting_candidates"]
    from trial_publication_lanes import primary_report, registry_lanes
    lanes = registry_lanes(out) if any(o.get("kind") == "primary_sources"
                                      for o in (compiled.get("analysis") or {}).get("obligations", [])) else {}
    reserve = min(4, sum(1 for lane in lanes.values() if lane.get("randomized") and lane.get("references")))
    maximum = min(MAX_PMIDS - reserve, 4 if out.get("speed") == "fast" else MAX_PMIDS)
    # Canonical ordering combines both parents' hints and is stable by PMID;
    # every unselected discovered PMID remains explicitly deferred.
    ordered = list(found)
    from trial_publication_lanes import reserved_registry_read
    registry_read = reserved_registry_read(out, ordered)
    if registry_read:
        pmid = registry_read["pmid"]
        ordered = [pmid] + [value for value in ordered if value != pmid]
    selected, deferred = ordered[:maximum], ordered[maximum:]
    receipt = {"schema": "primary-publication-acquisition/1", "selected_pmids": selected,
               "deferred_pmids": deferred, "conflicting_candidates": conflicts, "network_requests": 0,
               "status": "inapplicable" if not selected else "pending", "cache_hit": False,
               "model_calls": 0, "discovery": "existing_retrieval_pmid_identifiers_only",
               "selection": selection,
               "selection_method": "primary_source_reading_priority/1",
               "combined_priority_policy": "explicit-title-polarity-and-primary-type/1",
               "reading_priority": [dict(pmid=row["pmid"], combined_rank=row["rank"], **row["reading_hint"])
                                    for row in selection["ranked"]],
               "deferred_status": "not_acquired_under_current_budget; evidence_unknown",
               "all_discovered_pmids_selected": not deferred}
    if registry_read:
        receipt["reserved_registry_read"] = registry_read
    snapshots = []
    live = os.environ.get("RADAR_RESEARCH_NETWORK", "1") == "1" if network is None else bool(network)

    def fetch_batch(pmids, details):
        _checkpoint(cancelled)
        if acquire is None and not live:
            details.update(status="blocked", reason="publication_acquisition_network_disabled")
            return None
        before = getattr(_FETCH_ACTIVITY, "calls", 0)
        try:
            if acquire is not None:
                details.update(network_requests=1, acquisition="caller_supplied_transport")
                envelope = snapshot(acquire(tuple(pmids)), tuple(pmids))
            else:
                root_scope = str(Path(os.environ["RADAR_DATA"]).resolve()) if os.environ.get("RADAR_DATA") else "default"
                envelope = deepcopy(_fetch(root_scope, tuple(pmids), int(time.time() // 900)))
                details.update(cache_hit=getattr(_FETCH_ACTIVITY, "calls", 0) == before, acquisition="bounded_ncbi_efetch")
            details["status"] = "acquired"
            return envelope
        except (OSError, HTTPException, ValueError, TypeError) as error:
            details.update(status="unavailable", reason=type(error).__name__ + ": " + str(error))
            return None
        finally:
            if acquire is None:
                details["network_requests"] = getattr(_FETCH_ACTIVITY, "calls", 0) - before

    if selected:
        envelope = fetch_batch(selected, receipt)
        if envelope is not None:
            snapshots.append(envelope)
    names=(compiled.get("retrieval") or {}).get("trial_names") or []
    registry_ids={n for lane in (out.get("trial_name_lookup") or {}).get("lanes") or []
                  if len(names)==1 and lane.get("trial_name")==names[0] and lane.get("source")=="ClinicalTrials.gov"
                  and lane.get("scientific_admission") is False and lane.get("status") in
                  {"single_exact_trial_name_and_intervention","single_exact_registry_acronym"}
                  for n in lane.get("identifiers") or [] if isinstance(n,str) and NCT.fullmatch(n)}
    required_nct=next(iter(registry_ids)) if len(registry_ids)==1 else None
    try:
        parsed = extract_publications(snapshots, compiled, scope_verifier=scope_verifier,required_nct=required_nct)
    except (ValueError, ET.ParseError) as error:
        receipt.update(status="unavailable", reason=type(error).__name__ + ": " + str(error))
        parsed = extract_publications([], compiled, scope_verifier=scope_verifier,required_nct=required_nct)
        # Unparsed bytes remain in the query receipt for inspection, never clinical admission.
    ids = (compiled.get("retrieval") or {}).get("identifiers") or []
    trial = required_nct or (ids[0] if len(ids) == 1 and NCT.fullmatch(ids[0]) else None)
    has_primary_result = any(
        obs.get("kind") == "contrast" and (obs.get("extraction") or {}).get("endpoint_definition_source")
        for article in parsed["accepted"] for obs in article.get("observations", [])
    )
    need_archive = not parsed["accepted"] or (trial and not has_primary_result)
    if need_archive and len(snapshots) < MAX_SNAPSHOTS and live and acquire is None:
        excluded = {p for entry in (out.get("retrieval_evidence") or {}).get("candidates", []) if entry.get("identifier_conflicts")
                    for p in (entry.get("identifiers") or {}).get("pmid", [])}
        excluded.update(p for env in snapshots for p in env.get("read_pmids", env["requested_pmids"]))
        archive = _archived_publication(selected, trial, excluded, maximum)
        if archive:
            snapshots.append(archive)
            parsed = extract_publications(snapshots, compiled, scope_verifier=scope_verifier, required_nct=required_nct)
            receipt["public_source_archive"] = dict(read_pmids=archive["read_pmids"], sha256=archive["sha256"],
                originally_captured_at=archive["captured_at"], live_status=receipt["status"], reverified_for_current_query=True)
            if parsed["accepted"]:
                receipt.update(status="acquired", cache_hit=True)
    missing = {name: locator for name, locator in lanes.items() if locator.get("randomized") is True and
               not any(a["record"].get("source_paired_trial") == name and primary_report(a, locator["nct"], locator["enrollment"])
                       for a in parsed["accepted"])}
    # ClinicalTrials.gov identifies further documents to read, never scientific admission.
    # Allocate the bounded second EFetch across the unresolved trial lanes.
    conflicting_pmids = {p for entry in (out.get("retrieval_evidence") or {}).get("candidates", [])
                         if entry.get("identifier_conflicts") for p in (entry.get("identifiers") or {}).get("pmid", [])}
    choices = [[r["pmid"] for r in locator.get("references", []) if r["pmid"] not in set(selected) | conflicting_pmids]
               for locator in missing.values()]
    fallback_ids = []
    for rank in range(2):
        for refs in choices:
            if rank < len(refs) and len(fallback_ids) < MAX_PMIDS - len(selected):
                pmid = refs[rank]
                if pmid not in selected and pmid not in fallback_ids:
                    fallback_ids.append(pmid)
    if fallback_ids and len(snapshots) < MAX_SNAPSHOTS:
        details = {"source": "ClinicalTrials.gov referencesModule", "selection_is_admission": False,
                   "requested_pmids": fallback_ids, "trial_ids": [v["nct"] for v in missing.values()],
                   "network_requests": 0}
        receipt["registry_reference_fallback"] = details
        envelope = fetch_batch(fallback_ids, details)
        receipt["network_requests"] += details["network_requests"]
        if envelope is not None:
            try:
                parsed = extract_publications(snapshots + [envelope], compiled, scope_verifier=scope_verifier, required_nct=required_nct)
                snapshots.append(envelope)
                receipt.update(status="acquired", selected_pmids=selected + fallback_ids)
                receipt["deferred_pmids"] = [i for i in deferred if i not in fallback_ids]
                receipt["all_discovered_pmids_selected"] = not receipt["deferred_pmids"]
            except (ValueError, ET.ParseError) as error:
                details.update(status="unavailable", reason=type(error).__name__ + ": " + str(error))
    parsed["snapshots"] = snapshots
    parsed["acquisition"] = receipt
    if receipt.get("status") in {"blocked", "unavailable"}:
        parsed["held"].extend({"pmid": p, "reason": receipt["reason"]} for p in selected)
    parsed["receipt"]["held_articles"] = len(parsed["held"])
    parsed["receipt"]["prior_derived_events_retained_as_context"] = len(replaced)
    from publication_context import build as reading_inventory
    parsed["reading_context"] = reading_inventory(snapshots, compiled, parsed["accepted"])
    out["publication_evidence"] = parsed
    existing = {v.get("event_id") for v in out.get("items", [])}
    added = [v for v in parsed["events"] if v["event_id"] not in existing]
    out.setdefault("items", []).extend(deepcopy(added))
    out.setdefault("event_ledger", []).extend(deepcopy(added))
    return out


def _claims(article, asset):
    import clinical_intelligence as ci
    record = article["record"]
    rows = []
    for observation in article["observations"]:
        source = {"url": record["url"], "date": record["source_publication_date"],
                  "public_by": record["source_publication_date"], "version": record["source_publication_date"],
                  "locator": observation["extraction"]["locator"],
                  "source_type": "primary_publication", "source_sha256": article["snapshot_sha256"],
                  "normalized_sha256": article["article_sha256"],
                  "extraction_sha256": digest(observation), "extraction": deepcopy(observation["extraction"]),
                  "pmid": article["pmid"], "doi": article.get("doi"),
                  "linked_registry_ids": deepcopy(record["source_ncts"]),
                  "study_identity": "publication_document; trial_independence_not_established",
                  "retrieved_at": record["captured_at"], "historical_snapshot": False,
                  "version_basis": record["source_version_basis"],
                  "record_revision_date_bounds": record["record_revision_date_bounds"],
                  "verification": ("literal_reported_descriptive_source; not_inferential" if observation["kind"] != "contrast"
                                   else "literal_reported_source_ratio; direction_not_verified"),
                  "independent_review": False}
        if record.get("source_notices"):
            source["source_notices"] = deepcopy(record["source_notices"])
        row = {"study": "PMID:" + article["pmid"], "population": deepcopy(article["population"]),
               "scope": observation.get("scope", "candidate"), "kind": observation["kind"], "value": deepcopy(observation["value"]),
               "source": source, "publication_binding": {
                   "schema": "publication-claim-binding/1", "pmid": article["pmid"],
                   "article_sha256": article["article_sha256"], "snapshot_sha256": article["snapshot_sha256"],
                   "observation_id": observation["observation_id"],
                   "interpretation_hash": article["scope_verification"]["interpretation_hash"]}}
        rows.append(ci._claim(asset, row))
    return rows


def attach_publications(card, evidence, compiled, *, scope_verifier=None):
    """Copy the card and append guarded existing Pro5 calculations before finalize."""
    import clinical_intelligence as ci
    out = deepcopy(card)
    if not evidence:
        return out
    observation_policy = _observation_policy(evidence.get("observation_policy", LEGACY_OBSERVATION_POLICY))
    parsed = extract_publications(evidence.get("snapshots") or [], compiled, scope_verifier=scope_verifier,
                                  observation_policy=observation_policy,required_nct=evidence.get("required_nct"))
    if (digest(parsed["accepted"]) != digest(evidence.get("accepted") or [])
            or parsed["interpretation_hash"] != evidence.get("interpretation_hash")):
        raise ValueError("publication_source_or_scope_changed")
    cutoff = ((out.get("evidence") or {}).get("as_of")
              or (out.get("research_scope") or {}).get("query", {}).get("end"))
    if cutoff != compiled["retrieval"]["end"]:
        raise ValueError("publication_card_cutoff_mismatch")
    name = out.get("name") or ""
    selected = [a for a in parsed["accepted"] if _matches("product", a["record"]["name"], name)]
    # A name alias is not permission to move effects to another formulation,
    # combination or cell product. The adapter only serves the exact named asset.
    selected = [a for a in selected if name.casefold().strip() == a["record"]["name"].casefold().strip()]
    if not selected:
        return out
    contract = deepcopy(out.get("clinical_intelligence"))
    if not isinstance(contract, dict):
        contract = ci._base(out["key"], cutoff, {"studies": []})
    elif (contract.get("asset") != out["key"] or contract.get("as_of") != cutoff
          or not ci.validate_contract(contract).get("valid")):
        raise ValueError("existing_clinical_contract_invalid")
    known = {c["id"] for c in contract["claims"]}
    fresh = [claim for article in selected for claim in _claims(article, out["key"]) if claim["id"] not in known]
    if fresh:
        work = ci._base(out["key"], cutoff)
        work["claims"] = fresh
        ci._compute_observations(work)
        contract["claims"].extend(fresh)
        contract["calculations"].extend(work["calculations"])
        for article in selected:
            assessment = {"study": "PMID:" + article["pmid"], "source_type": "primary_publication",
                          "snapshot_sha256": article["snapshot_sha256"],
                          "population": deepcopy(article["population"]),
                          "risk_of_bias": "not_independently_assessed", "independence": "not_established"}
            if assessment not in contract["assessments"].setdefault("studies", []):
                contract["assessments"]["studies"].append(assessment)
    out["publication_evidence"] = {
        "schema": CARD_SCHEMA, "asset": out["key"], "as_of": cutoff,
        "observation_policy": observation_policy,
        "interpretation_hash": compiled["interpretation_hash"],
        "compiled": deepcopy(compiled), "snapshots": deepcopy(evidence.get("snapshots") or []),
        **({"required_nct":evidence["required_nct"]} if evidence.get("required_nct") else {}),
        "accepted": selected, "claim_ids": sorted(c["id"] for a in selected for c in _claims(a, out["key"])),
        "receipt": {"attached_articles": len(selected), "new_claims": len(fresh),
                    "new_calculations": len(work["calculations"]) if fresh else 0,
                    "new_source_reported_descriptive_observations": sum(c["kind"] != "contrast" for c in fresh),
                    "analysis_status": "partial_source_reported_evidence",
                    "computed_descriptive_effects": False,
                    "inferential_comparison_completed": False,
                    "full_question_completed": False,
                    "unresolved": ["comparative_estimand_and_compatible_precision", "clinical_relevance_and_bias",
                                   "long_term_safety", "market_inputs_and_strategy"],
                    "primary_source_reparsed": True, "model_calls": 0,
                    "clinical_effect_estimated": False}}
    contract = ci._finish(contract, out)
    out["clinical_intelligence"] = contract
    if isinstance(out.get("policy"), dict):
        out["policy"]["scientific_evidence"] = dict(
            contract["decision_projection"], contract_hash=contract["contract_hash"],
            evidence_validation=contract["evidence_validation"])
    return out


def verify_attached(card, *, scope_verifier=None):
    """Rebuild literal source claims; a persisted accepted flag is not evidence."""
    envelope = card.get("publication_evidence")
    claims = (card.get("clinical_intelligence") or {}).get("claims") or []
    publication_claims = [c for c in claims if c.get("publication_binding")
                          or c.get("source", {}).get("source_type") == "primary_publication"]
    if not envelope and not publication_claims:
        return {"valid": True, "errors": [], "articles": 0, "claims": 0, "source_bytes_replayed": False}
    try:
        if (not isinstance(envelope, dict) or envelope.get("schema") != CARD_SCHEMA
                or envelope.get("asset") != card.get("key")):
            raise ValueError("publication_card_binding")
        actual_compiled = ((card.get("research_scope") or {}).get("query") or {}).get("semantic_query")
        if (not actual_compiled or digest(actual_compiled) != digest(envelope["compiled"])
                or actual_compiled.get("interpretation_hash") != envelope.get("interpretation_hash")
                or envelope.get("as_of") != actual_compiled["retrieval"]["end"]):
            raise ValueError("publication_compiled_scope_changed")
        # Old cards retain their original ratio-only interpretation. A new
        # extraction capability never rewrites archived claims on read.
        observation_policy = _observation_policy(envelope.get("observation_policy", LEGACY_OBSERVATION_POLICY))
        parsed = extract_publications(envelope["snapshots"], actual_compiled, scope_verifier=scope_verifier,
                                      observation_policy=observation_policy,required_nct=envelope.get("required_nct"))
        selected = [a for a in parsed["accepted"] if a["record"]["name"].casefold().strip()
                    == (card.get("name") or "").casefold().strip()]
        if digest(selected) != digest(envelope["accepted"]):
            raise ValueError("publication_admission_changed")
        expected = {c["id"]: c for a in selected for c in _claims(a, card["key"])}
        actual = {c["id"]: c for c in publication_claims}
        if (len(actual) != len(publication_claims) or digest(expected) != digest(actual)
                or sorted(actual) != envelope.get("claim_ids")):
            raise ValueError("publication_literal_claim_mismatch")
        return {"valid": True, "errors": [], "articles": len(selected), "claims": len(expected),
                "source_bytes_replayed": True, "historical_web_version_established": False}
    except (ValueError, TypeError, KeyError, AttributeError, ET.ParseError, ImportError) as error:
        return {"valid": False, "errors": [str(error)], "source_bytes_replayed": False}
