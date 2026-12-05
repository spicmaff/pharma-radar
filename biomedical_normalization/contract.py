"""Versioned lossless interchange contract. No database or network side effects."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, time, timezone
import base64
import calendar
import hashlib
import json
import re
import unicodedata

VERSION = "biomedical-normalization/1.0.0"
POLICY_VERSION = "identity-evidence-gates/1"
KINDS = (
    "molecule", "product", "formulation", "combination", "target", "mechanism",
    "indication", "biomarker", "cohort", "therapy_line", "protocol", "study_arm",
    "outcome", "territory", "source", "date",
)
SLOTS = KINDS
ALIAS_RELATIONS = ("exact", "related", "broad", "narrow", "unverified")
NON_IDENTITY_RELATIONS = (
    "salt_of", "form_of", "has_active_moiety", "has_ingredient", "component_of",
    "has_component", "encodes", "targets", "has_mechanism", "broader_than",
    "narrower_than", "next_generation_of", "part_of", "studied_in", "measured_in",
)
HARD_FIELDS = (
    "salt", "stereochemistry", "isotope", "form", "route", "strength",
    "manufacturer", "manufacturer_product_id", "generation", "construct", "donor", "schedule", "ratio",
    "cell_origin", "sponsor", "therapy_line", "components", "protocol_id",
    "cohort_id", "arm_id", "table_id", "outcome_type", "timepoint", "population",
    "organism", "species", "taxon", "molecular_type", "target_type", "isoform", "reference_sequence", "variant", "assay",
    "biomarker_status", "granularity", "frame_id", "index_event",
)


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def lexical_key(value):
    """Typography only: retain salts, slashes, plus signs, suffixes and script."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).translate(str.maketrans({
        "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2212": "-",
    }))
    return " ".join(text.casefold().split())


def attribute_key(value, case_sensitive=False):
    if isinstance(value, str):
        return value if case_sensitive else lexical_key(value)
    if isinstance(value, list):
        # Multiset, not set: do not erase repeated components or doses.
        return tuple(sorted(canonical_json(attribute_key(v, case_sensitive)) for v in value))
    if isinstance(value, dict):
        return tuple((k, attribute_key(v, case_sensitive)) for k, v in sorted(value.items()))
    return value


OPAQUE_ATTRIBUTES = {"components", "protocol_id", "cohort_id", "arm_id", "table_id", "frame_id",
                     "manufacturer_product_id", "construct", "reference_sequence", "variant", "isoform",
                     "strength", "stereochemistry", "isotope", "assay"}

def identity_attribute_key(field, value):
    return attribute_key(value, case_sensitive=field in OPAQUE_ATTRIBUTES)


def date_bounds(value):
    """Conservative ISO bounds; imprecise dates never become invented exact dates."""
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"\d{4}", value):
            y = int(value)
            lo, hi = date(y, 1, 1), date(y, 12, 31)
        elif re.fullmatch(r"\d{4}-\d{2}", value):
            y, m = map(int, value.split("-"))
            lo, hi = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            lo = hi = date.fromisoformat(value)
        else:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                return None
            stamp = stamp.astimezone(timezone.utc)
            return stamp, stamp
        return (datetime.combine(lo, time.min, timezone.utc),
                datetime.combine(hi, time.max, timezone.utc))
    except (ValueError, OverflowError):
        return None


def source_eligible(source, as_of=None, *, allow_synthetic=False):
    issues = []
    synthetic = source.get("synthetic") is True
    if synthetic and not (allow_synthetic and source.get("scope") == "test_fixture_only"):
        issues.append("synthetic_source_not_production_evidence")
    if source.get("status") != "verified":
        issues.append("source_not_verified")
    for key in ("id", "url", "version", "license", "available_at"):
        if not isinstance(source.get(key), str) or not source[key].strip():
            issues.append("source_missing_" + key)
    url = source.get("url") or ""
    if not url.startswith("https://") and not (synthetic and allow_synthetic and url.startswith("urn:")):
        issues.append("source_url_not_verifiable")
    public = date_bounds(source.get("available_at"))
    cutoff = date_bounds(as_of) if as_of else (datetime.now(timezone.utc),) * 2
    if public is None:
        issues.append("source_availability_unknown")
    if as_of and cutoff is None:
        issues.append("invalid_as_of")
    elif cutoff and public and public[1] > cutoff[1]:
        issues.append("source_not_known_by_cutoff")
    if source.get("retracted") or source.get("record_status") in ("withdrawn", "obsolete", "retracted"):
        issues.append("source_withdrawn")
    return not issues, issues


