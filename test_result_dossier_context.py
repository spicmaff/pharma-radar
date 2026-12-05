"""Clinical quarantine across the saved-result delivery boundary.

The historical public archive is immutable and is a negative admission case.
Positive HTTP/browser inputs are NEW cards built by decision_hub.make from the
pinned original CT.gov bytes. No archived contract is patched, rebound or
resealed. Synthetic records are used only for the legacy/size boundary tests.
"""
from copy import deepcopy
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import base64
import json
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import test_result_dossier_integration as fixtures

REBUILT_RESULT_COUNT = 1263  # Presentation rows, not independent trials.


def json_stats(value):
    pending, count, maximum_depth = [(value, 0)], 0, 0
    while pending:
        item, depth = pending.pop()
        count += 1
        maximum_depth = max(maximum_depth, depth)
        if isinstance(item, dict):
            pending.extend((child, depth + 1) for pair in item.items() for child in pair)
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
    return {"nodes": count, "depth": maximum_depth}


@lru_cache(maxsize=1)
def _rebuild_public_bytes(card_bytes, question_bytes, raw_bytes, reference_json, methods_hash):
    """One actual source rebuild per method/input set in this TEST process."""
    import decision_clinic
    import decision_hub as hub
    from scientific_source_export import clinical_status

    historical, question = json.loads(card_bytes), json.loads(question_bytes)
    study = decision_clinic._parse(json.loads(raw_bytes), fixtures.NCT, fixtures.CUTOFF)
    study["source_sha256"] = fixtures.sha(raw_bytes)
    study["source_snapshot"] = json.loads(reference_json)
    candidate = {key: deepcopy(historical[key]) for key in ("key", "name", "kind", "aliases", "indices")}
    # The ordinary assembler assigns this same saved-query metadata before its
    # final seal. Supply it to make so the NEW card is sealed once by production
    # code; no historical research_trace/clinical contract is carried forward.
    semantic = question["semantic_query"]
    candidate["semantic_scope"] = {"interpretation_hash": semantic["interpretation_hash"],
                                   "constraints": deepcopy(semantic.get("constraints", []))}
    gap = "This isolated clinical rebuild does not acquire literature, regulatory, patent, manufacturing or economic evidence."
    sections = {"industry": {key: hub.failed(gap) for key in ("regulatory", "rights", "production", "competition")},
                "economics": hub.failed(gap)}
    attempted = []

    def forbidden(*args, **kwargs):
        attempted.append("external I/O or model process")
        raise AssertionError("Fixture rebuild may use only the pinned public bytes")

    with patch("socket.socket.connect", side_effect=forbidden), patch("subprocess.Popen", side_effect=forbidden):
        rebuilt = hub.make(candidate, question["items"], {fixtures.NCT: study}, fixtures.CUTOFF,
                           scope=deepcopy(historical["research_scope"]),
                           batch_papers=dict(hub.failed(gap), papers=[]), adaptive=False,
                           source_sections=sections, normalization=deepcopy(historical.get("normalization")))
    if attempted:
        raise AssertionError("A prohibited attempt was caught or suppressed: " + repr(attempted))
    rebuilt.update(input_hash=historical["input_hash"], run_hash=historical["run_hash"], version=hub.VERSION)
    verdict = clinical_status(rebuilt)
    if not verdict["valid"]:
        raise AssertionError("Actual public rebuild is not clinically bound: " + repr(verdict))
    if "integration_research" in rebuilt or "orchestra" in rebuilt:
        raise AssertionError("The historical native/model receipt must not be relabelled as a new run")
    # Match decision_hub.save: preserve mapping insertion order, compact JSON,
    # ensure_ascii=False and allow_nan=False. Existing trace.nodes includes
    # industry.items() order; sorted-key rewriting would change that graph.
    raw = (json.dumps(rebuilt, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode()
    from decision_audit import replay
    replay(json.loads(raw))  # A serialized current fixture must pass the real reader.
    receipt = {"schema": "result-dossier-public-rebuild-fixture/1", "method": "decision_hub.make",
               "method_manifest_sha256": methods_hash, "historical_card_sha256": fixtures.sha(card_bytes),
               "raw_snapshot_sha256": fixtures.sha(raw_bytes), "rebuilt_card_sha256": fixtures.sha(raw),
               "bytes": len(raw), **json_stats(rebuilt), "clinical_status": verdict,
               "claim_count": len(rebuilt["clinical_intelligence"]["claims"]),
               "calculation_count": len(rebuilt["clinical_intelligence"]["calculations"]),
               "external_requests": 0, "model_calls": 0, "historical_native_receipt_reused": False,
               "limitations": [gap, "This is a current reconstruction for delivery acceptance, not a new native DEEP run."]}
    return raw, json.dumps(receipt, sort_keys=True)


def rebuild_public_fixture(data):
    """Explicit TEST preparation; never called by an application/API read path.

    Requires an untouched exact extracted archive. Replaces only the temporary
    candidate card after computing a new one; source archive/raw/sidecars remain
    exact. The per-process memo only avoids repeating this deterministic test
    setup for each HTTP case, and its reuse is recorded in the returned receipt.
    """
    from source_snapshot_store import load_ctgov_snapshot
    import decision_hub as hub
    data = Path(data)
    if fixtures.fingerprint(data) != fixtures.EXPECTED_FILES:
        raise ValueError("Explicit rebuild requires the exact pinned public fixture before test policy setup")
    cached = json.loads((data / fixtures.TRIAL_PATH).read_bytes())
    loaded = load_ctgov_snapshot(cached["source_snapshot"], expected_nct=fixtures.NCT,
                                 as_of=fixtures.CUTOFF, data_root=data)
    hits = _rebuild_public_bytes.cache_info().hits
    raw, receipt_json = _rebuild_public_bytes((data / fixtures.CARD_PATH).read_bytes(),
        (data / fixtures.QUESTION_PATH).read_bytes(), loaded["raw_bytes"],
        json.dumps(loaded["reference"], sort_keys=True), hub.method_manifest()["hash"])
    (data / fixtures.CARD_PATH).write_bytes(raw)
    expected = dict(fixtures.EXPECTED_FILES, **{fixtures.CARD_PATH: fixtures.sha(raw)})
    if fixtures.fingerprint(data) != expected:
        raise AssertionError("Explicit rebuild changed a source, status, question or historical sidecar")
    receipt = json.loads(receipt_json)
    receipt["test_setup_cache_hit"] = _rebuild_public_bytes.cache_info().hits > hits
    return receipt


class ClinicalDeliveryBoundary(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="radar-result-context-")
        self.addCleanup(self.temporary.cleanup)
        self.data = Path(self.temporary.name) / "data"
        self.data.mkdir()
        fixtures.copy_public_fixture(fixtures.fixture_root(), self.data)
        import store
        import result_dossier_service
        self.service = result_dossier_service
        self.store_patch = patch.object(store, "DATA", self.data)
        self.store_patch.start()
        self.addCleanup(self.store_patch.stop)
        self.body = {"id": fixtures.QUESTION_ID, "key": fixtures.CARD_KEY}

    def provision_policy(self):
        import export_rights
        export_rights.initialize(self.data / "export_policy.sqlite3")

    def prepare_current(self):
        receipt = rebuild_public_fixture(self.data)
        self.provision_policy()
        return receipt

    def read_card(self):
        return json.loads((self.data / fixtures.CARD_PATH).read_bytes())

    def write_card(self, card):
        (self.data / fixtures.CARD_PATH).write_text(json.dumps(card, ensure_ascii=False) + "\n")

    def assert_rejected_read_only(self, *, context_message=False):
        before = fixtures.fingerprint(self.data)
        with patch.object(self.service, "_prepare", side_effect=AssertionError("Rejected context reached presentation")) as prepare, \
             patch("socket.socket.connect", side_effect=AssertionError("No network in saved delivery")), \
             patch("subprocess.Popen", side_effect=AssertionError("No model in saved delivery")):
            for operation in ("view", "archive"):
                with self.subTest(operation=operation):
                    with self.assertRaises(ValueError) as raised:
                        self.service.dispatch(operation, self.body)
                    if context_message:
                        self.assertIn("пересборка", str(raised.exception))
            prepare.assert_not_called()
        self.assertEqual(before, fixtures.fingerprint(self.data))

    def test_exact_historical_archive_is_quarantined_without_repair(self):
        from decision_audit import replay
        from scientific_source_export import clinical_status
        historical = self.read_card()
        verdict = clinical_status(replay(deepcopy(historical)))
        self.assertEqual(verdict["errors"], ["clinical_dossier_binding_missing"])
        self.assertEqual(fixtures.sha((self.data / fixtures.CARD_PATH).read_bytes()), fixtures.EXPECTED_FILES[fixtures.CARD_PATH])
        self.provision_policy()
        with patch("decision_export.action_guide", side_effect=AssertionError("Rejected clinical data reached recommendation")):
            self.assert_rejected_read_only(context_message=True)
        self.assertEqual(self.read_card(), historical)

    def test_actual_rebuild_delivers_quantitative_values_and_exact_source(self):
        receipt = self.prepare_current()
        self.assertTrue(receipt["clinical_status"]["valid"])
        self.assertGreater(receipt["nodes"], 150_000)
        self.assertEqual(receipt["claim_count"], 349)
        self.assertEqual(receipt["calculation_count"], 449)
        before = fixtures.fingerprint(self.data)
        view = self.service.dispatch("view", self.body)
        self.assertEqual(len(view["results"]), REBUILT_RESULT_COUNT)
        # Frozen raw primary IDFS analysis: HR 0.581, 99.5% CI 0.409..0.816.
        # This checks values crossing into the actual presentation, including
        # uncertainty and provenance; it does not assert clinical superiority.
        effect = next(row for row in view["results"] if row["origin"]["path"] == "/clinical/0/registry_observations/contrasts/0")
        self.assertEqual(effect["value"], 0.581)
        self.assertEqual({key: effect["uncertainty"][key] for key in ("lower", "upper", "level")},
                         {"lower": 0.409, "upper": 0.816, "level": 0.995})
        self.assertEqual(effect["scope"]["study_ids"], [fixtures.NCT])
        self.assertIs(effect["eligibility"]["decision_eligible"], False)
        self.assertIsNone(view["execution"]["status"])
        delivery = self.service.dispatch("archive", self.body)
        with ZipFile(BytesIO(base64.b64decode(delivery["content"], validate=True))) as archive:
            self.assertEqual(fixtures.sha(archive.read("sources/" + fixtures.SNAPSHOT_SHA + ".json")), fixtures.SNAPSHOT_SHA)
            self.assertEqual(json.loads(archive.read("results.json"))["results"], view["results"])
        self.assertEqual(before, fixtures.fingerprint(self.data))
        self.assertNotEqual(receipt["rebuilt_card_sha256"], receipt["historical_card_sha256"])

    def test_changed_name_with_intact_outer_trace_is_quarantined(self):
        from decision_audit import replay
        self.prepare_current()
        card = self.read_card()
        trace = deepcopy([card["trace"], card["research_trace"]])
        card["name"] = "Changed candidate context — engineering tamper"
        self.write_card(card)
        self.assertEqual([card["trace"], card["research_trace"]], trace)
        replay(deepcopy(card))  # This is the semantic gap: the outer graph passes.
        self.assert_rejected_read_only(context_message=True)

    def test_cached_valid_contract_does_not_bypass_context_check(self):
        from science_runtime import verify_clinical
        self.prepare_current()
        card = self.read_card()
        self.assertTrue(verify_clinical(card)[0]["valid"])
        self.assertTrue(verify_clinical(card)[0]["valid"])
        card["name"] = "Changed after cached verification"
        self.write_card(card)
        self.assert_rejected_read_only(context_message=True)

    def test_malformed_contract_cannot_reopen_legacy_delivery(self):
        historical = self.read_card()
        self.provision_policy()
        for malformed in (None, [], "", False, 0):
            with self.subTest(malformed=malformed):
                damaged = deepcopy(historical)
                damaged["clinical_intelligence"] = malformed
                self.write_card(damaged)
                self.assert_rejected_read_only()

    def test_stripped_contract_with_saved_trace_cannot_reopen_delivery(self):
        card = self.read_card()
        del card["clinical_intelligence"]
        self.write_card(card)
        self.provision_policy()
        self.assert_rejected_read_only()

    def test_genuine_legacy_without_contract_remains_readable(self):
        from quality_check import digest
        from decision_hub import dossier_query_hash
        question = {"id": fixtures.QUESTION_ID, "question": "Synthetic legacy transport fixture; no scientific claims",
                    "params": {"end": fixtures.CUTOFF}, "items": [], "semantic_query": {}}
        scope = {"question": question["question"], "end": fixtures.CUTOFF, "semantic_query": {}}
        status = {"id": fixtures.QUESTION_ID, "state": "done", "rows": [{"key": fixtures.CARD_KEY}],
                  "query_scope": scope, "hash": digest([]), "query_hash": dossier_query_hash(question, scope),
                  "normalization_manifest": {}, "candidate_scope": {}, "run_hash": digest([scope, [], {}, {}, None])}
        card = {"key": fixtures.CARD_KEY, "name": "Synthetic transport legacy", "clinical": [], "triage": {},
                "research_scope": {"query": scope}, "input_hash": status["hash"], "run_hash": status["run_hash"]}
        for path, value in ((fixtures.QUESTION_PATH, question), (fixtures.STATUS_PATH, status), (fixtures.CARD_PATH, card)):
            (self.data / path).write_text(json.dumps(value) + "\n")
        self.provision_policy()
        before = fixtures.fingerprint(self.data)
        self.assertEqual(self.service.dispatch("view", self.body)["schema_version"], "radar.result-view/1")
        self.assertEqual(fixtures.fingerprint(self.data), before)

    def test_adapter_still_rejects_an_over_limit_structure(self):
        from result_dossier_contract import build_result_dossier, ResultDossierValidationError, MAX_NODES
        with self.assertRaisesRegex(ResultDossierValidationError, "bounded adapter"):
            build_result_dossier({"key": fixtures.CARD_KEY, "synthetic_size_probe": [None] * MAX_NODES})


if __name__ == "__main__":
    unittest.main()
