"""Actual ordinary-hook regressions with explicitly mocked acquisition boundaries.

The XML and registry rows are manufactured engineering inputs, never clinical
evidence or benchmark/gold. The parser, source gates, normalizer, dossier maker,
scientific math, attachment and trace run their real implementations.
"""
from collections import Counter
from copy import deepcopy
from contextlib import ExitStack
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

import clinical_statistics
import decision_context
import decision_hub as hub
import integration_research
import publication_evidence_runtime as publication
import query_engine
import semantic_enforcement
import store
from semantic_query import compile_query
from quality_check import digest
from test_publication_evidence_runtime import xml, compiled, admitted, card

OBSERVATIONS = []
INTEREST = {
    ("publication_evidence_runtime.py", "enrich_query_record"),
    ("publication_evidence_runtime.py", "extract_publications"),
    ("publication_evidence_runtime.py", "attach_publications"),
    ("publication_evidence_runtime.py", "verify_attached"),
    ("clinical_statistics.py", "published_ratio"),
    ("decision_hub.py", "make"), ("decision_hub.py", "_run15"),
    ("decision_context.py", "project"), ("decision_context.py", "_semantic_cohort_check"),
    ("semantic_enforcement.py", "admit_retrieval_protocols"),
    ("semantic_enforcement.py", "enforce_items"),
}
FUNCTIONS = {name for _, name in INTEREST}


class Observe:
    def __init__(self, label):
        self.label = label
        self.calls = Counter()
        self.returns = Counter()
    def trace(self, frame, event, value):
        name = frame.f_code.co_name
        if name not in FUNCTIONS or event not in {"call", "return"}:
            return
        key = (frame.f_code.co_filename.rsplit("/", 1)[-1], name)
        if key in INTEREST:
            (self.calls if event == "call" else self.returns)[key[0]+":"+name] += 1
    def __enter__(self):
        self.previous = sys.getprofile()
        self.previous_thread = threading.getprofile()
        threading.setprofile_all_threads(self.trace)
        sys.setprofile(self.trace)
        return self
    def __exit__(self, *exc):
        threading.setprofile_all_threads(self.previous_thread)
        sys.setprofile(self.previous)
        OBSERVATIONS.append({"label": self.label, "calls": dict(self.calls), "returns": dict(self.returns),
                             "engineering_only": True, "actual_network": False})


def controlled_lookup(record, params):
    record.update(items=[], event_ledger=[], source_coverage=[], notes=[],
                  query_spec=dict(params), known=0, unknown_count=0)
    return record


def controlled_retrieval(record, **kwargs):
    out = deepcopy(record)
    out["retrieval_evidence"] = {
        "schema": "retrieval-evidence-candidates/1",
        "candidates": [{"candidate_id": "engineering-publication-id", "record_type": "publication",
                        "identifiers": {"pmid": ["900000001"]}, "identifier_conflicts": []}]}
    out["integration_research"] = {"status": "engineering_controlled_discovery", "model_calls": 0}
    return out