def _index(rows, name, issues):
    """Index well-formed rows only; all malformed rows remain in the caller's input."""
    out = {}
    if not isinstance(rows, list):
        issues.append(name + "_must_be_array")
        return out
    for pos, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
            issues.append(f"{name}[{pos}].id_missing")
            continue
        if row["id"] in out:
            issues.append(f"{name}.duplicate_id:{row['id']}")
            continue
        out[row["id"]] = row
    return out


def _json_issues(value):
    """Reject non-JSON values, non-string keys, cycles and non-finite numbers."""
    try:
        canonical_json(value).encode("utf-8")
    except (TypeError, ValueError, RecursionError, OverflowError, UnicodeError):
        return ["not_finite_json"]
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            if any(not isinstance(key, str) for key in item):
                return ["json_object_keys_must_be_strings"]
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
        elif item is not None and type(item) not in (str, bool, int, float):
            return ["non_json_value"]
    return []


def _shape_issues(value, schema, at="$"):
    """Dependency-free validation of the structural subset used by SCHEMA.

    Cross-record references, source availability and snapshot hashes are separate
    semantic checks. Format assertions here are always enforced, unlike the
    annotation-only default of some external JSON Schema implementations.
    """
    if "$ref" in schema:
        return _shape_issues(value, SCHEMA["$defs"][schema["$ref"].rsplit("/", 1)[-1]], at)
    issues = []
    kinds = schema.get("type")
    if kinds is not None:
        kinds = [kinds] if isinstance(kinds, str) else kinds
        matches = {
            "object": isinstance(value, dict), "array": isinstance(value, list),
            "string": isinstance(value, str), "null": value is None,
            "boolean": type(value) is bool, "integer": type(value) is int,
            "number": type(value) in (int, float),
        }
        if not any(matches.get(kind, False) for kind in kinds):
            return [at + ".invalid_type"]
    if "const" in schema and value != schema["const"]:
        issues.append(at + ".invalid_constant")
    if "enum" in schema and value not in schema["enum"]:
        issues.append(at + ".invalid_enum")
    if "anyOf" in schema and not any(not _shape_issues(value, option, at) for option in schema["anyOf"]):
        issues.append(at + ".invalid_shape")
    for option in schema.get("allOf", []):
        issues.extend(_shape_issues(value, option, at))
    if "if" in schema:
        branch = "else" if _shape_issues(value, schema["if"], at) else "then"
        if branch in schema:
            issues.extend(_shape_issues(value, schema[branch], at))
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            issues.append(at + ".empty_string")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            issues.append(at + ".invalid_pattern")
        if schema.get("format") in ("date", "date-time") and date_bounds(value) is None:
            issues.append(at + ".invalid_date")
    if type(value) in (int, float) and "minimum" in schema and value < schema["minimum"]:
        issues.append(at + ".below_minimum")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            issues.append(at + ".too_few_items")
        if schema.get("uniqueItems"):
            items = [canonical_json(item) for item in value]
            if len(items) != len(set(items)):
                issues.append(at + ".duplicate_values")
        if "items" in schema:
            for index, item in enumerate(value):
                issues.extend(_shape_issues(item, schema["items"], f"{at}[{index}]"))
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                issues.append(at + "." + key + ".required")
        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                issues.extend(_shape_issues(item, properties[key], at + "." + key))
            elif schema.get("additionalProperties") is False:
                issues.append(at + "." + key + ".unexpected_property")
    return issues


def _refs(values, index, at, issues):
    """Check declared reference arrays without coercing strings or dropping ids."""
    if not isinstance(values, list):
        issues.append(at + ".references_must_be_array")
        return
    for value in values:
        if not isinstance(value, str) or not value.strip():
            issues.append(at + ".invalid_reference")
        elif value not in index:
            issues.append(at + ".dangling_reference:" + value)


def _ref(value, index, at, issues, *, nullable=False):
    if nullable and value is None:
        return
    if not isinstance(value, str) or not value.strip():
        issues.append(at + ".invalid_reference")
    elif value not in index:
        issues.append(at + ".dangling_reference:" + value)


