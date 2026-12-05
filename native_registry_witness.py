"""Verbatim trial-level endpoint fields agreed by the posted results and protocol."""
import base64
import hashlib
import re
from datetime import date

from pharma_orchestra.contracts import digest
import source_snapshot_store

SCHEMA = "native-registry-primary-outcome/1"
FIELDS = {"endpoint": ("measure", "title"), "timeframe": ("timeFrame", "timeFrame")}


def outcome_fields(record, cutoff):
    protocol = record["protocolSection"]
    posted = (protocol.get("statusModule", {}).get("resultsFirstPostDateStruct") or {})
    if posted.get("type") != "ACTUAL" or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", posted.get("date") or ""):
        return {}
    if date.fromisoformat(posted["date"]) > date.fromisoformat(cutoff):
        return {}
    planned = (protocol.get("outcomesModule") or {}).get("primaryOutcomes") or []
    outcomes = (record.get("resultsSection", {}).get("outcomeMeasuresModule") or {}).get("outcomeMeasures") or []
    primary = [(i, o) for i, o in enumerate(outcomes) if o.get("type") == "PRIMARY"]
    if len(planned) != 1 or len(primary) != 1:
        return {}
    index, result = primary[0]
    if result.get("reportingStatus") != "POSTED":
        return {}
    if not isinstance(result.get("title"), str) or planned[0].get("measure") != result["title"]:
        return {}
    fields = {}
    for field, (protocol_key, result_key) in FIELDS.items():
        value = result.get(result_key)
        if isinstance(value, str) and 0 < len(value.strip()) <= 512 and planned[0].get(protocol_key) == value:
            fields[field] = dict(value=value, scope="trial_level_posted_primary_outcome",
                protocol_path="protocolSection.outcomesModule.primaryOutcomes[0]." + protocol_key,
                result_path=f"resultsSection.outcomeMeasuresModule.outcomeMeasures[{index}].{result_key}")
    return fields


def prepare(snapshots, semantic, requested, data_root):
    scope = semantic.get("retrieval", {})
    if len(snapshots) != 1 or not set(requested).intersection(FIELDS):
        return None, None
    sid, snapshot = next(iter(snapshots.items()))
    nct = snapshot["nct"]
    if scope.get("identifiers") != [nct] or not snapshot.get("primary_http_bytes_verified"):
        return None, None
    ref = snapshot.get("source_reference")
    cutoff = scope["end"]
    loaded = source_snapshot_store.load_ctgov_snapshot(ref, expected_nct=nct, as_of=cutoff, data_root=data_root)
    fields = outcome_fields(loaded["record"], cutoff)
    if not set(fields).intersection(requested):
        return None, None
    blob = dict(schema="ctgov-original-bytes-base64/1", body=base64.b64encode(loaded["raw_bytes"]).decode("ascii"))
    return dict(schema=SCHEMA, source_id=sid, reference=ref, artifact=digest(blob), fields=fields), blob


def verify(proof, manifest, semantic, store):
    ref = proof["reference"]
    scope = semantic["retrieval"]
    nct = ref["nct"]
    bound = manifest.get(proof["source_id"], {})
    if (proof.get("schema") != SCHEMA or len(manifest) != 1 or scope.get("identifiers") != [nct]
            or bound.get("nct") != nct or bound.get("primary_http_bytes_verified") is not True
            or bound.get("source_sha256") != ref.get("sha256")):
        raise ValueError("Native primary outcome source differs from the selected trial")
    source_snapshot_store._reference(ref, expected_nct=nct, as_of=scope["end"])
    blob = store.read_artifact(proof["artifact"])
    if blob.get("schema") != "ctgov-original-bytes-base64/1":
        raise ValueError("Invalid archived native primary record")
    raw = base64.b64decode(blob["body"], validate=True)
    if len(raw) != ref["byte_length"] or hashlib.sha256(raw).hexdigest() != ref["sha256"]:
        raise ValueError("Archived native primary record digest mismatch")
    record = source_snapshot_store._record(raw, nct=nct, registry_version=ref["registry_version"], as_of=scope["end"])
    if not proof["fields"] or proof["fields"] != outcome_fields(record, scope["end"]):
        raise ValueError("Native endpoint evidence does not reproduce from the registry bytes")