class PublicationOrdinaryHooks(unittest.TestCase):
    def setUp(self):
        root = Path(os.environ["RADAR_DATA"]) / "publication-hook-tests"
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.directory = Path(self.temp.name)
        self.network_attempts = []
        def denied(*args, **kwargs):
            self.network_attempts.append("socket.connect")
            raise AssertionError("Unexpected real network in engineering regression")
        self.network = patch("socket.socket.connect", side_effect=denied)
        self.network.start()
        self.original_data = store.DATA
        self.data = patch.object(store, "DATA", self.directory / "data")
        self.data.start()
        self.hubroot = patch.object(hub, "ROOT", self.directory / "decisions-v5")
        self.hubroot.start()
        store.init()
        publication._fetch.cache_clear()
    def tearDown(self):
        self.hubroot.stop()
        self.data.stop()
        self.network.stop()
        self.assertEqual(self.network_attempts, [])
        self.temp.cleanup()

    def test_normal_research_runs_parser_maker_attachment_and_real_math(self):
        item = {"id": uuid.uuid4().hex,
                "question": "Olaparib при раке яичников по состоянию на 31.12.2012",
                "speed": "fast", "created": "2026-12-04T20:00:00Z", "as_of": "2026-12-04", "state": "start"}
        body = xml(title="Olaparib maintenance in ovarian cancer",
                   methods="Patients with ovarian cancer received olaparib or placebo.",
                   results="Progression-free survival with olaparib versus placebo: hazard ratio 0.62; 95% CI 0.41 to 0.93.")
        calls = []
        def ncbi(service, params, **kwargs):
            calls.append({"service": service, "params": deepcopy(params), "max_bytes": kwargs["max_bytes"]})
            self.assertEqual(service, "efetch")
            self.assertEqual(params["id"], "900000001")
            return body
        def synchronous_worker(record, *args, **kwargs):
            hub._run15(record)
            return hub.readpath(hub.ledger(record["id"]) / "status.json")
        with ExitStack() as stack:
            stack.enter_context(patch.object(store, "asset_list", return_value=[]))
            stack.enter_context(patch.object(query_engine, "lookup", side_effect=controlled_lookup))
            stack.enter_context(patch.object(integration_research, "enrich_query", side_effect=controlled_retrieval))
            stack.enter_context(patch("quality_literature._ncbi", side_effect=ncbi))
            # Explicit offline policy boundary avoids unrelated source lookups.
            # Candidate scope, make, Pro5, finalizer, cache and trace remain real.
            stack.enter_context(patch("fast_gate.screen", return_value=dict(
                deep=False, audit=False, reason="engineering offline source budget", code="wait")))
            stack.enter_context(patch.object(hub, "ensure", side_effect=synchronous_worker))
            stack.enter_context(patch.dict(os.environ, {"RADAR_RESEARCH_NETWORK": "1", "RADAR_SEMANTIC_MODELS": "0"}))
            with Observe("ordinary_research_to_publication_scientific_card") as observed:
                query_engine.research(item)
        self.assertEqual(item["semantic_query"]["status"], "admitted")
        self.assertEqual(item["state"], "done", item.get("summary"))
        state = hub.readpath(hub.ledger(item["id"]) / "status.json")
        self.assertEqual(state["state"], "done", state.get("failures"))
        self.assertEqual(state["done"], 1, state)
        result = hub.readpath(hub.ledger(item["id"]) / (state["rows"][0]["key"] + ".json"))
        self.assertTrue(publication.verify_attached(result)["valid"])
        self.assertEqual(len(result["clinical_intelligence"]["claims"]), 1)
        self.assertEqual(len(result["clinical_intelligence"]["calculations"]), 1)
        self.assertEqual(result["clinical_intelligence"]["calculations"][0]["operation"], "published_ratio")
        self.assertEqual(result["clinical_intelligence"]["claims"][0]["study"], "PMID:900000001")
        self.assertEqual(result["ncts"], [])
        self.assertEqual(len(calls), 1)
        for key in ["publication_evidence_runtime.py:enrich_query_record",
                    "publication_evidence_runtime.py:extract_publications",
                    "publication_evidence_runtime.py:attach_publications",
                    "publication_evidence_runtime.py:verify_attached",
                    "decision_hub.py:make", "clinical_statistics.py:published_ratio",
                    "semantic_enforcement.py:admit_retrieval_protocols",
                    "semantic_enforcement.py:enforce_items"]:
            self.assertGreater(observed.calls[key], 0, key)
        self.assertTrue((hub.ledger(item["id"]) / "publication-evidence.json").is_file())
        nodes = {n["id"]: n["hash"] for n in result["research_trace"]["nodes"]}
        self.assertEqual(nodes["publication_evidence"], digest(result["publication_evidence"]))
        self.assertEqual(hub.trace(result), result["trace"])
        self.assertEqual(hub.research_trace(result), result["research_trace"])
        self.assertIn("publication_evidence_runtime.py", state["method_manifest"]["files"])
        self.assertEqual(state["query_hash"], hub.dossier_query_hash(item))
        mutated = deepcopy(item)
        mutated["publication_evidence"]["snapshots"][0]["captured_at"] = "2026-12-05T00:00:00+00:00"
        self.assertNotEqual(hub.dossier_query_hash(mutated), hub.dossier_query_hash(item))
        # Source bytes are retained on disk, never projected into a model request.
        from pharma_orchestra.adapters import request_from_card
        request = request_from_card(result, mode="FAST")
        encoded = json.dumps(request)
        self.assertNotIn("raw_base64", encoded)
        self.assertNotIn(result["publication_evidence"]["snapshots"][0]["raw_base64"], encoded)
        OBSERVATIONS[-1].update(
            parser_requests=len(calls), admitted_events=len(item["publication_evidence"]["events"]),
            claims=len(result["clinical_intelligence"]["claims"]),
            calculations=len(result["clinical_intelligence"]["calculations"]),
            publication_trace_bound=True, model_source_bytes_excluded=True,
            mocks=["initial registry acquisition", "existing retrieved PMID boundary",
                   "public PubMed HTTP response", "unrelated FAST source budget",
                   "scheduler handoff executed synchronously"])

    def test_adaptive_rebuild_keeps_same_publication_bundle(self):
        c = compiled()
        evidence = admitted(c)
        source = evidence["events"][0]
        record = {"semantic_query": c, "question": "ENGINEERING ONLY", "params": {
                  "start": c["retrieval"]["start"], "end": c["retrieval"]["end"],
                  "text": "Example disease", "countries": ["US"], "kinds": ["molecule"]},
                  "speed": "full", "items": [source]}
        q = decision_context.query(record, c["retrieval"]["end"])
        z = hub.identify([source], as_of=c["retrieval"]["end"], query=q)[0][0]
        scope = decision_context.project(q, z, [source], {})
        seen = []
        def rebuild_once(current, studies, rebuild, budget):
            self.assertTrue(publication.verify_attached(current)["valid"])
            seen.append(current["publication_evidence"]["snapshots"][0]["sha256"])
            output = rebuild(studies, current["papers"], False)
            seen.append(output["publication_evidence"]["snapshots"][0]["sha256"])
            return output
        with patch("decision_depth.execute", side_effect=rebuild_once), Observe("actual_make_and_adaptive_rebuild"):
            output = hub.make(z, [source], {}, c["retrieval"]["end"],
                              dict(deep=False, audit=False, reason="engineering offline"),
                              scope=scope, publication_evidence=evidence)
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0], seen[1])
        self.assertTrue(publication.verify_attached(output)["valid"])
        self.assertEqual(len(output["clinical_intelligence"]["claims"]), 1)

    def test_repeat_query_retires_prior_derived_events_when_current_source_is_held(self):
        from test_publication_evidence_runtime import query
        first = publication.enrich_query_record(query(), acquire=lambda ids: xml())
        # An explicitly different intervention conflicts with the carried-over
        # Methods. A generic title alone no longer excludes a named intervention.
        changed_body = xml(title="Othermab in Example disease")
        second = publication.enrich_query_record(first, acquire=lambda ids: changed_body)
        self.assertEqual(len(first["items"]), 1)
        self.assertEqual(second["items"], [])
        self.assertEqual(second["event_ledger"], [])
        self.assertEqual(second["publication_evidence"]["accepted"], [])
        self.assertTrue(second["prior_publication_context"]["context_only"])
        self.assertEqual(second["prior_publication_context"]["evidence"]["snapshots"], first["publication_evidence"]["snapshots"])
        self.assertEqual(second["publication_evidence"]["receipt"]["prior_derived_events_retained_as_context"], 1)

    def registry_context(self, eligibility, *, prior_passed=True):
        qualifier = {"kind": "sensitivity", "value": "platinum_sensitive", "polarity": "include",
                     "source": {"start": 0, "end": 18, "text": "platinum-sensitive"},
                     "source_question": "ENGINEERING ONLY"}
        c = compiled(clinical_qualifiers=[qualifier], countries=["US"])
        event = dict(name="Examplemab", interventions=["Examplemab"], source_interventions=["Examplemab"],
                     source_intervention_records=[{"name": "Examplemab", "type": "DRUG", "description": ""}],
                     nct="NCT00000001", event_id="engineering-registry", event="trial_update",
                     date="2012-06-01", kind="molecule", countries=["US"], phase="PHASE3",
                     status="COMPLETED", title="Examplemab in Example disease", source_title="Examplemab in Example disease",
                     source_conditions=["Example disease"], conditions=["Example disease"],
                     source_eligibility={"eligibilityCriteria": eligibility},
                     source="engineering registry boundary", url="https://clinicaltrials.gov/study/NCT00000001",
                     source_version="2012-06-01", source_snapshot_sha256=hashlib.sha256(eligibility.encode()).hexdigest(),
                     semantic_scope={"passed": prior_passed, "status": "verified",
                                     "interpretation_hash": c["interpretation_hash"]})
        record = {"question": "ENGINEERING ONLY", "semantic_query": c, "speed": "fast",
                  "params": {"start": "2010-01-01", "end": "2012-12-31", "text": "Example disease",
                             "countries": ["US"], "kinds": ["molecule"]}}
        q = decision_context.query(record, "2012-12-31")
        z = {"key": "engineering-asset", "name": "Examplemab", "kind": "molecule",
             "aliases": ["Examplemab"], "indices": [0]}
        study = {"nct": "NCT00000001", "updated": "2012-06-01", "conditions": ["Example disease"],
                 "title": "Examplemab in Example disease", "interventions": [{"name": "Examplemab", "aliases": []}]}
        return q, z, event, {"NCT00000001": study}

    def test_saved_passed_scope_cannot_authorize_unknown_cohort(self):
        q, z, event, db = self.registry_context("Inclusion Criteria:\nPatients with Example disease.")
        with Observe("fresh_cohort_scope_rejects_stored_pass"):
            scope = decision_context.project(q, z, [event], db)
        self.assertEqual(scope["cohort_status"]["NCT00000001"], "cohort_unverified")
        check = scope["semantic_cohort_checks"]["checks"][0]
        self.assertFalse(check["admitted"])
        self.assertEqual(check["source_snapshot_sha256"], event["source_snapshot_sha256"])
        self.assertEqual(check["source_event_sha256"], digest({k:v for k,v in event.items() if k != "semantic_scope"}))

    def test_current_source_evidence_can_establish_qualifier_scope(self):
        q, z, event, db = self.registry_context("Inclusion Criteria:\nPatients with platinum-sensitive Example disease.", prior_passed=False)
        scope = decision_context.project(q, z, [event], db)
        self.assertEqual(scope["cohort_status"]["NCT00000001"], "in_scope")
        self.assertTrue(scope["semantic_cohort_checks"]["checks"][0]["admitted"])

    def test_later_matching_event_does_not_erase_unverified_same_nct(self):
        q, z, unknown, db = self.registry_context("Inclusion Criteria:\nPatients with Example disease.")
        _, _, known, _ = self.registry_context("Inclusion Criteria:\nPatients with platinum-sensitive Example disease.")
        known["event_id"] = "engineering-registry-other"
        for rows in ([unknown, known], [known, unknown]):
            group = dict(z, indices=[0, 1])
            scope = decision_context.project(q, group, rows, db)
            self.assertEqual(scope["cohort_status"]["NCT00000001"], "cohort_unverified")
            self.assertEqual(len(scope["semantic_cohort_checks"]["checks"]), 2)

    def test_failed_publication_cohort_event_not_promoted_by_legacy_projection(self):
        c = compiled()
        evidence = admitted(c)
        event = deepcopy(evidence["events"][0])
        qualifier = {"kind": "sensitivity", "value": "platinum_sensitive", "polarity": "include",
                     "source": {"start": 0, "end": 18, "text": "platinum-sensitive"},
                     "source_question": "ENGINEERING ONLY"}
        changed = compiled(clinical_qualifiers=[qualifier])
        q = decision_context.query({"question": "ENGINEERING ONLY", "semantic_query": changed,
                                    "params": {"start": "2010-01-01", "end": "2012-12-31", "text": "Example disease"}}, "2012-12-31")
        group = {"key": "engineering", "name": "Examplemab", "kind": "molecule", "aliases": ["Examplemab"], "indices": [0]}
        scope = decision_context.project(q, group, [event], {})
        self.assertEqual(scope["indices"], [])
        self.assertFalse(scope["semantic_cohort_checks"]["checks"][0]["admitted"])
        self.assertEqual(scope["excluded"][0]["reason"], "semantic_cohort_unverified")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--receipt")
    args = parser.parse_args()
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(PublicationOrdinaryHooks))
    if args.receipt:
        Path(args.receipt).write_text(json.dumps({
            "schema": "ordinary-publication-hook-engineering-tests/1",
            "engineering_only": True, "source_inputs": "explicit manufactured XML and registry rows",
            "live_acquisition": False, "gold_used": False,
            "tests_run": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
            "observations": OBSERVATIONS}, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result.wasSuccessful() else 1)