def _snapshot_issues(catalog):
    """Verify retained snapshot projections, without interpreting provider content."""
    issues = []
    raw_import = catalog.get("raw_import")
    if not isinstance(raw_import, dict):
        return issues
    payload = raw_import.get("payload")
    if not isinstance(payload, dict) or "value" not in payload:
        return issues  # Structural validation reports this.
    encoding = payload.get("encoding")
    basis = {"base64": "original_bytes", "utf-8": "original_utf8", "json": "canonical_json_utf8"}
    try:
        if encoding == "base64" and isinstance(payload["value"], str):
            data = base64.b64decode(payload["value"], validate=True)
        elif encoding == "utf-8" and isinstance(payload["value"], str):
            data = payload["value"].encode("utf-8")
        elif encoding == "json":
            data = canonical_json(payload["value"]).encode("utf-8")
        else:
            issues.append("raw_import.payload.invalid_encoding_or_value")
            return issues
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return ["raw_import.payload.not_decodable"]
    if raw_import.get("hash_basis") != basis[encoding]:
        issues.append("raw_import.hash_basis_mismatch")
    if raw_import.get("sha256") != hashlib.sha256(data).hexdigest():
        issues.append("raw_import.sha256_mismatch")
    if raw_import.get("byte_length") != len(data):
        issues.append("raw_import.byte_length_mismatch")
    return issues


def validate_catalog(catalog):
    """Total, non-mutating structural and catalog-reference validation.

    Explicit unknown metadata may remain in an unverified source; a null date is
    also allowed on a verified source. Neither structural validity nor a supplied
    verification flag grants eligibility: source_eligible applies that gate.
    """
    if not isinstance(catalog, dict):
        return dict(valid=False, issues=["catalog_must_be_object"], entities=0, sources=0)
    issues = _json_issues(catalog)
    if issues:
        return dict(valid=False, issues=issues, entities=0, sources=0)
    issues.extend(_shape_issues(catalog, SCHEMA))
    sources = _index(catalog.get("sources"), "sources", issues)
    entities = _index(catalog.get("entities"), "entities", issues)
    for eid, row in entities.items():
        _refs(row.get("source_ids"), sources, eid + ".source_ids", issues)
        for field in ("aliases", "identifiers"):
            values = row.get(field, [])
            if not isinstance(values, list):
                continue
            for pos, item in enumerate(values):
                if isinstance(item, dict) and "source_ids" in item:
                    _refs(item["source_ids"], sources, f"{eid}.{field}[{pos}].source_ids", issues)
    relations = catalog.get("relations", [])
    for pos, edge in enumerate(relations if isinstance(relations, list) else []):
        if not isinstance(edge, dict):
            continue
        at = f"relations[{pos}]"
        _ref(edge.get("subject"), entities, at + ".subject", issues)
        # Truthy strings/numbers are never permission for an external reference.
        if edge.get("external") is not True:
            _ref(edge.get("object"), entities, at + ".object", issues)
        _refs(edge.get("source_ids"), sources, at + ".source_ids", issues)
    issues.extend(_snapshot_issues(catalog))
    return dict(valid=not issues, issues=list(dict.fromkeys(issues)), entities=len(entities), sources=len(sources))

def empty_context(context_id, *, source_ids=()):
    return dict(id=context_id, slots={
        kind: dict(status="unknown", entity_ids=[], source_ids=list(source_ids)) for kind in SLOTS
    }, evidence_transfer_allowed=False)


def mention_record(text, kind, source_id, source_version, locator, *, raw=None, attributes=None):
    if not isinstance(locator, str) or not locator:
        raise ValueError("A source locator is required for every mention")
    payload = deepcopy(text if raw is None else raw)
    identity = [source_id, source_version, locator, payload]
    return dict(id="mention:" + digest(identity), text=text, kind=kind, raw=payload,
                attributes=deepcopy(attributes or {}), source_id=source_id,
                source_version=source_version, locator=locator)


