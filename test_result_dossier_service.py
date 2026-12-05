"""Engineering transport tests; synthetic records contain no clinical findings."""
from copy import deepcopy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import export_rights
import store
import result_dossier_service as service
from source_snapshot_store import save_ctgov_snapshot


RUN = "7" * 32
KEY = "8" * 18
NCT = "NCT00000001"  # An engineering transport identifier, not study evidence.


class SavedRecordBoundary(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(patch.stopall)
        patch.object(store, "DATA", self.root).start()
        export_rights.initialize(self.root / "export_policy.sqlite3")
        self.paths = {
            "question": ("questions", RUN + ".json"),
            "status": ("decisions-v5", RUN, "status.json"),
            "card": ("decisions-v5", RUN, KEY + ".json"),
        }
        from quality_check import digest
        from decision_hub import dossier_query_hash
        self.question = {"id": RUN, "question": "Engineering transport fixture; no scientific claims", "params": {"end": "2020-02-01"}, "items": [], "semantic_query": {}}
        scope = {"question": self.question["question"], "end": "2020-02-01", "semantic_query": {}}
        self.status = {"id": RUN, "state": "done", "rows": [{"key": KEY}], "query_scope": scope,
                       "hash": digest([]), "query_hash": dossier_query_hash(self.question, scope),
                       "normalization_manifest": {}, "candidate_scope": {}}
        self.status["run_hash"] = digest([scope, [], {}, {}, None])
        self.card = {"key": KEY, "name": "Engineering fixture", "clinical": [], "triage": {},
                     "research_scope": {"query": scope}, "input_hash": self.status["hash"], "run_hash": self.status["run_hash"]}
        self.write("question", self.question)
        self.write("status", self.status)
        self.write("card", self.card)

    def write(self, name, obj):
        target = self.root.joinpath(*self.paths[name])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(obj))

    def load(self):
        with patch("decision_audit.replay", side_effect=lambda card: card) as replay, \
             patch("decision_export.action_guide", return_value={}), \
             patch("decision_hub.ensure", side_effect=AssertionError("Research must not be enqueued")):
            saved = service._load_saved({"id": RUN, "key": KEY})
            replay.assert_called_once()
        return saved

    def test_delivery_scans_tail_of_large_validated_view_and_keeps_input_bounded(self):
        fingerprint = "a" * 64
        rows = [{} for _ in range(250_001)]
        rows.append({"sha256": fingerprint})
        self.assertEqual(service._source_hashes({"raw_card": {}}, {"results": rows}), [fingerprint])
        with self.assertRaises(ValueError):
            service._source_hashes({"raw_card": {"results": rows}}, {})
        with patch("result_dossier_contract.MAX_VIEW_NODES", 2):
            with self.assertRaises(ValueError):
                service._source_hashes({"raw_card": {}}, {"results": rows})

    def test_archive_link_requires_same_scientific_question_context_and_trial(self):
        old = self.load()
        old["question"]["semantic_query"] = {"interpretation_hash": "a" * 64}
        old["raw_card"]["ncts"] = [NCT]
        self.assertTrue(service._same_subject(old, deepcopy(old)))
        for field, bad in (("cutoff", "2021-07-01"), ("question", "Other question"),
                           ("key", "1" * 18), ("name", "Other product"), ("ncts", ["NCT00000002"]),
                           ("interpretation_hash", "b" * 64)):
            with self.subTest(field=field):
                new = deepcopy(old)
                if field == "cutoff":
                    new[field] = bad
                elif field == "question":
                    new["question"][field] = bad
                elif field == "interpretation_hash":
                    new["question"]["semantic_query"][field] = bad
                else:
                    new["raw_card"][field] = bad
                self.assertFalse(service._same_subject(old, new))

    def test_withdrawn_replacement_does_not_hide_the_authorized_archive_metadata(self):
        old = self.load()
        old["question"].update(created="2021-01-01", semantic_query={"interpretation_hash": "a" * 64})
        old["raw_card"]["ncts"] = [NCT]
        replacement = deepcopy(old)
        replacement["id"] = "b" * 32
        candidate = {"id": replacement["id"], "question": old["question"]["question"],
                     "created": "2021-01-02", "state": "done"}
        with patch("publication_evidence_runtime.verify_attached", return_value={"valid": False, "errors": ["publication_admission_changed"]}), \
             patch.object(service, "_bound_records", return_value=old), patch("decision_audit.replay"), \
             patch("query_history.recent", return_value={"items": [candidate]}), \
             patch.object(service, "_load_saved", return_value=replacement), \
             patch("export_rights.check_delivery", side_effect=[None, export_rights.DeliveryWithdrawn("withdrawn")]):
            notice = service.archived_publication({"id":RUN, "key":KEY}, self.card)
        self.assertIsNone(notice["replacement"])
        self.assertNotIn("card", notice)
        self.assertNotIn("recommendation", notice)

    def test_archival_notice_is_not_available_for_scope_or_source_tampering(self):
        body = dict(id=RUN, key=KEY)
        for error in ("publication_compiled_scope_changed", "publication_literal_claim_mismatch"):
            with self.subTest(error=error), patch("publication_evidence_runtime.verify_attached",
                      return_value={"valid": False, "errors": [error]}):
                with self.assertRaises(ValueError):
                    service.archived_publication(body, self.card)
        with patch("publication_evidence_runtime.verify_attached", return_value={"valid": True, "errors": []}):
            self.assertIsNone(service.archived_publication(body, self.card))

    def test_request_rejects_paths_urls_bodies_and_extra_keys(self):
        for body in [{"id": "../private", "key": KEY}, {"id": RUN, "key": "../"},
                     {"id": RUN, "key": KEY, "path": "/etc/passwd"},
                     {"id": RUN, "key": KEY, "card": {}},
                     {"id": RUN, "key": KEY, "url": "https://example.com"}, []]:
            with self.subTest(body=body), self.assertRaises(ValueError):
                service._request(body)

    def test_load_is_read_only_and_binds_saved_membership(self):
        before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob("*") if p.is_file()}
        saved = self.load()
        self.assertEqual(saved["key"], KEY)
        self.assertEqual(set(saved["record_sha256"]), {"question", "status", "card"})
        after = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.write("status", {"state": "done", "rows": []})
        with self.assertRaisesRegex(ValueError, "не входит"):
            self.load()

    def test_busy_or_unbound_records_do_not_start_research(self):
        self.write("status", {"state": "running", "rows": [{"key": KEY}]})
        with self.assertRaisesRegex(ValueError, "не запускает исследование"):
            self.load()
        self.write("status", {"state": "partial", "rows": [{"key": KEY}]})
        self.write("question", {"id": "0" * 32})
        with self.assertRaisesRegex(ValueError, "не соответствует"):
            self.load()

    def test_card_integrity_error_propagates(self):
        with patch("decision_audit.replay", side_effect=ValueError("integrity fixture failure")):
            with self.assertRaisesRegex(ValueError, "integrity fixture failure"):
                service._load_saved({"id": RUN, "key": KEY})

    def test_same_candidate_key_from_another_question_is_rejected(self):
        substituted = deepcopy(self.card)
        substituted["research_scope"]["query"]["question"] = "Different indication; engineering substitution"
        self.write("card", substituted)
        with self.assertRaisesRegex(ValueError, "привязки"):
            self.load()
        self.write("card", dict(self.card, input_hash="a" * 64))
        with self.assertRaisesRegex(ValueError, "привязки"):
            self.load()

    def test_changed_question_payload_with_old_scope_is_rejected(self):
        self.write("question", dict(self.question, items=[{"engineering": "changed input"}]))
        with self.assertRaisesRegex(ValueError, "привязки"):
            self.load()

    def test_changed_card_aborts_delivery(self):
        saved = self.load()
        self.write("card", {"key": KEY, "changed": True})
        with self.assertRaisesRegex(ValueError, "изменился"):
            service._assert_unchanged(saved)

    def test_symlink_leaf_and_directory_are_rejected(self):
        target = self.root / "outside.json"
        target.write_text('{"private":"must not be read"}')
        leaf = self.root.joinpath(*self.paths["card"])
        leaf.unlink()
        leaf.symlink_to(target)
        with self.assertRaises(ValueError):
            service._read_record(self.root, self.paths["card"])
        (self.root / "linked").symlink_to(self.root / "questions", target_is_directory=True)
        with self.assertRaises(ValueError):
            service._read_record(self.root, ("linked", RUN + ".json"))

    def test_nonfinite_and_nonobject_saved_json_are_rejected(self):
        target = self.root.joinpath(*self.paths["card"])
        for raw in ['{"x":NaN}', '[1,2]', '{"x":Infinity}']:
            target.write_text(raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                service._read_record(self.root, self.paths["card"])

    def test_size_bound_is_checked_before_reading_contents(self):
        with patch.object(service, "MAX_RECORD_BYTES", 2):
            with self.assertRaisesRegex(ValueError, "размер"):
                service._read_record(self.root, self.paths["card"])

    def test_current_policy_is_checked_and_never_initialized_by_delivery(self):
        saved = self.load()
        sha = hashlib.sha256(b"engineering source fixture").hexdigest()
        view = {"source_inventory": [{"sha256": sha}]}
        service._check_delivery(saved, view)
        export_rights.deny_snapshot(sha, "test", "engineering withdrawal", self.root / "export_policy.sqlite3")
        with self.assertRaises(export_rights.DeliveryWithdrawn):
            service._check_delivery(saved, view)
        (self.root / "export_policy.sqlite3").unlink()
        with self.assertRaises(export_rights.PolicyUnavailable):
            service._check_delivery(saved, view)
        self.assertFalse((self.root / "export_policy.sqlite3").exists())

    def test_existing_complete_manifest_cannot_hide_a_displayed_denied_hash(self):
        saved = self.load()
        denied = hashlib.sha256(b"denied displayed source").hexdigest()
        saved["raw_card"][export_rights.PRIVATE_KEY] = []
        export_rights.deny_snapshot(denied, "test", "engineering withdrawal", self.root / "export_policy.sqlite3")
        with self.assertRaises(export_rights.DeliveryWithdrawn):
            service._check_delivery(saved, {"source_inventory": [{"sha256": denied}]})


class ExactSourceBinding(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.raw = json.dumps({"protocolSection": {
            "identificationModule": {"nctId": NCT, "briefTitle": "Engineering fixture without clinical data"},
            "statusModule": {"lastUpdatePostDateStruct": {"date": "2020-01-01"}},
        }}, indent=2).encode()
        self.ref = save_ctgov_snapshot(self.raw, nct=NCT, registry_version="2020-01-01", as_of="2020-02-01", data_root=self.root)
        self.saved = dict(raw_card={"source_ref": self.ref}, question={}, data_root=self.root, cutoff="2020-02-01")
        self.source = dict(id="engineering-source", record_id=NCT, sha256=self.ref["sha256"], archive={"reference": deepcopy(self.ref)})

    def test_only_exact_typed_bound_reference_delivers_original_bytes(self):
        view = {"source_inventory": [deepcopy(self.source)]}
        files = service._bind_archives(self.saved, view, include_files=True)
        self.assertEqual(list(files.values()), [self.raw])
        archive = view["source_inventory"][0]["archive"]
        self.assertEqual(archive["relative_url"], "sources/" + self.ref["sha256"] + ".json")
        self.assertTrue(archive["availability"] == "verified")
        self.assertFalse(archive["historical_availability_established"])
        self.assertIsNone(archive["reference"])

    def test_json_view_has_no_broken_relative_archive_link(self):
        view = {"source_inventory": [deepcopy(self.source)]}
        files = service._bind_archives(self.saved, view, include_files=False)
        self.assertEqual(files, {})
        self.assertNotIn("relative_url", view["source_inventory"][0]["archive"])
        self.assertEqual(view["source_inventory"][0]["archive"]["availability"], "verified")

    def test_no_join_by_name_or_unbound_reference(self):
        for changes in [{"record_id": "NCT00000002"}, {"sha256": "a" * 64}, {"version": "2020-01-02"}, {"sha256": "a" * 64, "archive": {"reference": None}},
                        {"archive": {"reference": dict(self.ref, relative_path="../../private")}}]:
            source = dict(deepcopy(self.source), **changes)
            with self.subTest(changes=changes):
                view = {"source_inventory": [source]}
                self.assertEqual(service._bind_archives(self.saved, view, include_files=True), {})
                self.assertEqual(source["archive"]["availability"], "unavailable")

    def test_snapshot_cutoff_must_equal_verified_dossier_cutoff(self):
        saved = dict(self.saved, cutoff="2021-02-01")
        view = {"source_inventory": [deepcopy(self.source)]}
        self.assertEqual(service._bind_archives(saved, view, include_files=True), {})
        self.assertEqual(view["source_inventory"][0]["archive"]["availability"], "unavailable")

    def test_corrupt_bytes_fail_closed_without_refetch(self):
        (self.root / self.ref["relative_path"]).write_bytes(b"corrupt")
        view = {"source_inventory": [deepcopy(self.source)]}
        files = service._bind_archives(self.saved, view, include_files=True)
        self.assertEqual(files, {})
        self.assertEqual(view["source_inventory"][0]["archive"]["reason_code"], "verification_failed")

    def test_budget_limit_is_explicit_and_never_hides_a_result(self):
        view = {"source_inventory": [deepcopy(self.source)], "results": [{"id": "kept"}]}
        with patch.object(service, "MAX_ARCHIVE_SOURCE_BYTES", 1):
            self.assertEqual(service._bind_archives(self.saved, view, include_files=True), {})
        self.assertEqual(view["results"], [{"id": "kept"}])
        self.assertEqual(view["source_inventory"][0]["archive"]["reason_code"], "budget_limited")

    def test_duplicate_source_bytes_are_stored_once(self):
        view = {"source_inventory": [deepcopy(self.source), dict(deepcopy(self.source), id="different-locator")]}
        with patch.object(service, "MAX_ARCHIVE_SOURCES", 1):
            files = service._bind_archives(self.saved, view, include_files=True)
        self.assertEqual(len(files), 1)
        self.assertTrue(all(source["archive"]["availability"] == "verified" for source in view["source_inventory"]))

    def test_exact_legacy_cache_reference_is_resolved_without_acquisition(self):
        saved = dict(raw_card={}, question={}, data_root=self.root, cutoff="2020-02-01")
        folder = self.root / "decisions-v5/cache/trial"
        folder.mkdir(parents=True)
        cached = dict(nct=NCT, source_sha256=self.ref["sha256"], source_snapshot=self.ref)
        path = folder / ("a" * 64 + ".json")
        path.write_text(json.dumps(cached))
        source = dict(deepcopy(self.source), archive={"reference": None})
        view = {"source_inventory": [source]}
        files = service._bind_archives(saved, view, include_files=True)
        self.assertEqual(list(files.values()), [self.raw])
        self.assertEqual(view["delivery"]["reference_lookup"]["matched"], 1)
        self.assertEqual(saved["record_sha256"]["source_reference:" + "a" * 64], hashlib.sha256(path.read_bytes()).hexdigest())
        service._assert_unchanged(saved)
        path.write_text(json.dumps(dict(cached, changed=True)))
        with self.assertRaises(ValueError):
            service._assert_unchanged(saved)

    def test_wrong_cache_identity_and_scan_limit_do_not_attach_a_source(self):
        saved = dict(raw_card={}, question={}, data_root=self.root, cutoff="2020-02-01")
        folder = self.root / "decisions-v5/cache/trial"
        folder.mkdir(parents=True)
        (folder / ("a" * 64 + ".json")).write_text(json.dumps(dict(nct="NCT00000002", source_sha256=self.ref["sha256"], source_snapshot=self.ref)))
        view = {"source_inventory": [dict(deepcopy(self.source), archive={"reference": None})]}
        self.assertEqual(service._bind_archives(saved, view, include_files=True), {})
        with patch.object(service, "MAX_REFERENCE_BYTES", 1):
            view = {"source_inventory": [dict(deepcopy(self.source), archive={"reference": None})]}
            self.assertEqual(service._bind_archives(saved, view, include_files=True), {})
        self.assertEqual(view["source_inventory"][0]["archive"]["reason_code"], "reference_lookup_incomplete")

    def test_partial_lookup_does_not_promote_first_matching_reference(self):
        saved = dict(raw_card={}, question={}, data_root=self.root, cutoff="2020-02-01")
        folder = self.root / "decisions-v5/cache/trial"
        folder.mkdir(parents=True)
        cached = dict(nct=NCT, source_sha256=self.ref["sha256"], source_snapshot=self.ref)
        for char in ("a", "b"):
            (folder / (char * 64 + ".json")).write_text(json.dumps(cached))
        view = {"source_inventory": [dict(deepcopy(self.source), archive={"reference": None})]}
        with patch.object(service, "MAX_REFERENCE_FILES", 1):
            self.assertEqual(service._bind_archives(saved, view, include_files=True), {})
        self.assertFalse(view["delivery"]["reference_lookup"]["complete"])
        self.assertEqual(view["delivery"]["reference_lookup"]["matched"], 1)
        self.assertEqual(view["delivery"]["reference_lookup"]["bound"], 0)
        self.assertNotIn("paths", saved)

    def test_reference_enumeration_is_bounded_before_sorting(self):
        saved = dict(raw_card={}, question={}, data_root=self.root, cutoff="2020-02-01")
        folder = self.root / "decisions-v5/cache/trial"
        folder.mkdir(parents=True)
        (folder / "unrelated-entry").write_text("no source")
        view = {"source_inventory": [dict(deepcopy(self.source), archive={"reference": None})]}
        with patch.object(service, "MAX_REFERENCE_DIRECTORY_ENTRIES", 0):
            self.assertEqual(service._bind_archives(saved, view, include_files=True), {})
        self.assertEqual(view["delivery"]["reference_lookup"]["files_read"], 0)
        self.assertFalse(view["delivery"]["reference_lookup"]["complete"])

    def test_zip_is_deterministic_and_has_only_relative_regular_files(self):
        files = {"results.json": b"{}", "sources/" + self.ref["sha256"] + ".json": self.raw}
        first = service._zip(files)
        self.assertEqual(first, service._zip(files))
        with ZipFile(BytesIO(first)) as archive:
            self.assertEqual({name: archive.read(name) for name in archive.namelist()}, files)
        with self.assertRaises(ValueError):
            service._zip({"../escape": b"x"})


if __name__ == "__main__":
    unittest.main()
