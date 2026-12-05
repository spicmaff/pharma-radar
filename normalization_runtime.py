"""Mandatory lossless normalization for ordinary query events.

Source occurrences are not a production chemical ontology. Only already
documented aliases, or an explicitly configured verified catalog, can establish
canonical identity. Legacy candidate hypotheses remain visible when unresolved.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from datetime import date
from functools import lru_cache
import base64
import hashlib
import json
from pathlib import Path
import time
from urllib.parse import urlsplit

from biomedical_normalization.adapters import normalize_record
from biomedical_normalization.contract import VERSION as CONTRACT, HARD_FIELDS, digest, validate_bundle, validate_catalog, date_bounds
from biomedical_normalization.service import NormalizationService

VERSION = "normalization-runtime/1"
SOURCE_HOSTS = {"pubmed.ncbi.nlm.nih.gov", "eutils.ncbi.nlm.nih.gov", "clinicaltrials.gov", "www.clinicaltrials.gov", "www.fda.gov", "fda.gov",
                "www.accessdata.fda.gov", "www.ema.europa.eu", "ema.europa.eu",
                "euclinicaltrials.eu", "www.clinicaltrialsregister.eu", "clinicaltrialsregister.eu"}


def _hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _kind(event):
    return "molecule" if event.get("kind") == "molecule" else "product"


def _values(event):
    values = event.get("interventions") or event.get("product_names") or [event.get("name", "")]
    return values if isinstance(values, list) else [values]


def _text(value):
    return str(value.get("text", value.get("name", ""))) if isinstance(value, dict) else str(value)


def _attrs(event, value=None):
    attrs = deepcopy(event.get("identity_attributes") or {})
    if not isinstance(attrs, dict):
        attrs = {"invalid_identity_attributes": deepcopy(attrs)}
    # Query events use top-level route for a recommended research action.
    # Only explicitly typed administration metadata may occupy identity.route.
    for field in HARD_FIELDS:
        if field != "route" and field in event and field not in attrs:
            attrs[field] = deepcopy(event[field])
    if "route" not in attrs and event.get("route_of_administration") is not None:
        attrs["route"] = deepcopy(event["route_of_administration"])
    if isinstance(value, dict) and isinstance(value.get("attributes"), dict):
        attrs.update(deepcopy(value["attributes"]))
    return attrs


def _source(event, index):
    url = event.get("url") or ""
    version = event.get("source_version") or event.get("source_available_at") or event.get("date")
    candidates = [v for v in (event.get("source_available_at"), event.get("available_by"),
                              event.get("source_version"), event.get("date")) if date_bounds(v)]
    available = max(candidates, key=lambda x: date_bounds(x)[1]) if candidates else None
    try:
        recognized = urlsplit(url).hostname in SOURCE_HOSTS and url.startswith("https://")
    except (ValueError, TypeError):
        recognized = False
    source_hash = event.get("source_snapshot_sha256")
    valid_hash = isinstance(source_hash, str) and len(source_hash) == 64 and all(c in "0123456789abcdef" for c in source_hash)
    return {"id": "runtime-source:" + digest([index, event]), "url": url,
            "version": str(version) if version is not None else "event-projection:" + digest(event),
            "available_at": available, "status": "verified" if recognized and available and valid_hash else "unverified",
            "license": "source occurrence retained; no redistribution or ontology entitlement inferred",
            "source_snapshot_sha256": source_hash if valid_hash else None,
            "snapshot_hash_kind": event.get("source_snapshot_hash_kind", "supplied_snapshot_representation_not_inferred") if valid_hash else "not_supplied",
            "source_record_id": event.get("source_record_id") or event.get("nct"),
            "source_locator": event.get("source_locator") or "query-event-projection",
            "identity_scope": "source_occurrence_only", "synthetic": False}



# A single pre-existing public Pro3 source snapshot is admitted at ingredient
# granularity. Other registries are not silently unioned into a canonical ID.
DEFAULT_SOURCE_ARTIFACTS = (
    {
        "path": "fixtures/biomedical_runtime/rxnorm_olaparib_1597582.json",
        "artifact_sha256": "770bc7a28abd9a57eacb27f7acf88121b41914408df8d6f6e63cc9740c5f15e3",
        "raw_sha256": "73e0491cb0fab747eb394890c8d53b78ff9075c2628a500e3d9d849021b1f29e",
        "provider": "rxnorm",
        "entity_ids": ["RXNORM:1597582"],
        "allowed_kind": "molecule",
    },
)


def _verified_source_catalogs():
    """Replay pinned public bytes; preserve their original first-known cutoff."""
    from biomedical_normalization.standards import import_records
    accepted = []
    for spec in DEFAULT_SOURCE_ARTIFACTS:
        path = Path(__file__).parent / spec["path"]
        artifact = path.read_bytes()
        if hashlib.sha256(artifact).hexdigest() != spec["artifact_sha256"]:
            raise ValueError("Pinned normalization source artifact hash mismatch")
        saved = json.loads(artifact)
        raw = saved.get("raw_import", {})
        payload = raw.get("payload", {})
        if raw.get("hash_basis") != "original_bytes" or payload.get("encoding") != "base64":
            raise ValueError("Pinned normalization source requires preserved original bytes")
        data = base64.b64decode(payload["value"], validate=True)
        if hashlib.sha256(data).hexdigest() != spec["raw_sha256"] or raw.get("sha256") != spec["raw_sha256"]:
            raise ValueError("Pinned normalization source raw hash mismatch")
        replay = import_records(spec["provider"], data, source=deepcopy(raw["source_input"]))
        if replay.get("import_status") != "accepted" or not validate_catalog(replay)["valid"]:
            raise ValueError("Pinned normalization source failed its native importer")
        if any(saved.get(key) != replay.get(key) for key in ("entities", "sources", "relations")):
            raise ValueError("Pinned normalization source projection differs from native bytes")
        if (sorted(e["id"] for e in replay["entities"]) != spec["entity_ids"]
                or any(e["kind"] != spec["allowed_kind"] for e in replay["entities"])
                or any(s.get("synthetic") for s in replay["sources"])):
            raise ValueError("Pinned normalization source scope mismatch")
        accepted.append({
            "artifact": spec["path"], "artifact_sha256": spec["artifact_sha256"],
            "raw_sha256": spec["raw_sha256"],
            "selection_scope": "native_ingredient_identity_only_no_cross_registry_union",
            "source_available_at": [s["available_at"] for s in replay["sources"]],
            "catalog": replay,
        })
    return accepted


def _curated_catalog():
    """Import the existing, dated factual alias file, never test ontology fixtures."""
    path = Path(__file__).parent / "fixtures" / "active_moiety_aliases.json"
    records = json.loads(path.read_text(encoding="utf-8"))
    catalog = {"schema_version": CONTRACT, "entities": [], "sources": [], "relations": []}
    for record in records:
        if (record.get("scope") != "active_moiety" or not record.get("available_by")
                or not record.get("url") or not record.get("locator")):
            continue
        sid = "curated-alias-source:" + digest(record)
        catalog["sources"].append({"id": sid, "url": record["url"], "version": record["available_by"],
            "available_at": record["available_by"], "license": "repository-curated factual alias mapping",
            "status": "verified", "locator": record["locator"], "synthetic": False,
            "authority": record.get("authority"), "curation_record_sha256": digest(record),
            "curation_file_sha256": _hash_file(path),
            "snapshot_hash_kind": "curation_record_not_HTTP_bytes"})
        kind = "molecule" if record.get("kind") == "molecule" else "product"
        eid = "curated-active-moiety:" + digest([kind, record["name"], record["scope"]])
        catalog["entities"].append({"id": eid, "kind": kind, "label": record["name"],
            "aliases": [{"text": name, "relation": "exact", "source_ids": [sid]}
                        for name in record.get("aliases", [])],
            "identifiers": [], "source_ids": [sid],
            "attributes": {"granularity": "active_moiety", "identity_eligible": True}})
    # Retain full public source snapshots, including original bytes, in every
    # normalization bundle. Their dates and native IDs remain unchanged.
    snapshots = _verified_source_catalogs()
    catalog["source_catalog_snapshots"] = deepcopy(snapshots)
    for snapshot in snapshots:
        for key in ("entities", "sources", "relations"):
            catalog[key].extend(deepcopy(snapshot["catalog"][key]))
    # Additional records must be deliberately provided in this run's own data root.
    import store
    configured = Path(store.DATA) / "normalization" / "catalog.json"
    if configured.exists():
        if configured.is_symlink() or configured.resolve().parent != configured.parent.resolve():
            raise ValueError("Normalization catalog must be an ordinary local data file")
        additional = json.loads(configured.read_text(encoding="utf-8"))
        check = validate_catalog(additional)
        if not check["valid"]:
            raise ValueError("Configured catalog invalid: " + ";".join(check["issues"]))
        for key in ("entities", "sources", "relations"):
            known = {r["id"]: r for r in catalog[key]}
            for row in additional[key]:
                if row["id"] in known and known[row["id"]] != row:
                    raise ValueError("Conflicting configured catalog ID: " + row["id"])
                if row["id"] not in known:
                    catalog[key].append(row)
                    known[row["id"]] = row
    check = validate_catalog(catalog)
    if not check["valid"]:
        raise ValueError("Runtime catalog invalid: " + ";".join(check["issues"]))
    return catalog, _hash_file(path)


@lru_cache(maxsize=4)
def _service(serialized):
    return NormalizationService(json.loads(serialized))


def _projection(event):
    kind = _kind(event)
    record = {kind: [{"text": _text(v), "attributes": _attrs(event, v),
                       "identifiers": deepcopy(v.get("identifiers") or event.get("identifiers") or []) if isinstance(v, dict) else deepcopy(event.get("identifiers") or [])}
                      for v in _values(event)], "raw_event": deepcopy(event)}
    for field, source_field in (("indication", "conditions"), ("territory", "countries")):
        values = event.get(source_field)
        if isinstance(values, list):
            record[field] = [str(v) for v in values]
    if event.get("nct"):
        record["protocol"] = [{"text": str(event["nct"]),
                               "attributes": {"protocol_id": event["nct"]},
                               "identifiers": [{"namespace": "clinicaltrials.gov", "value": event["nct"]}]}]
    if event.get("date"):
        record["dates"] = [event["date"]]
    if event.get("therapy_line"):
        record["therapy_lines"] = [event["therapy_line"]]
    for field in ("quantities", "doses", "effects", "money", "populations"):
        if field in event:
            record[field] = deepcopy(event[field])
    return record


def normalize_query_items(items, as_of, query=None):
    """Return old-compatible groups/skipped/links plus a validated full bundle.

    Source-scoped normalization is executed for every event. Candidate grouping
    is retained as a provisional hypothesis if no admissible canonical identity
    exists; incompatible hard attributes and unqualified cell protocols split.
    """
    if not isinstance(items, list):
        raise ValueError("Query items must be an array")
    date.fromisoformat(as_of)
    started = time.monotonic()
    original_hash = digest(items)
    catalog, alias_hash = _curated_catalog()
    service = _service(json.dumps(catalog, ensure_ascii=False, sort_keys=True, allow_nan=False))
    combined = deepcopy(catalog)
    combined.update(raw=deepcopy(items), mentions=[], contexts=[], claims=[], diagnostics=[],
                    event_projections=[], input_occurrences=0)
    indexes = {key: {row["id"]: row for row in combined[key]}
               for key in ("entities", "sources", "relations", "mentions", "contexts", "claims")}
    mention_map = defaultdict(list)
    sanitized = []
    malformed = []
    invalid_normalization = {}
    adapter_calls = 0
    empty_service = NormalizationService({"schema_version": CONTRACT, "entities": [], "sources": [], "relations": []})
    for index, event in enumerate(items):
        if not isinstance(event, dict):
            malformed.append({"index": index, "raw": deepcopy(event), "reason": "malformed_event"})
            sanitized.append({"name": "", "kind": "unknown"})
            continue
        copy = deepcopy(event)
        copy.setdefault("name", "")
        copy.setdefault("kind", "unknown")
        vals = _values(event)
        copy["interventions"] = [_text(v) for v in vals]
        sanitized.append(copy)
        source = _source(event, index)
        try:
            if event.get("identity_attributes") is not None and not isinstance(event["identity_attributes"], dict):
                raise ValueError("identity_attributes must be an object")
            if any(isinstance(v, dict) and v.get("attributes") is not None
                   and not isinstance(v["attributes"], dict) for v in vals):
                raise ValueError("intervention attributes must be an object")
            adapter_calls += 1
            part = normalize_record(_projection(event), source=source, service=service, as_of=as_of)
        except (ValueError, TypeError, KeyError) as error:
            invalid_normalization[index] = str(error)
            # Retain malformed semantic metadata in raw and candidate hypotheses;
            # an empty identity catalog makes this fallback explicitly unresolved.
            fallback = {_kind(event): [{"text": _text(v)} for v in vals], "raw_event": deepcopy(event)}
            adapter_calls += 1
            part = normalize_record(fallback, source=source, service=empty_service, as_of=as_of)
            combined["diagnostics"].append({"index": index, "code": "invalid_identity_metadata",
                                             "reason": str(error), "identity_admitted": False})
        for position, value in enumerate(vals):
            # An observed product label is a source instance, never an invented
            # global chemical identity or cross-registry sameAs.
            occurrence = {"id": "source-product:" + digest([source["id"], position, value]),
                          "kind": _kind(event), "label": _text(value) or "[unlabelled occurrence]",
                          "aliases": [], "identifiers": [], "source_ids": [source["id"]],
                          "attributes": dict(_attrs(event, value), source_instance=True,
                                             identity_eligible=False, source_event_index=index,
                                             occurrence_position=position)}
            part["entities"].append(occurrence)
        combined["input_occurrences"] += len(vals)
        combined["event_projections"].append({"index": index, "source_id": source["id"],
            "input_sha256": digest(event), "uninterpreted_fields": part.get("uninterpreted_fields", []),
            "adapter_manifest": part["manifest"]})
        for key in indexes:
            for row in part[key]:
                if row["id"] in indexes[key] and indexes[key][row["id"]] != row:
                    raise ValueError("Normalization bundle ID collision")
                if row["id"] not in indexes[key]:
                    indexes[key][row["id"]] = row
                    combined[key].append(row)
        for mention in part["mentions"]:
            if mention.get("kind") == _kind(event):
                mention_map[(index, mention["text"])].append(mention)
    # This function is deliberately retained as the legacy candidate hypothesis
    # generator. The ordinary pipeline calls this runtime wrapper, not vice versa.
    from decision_hub import identify
    legacy, skipped, old_links = identify(sanitized, as_of=as_of, query=query, normalizer=None)
    skipped.extend(malformed)
    groups, links = [], []
    resolution_receipts = []
    for group in legacy:
        entries = list(dict.fromkeys((i, label) for i, label, key in old_links if key == group["key"]))
        partitions = defaultdict(list)
        for i, label in entries:
            event = items[i]
            matches = [v for v in _values(event) if _text(v) == label] or [label]
            # Each occurrence stays in the source bundle, including repeated text.
            # Identical occurrence attributes need only one group-level lookup.
            seen_attributes = set()
            for value in matches:
                attrs = _attrs(event, value)
                identifiers = value.get("identifiers") if isinstance(value, dict) else event.get("identifiers")
                attr_key = digest([attrs, identifiers])
                if attr_key in seen_attributes:
                    continue
                seen_attributes.add(attr_key)
                if event.get("kind") == "cell":
                    # A cell product name does not link generations/manufacturers
                    # across unrelated protocols when the required fields are absent.
                    if not all(attrs.get(k) for k in ("manufacturer", "generation", "construct")):
                        attrs["protocol_id"] = event.get("nct") or event.get("source_record_id") or "event:" + str(i)
                hard = {k: attrs[k] for k in HARD_FIELDS if k in attrs and attrs[k] not in (None, "", [], {})}
                identifiers = value.get("identifiers") if isinstance(value, dict) else event.get("identifiers")
                resolver = empty_service if i in invalid_normalization else service
                request = {"text": group["name"], "kind": _kind(event), "attributes": attrs,
                           "identifiers": identifiers or []}
                if i in invalid_normalization:
                    request["identifiers"] = []
                resolution = resolver.resolve(request, as_of=as_of)
                if i in invalid_normalization:
                    resolution["runtime_input_error"] = invalid_normalization[i]
                partitions[digest([hard, identifiers or []])].append((i, label, hard, resolution))
        for signature, records in partitions.items():
            output = deepcopy(group)
            if len(partitions) > 1:
                output["key"] = digest([group["key"], signature])[:18]
            output["indices"] = list(dict.fromkeys(r[0] for r in records))
            output["aliases"] = list(dict.fromkeys(r[1] for r in records))
            if "dose_levels" in output:
                output["dose_levels"] = [d for d in output["dose_levels"] if d.get("index") in output["indices"]]
            canonical = {r[3].get("canonical_id") for r in records}
            resolved = len(canonical) == 1 and None not in canonical
            output["canonical_id"] = next(iter(canonical)) if resolved else None
            output["identity_status"] = "resolved" if resolved else "provisional_legacy_group"
            output["identity_context"] = records[0][2]
            output["effect_transfer_allowed"] = False
            output["normalization_manifest"] = service.manifest(as_of)
            output["normalization_mention_ids"] = sorted({m["id"] for i, label, _, _ in records
                                                         for m in mention_map[(i, label)]})
            output["normalization_resolution_ids"] = []
            if not resolved:
                # A curated name-level alias cannot validate a conflicting form,
                # generation or manufacturer; the original alias remains in raw.
                output.pop("identity_evidence", None)
            for i, label, _, resolution in records:
                rid = "group-resolution:" + digest([output["key"], i, label, resolution])
                output["normalization_resolution_ids"].append(rid)
                resolution_receipts.append({"id": rid, "group_key": output["key"], "index": i,
                    "raw_label": label, "resolution": resolution,
                    "candidate_group_is_identity_assertion": resolved})
                link = [i, label, output["key"]]
                if link not in links:
                    links.append(link)
            output["normalization_resolution_ids"] = list(dict.fromkeys(output["normalization_resolution_ids"]))
            groups.append(output)
    manifest = dict(service.manifest(as_of), runtime_version=VERSION, alias_file_sha256=alias_hash,
                    default_source_snapshots=[{k: deepcopy(v) for k, v in snapshot.items() if k != "catalog"}
                                              for snapshot in catalog.get("source_catalog_snapshots", [])],
                    input_events_sha256=original_hash, query_sha256=digest(query),
                    source_index_sha256=digest(combined["sources"]),
                    runtime_code_sha256=_hash_file(Path(__file__)),
                    adapter_code_sha256=_hash_file(Path(__file__).parent / "biomedical_normalization" / "adapters.py"),
                    method_sha256={p.name: _hash_file(p) for p in sorted(
                        (Path(__file__).parent / "biomedical_normalization").glob("*.py"))},
                    legacy_grouping_module_sha256=_hash_file(Path(__file__).parent / "decision_hub.py"))
    for group in groups:
        group["normalization_manifest"] = deepcopy(manifest)
    combined["manifest"] = manifest
    combined["group_resolutions"] = resolution_receipts
    combined["groups"] = deepcopy(groups)
    combined["skipped"] = deepcopy(skipped)
    combined["links"] = deepcopy(links)
    combined["integrity"] = validate_bundle(combined)
    if not combined["integrity"]["valid"]:
        raise ValueError("Invalid aggregate normalization bundle: " + ";".join(combined["integrity"]["issues"]))
    accounted = {i for group in groups for i in group["indices"]} | {s["index"] for s in skipped if "index" in s}
    combined["receipt"] = {
        "schema": VERSION, "normalization_service_executed": True,
        "record_adapter_invocations": adapter_calls,
        "group_resolution_invocations": len(resolution_receipts),
        "malformed_identity_events": len(invalid_normalization),
        "input_events": len(items), "input_occurrences": combined["input_occurrences"],
        "retained_original_occurrences": sum(len(v) for v in mention_map.values()),
        "legacy_candidate_groups": len(legacy), "output_candidate_groups": len(groups),
        "resolved_groups": sum(g["canonical_id"] is not None for g in groups),
        "provisional_groups": sum(g["canonical_id"] is None for g in groups),
        "all_input_events_accounted_for": accounted == set(range(len(items))),
        "raw_preserved": digest(combined["raw"]) == original_hash,
        "synthetic_catalog_allowed": False, "model_calls": 0, "external_requests": 0,
        "elapsed_ms": round((time.monotonic() - started) * 1000, 3),
        "source_catalog_import_invocations": len(catalog.get("source_catalog_snapshots", [])),
        "catalog_scope": "documented aliases, pinned public ingredient snapshot and explicitly configured local catalog; source occurrences retained separately",
    }
    return {"groups": groups, "skipped": skipped, "links": links, "bundle": combined,
            "normalization_manifest": manifest}
