"""Candidate-specific scope admission after source-record screening.

A trial topic/class/ADC title never classifies every intervention in that trial.
The original rows and comparator metadata remain untouched. Unresolved groups
are returned in full for audit and further source verification.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re

import query_indications as indications
import semantic_lexicon as lex
import semantic_query
import semantic_source_verification as source_verifier

SCHEMA = "semantic-candidate-scope/1"
CANDIDATE_KINDS = {"product", "mechanism", "pharmacological_class", "modality", "target"}
ADC = re.compile(r"[a-z]{3,}mab\s+(?:deruxtecan|emtansine|vedotin|govitecan|ozogamicin|tesirine|mafodotin)", re.I)
ANTIBODY = re.compile(r"[a-z]{3,}(?:mab|bart|mig|tug)", re.I)


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _norm(value):
    return source_verifier._term(value)


def _terms(kind, label):
    row = next((r for r in lex.catalog() if r["kind"] == kind and r["label"] == label), None)
    return list(dict.fromkeys([label, *(row["aliases"] if row else [])]))


def _text_values(value):
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            name = item.get("name") or item.get("text") or item.get("label")
            if isinstance(name, str):
                out.append(name)
    return out


def _metadata(event):
    found = []
    raw = event.get("source_intervention_records")
    if isinstance(raw, list):
        found.extend((row, "source_intervention_records[" + str(i) + "]")
                     for i, row in enumerate(raw) if isinstance(row, dict))
    for root, prefix in ((event, ""), (event.get("raw_event") or {}, "raw_event.")):
        p = root.get("protocolSection") if isinstance(root, dict) else None
        rows = (p.get("armsInterventionsModule") or {}).get("interventions") if isinstance(p, dict) else None
        if isinstance(rows, list):
            found.extend((row, prefix + "protocolSection.armsInterventionsModule.interventions[" + str(i) + "]")
                         for i, row in enumerate(rows) if isinstance(row, dict))
    application = event.get("fda_application") or {}
    if (event.get("event") == "regulatory" and event.get("source") == "FDA Drugs@FDA"
            and application.get("type") in ("NDA", "BLA")
            and re.fullmatch(r"[0-9a-f]{64}", str(event.get("source_version") or ""))
            and event.get("source_snapshot_sha256") == event.get("source_version")):
        for index, product in enumerate(application.get("products") or []):
            if not isinstance(product, dict) or not product.get("active_ingredient"):
                continue
            meta = {"name": product["active_ingredient"], "otherNames": [product.get("brand") or ""]}
            found.append((meta, "fda_application.products[" + str(index) + "]"))
    if not found and isinstance(event.get("interventions"), list):
        found.extend((row, "interventions[" + str(i) + "]") for i, row in enumerate(event["interventions"])
                     if isinstance(row, dict))
    return found


def _views(group, items):
    wanted = {_norm(v) for v in group.get("aliases") or [group.get("name", "")] if isinstance(v, str) and v}
    out, missing = [], []
    for index in group.get("indices") or []:
        if type(index) is not int or not 0 <= index < len(items) or not isinstance(items[index], dict):
            missing.append({"index": index, "reason": "invalid_source_link"})
            continue
        event = items[index]
        matches = []
        all_names = _text_values(event.get("source_interventions") or event.get("interventions"))
        for meta, path in _metadata(event):
            names = list(dict.fromkeys(_text_values(meta.get("name")) + _text_values(meta.get("otherNames"))))
            if wanted.intersection(_norm(v) for v in names):
                matches.append((names, meta, path))
        if not matches:
            source_names = _text_values(event.get("interventions") or event.get("product_names") or event.get("name"))
            for name in source_names:
                if _norm(name) in wanted:
                    matches.append(([name], {}, "interventions"))
        if not matches:
            missing.append({"index": index, "reason": "no_exact_candidate_source_mention"})
        for names, meta, path in matches:
            # A description is linked by the source intervention object. If it
            # discusses another intervention, do not infer an unparsed subject.
            description = meta.get("description") if isinstance(meta.get("description"), str) else ""
            other_names = [v for v in all_names if _norm(v) not in {_norm(n) for n in names}]
            contaminated = any(re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", description, re.I)
                               for v in other_names if len(v) > 3)
            if contaminated:
                description = ""
            view = {k: deepcopy(event.get(k)) for k in ("source", "url", "nct", "date", "event_id",
                    "source_version", "source_snapshot_sha256", "source_snapshot_hash_kind") if event.get(k) is not None}
            view.update(interventions=names, title=description)
            # Do not copy trial title, keywords, other intervention names, or
            # generic mechanisms/classes into this candidate's evidence.
            out.append({"index": index, "source_path": path, "source_intervention": deepcopy(meta),
                        "view": view, "names": names, "description": description,
                        "description_held_for_other_intervention": contaminated,
                        "regulatory_application_type": (event.get("fda_application") or {}).get("type")
                            if path.startswith("fda_application.products[") else None,
                        "source_record_sha256": _hash(event)})
    return out, missing


def _phrase(terms, text):
    return any(any(source_verifier._title_spans(text, term)) for term in terms)


def _modalities(view):
    names, description = view["names"], view["description"]
    categories, evidence = set(), []
    for name in names:
        plain = " ".join(name.strip().split())
        if ADC.fullmatch(plain):
            categories.update({"adc", "antibody"})
            evidence.append({"basis": "complete_qualified_adc_name", "exact_source_name": name})
        elif ANTIBODY.fullmatch(plain):
            categories.add("antibody")
            evidence.append({"basis": "complete_antibody_name", "exact_source_name": name})
        elif indications._SMALL_NAME.fullmatch(indications.norm(plain)):
            categories.add("molecule")
            evidence.append({"basis": "complete_small_molecule_nomenclature", "exact_source_name": name})
    for modality in ("cell", "car_t", "car_nk", "til", "adc", "antibody", "bispecific_antibody", "molecule", "gene"):
        values = _terms("modality", modality)
        # Exact candidate names can contain technical cell product wording.
        if modality == "car_t":
            # Use the same literal source predicate as record admission;
            # licensed CAR-positive viable T cells must not vanish at grouping.
            from semantic_enforcement import _matches
            matched_names = [n for n in names if _matches("modality", modality, n)]
            matched_description = _matches("modality", modality, description)
        else:
            matched_names = [n for n in names if _phrase(values, n)]
            matched_description = _phrase(values, description)
        if matched_names or matched_description:
            categories.add(modality)
            evidence.append({"basis": "candidate_linked_explicit_modality", "modality": modality,
                             "source_names": matched_names, "description": description,
                             "source_path": view["source_path"]})
    if categories & {"car_t", "car_nk", "til"}:
        categories.add("cell")
    if categories & {"adc", "bispecific_antibody"}:
        categories.add("antibody")
    return categories, evidence


def _positive(view, kind, value):
    if kind == "product_any":
        results=[_positive(view,"product",v) for v in value]
        return any(v[0] for v in results),{"basis":"explicit_alternative_name_or_comparison_subject","alternatives":[v[1] for v in results],"identity_assertion":False}
    if kind == "product":
        wanted = {_norm(v) for v in _terms(kind, value)}
        matched = [name for name in view["names"] if _norm(name) in wanted]
        if not matched and view.get("regulatory_application_type") == "BLA":
            from query_fda import _named_product_match
            active = view["source_intervention"].get("name", "")
            if _named_product_match(value, active, "", "BLA"):
                return True, {"basis": "FDA_BLA_active_ingredient_base_name_for_regulatory_lookup",
                              "exact_product": active, "source_path": view["source_path"],
                              "source_record_sha256": view["source_record_sha256"],
                              "clinical_effect_transfer": False, "identity_assertion": False}
        return bool(matched), {"basis": "complete_source_name_or_explicit_source_alias",
                              "source_names": matched, "identity_assertion": False}
    if kind == "target":
        from semantic_predicates import target_property_verdict
        native=dict(view["source_intervention"],name=" / ".join(view["names"]),description=view["description"])
        proof=target_property_verdict({"source_intervention_records":[native]},value)
        return proof["passed"],dict(proof,source_path=view["source_path"],source_record_sha256=view["source_record_sha256"])
    if kind == "modality":
        categories, evidence = _modalities(view)
        return bool(categories.intersection(value)), {"candidate_modalities": sorted(categories), "evidence": evidence}
    proof = source_verifier.verify_source_concept(view["view"], kind, value)
    return proof["passed"], {"source_verification": proof,
                            "source_path": view["source_path"],
                            "title_projection": "exact_linked_intervention_description_only",
                            "source_record_sha256": view["source_record_sha256"]}


def scope_groups(groups, items, compiled):
    """Return {groups, excluded, receipt}; never modify source rows or inputs."""
    if not isinstance(groups, list) or not isinstance(items, list):
        raise ValueError("Candidate groups and source events must be lists")
    if compiled is None:
        return {"groups": deepcopy(groups), "excluded": [], "receipt": {
            "schema": SCHEMA, "status": "not_required", "reason": "legacy_query_without_semantic_contract",
            "model_calls": 0, "external_requests": 0}}
    verdict = semantic_query.validate(compiled)
    if not verdict["valid"] or compiled.get("status") != "admitted":
        raise ValueError("Candidate scope requires a valid admitted semantic query")
    r = compiled["retrieval"]
    predicates = [(kind, value) for kind, field in (
        ("product", "products"), ("mechanism", "mechanisms"), ("pharmacological_class", "classes"), ("target","targets"))
        for value in r[field]]
    if r.get("product_logic")=="any" and r["products"]:
        predicates=[v for v in predicates if v[0]!="product"]+[("product_any",r["products"])]
    if r["modalities"]:
        from semantic_predicates import most_specific_modalities
        predicates.append(("modality", most_specific_modalities(r["modalities"])))
    exclusions = [x for x in r["exclusions"] if x["kind"] in CANDIDATE_KINDS]
    admitted, excluded = [], []
    for original in groups:
        group = deepcopy(original)
        views, missing = _views(group, items) if predicates or exclusions else ([], [])
        checks = []
        if (predicates or exclusions) and (missing or not views):
            checks.append({"kind": "candidate_binding", "passed": False, "status": "unresolved",
                           "reason": "candidate_source_binding_missing", "missing": missing})
        from semantic_predicates import cohort_ambiguity
        for index in group.get("indices") or []:
            if type(index) is int and 0<=index<len(items) and items[index].get("event")!="regulatory":
                ambiguous=cohort_ambiguity(items[index])
                if ambiguous:checks.append({"kind":"cohort_binding","passed":False,"status":"unresolved","index":index,
                                            "reason":"candidate_cohort_binding_missing","evidence":ambiguous})
        for view in views:
            for kind, value in predicates:
                passed, evidence = _positive(view, kind, value)
                checks.append({"kind": kind, "value": deepcopy(value), "polarity": "include",
                               "index": view["index"], "source_path": view["source_path"],
                               "passed": passed, "status": "verified" if passed else "unresolved",
                               "reason": None if passed else "candidate_specific_membership_not_established",
                               "evidence": evidence})
            for qualifier in r.get("clinical_qualifiers",[]):
                if qualifier["kind"] not in ("cell_origin","therapy_setting"):continue
                from semantic_predicates import qualifier_verdict
                native=items[view["index"]]
                candidate_record={k:deepcopy(native.get(k)) for k in ("event","title","source_title") if native.get(k) is not None}
                candidate_record["source_intervention_records"]=[deepcopy(view["source_intervention"])]
                # Publication-native methods are admitted upstream; a candidate
                # property still needs its own bound intervention description/title.
                candidate_record["event"]="candidate_scope"
                qproof=qualifier_verdict(candidate_record,qualifier,view["names"])
                checks.append(dict(qproof,index=view["index"],source_path=view["source_path"],candidate_specific=True))
            for ex in exclusions:
                value = [ex["value"]] if ex["kind"] == "modality" else ex["value"]
                positive, evidence = _positive(view, ex["kind"], value)
                # Absence of a PA/name match is not proof of scientific absence.
                from semantic_predicates import disjoint_modality
                categories,_=_modalities(view)
                disjoint=bool(ex["kind"]=="modality" and not positive and disjoint_modality(ex["value"],categories))
                checks.append({"kind": ex["kind"], "value": deepcopy(ex["value"]), "polarity": "exclude",
                               "index": view["index"], "source_path": view["source_path"], "passed": disjoint,
                               "status": "verified" if disjoint else "contradicted" if positive else "unresolved",
                               "reason": "source_bound_disjoint_primary_modality" if disjoint else "excluded_candidate_concept_confirmed" if positive else "absence_of_match_does_not_prove_exclusion",
                               "evidence": evidence})
        proof = {"schema": SCHEMA, "interpretation_hash": compiled["interpretation_hash"],
                 "status": "verified" if all(c["passed"] for c in checks) else "unresolved",
                 "checks": checks, "source_views": len(views),
                 "trial_topic_transferred_to_candidate": False, "identity_assertion": False,
                 "clinical_claim_admission": False, "effect_transfer_allowed": False}
        group["semantic_candidate_scope"] = proof
        if proof["status"] == "verified":
            admitted.append(group)
        else:
            excluded.append({"key": group.get("key"), "name": group.get("name"),
                             "reason": "candidate_semantic_scope_unresolved_or_contradicted",
                             "group": group, "checks": checks})
    methods = {name: hashlib.sha256((Path(__file__).parent / name).read_bytes()).hexdigest()
               for name in ("semantic_candidate_scope.py", "semantic_source_verification.py",
                            "semantic_query.py", "semantic_lexicon.py", "query_indications.py", "semantic_composition.py", "semantic_predicates.py")}
    receipt = {"schema": SCHEMA, "status": "invoked", "invoked": True,
               "input_groups": len(groups), "admitted_groups": len(admitted), "excluded_groups": len(excluded),
               "input_sha256": _hash([groups, items, compiled["interpretation_hash"]]),
               "result_sha256": _hash([admitted, excluded]), "methods": methods,
               "source_rows_unchanged": True, "comparators_preserved_in_sources": True,
               "model_calls": 0, "external_requests": 0}
    return {"groups": admitted, "excluded": excluded, "receipt": receipt}
