"""Offline, lossless adapters for explicitly supplied terminology snapshots.

No network, database, service mutation, dependency installation or licensed dataset
is performed here. Original input and a reproducible digest accompany all results,
including refusals. Names, chemical forms, products, mappings and ontology parents
are deliberately not interchangeable identity claims.
"""
from __future__ import annotations

import base64
import copy
import csv
import datetime as dt
import hashlib
import io
import json
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

SCHEMA_VERSION = "biomedical-normalization/1.0.0"
ADAPTER_VERSION = "standards-adapters/1.0.0"
POLICY_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "biomedical_normalization" / "standards_policy.json"
KINDS = {
    "molecule", "product", "formulation", "combination", "target", "mechanism",
    "indication", "biomarker", "cohort", "therapy_line", "protocol", "study_arm",
    "outcome", "territory", "source", "date",
}
PROVIDER_ALIASES = {
    "rxnconso": "rxnorm", "disease_ontology": "doid", "diseaseontology": "doid",
    "nci": "ncit", "obograph": "ontology", "obographs": "ontology",
}
RXN_COLUMNS = (
    "RXCUI", "LAT", "TS", "LUI", "STT", "SUI", "ISPREF", "RXAUI", "SAUI",
    "SCUI", "SDUI", "SAB", "TTY", "CODE", "STR", "SRL", "SUPPRESS", "CVF",
)
RXN_TYPES = {
    "IN": ("molecule", "ingredient"), "PIN": ("formulation", "precise_ingredient"),
    "MIN": ("combination", "multiple_ingredients"),
    "SCD": ("product", "clinical_drug"), "SBD": ("product", "branded_drug"),
    "BN": ("product", "brand_family"), "SCDC": ("product", "ingredient_strength"),
    "SBDC": ("product", "branded_ingredient_strength"),
    "SCDF": ("formulation", "clinical_drug_form"),
    "SCDFP": ("formulation", "precise_clinical_drug_form"),
    "SBDF": ("formulation", "branded_drug_form"),
    "SBDFP": ("formulation", "precise_branded_drug_form"),
    "SCDG": ("formulation", "clinical_drug_form_group"),
    "SCDGP": ("formulation", "precise_clinical_drug_form_group"),
    "SBDG": ("formulation", "branded_drug_form_group"),
    "GPCK": ("product", "generic_pack"), "BPCK": ("product", "branded_pack"),
    "DF": ("formulation", "dose_form"), "DFG": ("formulation", "dose_form_group"),
}
UNIPROT_ID = re.compile(r"(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})(?:-[1-9][0-9]*)?")
MESH_UI = re.compile(r"(?:[DCQT](?:[0-9]{6}|[0-9]{9})|M(?:[0-9]{7}|[0-9]{9}))")


class ImportProblem(ValueError):
    """Rejected snapshot or row; original payload remains in raw_import."""
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _json_text(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _snapshot(payload):
    if isinstance(payload, bytes):
        data = payload
        body = {"encoding": "base64", "value": base64.b64encode(payload).decode("ascii")}
        basis = "original_bytes"
    elif isinstance(payload, str):
        data = payload.encode("utf-8")
        body = {"encoding": "utf-8", "value": payload}
        basis = "original_utf8"
    elif isinstance(payload, (dict, list)):
        # Python objects have no recoverable original wire serialization.
        data = _json_text(payload).encode("utf-8")
        body = {"encoding": "json", "value": json.loads(data)}
        basis = "canonical_json_utf8"
    else:
        raise TypeError("payload must be JSON dict/list, str, or bytes")
    return {"sha256": hashlib.sha256(data).hexdigest(), "hash_basis": basis,
            "payload": body, "byte_length": len(data)}


def _text(payload):
    if isinstance(payload, bytes):
        try:
            return payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ImportProblem("invalid_utf8", "Text snapshots must be UTF-8; original bytes are preserved") from exc
    if isinstance(payload, str):
        return payload.lstrip("\ufeff")
    raise ImportProblem("expected_text", "This format requires a string or UTF-8 bytes")


def _json(payload):
    if isinstance(payload, (dict, list)):
        return copy.deepcopy(payload)
    try:
        # Never silently replace duplicate JSON object members.
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ImportProblem("duplicate_json_key", "Duplicate JSON object member: " + key)
                result[key] = value
            return result
        def invalid_constant(value):
            raise ImportProblem("nonfinite_json_number", value)
        return json.loads(_text(payload), object_pairs_hook=pairs, parse_constant=invalid_constant)
    except json.JSONDecodeError as exc:
        raise ImportProblem("malformed_json", str(exc)) from exc


def _require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ImportProblem("missing_or_invalid_field", field + " must be a non-empty string")
    return value.strip()


def _positive_id(value, field):
    if isinstance(value, bool):
        raise ImportProblem("invalid_identifier", field + " is not an integer identifier")
    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise ImportProblem("invalid_identifier", field + " must be digits, not a coerced float")
    if not re.fullmatch(r"[1-9][0-9]*", text):
        raise ImportProblem("invalid_identifier", field + " must be a positive decimal integer")
    return text


def _list_strings(value):
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split("|") if v.strip()]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return [v.strip() for v in value if v.strip()]
    raise ImportProblem("invalid_list_field", "Expected string list or pipe-delimited string")


def _tsv(payload):
    reader = csv.DictReader(io.StringIO(_text(payload)), delimiter="\t")
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ImportProblem("invalid_tsv_header", "TSV requires non-duplicated column names")
    rows = []
    for index, row in enumerate(reader, 2):
        if None in row or any(value is None for value in row.values()):
            rows.append((f"line:{index}", {
                "_parse_error": "TSV column count differs from header",
                "_row": {key: value for key, value in row.items() if key is not None},
                "_extra_columns": row.get(None, []),
            }))
        else:
            rows.append((f"line:{index}", row))
    return rows


