"""Mandatory normalization integration checks; no network and no synthetic catalog.

Small adversarial event inputs are synthetic engineering examples. A separate
replay below uses the already supplied five public CT.gov snapshots.
"""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from biomedical_normalization.contract import validate_bundle
from decision_hub import identify
import normalization_runtime as nr


def event(name="Olaparib", nct="NCT00000001", kind="molecule", **more):
    item = dict(name=name, interventions=[name], kind=kind, nct=nct,
        source="ClinicalTrials.gov", url="https://clinicaltrials.gov/study/" + nct,
        source_version="2024-01-01", source_snapshot_sha256="a" * 64,
        date="2024-01-01", countries=["US"], conditions=["Breast Cancer"],
        event="trial_results", phase="PHASE3")
    item.update(more)
    return item


class MandatoryNormalization(unittest.TestCase):
    def test_existing_candidates_retained_with_explicit_provisional_identity(self):
        items = [event(), event("Unknown research code"), event(interventions=["Pemetrexed/Cisplatin", "Placebo"])]
        before = deepcopy(items)
        old, _, _ = identify(items, as_of="2026-12-04")
        out = nr.normalize_query_items(items, "2026-12-04")
        self.assertEqual(items, before)
        self.assertEqual({g["key"] for g in out["groups"]}, {g["key"] for g in old})
        self.assertEqual(out["bundle"]["raw"], items)
        self.assertTrue(validate_bundle(out["bundle"])["valid"])
        self.assertTrue(out["bundle"]["receipt"]["all_input_events_accounted_for"])
        for group in out["groups"]:
            if group["name"].lower() == "olaparib":
                self.assertEqual(group["canonical_id"], "RXNORM:1597582")
                self.assertEqual(group["identity_status"], "resolved")
            else:
                self.assertEqual(group["identity_status"], "provisional_legacy_group")
                self.assertIsNone(group["canonical_id"])

    def test_documented_alias_uses_real_source_and_never_synthetic_catalog(self):
        out = nr.normalize_query_items([event("Keytruda"), event("MK-3475", nct="NCT00000002")], "2026-12-04")
        self.assertEqual(len(out["groups"]), 1)
        group = out["groups"][0]
        self.assertEqual(group["name"], "pembrolizumab")
        self.assertEqual(group["identity_status"], "resolved")
        self.assertTrue(group["canonical_id"].startswith("curated-active-moiety:"))
        sources = out["bundle"]["sources"]
        self.assertTrue(any("accessdata.fda.gov" in s["url"] and s.get("locator") for s in sources))
        self.assertFalse(out["normalization_manifest"]["synthetic_evidence_allowed"])
        self.assertFalse(group["effect_transfer_allowed"])

    def test_known_alias_not_available_before_source_cutoff(self):
        out = nr.normalize_query_items([event("Keytruda")], "2013-01-01")
        self.assertIsNone(out["groups"][0]["canonical_id"])
        self.assertNotIn("identity_evidence", out["groups"][0])

    def test_same_name_incompatible_salts_or_manufacturers_do_not_merge(self):
        for field in ("salt", "manufacturer", "generation", "components"):
            a, b = event("Candidate X"), event("Candidate X", nct="NCT00000002")
            a["identity_attributes"] = {field: ["A"] if field == "components" else "A"}
            b["identity_attributes"] = {field: ["B"] if field == "components" else "B"}
            out = nr.normalize_query_items([a, b], "2026-12-04")
            self.assertEqual(len(out["groups"]), 2, field)
            self.assertEqual(sorted(g["indices"] for g in out["groups"]), [[0], [1]])
            self.assertNotEqual(out["groups"][0]["key"], out["groups"][1]["key"])

    def test_unqualified_cell_products_are_protocol_scoped(self):
        items = [event("CD19/CD22 CAR-T cells", kind="cell"),
                 event("CD19/CD22 CAR-T cells", nct="NCT00000002", kind="cell")]
        out = nr.normalize_query_items(items, "2026-12-04")
        self.assertEqual(len(out["groups"]), 2)
        self.assertTrue(all(g["canonical_id"] is None for g in out["groups"]))
        self.assertEqual({g["identity_context"]["protocol_id"] for g in out["groups"]},
                         {"NCT00000001", "NCT00000002"})

    def test_repeated_occurrences_controls_and_raw_extra_fields_are_retained(self):
        items = [event(interventions=["Olaparib", "Olaparib", "Placebo"],
                       future_metadata={"must": ["survive", None]})]
        out = nr.normalize_query_items(items, "2026-12-04")
        self.assertEqual(len(out["groups"]), 1)
        self.assertEqual(len(out["groups"][0]["normalization_mention_ids"]), 2)
        self.assertEqual(out["bundle"]["receipt"]["input_occurrences"], 3)
        self.assertEqual(out["bundle"]["receipt"]["retained_original_occurrences"], 3)
        self.assertEqual(out["bundle"]["raw"], items)
        self.assertTrue(any(s["reason"] == "control" for s in out["skipped"]))
        source_products = [e for e in out["bundle"]["entities"] if e["id"].startswith("source-product:")]
        self.assertEqual(len(source_products), 3)
        self.assertTrue(all(e["attributes"]["identity_eligible"] is False for e in source_products))

    def test_nested_intervention_attributes_do_not_disappear(self):
        items = [event(interventions=[
            {"name": "X", "attributes": {"manufacturer": "A", "generation": "1"}},
            {"name": "X", "attributes": {"manufacturer": "B", "generation": "2"}}])]
        out = nr.normalize_query_items(items, "2026-12-04")
        self.assertEqual(len(out["groups"]), 2)
        self.assertEqual({g["identity_context"]["manufacturer"] for g in out["groups"]}, {"A", "B"})
        self.assertEqual(out["bundle"]["receipt"]["retained_original_occurrences"], 2)

    def test_curated_alias_does_not_override_conflicting_form_scope(self):
        out = nr.normalize_query_items([event("Keytruda", identity_attributes={"form": "unknown-fixture-form"})], "2026-12-04")
        self.assertIsNone(out["groups"][0]["canonical_id"])
        self.assertNotIn("identity_evidence", out["groups"][0])
        self.assertTrue(any("catalog_missing_form" in (r["resolution"].get("issues") or [])
                            or "catalog_missing_form" in str(r["resolution"])
                            for r in out["bundle"]["group_resolutions"]))

    def test_query_filters_and_exclusions_are_preserved(self):
        query = {"start": "2023-01-01", "end": "2026-12-04", "countries": ["US"],
                 "kinds": ["molecule"], "event_classes": ["clinical"], "regulatory_classes": [],
                 "phases": ["PHASE3"]}
        items = [event(), event("Other", countries=["CN"]), event("Before", date="2020-01-01"),
                 event("Phase 1", phase="PHASE1"), event("Cells", kind="cell")]
        old, skipped, _ = identify(items, as_of=query["end"], query=query)
        out = nr.normalize_query_items(items, query["end"], query)
        self.assertEqual([g["name"] for g in out["groups"]], [g["name"] for g in old])
        self.assertEqual({(s["index"], s["reason"]) for s in out["skipped"]},
                         {(s["index"], s["reason"]) for s in skipped})
        self.assertEqual(out["bundle"]["raw"], items)
        self.assertEqual(out["normalization_manifest"]["query_sha256"], nr.digest(query))

    def test_manifest_changes_with_source_query_and_cutoff(self):
        item = event()
        first = nr.normalize_query_items([item], "2026-12-04")
        same = nr.normalize_query_items([item], "2026-12-04")
        self.assertEqual(first["normalization_manifest"], same["normalization_manifest"])
        changed = deepcopy(item); changed["source_snapshot_sha256"] = "b" * 64
        second = nr.normalize_query_items([changed], "2026-12-04")
        earlier = nr.normalize_query_items([item], "2025-01-01")
        self.assertNotEqual(first["normalization_manifest"], second["normalization_manifest"])
        self.assertNotEqual(first["normalization_manifest"], earlier["normalization_manifest"])
        self.assertIn("service.py", first["normalization_manifest"]["method_sha256"])

    def test_quantities_remain_typed_without_clinical_admission(self):
        item = event(quantities=[{"value": "0,5", "unit": "mg", "locale": "ru"}],
                     effects=[{"measure": "HR", "estimate": "0.7"}])
        out = nr.normalize_query_items([item], "2026-12-04")
        claims = out["bundle"]["claims"]
        self.assertTrue(any(c["kind"] == "quantities" for c in claims))
        self.assertTrue(any(c["kind"] == "effects" for c in claims))
        self.assertTrue(all(c["admission_ready"] is False for c in claims))

    def test_no_network_and_unknown_source_metadata_not_fabricated(self):
        item = event(); item.pop("source_snapshot_sha256")
        with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
            out = nr.normalize_query_items([item, None], "2026-12-04")
        source = next(s for s in out["bundle"]["sources"] if s["id"].startswith("runtime-source:"))
        self.assertEqual(source["status"], "unverified")
        self.assertIsNone(source["source_snapshot_sha256"])
        self.assertEqual(out["bundle"]["receipt"]["external_requests"], 0)
        self.assertTrue(out["bundle"]["receipt"]["all_input_events_accounted_for"])

    def test_malformed_identity_metadata_preserves_raw_and_provisional_candidates(self):
        for changed in ({"identity_attributes": ["invalid"]}, {"identifiers": "not-an-array"}):
            item = event("Keytruda", **changed)
            out = nr.normalize_query_items([item], "2026-12-04")
            self.assertEqual(len(out["groups"]), 1)
            self.assertIsNone(out["groups"][0]["canonical_id"])
            self.assertEqual(out["bundle"]["raw"], [item])
            self.assertEqual(out["bundle"]["receipt"]["malformed_identity_events"], 1)
            self.assertTrue(out["bundle"]["diagnostics"])

    def test_configured_catalog_is_explicit_and_never_mutated(self):
        import store
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "normalization" / "catalog.json"
            path.parent.mkdir()
            path.write_text(json.dumps({"schema_version": nr.CONTRACT, "entities": [], "sources": [], "relations": []}))
            before = path.read_bytes()
            with patch.object(store, "DATA", Path(directory)):
                out = nr.normalize_query_items([event()], "2026-12-04")
            self.assertEqual(path.read_bytes(), before)
            self.assertTrue(out["bundle"]["integrity"]["valid"])


    def test_research_action_route_never_splits_administration_identity(self):
        items = [event(route="Проверить сравнительный эффект и безопасность"),
                 event(route="Наблюдать до появления проверяемых результатов")]
        before = deepcopy(items)
        old, _, _ = identify(items, as_of="2026-12-04")
        out = nr.normalize_query_items(items, "2026-12-04")
        self.assertEqual(len(old), 1)
        self.assertEqual(len(out["groups"]), 1)
        self.assertEqual(out["groups"][0]["indices"], [0, 1])
        self.assertNotIn("route", out["groups"][0]["identity_context"])
        self.assertEqual(out["bundle"]["raw"], before)
        self.assertEqual(items, before)

    def test_explicit_administration_routes_remain_hard_identity_fields(self):
        for representation in ("identity_attributes", "route_of_administration", "intervention_attributes"):
            a, b = event("Candidate X"), event("Candidate X")
            a["route"], b["route"] = "Review effect", "Wait for results"
            for record, route in ((a, "oral"), (b, "intravenous")):
                if representation == "identity_attributes":
                    record["identity_attributes"] = {"route": route}
                elif representation == "route_of_administration":
                    record["route_of_administration"] = route
                else:
                    record["interventions"] = [{"name": "Candidate X", "attributes": {"route": route}}]
            out = nr.normalize_query_items([a, b], "2026-12-04")
            self.assertEqual(len(out["groups"]), 2, representation)
            self.assertEqual({g["identity_context"]["route"] for g in out["groups"]},
                             {"oral", "intravenous"}, representation)
            self.assertEqual(out["bundle"]["raw"], [a, b])

    def test_pinned_public_rxnorm_native_bytes_are_used_and_retained(self):
        import base64
        out = nr.normalize_query_items([event()], "2026-12-04")
        group = out["groups"][0]
        self.assertEqual(group["canonical_id"], "RXNORM:1597582")
        self.assertFalse(group["effect_transfer_allowed"])
        snapshots = out["bundle"]["source_catalog_snapshots"]
        self.assertEqual(len(snapshots), 1)
        raw = snapshots[0]["catalog"]["raw_import"]
        payload = base64.b64decode(raw["payload"]["value"], validate=True)
        self.assertEqual(hashlib.sha256(payload).hexdigest(),
                         "73e0491cb0fab747eb394890c8d53b78ff9075c2628a500e3d9d849021b1f29e")
        self.assertEqual(json.loads(payload)["properties"]["tty"], "IN")
        self.assertEqual(snapshots[0]["catalog"]["entities"][0]["kind"], "molecule")
        self.assertEqual(out["normalization_manifest"]["default_source_snapshots"][0]["raw_sha256"],
                         raw["sha256"])
        self.assertFalse(out["normalization_manifest"]["synthetic_evidence_allowed"])
        self.assertTrue(validate_bundle(out["bundle"])["valid"])

    def test_rxnorm_snapshot_does_not_invent_prior_availability_product_or_form(self):
        cases = [(event(), "2026-12-03"),
                 (event(kind="product"), "2026-12-04"),
                 (event(identity_attributes={"form": "tablet"}), "2026-12-04")]
        for item, cutoff in cases:
            out = nr.normalize_query_items([item], cutoff)
            self.assertEqual(len(out["groups"]), 1)
            self.assertIsNone(out["groups"][0]["canonical_id"])
            self.assertFalse(out["groups"][0]["effect_transfer_allowed"])
            self.assertEqual(out["bundle"]["raw"], [item])

    def test_pinned_source_tampering_is_rejected_without_fallback_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            altered = Path(directory) / "changed.json"
            original = Path(nr.__file__).parent / nr.DEFAULT_SOURCE_ARTIFACTS[0]["path"]
            data = json.loads(original.read_text())
            data["entities"][0]["label"] = "Different molecule"
            altered.write_text(json.dumps(data))
            specs = deepcopy(nr.DEFAULT_SOURCE_ARTIFACTS)
            specs[0]["path"] = str(altered)
            with patch.object(nr, "DEFAULT_SOURCE_ARTIFACTS", specs):
                with self.assertRaisesRegex(ValueError, "artifact hash mismatch"):
                    nr.normalize_query_items([event()], "2026-12-04")


    def test_saved_public_registry_snapshots_are_replayed_losslessly(self):
        result = real_source_replay()
        self.assertEqual(result["snapshots"], 5)
        self.assertGreater(result["events"], 0)
        self.assertTrue(result["receipt"]["raw_preserved"])
        self.assertTrue(result["receipt"]["all_input_events_accounted_for"])
        self.assertEqual(result["receipt"]["input_occurrences"], result["receipt"]["retained_original_occurrences"])