def validate_bundle(bundle):
    """Validate all evidence dimensions and references, including malformed JSON."""
    result = validate_catalog(bundle)
    issues = list(result["issues"])
    if not isinstance(bundle, dict) or _json_issues(bundle):
        return dict(result, valid=False, issues=issues, mentions=0, contexts=0, claims=0)
    # Index helpers tolerate malformed arrays and ids. Do not construct unsafe
    # comprehensions from untrusted JSON or alter the preserved input.
    entities = _index(bundle.get("entities"), "entities", issues)
    sources = _index(bundle.get("sources"), "sources", issues)
    mentions = _index(bundle.get("mentions", []), "mentions", issues)
    contexts = _index(bundle.get("contexts", []), "contexts", issues)
    claims = _index(bundle.get("claims", []), "claims", issues)
    for mid, row in mentions.items():
        _ref(row.get("source_id"), sources, mid + ".source_id", issues)
        source = sources.get(row.get("source_id")) if isinstance(row.get("source_id"), str) else None
        if source and row.get("source_version") != source.get("version"):
            issues.append(mid + ".source_version_mismatch")
        if "context_id" in row:
            _ref(row["context_id"], contexts, mid + ".context_id", issues)
        if "context_ids" in row:
            _refs(row["context_ids"], contexts, mid + ".context_ids", issues)
        for field, index in (("source_ids", sources), ("claim_ids", claims)):
            if field in row:
                _refs(row[field], index, mid + "." + field, issues)
        resolution = row.get("resolution")
        if not isinstance(resolution, dict):
            continue
        canonical = resolution.get("canonical_id")
        if canonical is not None:
            _ref(canonical, entities, mid + ".resolution.canonical_id", issues)
            target = entities.get(canonical) if isinstance(canonical, str) else None
            if target and target.get("kind") != row.get("kind"):
                issues.append(mid + ".resolution.kind_mismatch")
            if resolution.get("status") != "resolved":
                issues.append(mid + ".resolution.nonresolved_canonical_id")
        elif resolution.get("status") == "resolved":
            issues.append(mid + ".resolution.resolved_without_identity")
        if "evidence_source_ids" in resolution:
            _refs(resolution["evidence_source_ids"], sources, mid + ".resolution.evidence_source_ids", issues)
        for field in ("candidates", "alternatives"):
            rows = resolution.get(field, [])
            for pos, candidate in enumerate(rows if isinstance(rows, list) else []):
                if not isinstance(candidate, dict):
                    continue
                at = f"{mid}.resolution.{field}[{pos}]"
                _ref(candidate.get("entity_id"), entities, at + ".entity_id", issues)
                for refs_field in ("evidence_source_ids", "name_source_ids", "source_ids"):
                    if refs_field in candidate:
                        _refs(candidate[refs_field], sources, at + "." + refs_field, issues)
    for cid, row in contexts.items():
        for field, index in (("source_ids", sources), ("mention_ids", mentions), ("claim_ids", claims)):
            if field in row:
                _refs(row[field], index, cid + "." + field, issues)
        slots = row.get("slots")
        if not isinstance(slots, dict):
            continue
        for kind, slot in slots.items():
            if not isinstance(slot, dict):
                continue
            at = cid + ".slots." + kind
            ids = slot.get("entity_ids")
            _refs(ids, entities, at + ".entity_ids", issues)
            _refs(slot.get("source_ids"), sources, at + ".source_ids", issues)
            if "mention_ids" in slot:
                _refs(slot["mention_ids"], mentions, at + ".mention_ids", issues)
            if isinstance(ids, list):
                for eid in ids:
                    entity = entities.get(eid) if isinstance(eid, str) else None
                    if entity and entity.get("kind") != kind:
                        issues.append(at + ".entity_kind_mismatch")
                if slot.get("status") == "known" and not ids:
                    issues.append(at + ".empty_known_slot")
                if slot.get("status") == "unknown" and ids:
                    issues.append(at + ".populated_unknown_slot")
    for cid, claim in claims.items():
        _ref(claim.get("context_id"), contexts, cid + ".context_id", issues)
        _ref(claim.get("source_id"), sources, cid + ".source_id", issues)
        source = sources.get(claim.get("source_id")) if isinstance(claim.get("source_id"), str) else None
        if source and "source_version" in claim and claim["source_version"] != source.get("version"):
            issues.append(cid + ".source_version_mismatch")
        for field, index in (("source_ids", sources), ("mention_ids", mentions), ("entity_ids", entities),
                             ("related_claim_ids", claims)):
            if field in claim:
                _refs(claim[field], index, cid + "." + field, issues)
    manifest = bundle.get("manifest")
    if isinstance(manifest, dict):
        if manifest.get("raw_retained") is True and "raw" not in bundle:
            issues.append("manifest.raw_retained_without_raw")
        expected = manifest.get("input_canonical_sha256")
        if expected is not None:
            if "raw" not in bundle:
                issues.append("manifest.input_hash_without_raw")
            elif expected != digest(bundle["raw"]):
                issues.append("manifest.input_canonical_sha256_mismatch")
    return dict(result, valid=not issues, issues=list(dict.fromkeys(issues)),
                mentions=len(mentions), contexts=len(contexts), claims=len(claims))