def _rows(payload, containers=()):
    obj = _json(payload)
    if isinstance(obj, list):
        return [(f"/{i}", row) for i, row in enumerate(obj)]
    if not isinstance(obj, dict):
        raise ImportProblem("unsupported_payload_shape", "Expected JSON record or array")
    for path in containers:
        node = obj
        for key in path:
            if not isinstance(node, dict) or key not in node:
                node = None
                break
            node = node[key]
        if node is not None:
            if not isinstance(node, list):
                raise ImportProblem("unsupported_payload_shape", "/".join(path) + " must be an array")
            return [("/" + "/".join(path) + "/" + str(i), row) for i, row in enumerate(node)]
    return [("/", obj)]


def _typed_kind(source, native_id=None, supplied=None, default=None):
    value = supplied
    if value is None:
        mapping = source.get("kind_by_id", {})
        value = mapping.get(native_id) if isinstance(mapping, dict) else None
    if value is None:
        value = source.get("entity_kind", default)
    if value not in KINDS:
        raise ImportProblem("explicit_entity_kind_required", "Valid explicit entity_kind or kind_by_id entry required")
    return value


def _curie(value):
    value = _require_text(value, "identifier")
    match = re.fullmatch(r"https?://purl\.obolibrary\.org/obo/([A-Za-z][A-Za-z0-9]*)_(.+)", value)
    if match:
        return match.group(1).upper() + ":" + match.group(2)
    match = re.fullmatch(r"https?://ncicb\.nci\.nih\.gov/xml/owl/EVS/Thesaurus\.owl#(C[0-9]+)", value)
    if match:
        return "NCIT:" + match.group(1)
    if value.startswith("NCIt:"):
        return "NCIT:" + value[5:]
    return value


