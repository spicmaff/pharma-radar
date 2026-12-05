"""Conservative source-record concept admission, without models or similarity.

A MeSH pharmacological action classifies an exact source name as a search
concept. It does not merge product identity or establish clinical efficacy.
Entry terms may be narrower than their descriptor: broad MeSH checkpoint
actions must never prove PD-1 versus PD-L1 versus CTLA-4 inhibition.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import unicodedata

import semantic_lexicon as lex

SCHEMA = "semantic-source-verification/1"
# Reviewed QUERY -> preferred action labels, not a drug membership catalog.
# Every relation still needs an actual edge in the pinned MeSH source.
MECHANISM_ACTION_LABELS = {
    "PARP inhibition": "Poly(ADP-ribose) Polymerase Inhibitors",
}
NAME_FIELDS = ("interventions", "source_interventions", "product_names", "name")
CONCEPT_FIELDS = ("source_keywords", "keywords", "source_classes", "classes",
                  "source_mechanisms", "mechanisms")
KINDS = {"mechanism", "pharmacological_class"}


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _term(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(text.translate(str.maketrans({"‑": "-", "‐": "-", "–": "-", "−": "-"})).split())


@lru_cache(maxsize=1)
def _index():
    mesh = lex.mesh()
    rows = mesh.get("records") or []
    by_id, terms, preferred = {}, {}, {}
    for row in rows:
        by_id[row["id"]] = row
        preferred.setdefault(_term(row["label"]), []).append(row)
        for name in dict.fromkeys([row["label"], *row.get("aliases", [])]):
            entries = terms.setdefault(_term(name), [])
            if not any(x["id"] == row["id"] for x in entries):
                entries.append(row)
    return mesh, by_id, terms, preferred


@lru_cache(maxsize=1)
def _manifest():
    m = lex.manifest()
    return {"schema": SCHEMA, "ontology_provider": "NLM MeSH",
            "ontology_version": m.get("mesh_version"),
            "ontology_raw_sha256": m.get("mesh_raw_sha256"),
            "ontology_derived_sha256": m.get("mesh_derived_sha256"),
            "ontology_source_url": lex.mesh().get("source_url"),
            "ontology_temporal_role": "search_vocabulary_not_historical_clinical_evidence",
            "ontology_records": m["mesh_records"], "lexicon_sha256": m["code_sha256"],
            "method_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "mechanism_action_labels": dict(MECHANISM_ACTION_LABELS),
            "identity_decision": False, "model_calls": 0, "external_requests": 0}


def verification_manifest():
    return deepcopy(_manifest())


def _target(kind, label):
    _, _, terms, preferred = _index()
    row = next((r for r in lex.catalog() if r["kind"] == kind and r["label"] == label), None)
    query_terms = list(dict.fromkeys([label, *(row["aliases"] if row else [])]))
    if kind == "mechanism":
        anchor = MECHANISM_ACTION_LABELS.get(label)
        candidates = preferred.get(_term(anchor), []) if anchor else []
        reason = "reviewed_query_to_preferred_action" if anchor else "precise_mechanism_not_in_reviewed_action_map"
    else:
        candidates = preferred.get(_term(label), [])
        reason = "exact_preferred_descriptor"
        if not candidates and row:
            # A versioned class synonym (e.g. Statins) may link to one descriptor.
            candidates = list({r["id"]: r for alias in query_terms for r in terms.get(_term(alias), [])}.values())
            reason = "versioned_class_query_to_exact_mesh_entry"
    unique = {r["id"]: r for r in candidates}
    selected = next(iter(unique.values())) if len(unique) == 1 else None
    if selected:
        # Only class queries and explicitly reviewed exact mechanism mappings
        # can use the descriptor's broader entry terms for record-topic matching.
        query_terms.extend([selected["label"], *selected.get("aliases", [])])
    return {"ontology_id": selected["id"] if selected else None,
            "ontology_label": selected["label"] if selected else None,
            "mapping_basis": reason, "ambiguous": len(unique) > 1,
            "candidate_ids": sorted(unique)}, list(dict.fromkeys(query_terms))


def _protocol(record):
    p = record.get("protocolSection")
    if isinstance(p, dict):
        return p, "protocolSection"
    raw = record.get("raw_event")
    if isinstance(raw, dict) and isinstance(raw.get("protocolSection"), dict):
        return raw["protocolSection"], "raw_event.protocolSection"
    return {}, "protocolSection"


def _entries(value, field):
    values = value if isinstance(value, list) else [value]
    for i, item in enumerate(values):
        path = field + ("[" + str(i) + "]" if isinstance(value, list) else "")
        if isinstance(item, str) and item.strip():
            yield item, path, {}
        elif isinstance(item, dict):
            for key in ("name", "text", "label"):
                if isinstance(item.get(key), str) and item[key].strip():
                    yield item[key], path + "." + key, {
                        k: deepcopy(item[k]) for k in ("type", "role", "armGroupLabels") if k in item}
                    break
            for j, alias in enumerate(item.get("otherNames") or []):
                if isinstance(alias, str) and alias.strip():
                    yield alias, path + ".otherNames[" + str(j) + "]", {
                        "primary_source_name": item.get("name"), "source_alias_only": True}


def _source_fields(record):
    names, concepts, titles = [], [], []
    for field in NAME_FIELDS:
        names.extend(_entries(record.get(field), field))
    for field in CONCEPT_FIELDS:
        concepts.extend(_entries(record.get(field), field))
    if isinstance(record.get("title"), str):
        titles.append((record["title"], "title", {}))
    p, prefix = _protocol(record)
    names.extend(_entries((p.get("armsInterventionsModule") or {}).get("interventions"),
                          prefix + ".armsInterventionsModule.interventions"))
    concepts.extend(_entries((p.get("conditionsModule") or {}).get("keywords"),
                             prefix + ".conditionsModule.keywords"))
    title = (p.get("identificationModule") or {}).get("briefTitle")
    if isinstance(title, str):
        titles.append((title, prefix + ".identificationModule.briefTitle", {}))
    return names, concepts, titles


def _provenance(record):
    p, _ = _protocol(record)
    nct = (p.get("identificationModule") or {}).get("nctId")
    if nct and record.get("nct") and nct != record["nct"]:
        raise ValueError("protocol_identifier_conflict")
    nct = record.get("nct") or nct
    url = record.get("url")
    if not url and isinstance(nct, str) and re.fullmatch(r"NCT[0-9]{8}", nct):
        url = "https://clinicaltrials.gov/study/" + nct
    if not isinstance(url, str) or not re.match(r"https?://[^/\s]+", url):
        raise ValueError("source_reference_unavailable")
    return {"source": record.get("source") or ("ClinicalTrials.gov" if nct else None),
            "url": url, "nct": nct, "event_id": record.get("event_id"),
            "date": record.get("date"), "source_version": record.get("source_version"),
            "source_snapshot_sha256": record.get("source_snapshot_sha256") or record.get("source_sha256"),
            "source_snapshot_hash_kind": record.get("source_snapshot_hash_kind"),
            "record_sha256": _hash(record),
            "record_hash_is_not_original_http_bytes": True}


def _title_spans(text, term):
    pattern = r"(?<![\w-])" + re.escape(term).replace(r"\ ", r"\s+") + r"(?![\w-])"
    for m in re.finditer(pattern, text, re.I):
        prefix = re.split(r"[.;:]", text[max(0, m.start() - 70):m.start()])[-1]
        # Negation and prior exposure in prose cannot establish current mechanism.
        if re.search(r"\b(?:no|not|non|without|excluding|excluded|prior|previous|history|previously|не|без|ранее|исключая)\b", prefix, re.I):
            continue
        yield m


def verify_source_concept(record, kind, label):
    """Return a persisted proof or an explicit abstention for one source concept.

    passed=True means this SOURCE RECORD has the requested concept. It is not
    a claim about every intervention, experimental role or patient outcome.
    """
    result = {"schema": SCHEMA, "kind": kind, "label": label, "passed": False,
              "status": "unavailable", "proofs": [], "diagnostics": [],
              "scope": "source_record_only", "identity_decision": False,
              "clinical_claim_admission": False, "effect_transfer_allowed": False,
              "experimental_product_attribution": False,
              "receipt": {"tool": "semantic_source_verification.verify_source_concept",
                          "status": "invoked", "invoked": True, "outcome": "unavailable",
                          "source_names_examined": 0, "proofs": 0, "input_sha256": None,
                          "model_calls": 0, "external_requests": 0}}
    if kind not in KINDS or not isinstance(label, str) or not label.strip():
        result["diagnostics"].append("unsupported_concept_kind_or_label")
        return result
    if not isinstance(record, dict):
        result["diagnostics"].append("source_record_must_be_an_object")
        return result
    try:
        provenance = _provenance(record)
    except (ValueError, TypeError, RecursionError) as exc:
        result["diagnostics"].append(str(exc))
        return result
    result["source"] = provenance
    result["manifest"] = verification_manifest()
    target, aliases = _target(kind, label)
    result["target_resolution"] = target
    names, concepts, titles = _source_fields(record)
    exact = {_term(t): t for t in aliases}
    seen = set()

    def add(proof):
        key = _hash(proof)
        if key not in seen:
            seen.add(key)
            proof["proof_sha256"] = key
            result["proofs"].append(proof)

    for value, field, context in concepts:
        matched = exact.get(_term(value))
        if matched:
            add({"basis": "explicit_source_concept", "field": field, "source_value": value,
                 "matched_query_term": matched, "match": "complete_casefolded_term",
                 "concept_role": "registered_keyword_or_class", "context": context,
                 "ontology_id": target["ontology_id"]})
    for value, field, context in titles:
        for term in aliases:
            for m in _title_spans(value, term):
                add({"basis": "explicit_source_concept", "field": field, "source_value": value,
                     "exact_source_term": m.group(), "matched_query_term": term,
                     "span": [m.start(), m.end()], "match": "bounded_explicit_phrase",
                     "concept_role": "source_title_topic", "context": context,
                     "ontology_id": target["ontology_id"]})

    _, _, terms, _ = _index()
    examined = []
    for value, field, context in names:
        candidates = terms.get(_term(value), [])
        unique = {r["id"]: r for r in candidates}
        row = next(iter(unique.values())) if len(unique) == 1 else None
        examined.append({"source_name": value, "field": field,
                         "ontology_candidates": sorted(unique),
                         "status": "ambiguous" if len(unique) > 1 else "available" if row else "not_in_snapshot"})
        if row is None or not target["ontology_id"]:
            continue
        action = next((a for a in row.get("pharmacological_actions", [])
                       if a["id"] == target["ontology_id"]), None)
        if action:
            ontology_term = next(t for t in [row["label"], *row.get("aliases", [])] if _term(t) == _term(value))
            add({"basis": "exact_source_name_and_pinned_pharmacological_action",
                 "field": field, "exact_source_name": value, "ontology_entry_term": ontology_term,
                 "ontology_subject_id": row["id"], "ontology_subject_label": row["label"],
                 "pharmacological_action": deepcopy(action),
                 "edge_locator": row["id"] + ".pharmacological_actions",
                 "ontology_raw_sha256": result["manifest"]["ontology_raw_sha256"],
                 "ontology_derived_sha256": result["manifest"]["ontology_derived_sha256"],
                 "context": context, "match": "complete_casefolded_entry_term",
                 "product_identity_or_form_equivalence": False})
    result["examined_source_names"] = examined
    result["passed"] = bool(result["proofs"])
    result["status"] = "verified" if result["passed"] else "ambiguous" if target["ambiguous"] else "unavailable"
    if not result["passed"]:
        if not target["ontology_id"]:
            result["diagnostics"].append(target["mapping_basis"])
        result["diagnostics"].append("no_explicit_concept_or_exact_pinned_action_edge")
    result["receipt"] = {"tool": "semantic_source_verification.verify_source_concept",
                         "status": "invoked", "invoked": True, "outcome": result["status"],
                         "source_names_examined": len(examined), "proofs": len(result["proofs"]),
                         "input_sha256": _hash([record, kind, label]), "model_calls": 0, "external_requests": 0}
    result["proof_bundle_sha256"] = _hash(result)
    return result