_TEXT = {"type": "string", "minLength": 1, "pattern": r"\S"}
_DATE_PREFIX = r"(?!0000)[0-9]{4}"
_DATE_END = r"$(?![\s\S])"
_PARTIAL_DATE = {
    "anyOf": [
        {"type": "null"},
        {"type": "string", "pattern": "^" + _DATE_PREFIX + _DATE_END},
        {"type": "string", "pattern": "^" + _DATE_PREFIX + r"-(0[1-9]|1[0-2])" + _DATE_END},
        {"type": "string", "pattern": "^" + _DATE_PREFIX + r"-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])" + _DATE_END, "format": "date"},
        {"type": "string", "pattern": "^" + _DATE_PREFIX + r"-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]+)?(Z|[+-]([01][0-9]|2[0-3]):[0-5][0-9])" + _DATE_END, "format": "date-time"},
    ]
}
_REFS = {"$ref": "#/$defs/refs"}
_HASH = {"type": "string", "pattern": r"^[a-f0-9]{64}$(?![\s\S])"}

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:pharma-radar:biomedical-normalization:1.0.0",
    "title": "PHARMA RADAR biomedical normalization catalog and evidence bundle",
    "description": "JSON Schema structural validation must assert formats. Cross-record references and snapshot hashes additionally require validate_catalog or validate_bundle. Explicit null availability never authorizes identity.",
    "type": "object",
    "required": ["schema_version", "entities", "sources", "relations"],
    "properties": {
        "schema_version": {"const": VERSION},
        "entities": {"type": "array", "items": {"$ref": "#/$defs/entity"}},
        "sources": {"type": "array", "items": {"$ref": "#/$defs/source"}},
        "relations": {"type": "array", "items": {"$ref": "#/$defs/relation"}},
        "mentions": {"type": "array", "items": {"$ref": "#/$defs/mention"}},
        "contexts": {"type": "array", "items": {"$ref": "#/$defs/context"}},
        "claims": {"type": "array", "items": {"$ref": "#/$defs/claim"}},
        "raw": {},
        "raw_import": {"$ref": "#/$defs/raw_import"},
        "manifest": {"type": "object", "properties": {
            "raw_retained": {"type": "boolean"}, "input_canonical_sha256": _HASH}},
    },
    "$defs": {
        "refs": {"type": "array", "items": _TEXT, "uniqueItems": True},
        "entity": {"type": "object", "required": ["id", "kind", "label", "source_ids"],
            "properties": {
                "id": _TEXT, "kind": {"enum": list(KINDS)}, "label": _TEXT,
                "attributes": {"type": "object"}, "source_ids": _REFS,
                "aliases": {"type": "array", "items": {"type": "object", "required": ["text", "relation"],
                    "properties": {"text": _TEXT, "language": _TEXT,
                        "relation": {"enum": list(ALIAS_RELATIONS)}, "source_ids": _REFS}}},
                "identifiers": {"type": "array", "items": {"$ref": "#/$defs/identifier"}}}},
        "identifier": {"type": "object", "required": ["namespace", "value"],
            "properties": {"namespace": _TEXT, "value": _TEXT, "source_ids": _REFS,
                "scope": {"type": ["string", "null"]}, "status": {"enum": ["verified", "asserted", "obsolete"]}}},
        "source": {"type": "object", "required": ["id", "url", "version", "available_at", "license", "status"],
            "properties": {"id": _TEXT, "url": {"type": "string"}, "version": {"type": "string"},
                "available_at": _PARTIAL_DATE, "retrieved_at": _PARTIAL_DATE,
                "license": {"type": "string"}, "sha256": _HASH,
                "status": {"enum": ["verified", "unverified", "withdrawn"]},
                "scope": _TEXT, "language": _TEXT, "synthetic": {"type": "boolean"},
                "retracted": {"type": "boolean"}, "record_status": _TEXT},
            "allOf": [{"if": {"properties": {"status": {"const": "verified"}}, "required": ["status"]},
                       "then": {"properties": {field: _TEXT for field in ("url", "version", "license")}}}]},
        "relation": {"type": "object", "required": ["subject", "predicate", "object", "source_ids"],
            "properties": {"subject": _TEXT, "predicate": _TEXT, "object": _TEXT,
                "external": {"type": "boolean"}, "source_ids": _REFS}},
        "mention": {"type": "object", "required": ["id", "text", "kind", "raw", "source_id", "source_version", "locator"],
            "properties": {"id": _TEXT, "text": {"type": "string"}, "kind": {"enum": list(KINDS)},
                "source_id": _TEXT, "source_version": _TEXT, "locator": _TEXT,
                "attributes": {"type": "object"}, "raw": {}, "context_id": _TEXT,
                "context_ids": _REFS, "claim_ids": _REFS, "source_ids": _REFS,
                "resolution": {"$ref": "#/$defs/resolution"}}},
        "resolution": {"type": "object", "properties": {
            "canonical_id": {"anyOf": [_TEXT, {"type": "null"}]},
            "status": {"enum": ["resolved", "ambiguous", "unresolved", "conflict"]},
            "evidence_source_ids": _REFS,
            "candidates": {"type": "array", "items": {"$ref": "#/$defs/candidate"}},
            "alternatives": {"type": "array", "items": {"$ref": "#/$defs/candidate"}}},
            "allOf": [
                {"if": {"required": ["status"], "properties": {"status": {"const": "resolved"}}},
                 "then": {"required": ["canonical_id"], "properties": {"canonical_id": _TEXT}}},
                {"if": {"required": ["canonical_id"], "properties": {"canonical_id": _TEXT}},
                 "then": {"required": ["status"], "properties": {"status": {"const": "resolved"}}}},
            ]},
        "candidate": {"type": "object", "required": ["entity_id"],
            "properties": {"entity_id": _TEXT, "evidence_source_ids": _REFS, "name_source_ids": _REFS,
                "source_ids": _REFS, "kind": {"enum": list(KINDS)}, "label": {"type": "string"}}},
        "context": {"type": "object", "required": ["id", "slots", "evidence_transfer_allowed"],
            "properties": {"id": _TEXT, "evidence_transfer_allowed": {"type": "boolean"},
                "source_ids": _REFS, "mention_ids": _REFS, "claim_ids": _REFS,
                "slots": {"type": "object", "required": list(SLOTS), "additionalProperties": False,
                    "properties": {kind: {"$ref": "#/$defs/slot"} for kind in SLOTS}}}},
        "slot": {"type": "object", "required": ["status", "entity_ids", "source_ids"],
            "properties": {"status": {"enum": ["known", "unknown", "ambiguous", "conflict"]},
                "entity_ids": _REFS, "source_ids": _REFS, "mention_ids": _REFS},
            "allOf": [
                {"if": {"required": ["status"], "properties": {"status": {"const": "known"}}},
                 "then": {"properties": {"entity_ids": {"minItems": 1}}}},
                {"if": {"required": ["status"], "properties": {"status": {"const": "unknown"}}},
                 "then": {"properties": {"entity_ids": {"const": []}}}},
            ]},
        "claim": {"type": "object", "required": ["id", "context_id", "source_id", "locator", "raw"],
            "properties": {"id": _TEXT, "context_id": _TEXT, "source_id": _TEXT, "locator": _TEXT,
                "source_version": _TEXT, "raw": {}, "normalized": {"type": "object"},
                "source_ids": _REFS, "mention_ids": _REFS, "entity_ids": _REFS, "related_claim_ids": _REFS}},
        "raw_import": {"type": "object", "required": ["sha256", "hash_basis", "byte_length", "payload"],
            "properties": {"sha256": _HASH, "hash_basis": {"enum": ["original_bytes", "original_utf8", "canonical_json_utf8"]},
                "byte_length": {"type": "integer", "minimum": 0},
                "payload": {"type": "object", "required": ["encoding", "value"],
                    "properties": {"encoding": {"enum": ["base64", "utf-8", "json"]}, "value": {}},
                    "allOf": [{"if": {"required": ["encoding"], "properties": {"encoding": {"enum": ["base64", "utf-8"]}}},
                               "then": {"properties": {"value": {"type": "string"}}}}]}}},
    },
}
SCHEMA_HASH = digest(SCHEMA)