class _Import:
    def __init__(self, provider, payload, source):
        self.provider = provider
        self.source = copy.deepcopy(source) if isinstance(source, dict) else {}
        self.snapshot = _snapshot(payload)
        self.result = {
            "schema_version": SCHEMA_VERSION, "entities": [], "sources": [],
            "relations": [], "diagnostics": [], "rejected_records": [],
            "raw_import": {
                "provider": provider, "adapter_version": ADAPTER_VERSION,
                **self.snapshot, "source_input": copy.deepcopy(source),
                "preservation": "complete_input; projected fields do not replace the snapshot",
                "verification": "provenance status supplied by caller; adapter verifies format and hash only",
            },
        }
        self._blocked = False
        self._current_record_hash = None

    def diag(self, code, message, *, locator="/", severity="warning"):
        self.result["diagnostics"].append(
            {"code": code, "severity": severity, "locator": locator, "message": message})

    def reject(self, code, message, *, locator="/", raw=None):
        self.result["rejected_records"].append(
            {"code": code, "message": message, "locator": locator, "raw": copy.deepcopy(raw)})
        self.diag(code, message, locator=locator, severity="error")

    def fail(self, code, message):
        self._blocked = True
        self.diag(code, message, severity="error")

    def source_gate(self):
        for field in ("id", "url", "version", "available_at", "license"):
            if not isinstance(self.source.get(field), str) or not self.source[field].strip():
                self.fail("source_metadata_required", "source." + field + " is required")
        if self.source.get("status") not in {"verified", "unverified"}:
            self.fail("source_status_required", "source.status must be verified or unverified")
        if self._blocked:
            return
        try:
            parsed = urlsplit(self.source["url"])
            if parsed.scheme not in {"https", "http"} or not parsed.netloc or parsed.username or parsed.password:
                raise ValueError("Invalid provenance URL")
        except ValueError:
            self.fail("invalid_source_url", "source.url requires HTTP(S) provenance URL without credentials")
        language = self.source.get("language", "en")
        if not isinstance(language, str) or not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", language):
            self.fail("invalid_source_language", "source.language must be a language tag")
        if self.source["license"].strip().lower() in {"unknown", "none", "n/a", "unspecified"}:
            self.fail("source_license_unknown", "A source-specific license declaration is required")
        try:
            available = self.source["available_at"]
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", available):
                dt.date.fromisoformat(available)
            else:
                point = dt.datetime.fromisoformat(available.replace("Z", "+00:00"))
                if point.tzinfo is None:
                    raise ValueError("timezone missing")
        except (ValueError, TypeError):
            self.fail("invalid_available_at", "available_at requires ISO day or timezone-aware timestamp")
        expected = self.source.get("sha256")
        if expected and expected != self.snapshot["sha256"]:
            self.fail("source_hash_mismatch", "Supplied source.sha256 does not match preserved payload")
        self.source["sha256"] = self.snapshot["sha256"]
        self.source["hash_basis"] = self.snapshot["hash_basis"]
        self.source["adapter_version"] = ADAPTER_VERSION
        self.result["sources"] = [self.source]
        if self.source.get("synthetic") is True:
            self.diag("synthetic_fixture", "Synthetic specimen; never evidence of a real terminology record", severity="info")
        if self.source.get("status") == "unverified":
            self.diag("unverified_source", "Identifiers are asserted; source verification was not supplied")

    def entitlement_gate(self, policy, entitlements):
        requirements = []
        if policy.get("requires_entitlement"):
            requirements.append(self.provider)
        if self.provider == "mesh" and not self.source.get("language", "en").lower().startswith("en"):
            requirements.append("mesh_translation")
        # A caller may explicitly attest translation rights before XML language
        # attributes reveal that the supplied source includes translated terms.
        if self.provider == "mesh" and isinstance(entitlements, dict) and "mesh_translation" in entitlements:
            if "mesh_translation" not in requirements:
                requirements.append("mesh_translation")
        for key in requirements:
            permit = entitlements.get(key) if isinstance(entitlements, dict) else None
            if not (
                isinstance(permit, dict) and permit.get("allowed") is True
                and permit.get("scope") == "local_import"
                and permit.get("source_id") == self.source.get("id")
                and permit.get("version") == self.source.get("version")
                and isinstance(permit.get("evidence"), str) and permit["evidence"].strip()
            ):
                self.fail("entitlement_required",
                          key + " requires explicit allowed/local_import/source_id/version/evidence attestation")
            else:
                self.result["raw_import"].setdefault("entitlement_attestations", {})[key] = copy.deepcopy(permit)
                self.diag("entitlement_attested", key + ": caller attestation recorded; redistribution not authorized",
                          severity="info")
        if policy.get("contributor_license_review"):
            self.diag("contributor_license_review", "Access is not a blanket license for contributor annotations")
        self.result["raw_import"]["policy"] = copy.deepcopy(policy)

    def identifier(self, namespace, value, *, scope=None):
        item = {"namespace": namespace, "value": str(value),
                "status": "verified" if self.source.get("status") == "verified" else "asserted"}
        if scope is not None:
            item["scope"] = scope
        return item

    def alias(self, text, relation="exact", language=None, **extra):
        return {"text": _require_text(text, "alias.text"),
                "language": language or self.source.get("language", "en"),
                "relation": relation, "source_ids": [self.source["id"]], **extra}

    def entity(self, eid, kind, label, identifiers, locator, *, aliases=(), attributes=None):
        if kind not in KINDS:
            raise ImportProblem("invalid_entity_kind", str(kind))
        attrs = dict(attributes or {})
        attrs.setdefault("record_status", "active")
        attrs.setdefault("identity_eligible", attrs["record_status"] == "active")
        attrs.update(source_locator=locator, provider=self.provider, snapshot_sha256=self.snapshot["sha256"])
        if self._current_record_hash is not None:
            attrs["source_record_projection_sha256"] = self._current_record_hash
        clean, seen = [], set()
        for alias in aliases:
            key = _json_text(alias)
            if key not in seen:
                clean.append(alias)
                seen.add(key)
        item = {
            "id": _require_text(eid, "id"), "kind": kind, "label": _require_text(label, "label"),
            "aliases": clean, "identifiers": identifiers, "attributes": attrs, "source_ids": [self.source["id"]],
        }
        self.result["entities"].append(item)
        return item

    def relation(self, subject, predicate, obj, locator, **extra):
        self.result["relations"].append({
            "subject": subject, "predicate": predicate, "object": obj,
            "source_ids": [self.source["id"]], "source_locator": locator,
            "identity_eligible": False, **extra,
        })

    def rowwise(self, rows, parser):
        for locator, row in rows:
            ne, nr = len(self.result["entities"]), len(self.result["relations"])
            try:
                if not isinstance(row, dict):
                    raise ImportProblem("invalid_record", "A record must be an object")
                if "_parse_error" in row:
                    raise ImportProblem("malformed_tsv_row", row["_parse_error"])
                self._current_record_hash = hashlib.sha256(_json_text(row).encode("utf-8")).hexdigest()
                parser(row, locator)
            except (ImportProblem, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
                del self.result["entities"][ne:]
                del self.result["relations"][nr:]
                self.reject(exc.code if isinstance(exc, ImportProblem) else "malformed_record",
                            str(exc), locator=locator, raw=row)
            finally:
                self._current_record_hash = None

    def finish(self):
        groups = defaultdict(list)
        for entity in self.result["entities"]:
            groups[entity["id"]].append(entity)
        kept = []
        for eid, group in groups.items():
            if len(group) == 1:
                kept.append(group[0])
                continue
            compare = []
            for entity in group:
                value = copy.deepcopy(entity)
                value["attributes"].pop("source_locator", None)
                compare.append(_json_text(value))
            if len(set(compare)) == 1:
                group[0]["attributes"]["source_locators"] = [e["attributes"]["source_locator"] for e in group]
                kept.append(group[0])
                self.diag("duplicate_record_retained_once", "Identical projections retain all input locations: " + eid,
                          severity="info")
            else:
                self.reject("conflicting_native_id", "Conflicting records share one native identifier: " + eid, raw=group)
        self.result["entities"] = kept
        local, relations = {item["id"] for item in kept}, []
        for edge in self.result["relations"]:
            if edge["subject"] not in local:
                self.reject("unprojected_relation_subject", "Relation subject was not imported", raw=edge,
                            locator=edge.get("source_locator", "/"))
            else:
                edge["external"] = edge["object"] not in local
                relations.append(edge)
        self.result["relations"] = relations
        if self._blocked:
            self.result["entities"] = []
            self.result["relations"] = []
            status = "rejected"
        elif not kept:
            status = "rejected" if self.result["rejected_records"] else "empty"
        else:
            status = "partial" if self.result["rejected_records"] else "accepted"
        self.result["import_status"] = status
        self.result["summary"] = {
            "entities": len(self.result["entities"]), "relations": len(self.result["relations"]),
            "rejected_records": len(self.result["rejected_records"]), "complete_payload_preserved": True,
        }
        return self.result


def _chembl(ctx, payload):
    def one(row, loc):
        native = _require_text(row.get("molecule_chembl_id"), "molecule_chembl_id")
        if not re.fullmatch(r"CHEMBL[1-9][0-9]*", native):
            raise ImportProblem("invalid_identifier", native)
        hierarchy = row.get("molecule_hierarchy") or {}
        if not isinstance(hierarchy, dict):
            raise ImportProblem("invalid_hierarchy", "molecule_hierarchy must be an object")
        parent = hierarchy.get("parent_chembl_id")
        if parent and not re.fullmatch(r"CHEMBL[1-9][0-9]*", str(parent)):
            raise ImportProblem("invalid_identifier", "Invalid parent_chembl_id")
        form = bool(parent and parent != native)
        kind = "formulation" if form else "molecule"
        mtype = row.get("molecule_type")
        if mtype in {"Cell", "Cell therapy"}:
            kind = "product"
        eid, aliases = "CHEMBL:" + native, []
        for index, synonym in enumerate(row.get("molecule_synonyms") or []):
            if not isinstance(synonym, dict):
                raise ImportProblem("invalid_synonym", "molecule_synonyms entries must be objects")
            text = synonym.get("molecule_synonym") or synonym.get("synonyms")
            if text:
                aliases.append(ctx.alias(text, "related", source_field=f"molecule_synonyms/{index}",
                                         native_synonym_type=synonym.get("syn_type")))
        ids = [ctx.identifier("CHEMBL", native, scope="molecule")]
        structures = row.get("molecule_structures") or {}
        if not isinstance(structures, dict):
            raise ImportProblem("invalid_structure", "molecule_structures must be an object")
        for field, namespace in (("standard_inchi_key", "INCHIKEY"), ("standard_inchi", "INCHI")):
            if structures.get(field):
                ids.append(ctx.identifier(namespace, _require_text(structures[field], field), scope="chemical_structure"))
        attrs = {
            "granularity": "chemical_form" if form else "chembl_molecule_record",
            "entity_type": mtype, "structures": copy.deepcopy(structures),
            "molecule_hierarchy": copy.deepcopy(hierarchy),
            # Market withdrawal is not deletion of a molecule identity.
            "market_withdrawn": row.get("withdrawn_flag") is True,
        }
        ctx.entity(eid, kind, row.get("pref_name") or native, ids, loc, aliases=aliases, attributes=attrs)
        if form:
            ctx.relation(eid, "form_of", "CHEMBL:" + parent, loc + "/molecule_hierarchy/parent_chembl_id")
        active = hierarchy.get("active_chembl_id")
        if active and active != native:
            if not re.fullmatch(r"CHEMBL[1-9][0-9]*", str(active)):
                raise ImportProblem("invalid_identifier", "Invalid active_chembl_id")
            ctx.relation(eid, "has_active_moiety", "CHEMBL:" + active,
                         loc + "/molecule_hierarchy/active_chembl_id")
    ctx.rowwise(_rows(payload, (("molecules",),)), one)


def _pubchem(ctx, payload):
    obj = _json(payload)
    if isinstance(obj, dict) and "PC_Substances" in obj:
        raise ImportProblem("unsupported_pubchem_format", "PC_Substances retained but not projected; use explicit SID records")
    def one(row, loc):
        nested = row.get("id", {}).get("id", {}) if isinstance(row.get("id"), dict) else {}
        if not isinstance(nested, dict):
            raise ImportProblem("invalid_identifier", "id.id must be an object")
        cid, sid = row.get("CID", nested.get("cid")), row.get("SID")
        if cid is None and sid is None:
            raise ImportProblem("missing_identifier", "PubChem record requires CID or explicit SID")
        if cid is not None and sid is not None:
            raise ImportProblem("mixed_pubchem_granularity", "CID and SID require separate records and a typed relation")
        native = _positive_id(cid if cid is not None else sid, "CID" if cid is not None else "SID")
        namespace = "pubchem.cid" if cid is not None else "pubchem.sid"
        eid, properties = namespace + ":" + native, {}
        for prop in row.get("props") or []:
            if isinstance(prop, dict):
                urn, value = prop.get("urn") or {}, prop.get("value") or {}
                key = (urn.get("label"), urn.get("name"))
                if isinstance(value, dict) and isinstance(value.get("sval"), str):
                    properties[key] = value["sval"]
        iupac = row.get("IUPACName") or properties.get(("IUPAC Name", "Preferred"))
        label, aliases = row.get("Title") or iupac or eid, []
        if iupac and iupac != label:
            aliases.append(ctx.alias(iupac, "exact", source_field="IUPACName"))
        synonyms = row.get("Synonym") or row.get("Synonyms") or []
        if not isinstance(synonyms, list):
            raise ImportProblem("invalid_synonym", "PubChem synonyms must be an array, not a string")
        for synonym in synonyms:
            aliases.append(ctx.alias(synonym, "related", source_field="Synonym"))
        ids = [ctx.identifier(namespace, native, scope="compound_structure" if cid is not None else "contributor_substance")]
        for field, ns, propkey in (
            ("InChIKey", "INCHIKEY", ("InChIKey", "Standard")),
            ("InChI", "INCHI", ("InChI", "Standard")),
        ):
            value = row.get(field) or properties.get(propkey)
            if value and cid is not None:
                ids.append(ctx.identifier(ns, _require_text(value, field), scope="chemical_structure"))
        ctx.entity(eid, "molecule", label, ids, loc, aliases=aliases, attributes={
            "granularity": "compound_structure" if cid is not None else "contributor_substance",
            "contributor": copy.deepcopy(row.get("SourceName") or row.get("source")),
            "identity_eligible": cid is not None,
        })
    ctx.rowwise(_rows(obj, (("PropertyTable", "Properties"), ("InformationList", "Information"), ("PC_Compounds",))), one)


def _rxnorm(ctx, payload):
    if isinstance(payload, (str, bytes)) and not _text(payload).lstrip().startswith(("{", "[")):
        raw = _text(payload)
        if raw.splitlines() and "\t" in raw.splitlines()[0]:
            rows = _tsv(raw)
        else:
            rows = []
            for line_no, line in enumerate(raw.splitlines(), 1):
                if not line.strip():
                    continue
                cols = line.split("|")
                if cols and cols[-1] == "":
                    cols.pop()
                if len(cols) != len(RXN_COLUMNS):
                    ctx.reject("malformed_rxnconso_row", "RXNCONSO requires 18 fields", locator=f"line:{line_no}", raw=line)
                    continue
                rows.append((f"line:{line_no}", dict(zip(RXN_COLUMNS, cols))))
    else:
        obj = _json(payload)
        if isinstance(obj, dict) and ("properties" in obj or not obj):
            props = obj.get("properties")
            if props is None:
                ctx.diag("no_active_rxnorm_concept", "RxNav properties response contains no active concept", severity="info")
                return
            if not isinstance(props, dict):
                raise ImportProblem("invalid_rxnav_properties", "properties must be an object")
            # Documented getRxConceptProperties scope is active SAB=RXNORM.
            # Do not generalize this conversion to other RxNav API responses.
            row = {
                "RXCUI": props.get("rxcui"), "STR": props.get("name"),
                "TTY": props.get("tty"), "LAT": props.get("language"),
                "SUPPRESS": props.get("suppress"), "SAB": "RXNORM",
            }
            rows = [("/properties", row)]
            if props.get("synonym"):
                rows.append(("/properties/synonym", dict(row, STR=props["synonym"], TTY="SY")))
        else:
            rows = _rows(obj, (("RXNCONSO",), ("records",)))
    groups = defaultdict(list)
    for loc, row in rows:
        try:
            if not isinstance(row, dict) or "_parse_error" in row:
                raise ImportProblem("malformed_rxnconso_row", "Malformed row")
            native = _positive_id(row.get("RXCUI"), "RXCUI")
            if row.get("SAB") != "RXNORM":
                raise ImportProblem("non_rxnorm_source_rejected", "Only NLM SAB=RXNORM implemented; source rights not inherited")
            if row.get("LAT") != "ENG":
                raise ImportProblem("unsupported_rxnorm_language", "RXNCONSO adapter implements English RXNORM subset")
            if row.get("SUPPRESS") not in {"N", "Y", "E", "O"}:
                raise ImportProblem("invalid_suppress_status", "RXNCONSO SUPPRESS must be explicit")
            _require_text(row.get("STR"), "STR")
            groups[native].append((loc, row))
        except ImportProblem as exc:
            ctx.reject(exc.code, str(exc), locator=loc, raw=row)
    for native, entries in groups.items():
        active = [(loc, row) for loc, row in entries if row["SUPPRESS"] == "N"]
        considered = active or entries
        main = [(loc, row) for loc, row in considered if row.get("TTY") in RXN_TYPES]
        types, labels = {row["TTY"] for _, row in main}, {row["STR"] for _, row in main}
        if len(types) != 1 or len(labels) != 1:
            ctx.reject("ambiguous_rxnorm_concept", "One RXCUI requires one native semantic TTY and normalized label",
                       locator="RXCUI:" + native, raw=[row for _, row in entries])
            continue
        tty = next(iter(types))
        kind, granularity = RXN_TYPES[tty]
        aliases = []
        for loc, row in considered:
            if row.get("TTY") in {"PSN", "SY", "TMSY"}:
                aliases.append(ctx.alias(row["STR"], "exact" if active else "unverified",
                                         source_field=loc, native_term_type=row["TTY"]))
            elif row.get("TTY") not in RXN_TYPES:
                ctx.reject("unsupported_rxnorm_tty", "Unimplemented synonym/entry term type", locator=loc, raw=row)
        ctx.entity("RXNORM:" + native, kind, next(iter(labels)),
                   [ctx.identifier("RXNORM", native, scope=tty)], "RXCUI:" + native,
                   aliases=aliases, attributes={
                       "native_term_type": tty, "granularity": granularity,
                       "record_status": "active" if active else "suppressed",
                       "identity_eligible": bool(active),
                       "source_locators": [loc for loc, _ in entries],
                       "suppressed_atoms": [row for _, row in entries if row["SUPPRESS"] != "N"],
                       "composition_not_inferred": tty == "MIN",
                   })


def _hgnc(ctx, payload):
    rows = _tsv(payload) if isinstance(payload, (str, bytes)) and not _text(payload).lstrip().startswith(("{", "[")) else _rows(payload, (("response", "docs"), ("docs",)))
    def one(row, loc):
        native = _require_text(row.get("hgnc_id"), "hgnc_id")
        if not re.fullmatch(r"HGNC:[1-9][0-9]*", native):
            raise ImportProblem("invalid_identifier", native)
        symbol = _require_text(row.get("symbol"), "symbol")
        status = row.get("status")
        if status not in {"Approved", "Entry Withdrawn"}:
            raise ImportProblem("unknown_hgnc_status", "HGNC status must be Approved or Entry Withdrawn")
        active, aliases = status == "Approved", []
        if row.get("name"):
            aliases.append(ctx.alias(row["name"], "exact" if active else "unverified", source_field="name"))
        for field in ("alias_symbol", "alias_name", "prev_symbol", "prev_name"):
            for value in _list_strings(row.get(field)):
                aliases.append(ctx.alias(value, "related", source_field=field,
                                         temporal_scope="historical" if field.startswith("prev_") else "unspecified"))
        ctx.entity(native, "target", symbol, [ctx.identifier("HGNC", native.split(":")[1], scope="gene")],
                   loc, aliases=aliases, attributes={
                       "target_type": "gene", "granularity": "gene", "taxon": "NCBITaxon:9606",
                       "record_status": "active" if active else "withdrawn", "identity_eligible": active,
                       "locus_type": row.get("locus_type"),
                   })
        for field, prefix, predicate in (
            ("uniprot_ids", "UNIPROT", "encodes"), ("ensembl_gene_id", "ENSEMBL", "xref"),
            ("entrez_id", "NCBI_GENE", "xref"),
        ):
            for value in _list_strings(row.get(field)):
                ctx.relation(native, predicate, prefix + ":" + value, loc + "/" + field)
    ctx.rowwise(rows, one)


def _uniprot(ctx, payload):
    tsv = isinstance(payload, (str, bytes)) and not _text(payload).lstrip().startswith(("{", "["))
    rows = _tsv(payload) if tsv else _rows(payload, (("results",),))
    def one(row, loc):
        native = row.get("isoformAccession") or row.get("primaryAccession") or row.get("Entry")
        native = _require_text(native, "primaryAccession/Entry")
        if not UNIPROT_ID.fullmatch(native):
            raise ImportProblem("invalid_identifier", native)
        eid = "UNIPROT:" + native
        desc = row.get("proteinDescription") or {}
        if not isinstance(desc, dict):
            raise ImportProblem("invalid_protein_description", "proteinDescription must be an object")
        rec = desc.get("recommendedName") or {}
        if not isinstance(rec, dict):
            raise ImportProblem("invalid_recommended_name", "recommendedName must be an object")
        full = rec.get("fullName") or {}
        if not isinstance(full, dict):
            raise ImportProblem("invalid_protein_name", "recommendedName.fullName must be an object")
        label, aliases = full.get("value") or row.get("Protein names") or native, []
        for name in desc.get("alternativeNames") or []:
            if not isinstance(name, dict) or not isinstance(name.get("fullName", {}), dict):
                raise ImportProblem("invalid_protein_name", "alternativeNames must be objects")
            value = (name.get("fullName") or {}).get("value")
            if value:
                aliases.append(ctx.alias(value, "exact", source_field="proteinDescription.alternativeNames"))
        if row.get("uniProtkbId") or row.get("Entry Name"):
            aliases.append(ctx.alias(row.get("uniProtkbId") or row["Entry Name"], "related", source_field="uniProtkbId"))
        organism = row.get("organism") or {}
        taxon = organism.get("taxonId") if isinstance(organism, dict) else None
        taxon = taxon or row.get("Organism (ID)")
        if taxon is None:
            raise ImportProblem("taxon_required", "Protein identity requires an explicit organism taxonId")
        taxon = _positive_id(taxon, "taxonId")
        attrs = {
            "target_type": "protein", "granularity": "protein_isoform" if "-" in native else "protein_entry",
            "taxon": "NCBITaxon:" + taxon, "entry_type": row.get("entryType") or row.get("Status"),
            "gene_names": copy.deepcopy(row.get("genes") or row.get("Gene Names") or []),
            "sequence": copy.deepcopy(row.get("sequence")),
        }
        ctx.entity(eid, "target", label, [ctx.identifier("UNIPROT", native, scope=attrs["granularity"])],
                   loc, aliases=aliases, attributes=attrs)
        if "-" in native:
            ctx.relation(eid, "isoform_of", "UNIPROT:" + native.split("-")[0], loc + "/isoformAccession")
        for secondary in _list_strings(row.get("secondaryAccessions")):
            # Secondary accessions can be one-to-many after demerging.
            ctx.relation(eid, "secondary_accession", "UNIPROT:" + secondary, loc + "/secondaryAccessions")
        for comment in row.get("comments") or []:
            if isinstance(comment, dict) and comment.get("commentType") == "ALTERNATIVE PRODUCTS":
                for isoform in comment.get("isoforms") or []:
                    if not isinstance(isoform, dict):
                        raise ImportProblem("invalid_isoform", "isoforms must be objects")
                    for alt in _list_strings(isoform.get("isoformIds")):
                        ctx.relation(eid, "has_isoform", "UNIPROT:" + alt, loc + "/comments")
    ctx.rowwise(rows, one)


def _ontology(ctx, payload):
    obj = _json(payload)
    if not isinstance(obj, dict) or not isinstance(obj.get("graphs"), list):
        raise ImportProblem("unsupported_ontology_format", "Expected OBOGraph JSON with graphs/nodes/edges")
    for gi, graph in enumerate(obj["graphs"]):
        gloc = f"/graphs/{gi}"
        if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
            ctx.reject("invalid_graph", "Each OBOGraph requires a nodes array", locator=gloc, raw=graph)
            continue
        def one(node, loc):
            if node.get("type") not in {None, "CLASS"}:
                raise ImportProblem("unsupported_ontology_node_type", "Only CLASS nodes are projected")
            native = _curie(node.get("id"))
            default = "indication" if ctx.provider in {"mondo", "doid"} else None
            kind = _typed_kind(ctx.source, native, node.get("kind"), default)
            label = _require_text(node.get("lbl"), "lbl")
            meta = node.get("meta") or {}
            if not isinstance(meta, dict):
                raise ImportProblem("invalid_node_metadata", "meta must be an object")
            deprecated = meta.get("deprecated") is True or meta.get("deprecated") == "true"
            aliases = []
            for syn in meta.get("synonyms") or []:
                if not isinstance(syn, dict):
                    raise ImportProblem("invalid_synonym", "Ontology synonyms require objects with val/pred")
                pred = syn.get("pred") or ""
                localpred = pred.rsplit("#", 1)[-1].rsplit("/", 1)[-1]
                exact = localpred in {"hasExactSynonym", "oboInOwl:hasExactSynonym"}
                relation = "exact" if exact and not deprecated else "related" if pred else "unverified"
                aliases.append(ctx.alias(syn.get("val"), relation, syn.get("lang"),
                                         native_predicate=pred, native_xrefs=copy.deepcopy(syn.get("xrefs", []))))
            namespace, sep, value = native.partition(":")
            if not sep or not value:
                raise ImportProblem("identifier_namespace_required", "Ontology identifier requires a URI or CURIE namespace")
            ctx.entity(native, kind, label, [ctx.identifier(namespace, value, scope="ontology_class")],
                       loc, aliases=aliases, attributes={
                           "granularity": "ontology_class", "record_status": "obsolete" if deprecated else "active",
                           "identity_eligible": not deprecated, "definition": copy.deepcopy(meta.get("definition")),
                           "native_meta": copy.deepcopy(meta), "native_uri": node.get("id"),
                       })
            for xref in meta.get("xrefs") or []:
                value = xref.get("val") if isinstance(xref, dict) else xref
                if value:
                    ctx.relation(native, "xref", _curie(value), loc + "/meta/xrefs")
        ctx.rowwise([(f"{gloc}/nodes/{i}", node) for i, node in enumerate(graph["nodes"])], one)
        for ei, edge in enumerate(graph.get("edges") or []):
            loc = f"{gloc}/edges/{ei}"
            try:
                if not isinstance(edge, dict):
                    raise ImportProblem("invalid_edge", "Edges must be objects")
                sub, obj_id = _curie(edge.get("sub")), _curie(edge.get("obj"))
                pred = _require_text(edge.get("pred"), "pred")
                # Native mapping semantics are preserved, never upgraded to sameAs.
                ctx.relation(sub, pred, obj_id, loc, native_edge=copy.deepcopy(edge))
            except ImportProblem as exc:
                ctx.reject(exc.code, str(exc), locator=loc, raw=edge)
        for field in ("equivalentNodesSets", "logicalDefinitionAxioms", "domainRangeAxioms", "propertyChainAxioms"):
            if graph.get(field):
                ctx.diag("unprojected_graph_axiom",
                         field + " retained verbatim in raw_import; not expanded into identity edges",
                         locator=gloc + "/" + field)


def _mesh(ctx, payload):
    raw = _text(payload)
    if re.search(r"<!\s*ENTITY\b", raw, flags=re.I):
        raise ImportProblem("xml_dtd_not_allowed", "Entity declarations are not accepted")
    # Standard NLM XML declares an external SYSTEM DTD. It is not fetched or
    # interpreted: remove only a complete declaration with no internal subset.
    doctype = re.compile(r"""<!DOCTYPE\s+[A-Za-z_:][A-Za-z0-9_.:-]*\s+SYSTEM\s+(?:"[^"]*"|'[^']*')\s*>""", re.I)
    parse_text, declarations = doctype.subn("", raw)
    if re.search(r"<!\s*DOCTYPE\b", parse_text, flags=re.I):
        raise ImportProblem("xml_dtd_not_allowed", "Internal or unsupported DTD declarations are not accepted")
    if declarations:
        ctx.diag("external_dtd_not_loaded", "External SYSTEM DTD retained in snapshot but not fetched or interpreted",
                 severity="info")
    try:
        tree = ET.fromstring(parse_text)
    except ET.ParseError as exc:
        raise ImportProblem("malformed_xml", str(exc)) from exc
    for element in tree.iter():
        language = element.get("{http://www.w3.org/XML/1998/namespace}lang")
        if language and not language.lower().startswith("en"):
            permits = ctx.result["raw_import"].get("entitlement_attestations", {})
            if "mesh_translation" not in permits:
                raise ImportProblem("mesh_translation_entitlement_required",
                                    "Non-English MeSH content requires separate explicit translation entitlement")
        if "}" in element.tag:
            element.tag = element.tag.rsplit("}", 1)[-1]
    shapes = {
        "DescriptorRecord": ("DescriptorUI", "DescriptorName", "mesh_descriptor"),
        "SupplementalRecord": ("SupplementalRecordUI", "SupplementalRecordName", "mesh_supplemental_record"),
        "QualifierRecord": ("QualifierUI", "QualifierName", "mesh_qualifier"),
    }
    records = [element for element in tree.iter() if element.tag in shapes]
    if not records:
        raise ImportProblem("unsupported_mesh_xml", "No MeSH Descriptor/Supplemental/Qualifier records found")
    for ri, record in enumerate(records):
        loc = f"/{record.tag}[{ri}]"
        def xmltext(element, path):
            return element.findtext(path, default="").strip()
        def valid_ui(value):
            if not MESH_UI.fullmatch(value):
                raise ImportProblem("invalid_mesh_identifier", value or "missing MeSH UI")
            return value
        ne, nr = len(ctx.result["entities"]), len(ctx.result["relations"])
        ctx._current_record_hash = hashlib.sha256(ET.tostring(record, encoding="utf-8")).hexdigest()
        try:
            idfield, namefield, granularity = shapes[record.tag]
            native = valid_ui(xmltext(record, idfield))
            label = xmltext(record, namefield + "/String")
            kind = _typed_kind(ctx.source, "MESH:" + native)
            eid = "MESH:" + native
            ctx.entity(eid, kind, label, [ctx.identifier("MESH", native, scope=granularity)], loc,
                       attributes={"granularity": granularity, "identity_eligible": False,
                                   "tree_numbers": [node.text for node in record.findall("./TreeNumberList/TreeNumber")]})
            concepts = record.findall("./ConceptList/Concept")
            if not concepts:
                raise ImportProblem("mesh_concepts_missing", "A MeSH record requires at least one explicitly identified Concept")
            for ci, concept in enumerate(concepts):
                c_loc = loc + f"/ConceptList/Concept[{ci}]"
                cui = valid_ui(xmltext(concept, "ConceptUI"))
                if not cui.startswith("M"):
                    raise ImportProblem("invalid_mesh_concept_identifier", "ConceptUI must use the M namespace")
                cid = "MESH:" + cui
                ckind = _typed_kind(ctx.source, cid, default=kind)
                aliases = []
                for ti, term in enumerate(concept.findall("./TermList/Term")):
                    term_id = xmltext(term, "TermUI")
                    if term_id:
                        valid_ui(term_id)
                        if not term_id.startswith("T"):
                            raise ImportProblem("invalid_mesh_term_identifier", "TermUI must use the T namespace")
                    language = term.get("{http://www.w3.org/XML/1998/namespace}lang") or ctx.source.get("language", "en")
                    aliases.append(ctx.alias(xmltext(term, "String"), "exact", language,
                                             term_id="MESH:" + term_id if term_id else None,
                                             source_field=c_loc + f"/TermList/Term[{ti}]"))
                ctx.entity(cid, ckind, xmltext(concept, "ConceptName/String"),
                           [ctx.identifier("MESH", cui, scope="concept")], c_loc, aliases=aliases,
                           attributes={"granularity": "mesh_concept", "descriptor_id": eid,
                                       "scope_note": xmltext(concept, "ScopeNote"),
                                       "registry_number_raw": xmltext(concept, "RegistryNumber")})
                ctx.relation(cid, "preferred_concept_of" if concept.get("PreferredConceptYN") == "Y" else "concept_of",
                             eid, c_loc)
            for relation in record.findall(".//ConceptRelation"):
                first = valid_ui(xmltext(relation, "Concept1UI"))
                second = valid_ui(xmltext(relation, "Concept2UI"))
                native_pred = relation.get("RelationName")
                pred = {"NRW": "narrower_than", "BRD": "broader_than", "REL": "related_to"}.get(native_pred)
                if pred is None:
                    raise ImportProblem("unknown_mesh_relation", str(native_pred))
                # NLM: Concept2 has RelationName WITH RESPECT TO Concept1.
                ctx.relation("MESH:" + second, pred, "MESH:" + first, loc + "/ConceptRelation",
                             native_relation=native_pred)
            for heading in record.findall(".//HeadingMappedTo/DescriptorReferredTo/DescriptorUI"):
                if heading.text:
                    ctx.relation(eid, "indexing_mapped_to", "MESH:" + valid_ui(heading.text.strip()),
                                 loc + "/HeadingMappedTo")
        except (ImportProblem, ValueError, TypeError, AttributeError, IndexError) as exc:
            del ctx.result["entities"][ne:]
            del ctx.result["relations"][nr:]
            ctx.reject(exc.code if isinstance(exc, ImportProblem) else "malformed_mesh_record",
                       str(exc), locator=loc, raw=ET.tostring(record, encoding="unicode"))
        finally:
            ctx._current_record_hash = None


def _restricted_records(ctx, payload):
    """Entitled local projection only; not a parser for proprietary dump formats."""
    def one(row, loc):
        native = _require_text(row.get("id"), "id")
        kind = _typed_kind(ctx.source, native, row.get("kind"))
        label = _require_text(row.get("label"), "label")
        aliases = []
        for alias in row.get("aliases") or []:
            if not isinstance(alias, dict):
                raise ImportProblem("explicit_alias_scope_required", "Restricted projections need scoped alias objects")
            relation = alias.get("relation")
            if relation not in {"exact", "related", "unverified"}:
                raise ImportProblem("explicit_alias_scope_required", "alias.relation is required")
            aliases.append(ctx.alias(alias.get("text"), relation, alias.get("language")))
        namespace = ctx.provider.upper()
        value = native.split(":", 1)[1] if native.startswith(namespace + ":") else native
        attrs = copy.deepcopy(row.get("attributes") or {})
        if not isinstance(attrs, dict):
            raise ImportProblem("invalid_attributes", "attributes must be an object")
        if ctx.provider == "meddra":
            level = row.get("level")
            if level not in {"LLT", "PT", "HLT", "HLGT", "SOC"} or not re.fullmatch(r"[0-9]{8}", value):
                raise ImportProblem("meddra_granularity_required", "MedDRA projection requires eight-digit ID and explicit LLT/PT/HLT/HLGT/SOC level")
            attrs["granularity"] = "meddra_" + level
            attrs["native_level"] = level
            attrs["identity_eligible"] = level in {"LLT", "PT"}
        elif ctx.provider == "atc":
            if not re.fullmatch(r"[A-Z](?:[0-9]{2}(?:[A-Z](?:[A-Z](?:[0-9]{2})?)?)?)?", value):
                raise ImportProblem("invalid_atc_code", value)
            attrs["granularity"] = "atc_level_" + str({1: 1, 3: 2, 4: 3, 5: 4, 7: 5}[len(value)])
            attrs["identity_eligible"] = False
        elif ctx.provider == "snomed":
            if not re.fullmatch(r"[1-9][0-9]{5,17}", value):
                raise ImportProblem("invalid_snomed_identifier", "SCTID syntax requires 6-18 decimal digits")
            attrs.setdefault("granularity", "snomed_concept")
            attrs["identifier_validation"] = "syntax_only; existence and check digit not verified here"
        attrs["entitled_local_projection"] = True
        ctx.entity(namespace + ":" + value, kind, label, [ctx.identifier(namespace, value, scope=attrs["granularity"])],
                   loc, aliases=aliases, attributes=attrs)
    ctx.rowwise(_rows(payload, (("records",),)), one)
    ctx.diag("restricted_projection_only", "Only caller-supplied JSON projections supported; no proprietary dump bundled",
             severity="info")


def import_records(provider, payload, *, source, entitlements=None):
    """Project a supplied snapshot into the common catalog contract.

    source requires id, url, version, available_at, license, status. All input is
    retained in raw_import; malformed records appear in rejected_records.
    Python dict/list checksums describe canonical JSON, not original wire bytes.
    Actual bytes/text are hashed unchanged.

    Restricted imports require e.g. entitlements={"meddra": {
        "allowed": True, "scope": "local_import", "source_id": source["id"],
        "version": source["version"], "evidence": "organization-license-record"
    }}. This records a caller attestation, never grants or verifies legal rights.
    """
    if not isinstance(provider, str):
        raise TypeError("provider must be a string")
    provider = PROVIDER_ALIASES.get(provider.strip().lower(), provider.strip().lower())
    ctx = _Import(provider, payload, source)
    ctx.source_gate()
    if ctx._blocked:
        return ctx.finish()
    try:
        policy_doc = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        policy = policy_doc["providers"].get(provider)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        ctx.fail("policy_unavailable", "Cannot read local standards policy: " + str(exc))
        return ctx.finish()
    if not isinstance(policy, dict):
        ctx.fail("unsupported_provider", provider)
        return ctx.finish()
    ctx.result["raw_import"]["policy_version"] = policy_doc["policy_version"]
    ctx.entitlement_gate(policy, entitlements)
    if ctx._blocked:
        return ctx.finish()
    parsers = {
        "chembl": _chembl, "pubchem": _pubchem, "rxnorm": _rxnorm, "hgnc": _hgnc,
        "uniprot": _uniprot, "mondo": _ontology, "doid": _ontology, "ncit": _ontology,
        "ontology": _ontology, "mesh": _mesh,
        "atc": _restricted_records, "meddra": _restricted_records, "snomed": _restricted_records,
    }
    parser = parsers.get(provider)
    if parser is None:
        ctx.fail("unsupported_format", "No executable adapter claimed for " + provider)
        return ctx.finish()
    try:
        parser(ctx, payload)
    except (ImportProblem, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        ctx.fail(exc.code if isinstance(exc, ImportProblem) else "malformed_payload", str(exc))
    return ctx.finish()