def real_source_replay():
    """Run the actual event extractor and normalizer on supplied public snapshots."""
    import query_live
    folder = Path(__file__).parent / "fixtures" / "release_quantitative_v56"
    events, sources = [], []
    for path in sorted(folder.glob("NCT*.json.gz")):
        raw = gzip.decompress(path.read_bytes())
        payload = json.loads(raw)
        protocol = payload["protocolSection"]
        nct = protocol["identificationModule"]["nctId"]
        source_hash = hashlib.sha256(raw).hexdigest()
        rows = list(query_live._extract(payload, "2000-01-01", "2026-12-04",
                                       ["US", "JP", "CN"], ["molecule", "cell"]))
        for row in rows:
            row["source_record_id"] = nct
            row["source_snapshot_sha256"] = source_hash
            row["source_snapshot_hash_kind"] = "supplied_public_fixture_JSON_bytes"
            row["source_version"] = protocol["statusModule"].get("lastUpdatePostDateStruct", {}).get("date")
            row["source_locator"] = "protocolSection.armsInterventionsModule.interventions"
        events.extend(rows)
        sources.append({"nct": nct, "path": str(path.relative_to(Path(__file__).parent)),
                        "sha256": source_hash, "events": len(rows)})
    out = nr.normalize_query_items(events, "2026-12-04")
    return {"schema": "normalization-source-replay/1",
            "evidence_class": "public_source_snapshot_replay_NOT_live_search_or_identity_validation",
            "snapshots": len(sources), "sources": sources, "events": len(events),
            "receipt": out["bundle"]["receipt"], "normalization_manifest": out["normalization_manifest"],
            "bundle_sha256": nr.digest(out["bundle"]), "bundle": out["bundle"]}


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "--receipt":
        from collections import Counter
        observed = Counter()
        previous = sys.getprofile()
        def observer(frame, action, arg):
            if action == "call":
                name, filename = frame.f_code.co_name, frame.f_code.co_filename
                if ("biomedical_normalization" in filename and name in {"resolve", "normalize_record", "validate_bundle"}
                        or filename.endswith("normalization_runtime.py") and name == "normalize_query_items"):
                    observed[filename.split("/")[-1] + ":" + name] += 1
        sys.setprofile(observer)
        try:
            result = real_source_replay()
        finally:
            sys.setprofile(previous)
        result["observed_python_function_calls"] = dict(observed)
        target = Path(sys.argv[2]); target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        raise SystemExit(0 if result["receipt"]["raw_preserved"] and result["receipt"]["all_input_events_accounted_for"] else 1)
    unittest.main()
