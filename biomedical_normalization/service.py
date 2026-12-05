"""Conservative local entity resolution. Similarity proposes; evidence permits a link.

This is a non-destructive overlay. It never unions catalogue records, rewrites source
text, attributes a combination effect to an ingredient, or fetches external data.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import re

from .contract import (
    VERSION, POLICY_VERSION, SCHEMA_HASH, KINDS, HARD_FIELDS, attribute_key, identity_attribute_key, digest,
    lexical_key, source_eligible, validate_catalog,
)
from .retrieval import LexicalIndex

NAMESPACE_ALIASES = {
    "nct": "clinicaltrials.gov", "ctgov": "clinicaltrials.gov", "clinicaltrials": "clinicaltrials.gov",
    "rxnorm": "rxnorm", "rxcui": "rxnorm", "pubchem_compound": "pubchem.cid",
    "cid": "pubchem.cid", "sid": "pubchem.sid", "pubchem_substance": "pubchem.sid", "ncit": "ncit", "nci": "ncit",
    "do": "doid", "disease_ontology": "doid", "uniprotkb": "uniprot",
}
SCOPED_NAMESPACES = {"local", "research", "sponsor", "ctgov.arm", "ctgov.group", "ctgov.intervention"}
GLOBAL_NAMESPACES = {
    "clinicaltrials.gov", "chembl", "pubchem.cid", "pubchem.sid", "rxnorm", "ncit",
    "mondo", "doid", "hgnc", "uniprot", "mesh", "pmid", "doi", "atc", "meddra",
}
CODE = re.compile(r"[A-Za-z]{1,10}[- ]?\d{1,8}(?:[- ][A-Za-z0-9]+)?$")
CELL_FIELDS = ("generation", "construct", "donor", "manufacturer")
SCOPED_KINDS = {
    "cohort": ("protocol_id", "cohort_id"),
    "study_arm": ("protocol_id", "arm_id"),
    "biomarker": ("biomarker_status",),
}
RESEARCH_HINTS = re.compile(r"\b(?:car[- ]?t|car[- ]?nk|tcr[- ]?t)\b", re.I)


STEREO_TOKENS = re.compile(r"\((?:\d*[RrSsEeZz](?:,\s*\d*[RrSsEeZz])*)\)|(?<!\w)[DLdlRSrs]-|(?<!\w)[cgrmpnCGRMPN]\.[^\s,;]+")

def identity_name_key(value):
    # Upper/lower stereodescriptors and sequence-variant notation are not casing variants.
    protected = tuple(re.sub(r"\s+", "", m.group()) for m in STEREO_TOKENS.finditer(value or ""))
    return lexical_key(value), protected


def _identifier_key(raw):
    if not isinstance(raw, dict):
        return None
    ns = str(raw.get("namespace") or "").strip().casefold()
    ns = NAMESPACE_ALIASES.get(ns, ns)
    value = str(raw.get("value") or "").strip()
    scope = raw.get("scope")
    scope = scope.strip() if isinstance(scope, str) else ""
    if not ns or not value:
        return None
    if ns in SCOPED_NAMESPACES or ns.startswith(("research.", "local.")):
        return (ns, value, scope) if scope else None
    if ns not in GLOBAL_NAMESPACES:
        return None
    # Syntactic validity is separate from existence, activity and source evidence.
    from .quantities import normalize_identifier
    checked = normalize_identifier(value, ns)
    if checked.get("status") != "normalized":
        return None
    return (checked["namespace"], checked["value"], scope)


def _present(value):
    return value is not None and value != "" and value != [] and value != {}


def conflicts(left, right):
    """Missing does not equal known. Report only proven contradictions here."""
    out = []
    for field in HARD_FIELDS:
        a, b = left.get(field), right.get(field)
        if _present(a) and _present(b) and identity_attribute_key(field, a) != identity_attribute_key(field, b):
            out.append("conflicting_" + field)
    return out


class NormalizationService:
    def __init__(self, catalog, *, allow_synthetic=False):
        validation = validate_catalog(catalog)
        if not validation["valid"]:
            raise ValueError("Invalid normalization catalog: " + "; ".join(validation["issues"]))
        self.catalog = deepcopy(catalog)
        self.catalog_hash = digest(catalog)
        self.allow_synthetic = bool(allow_synthetic)
        self.default_as_of = datetime.now(timezone.utc).isoformat()
        self.entities = {e["id"]: e for e in self.catalog["entities"]}
        self.sources = {s["id"]: s for s in self.catalog["sources"]}
        self.lexical_index = LexicalIndex(self.entities.values())
        self.names = defaultdict(list)
        self.identifiers = defaultdict(list)
        for entity in self.entities.values():
            self.names[identity_name_key(entity["label"])].append((
                entity["id"], entity.get("source_ids", []), "preferred_label"))
            for alias in entity.get("aliases", []):
                if alias.get("relation") == "exact":
                    self.names[identity_name_key(alias["text"])].append((
                        entity["id"], alias.get("source_ids", entity.get("source_ids", [])), "documented_exact_alias"))
            for identifier in entity.get("identifiers", []):
                key = _identifier_key(identifier)
                if key:
                    self.identifiers[key].append((entity["id"], identifier))

    def manifest(self, as_of=None):
        return dict(contract_version=VERSION, policy_version=POLICY_VERSION,
                    schema_sha256=SCHEMA_HASH, catalog_sha256=self.catalog_hash, as_of=as_of or self.default_as_of,
                    synthetic_evidence_allowed=self.allow_synthetic)

    def _evidence(self, source_ids, as_of):
        used, issues = [], []
        for sid in source_ids:
            source = self.sources.get(sid, {})
            valid, why = source_eligible(source, as_of, allow_synthetic=self.allow_synthetic)
            if valid:
                used.append(sid)
            else:
                issues.extend(why)
        return bool(used), sorted(set(used)), sorted(set(issues)) if not used else []

    def _gate(self, mention, entity, *, by_id=False):
        attr = mention.get("attributes") or {}
        target = entity.get("attributes") or {}
        reasons = []
        if mention.get("kind") != entity["kind"]:
            reasons.append("different_entity_kind")
        if target.get("identity_eligible") is False or target.get("record_status", "active") not in ("active", "current"):
            reasons.append("inactive_or_ineligible_entity")
        reasons.extend(conflicts(attr, target))
        structural = ("salt", "stereochemistry", "isotope", "form", "route", "strength",
                      "manufacturer_product_id", "generation", "construct", "donor", "cell_origin",
                      "components", "molecular_type", "target_type", "species", "taxon", "organism",
                      "isoform", "reference_sequence", "variant", "biomarker_status")
        for field in structural:
            if _present(attr.get(field)) and not _present(target.get(field)):
                reasons.append("catalog_missing_" + field)
        if by_id:
            return reasons
        text = str(mention.get("text") or "").strip()
        if CODE.fullmatch(text) and _present(target.get("sponsor")):
            if not _present(attr.get("sponsor")):
                reasons.append("research_code_missing_sponsor")
        cell = (target.get("modality") in ("cell", "cell_therapy", "cell_product")
                or target.get("entity_type") in ("cell", "cell_therapy", "cell_product")
                or any(_present(target.get(k)) for k in ("donor", "cell_origin"))
                or RESEARCH_HINTS.search(entity.get("label", "")) or RESEARCH_HINTS.search(text)
                or any(RESEARCH_HINTS.search(a.get("text", "")) for a in entity.get("aliases", [])))
        if cell and entity["kind"] in ("product", "molecule", "formulation"):
            for field in CELL_FIELDS:
                if not _present(attr.get(field)) or not _present(target.get(field)):
                    reasons.append("cell_identity_missing_" + field)
        if entity["kind"] == "combination":
            if not _present(attr.get("components")) or not _present(target.get("components")):
                reasons.append("combination_members_unverified")
            # A schedule/ratio in the catalogue is material even if the name matches.
            for field in ("schedule", "ratio"):
                if _present(target.get(field)) and not _present(attr.get(field)):
                    reasons.append("combination_missing_" + field)
                elif _present(attr.get(field)) and _present(target.get(field)) and attribute_key(attr[field]) != attribute_key(target[field]):
                    reasons.append("conflicting_" + field)
        for field in SCOPED_KINDS.get(entity["kind"], ()):
            if not _present(attr.get(field)) or not _present(target.get(field)):
                reasons.append("scope_missing_" + field)
        # Endpoint concepts and named cohorts are distinct from their observed estimates.
        # Never invent a universal population/line; qualifiers present in the catalogue
        # remain mandatory, while claim applicability is checked separately.
        conditional = {"cohort": ("therapy_line", "population", "frame_id", "index_event"),
                       "outcome": ("timepoint", "population", "protocol_id", "cohort_id"),
                       "target": ("taxon", "species", "organism", "isoform", "molecular_type", "target_type"),
                       "biomarker": ("reference_sequence", "variant", "assay", "taxon", "species")}
        for field in conditional.get(entity["kind"], ()):
            if _present(target.get(field)) and not _present(attr.get(field)):
                reasons.append("scope_missing_" + field)
        # Local arm group IDs only have meaning in their own result table.
        if entity["kind"] == "study_arm" and target.get("table_id") and not attr.get("table_id"):
            reasons.append("scope_missing_table_id")
        if entity["kind"] == "therapy_line" and not target.get("therapy_line"):
            reasons.append("scope_missing_therapy_line")
        return list(dict.fromkeys(reasons))

    def resolve(self, mention, as_of=None, limit=10):
        if not isinstance(mention, dict):
            raise ValueError("mention must be an object")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be in 1..100")
        as_of = as_of or self.default_as_of
        original = deepcopy(mention)
        mention = deepcopy(mention)
        mention.setdefault("attributes", {})
        mention.setdefault("identifiers", [])
        if not isinstance(mention["attributes"], dict) or not isinstance(mention["identifiers"], list):
            raise ValueError("attributes must be an object and identifiers an array")
        text = mention.get("text", "")
        if not isinstance(text, str) or len(text) > 20000:
            raise ValueError("text must be a string of at most 20000 characters")
        key = identity_name_key(text)
        exact = self.names.get(key, []) if key else []
        proposals = {p["entity_id"]: dict(p) for p in self.lexical_index.propose(text, limit=limit)}
        evidence = defaultdict(list)
        eligibility = {}
        usable_names = set()
        matching_names = set()
        for eid, refs, method in exact:
            matching_names.add(eid)
            entity = self.entities[eid]
            ok, used, why = self._evidence(refs, as_of)
            entity_ok, entity_refs, entity_issues = self._evidence(entity.get("source_ids", []), as_of)
            ok = ok and entity_ok
            used = sorted(set(used + entity_refs))
            why += entity_issues
            blocked = self._gate(mention, entity)
            eligibility.setdefault(eid, []).extend(blocked + why)
            if ok and not blocked:
                usable_names.add(eid)
                evidence[eid].extend(used)
            proposals[eid] = dict(entity_id=eid, score=1.0, method=method,
                                  reasons=list(dict.fromkeys(blocked + why)),
                                  evidence_source_ids=used, name_source_ids=list(refs))
        id_sets = []
        any_id = False
        invalid_ids = []
        for identifier in mention["identifiers"]:
            if isinstance(identifier, dict) and identifier.get("status") not in (None, "verified", "asserted", "active"):
                invalid_ids.append("mention_identifier_inactive_or_unverified")
                continue
            ik = _identifier_key(identifier)
            if not ik:
                invalid_ids.append("identifier_invalid_unsupported_or_unscoped")
                continue
            any_id = True
            hits = self.identifiers.get(ik, [])
            permitted = set()
            for eid, known in hits:
                refs = known.get("source_ids", self.entities[eid].get("source_ids", []))
                ok, used, why = self._evidence(refs, as_of)
                entity_ok, entity_refs, entity_issues = self._evidence(self.entities[eid].get("source_ids", []), as_of)
                ok = ok and entity_ok
                used = sorted(set(used + entity_refs))
                why += entity_issues
                blocked = self._gate(mention, self.entities[eid], by_id=True)
                if known.get("status") != "verified":
                    blocked.append("catalog_identifier_unverified")
                if ok and not blocked:
                    permitted.add(eid)
                    evidence[eid].extend(used)
                eligibility.setdefault(eid, []).extend(blocked + why)
                proposals[eid] = dict(entity_id=eid, score=1.0, method="scoped_identifier",
                    reasons=list(dict.fromkeys(blocked + why)), evidence_source_ids=used, name_source_ids=list(refs))
            id_sets.append(permitted)

        reasons = list(invalid_ids)
        selected = set()
        conflict = False
        if id_sets:
            selected = set.intersection(*id_sets)
            nonempty = [v for v in id_sets if v]
            if len(nonempty) > 1 and not set.intersection(*nonempty):
                conflict = True
                reasons.append("identifiers_disagree")
            if not selected:
                reasons.append("not_all_identifiers_resolved")
            # A known contradictory label is never hidden by a correct-looking ID.
            name_candidates = {eid for eid in matching_names if self.entities[eid]["kind"] == mention.get("kind")}
            if selected and name_candidates and not selected.intersection(name_candidates):
                conflict = True
                reasons.append("identifier_name_conflict")
            if invalid_ids:
                selected.clear()
        elif not mention["identifiers"]:
            selected = usable_names
        if len(selected) == 1 and not conflict:
            status, canonical_id = "resolved", next(iter(selected))
            reasons.append("documented_identity_at_matching_granularity")
        else:
            canonical_id = None
            if conflict:
                status = "conflict"
            elif len(selected) > 1:
                status = "ambiguous"
                reasons.append("multiple_documented_identities")
            elif matching_names:
                compatible = {eid for eid in matching_names if self.entities[eid]["kind"] == mention.get("kind")}
                conflicts_only = [reason for eid in compatible for reason in eligibility.get(eid, [])
                                  if reason.startswith("conflicting_")]
                if conflicts_only and len(compatible) == 1:
                    status = "conflict"
                elif compatible:
                    status = "ambiguous"
                else:
                    status = "unresolved"
                reasons.extend(reason for eid in matching_names for reason in eligibility.get(eid, []))
            else:
                status = "unresolved"
                reasons.append("no_documented_exact_identity")
        if mention.get("kind") not in KINDS:
            status, canonical_id = "unresolved", None
            reasons.append("unknown_entity_kind")
        # Graph edges expand recall, never identity. No transitive union or effect propagation.
        hit_ids = matching_names | set(selected)
        for edge in self.catalog.get("relations", []):
            if edge["subject"] in hit_ids and edge["object"] in self.entities:
                other = edge["object"]
            elif edge["object"] in hit_ids and edge["subject"] in self.entities:
                other = edge["subject"]
            else:
                continue
            if other not in proposals:
                proposals[other] = dict(entity_id=other, score=0.25, method="typed_graph_neighbor",
                    reasons=["relation_is_not_identity", edge["predicate"]],
                    name_source_ids=list(edge.get("source_ids", [])), supporting_relations=[deepcopy(edge)])
        ranked = sorted(proposals.values(), key=lambda p: (
            0 if p["entity_id"] == canonical_id else 1,
            0 if p["entity_id"] in selected else 1,
            0 if p["entity_id"] in matching_names else 1,
            -p["score"], p["entity_id"]))
        for row in ranked:
            ent = self.entities[row["entity_id"]]
            row["kind"] = ent["kind"]
            row["label"] = ent["label"]
            row["identity_accepted"] = row["entity_id"] == canonical_id
            row["score_is_probability"] = False
            gate = self._gate(mention, ent, by_id=(row.get("method") == "scoped_identifier"))
            valid_entity_source, refs, source_issues = self._evidence(ent.get("source_ids", []), as_of)
            name_refs = row["name_source_ids"] if "name_source_ids" in row else row.get("evidence_source_ids", ent.get("source_ids", []))
            valid_name_source, name_sources, name_issues = self._evidence(name_refs, as_of)
            valid_source = valid_entity_source and valid_name_source
            source_issues += name_issues
            if not name_refs:source_issues.append("matched_name_has_no_evidence")
            row["eligible_at_cutoff"] = valid_source
            row["source_eligible"] = valid_source
            row.setdefault("evidence_source_ids", sorted(set(refs + name_sources)))
            row["reasons"] = list(dict.fromkeys(row.get("reasons", []) + gate + source_issues))
        hypotheses = [dict(entity_id=eid, reasons=list(dict.fromkeys(eligibility.get(eid, []))))
                      for eid in sorted(matching_names | set().union(*id_sets) if id_sets else matching_names)]
        return dict(status=status, canonical_id=canonical_id, candidates=ranked[:limit],
                    alternatives=hypotheses, candidate_count=len(ranked), candidates_truncated=len(ranked) > limit,
                    reasons=list(dict.fromkeys(reasons)), evidence_source_ids=sorted(set(evidence.get(canonical_id, []))),
                    raw=original, manifest=self.manifest(as_of),
                    review_required=status != "resolved", effect_transfer_allowed=False)

    def compare(self, left, right, as_of=None):
        l = self.resolve(left, as_of=as_of)
        r = self.resolve(right, as_of=as_of)
        hard = conflicts(left.get("attributes") or {}, right.get("attributes") or {})
        reasons = list(hard)
        if left.get("kind") != right.get("kind"):
            reasons.append("different_entity_kind")
        if reasons:
            decision = "different"
        elif l["canonical_id"] and r["canonical_id"]:
            if l["canonical_id"] == r["canonical_id"]:
                decision = "same"
                reasons.append("same_canonical_entity")
            else:
                # Separate database records can describe the same entity. Only a
                # documented structural contradiction supports a negative identity.
                a = self.entities[l["canonical_id"]].get("attributes", {})
                b = self.entities[r["canonical_id"]].get("attributes", {})
                structural = conflicts(a, b)
                if structural:
                    decision = "different"
                    reasons.extend("catalog_" + why for why in structural)
                else:
                    decision = "unresolved"
                    reasons.append("distinct_catalog_records_identity_not_established")
        else:
            decision = "ambiguous" if "ambiguous" in (l["status"], r["status"]) else "unresolved"
            reasons.append("identity_requires_more_evidence")
        return dict(decision=decision, reasons=reasons, left=l, right=r,
                    effect_transfer_allowed=False, destructive_merge=False)

    def normalize_batch(self, mentions, *, as_of=None, limit=10):
        if not isinstance(mentions, list):
            raise ValueError("mentions must be an array")
        rows = [self.resolve(row, as_of=as_of, limit=limit) for row in mentions]
        groups = defaultdict(list)
        for i, row in enumerate(rows):
            # Unresolved records never disappear or share an accidental null key.
            key = row["canonical_id"] or "unresolved:" + str(i)
            groups[key].append(i)
        return dict(manifest=self.manifest(as_of), results=rows,
                    groups=[dict(canonical_id=key if not key.startswith("unresolved:") else None,
                                 indices=indices) for key, indices in groups.items()],
                    input_count=len(mentions), output_count=len(rows),
                    unresolved_count=sum(r["canonical_id"] is None for r in rows))

    def expand_query(self, mention, *, as_of=None, limit=40):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be in 1..500")
        result = self.resolve(mention, as_of=as_of)
        as_of = result["manifest"]["as_of"]
        chosen = [result["canonical_id"]] if result["canonical_id"] else [
            c["entity_id"] for c in result["candidates"] if c["kind"] == mention.get("kind")]
        terms = []
        for eid in chosen:
            entity = self.entities[eid]
            entity_ok, _, _ = self._evidence(entity.get("source_ids", []), as_of)
            if not entity_ok:
                continue
            entries = [dict(text=entity["label"], relation="preferred", source_ids=entity.get("source_ids", []))]
            entries += entity.get("aliases", [])
            for entry in entries:
                ok, used, _ = self._evidence(entry.get("source_ids", entity.get("source_ids", [])), as_of)
                if ok:
                    terms.append(dict(text=entry["text"], entity_id=eid,
                                      relation=entry.get("relation", "unverified"), source_ids=used,
                                      identity_accepted=eid == result["canonical_id"] and entry.get("relation") in ("exact", "preferred")))
        unique = {}
        for term in terms:
            unique[(term["entity_id"], lexical_key(term["text"]))] = term
        all_terms = sorted(unique.values(), key=lambda t: (t["entity_id"], lexical_key(t["text"])))
        return dict(original=deepcopy(mention), resolution=result, terms=all_terms[:limit],
                    total_terms=len(all_terms), truncated=len(all_terms) > limit,
                    purpose="search_expansion_only", effect_transfer_allowed=False)
