"""Independent scope integration regressions using actual compiler/runtime code.

Only HTTP boundaries use explicit local doubles. Public CT snapshots remain
unaltered. Fault rows and mixed-product probes are labelled synthetic; no result
is represented as a live search or clinical validation.
"""
from collections import Counter
from copy import deepcopy
from functools import lru_cache
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
import integration_research
import normalization_runtime
import decision_context
import query_events
import query_engine
import query_registry_id
import semantic_candidate_scope
import semantic_enforcement
import semantic_query
import store
from retrieval_coverage.registries import ClinicalTrialsGovAdapter
from retrieval_coverage.transport import HttpTransport

ROOT = Path(__file__).parent
NOW = "2026-12-04"
WINDOW = "2000-01-01 to 2026-12-04"
OBSERVATIONS = []
OBSERVED_MODULES = {"semantic_query.py", "semantic_enforcement.py", "semantic_candidate_scope.py",
                    "semantic_source_verification.py", "integration_research.py", "query_engine.py",
                    "query_registry_id.py", "decision_geo.py", "normalization_runtime.py", "registries.py"}


class Observe:
    def __init__(self, label):
        self.label, self.calls = label, Counter()
        self.lock = threading.Lock()
    def record(self, frame, event, arg):
        name = Path(frame.f_code.co_filename).name
        if event == "call" and name in OBSERVED_MODULES:
            with self.lock:
                self.calls[name + ":" + frame.f_code.co_name] += 1
    def __enter__(self):
        self.previous = sys.getprofile()
        self.previous_threads = threading.getprofile()
        sys.setprofile(self.record)
        threading.setprofile(self.record)
        return self
    def __exit__(self, *args):
        sys.setprofile(self.previous)
        threading.setprofile(self.previous_threads)
        OBSERVATIONS.append({"label": self.label, "observed_function_calls": dict(self.calls)})


@lru_cache(maxsize=32)
def _compile(question):
    return semantic_query.compile_query(question, today=NOW, use_model=False)


def compile_query(question):
    return deepcopy(_compile(question))


def snapshot(nct):
    raw = gzip.decompress((ROOT / "fixtures/release_quantitative_v56" / (nct + ".json.gz")).read_bytes())
    return json.loads(raw)


def query_record(compiled):
    return dict(id="c" * 32, speed="fast", question=compiled["question"], created="2026-12-04T00:00:00Z",
                semantic_query=deepcopy(compiled), params=semantic_query.legacy_params(compiled),
                phases=compiled["retrieval"]["phases"], items=[], event_ledger=[], notes=[])


def source_probe(names, conditions=None, **extra):
    row = dict(name=" / ".join(names), interventions=list(names), source_interventions=list(names),
               nct="NCT00000001", event_id="synthetic-source-event", event="trial_update", date="2025-01-01",
               kind="molecule", countries=["US"], phase="PHASE3", status="COMPLETED",
               title="Synthetic scope probe", source_conditions=conditions or ["Breast Cancer"],
               source="synthetic scope probe", url="https://example.invalid/synthetic-source",
               source_intervention_records=[{"name": name, "type": "DRUG", "description": ""} for name in names],
               test_evidence_class="synthetic_scope_probe_no_clinical_outcomes")
    row.update(extra)
    return row


class MockHTTPBody(io.BytesIO):
    status = 200
    headers = {"Content-Type": "application/json"}


class SemanticPipelineIntegration(unittest.TestCase):
    def setUp(self):
        root = Path(os.environ["RADAR_DATA"]) / "semantic-pipeline-tests"
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.directory = Path(self.temp.name)
        self.network = patch("socket.socket.connect", side_effect=AssertionError("real network forbidden"))
        self.network.start()
    def tearDown(self):
        self.network.stop()
        self.temp.cleanup()
    def admitted(self, question):
        result = compile_query(question)
        self.assertEqual(result["status"], "admitted", result["unresolved"])
        return result
    def httpx_source(self, calls):
        def get(url, params=None, **kwargs):
            calls.append(deepcopy(params or {}))
            requested = (params or {}).get("filter.ids", "").split(",")
            rows = [snapshot(nct) for nct in requested if nct in {"NCT01081951", "NCT02032823", "NCT03318523"}]
            return httpx.Response(200, json={"studies": rows, "totalCount": len(rows)},
                                  request=httpx.Request("GET", url))
        return get
    def lookup(self, compiled):
        record = query_record(compiled)
        calls = []
        with patch("query_registry_id.httpx.get", side_effect=self.httpx_source(calls)):
            query_registry_id.lookup(record, semantic_query.legacy_params(compiled),
                                     compiled["retrieval"]["identifiers"],
                                     {"params": semantic_query.legacy_params(compiled)})
        return record, calls
    def groups(self, row, compiled):
        original = deepcopy(row)
        norm = normalization_runtime.normalize_query_items([row], NOW,
                   decision_context.query(query_record(compiled), NOW))
        result = semantic_candidate_scope.scope_groups(norm["groups"], [row], compiled)
        self.assertEqual(row, original)
        self.assertEqual(len(result["groups"]) + len(result["excluded"]), len(norm["groups"]))
        return result

    def test_actual_compiler_contract_is_accepted_by_retrieval_bridge(self):
        for question in ("breast cancer trials in USA " + WINDOW,
                         "breast cancer trials with published results in USA " + WINDOW):
            compiled = self.admitted(question)
            spec = integration_research._public_spec(query_record(compiled))
            self.assertEqual(spec, compiled["retrieval"])
            self.assertIs(type(spec["require_results"]), bool)

    def test_exact_nct_enrichment_uses_actual_adapter_and_never_admits_foreign_response(self):
        compiled = self.admitted("NCT01081951 ovarian cancer clinical trials in USA " + WINDOW)
        captured = []
        def opener(request, **kwargs):
            captured.append(request.full_url)
            # Deliberate provider fault: one foreign NCT in an exact-ID response.
            body = {"studies": [snapshot("NCT01081951"), snapshot("NCT02032823")], "totalCount": 2}
            return MockHTTPBody(json.dumps(body).encode())
        transport = HttpTransport(self.directory / "http", opener=opener, sleeper=lambda _: None, retries=0)
        adapter = ClinicalTrialsGovAdapter(transport)
        with Observe("actual_enrichment_with_mock_http") as observer:
            out = integration_research.enrich_query(query_record(compiled), directory=self.directory,
                    adapters={"ctgov": adapter}, transport=transport)
            first_calls = len(captured)
            repeated = integration_research.enrich_query(query_record(compiled), directory=self.directory,
                    adapters={"ctgov": adapter}, transport=transport)
        self.assertNotEqual(out["integration_research"]["status"], "blocked_scope")
        self.assertGreater(first_calls, 0)
        self.assertEqual(len(captured), first_calls)
        for url in captured:
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(params.get("filter.ids"), ["NCT01081951"])
        self.assertTrue(repeated["integration_research"]["cache_hit"])
        ids = {nct for row in out["retrieval_evidence"]["candidates"]
               for nct in (row.get("identifiers") or {}).get("nct", [])}
        self.assertEqual(ids, {"NCT01081951"})
        self.assertEqual(out["retrieval_evidence"]["scope_review"]["compiler_constraints"], compiled["retrieval"])
        self.assertGreater(observer.calls["registries.py:search"], 0)

    def test_admission_fetches_only_requested_identifiers_then_runs_real_source_filters(self):
        compiled = self.admitted("NCT01081951 ovarian cancer clinical trials in USA " + WINDOW)
        record = query_record(compiled)
        record["retrieval_evidence"] = {"candidates": [
            {"identifiers": {"nct": ["NCT02032823", "NCT01081951"]}, "identifier_conflicts": []}]}
        calls = []
        with patch("query_registry_id.httpx.get", side_effect=self.httpx_source(calls)):
            with Observe("actual_admission_with_mock_http") as observer:
                admitted = semantic_enforcement.admit_retrieval_protocols(record)
                admitted = semantic_enforcement.enforce_items(admitted)
        self.assertEqual([x["filter.ids"] for x in calls], ["NCT01081951"])
        self.assertEqual({x["nct"] for x in admitted["items"]}, {"NCT01081951"})
        self.assertEqual(admitted["retrieval_admission"]["requested"], ["NCT01081951"])
        self.assertGreater(observer.calls["query_registry_id.py:lookup"], 0)
        self.assertGreater(observer.calls["semantic_enforcement.py:record_verdict"], 0)
        self.assertEqual(record["items"], [])

    def test_record_filter_cannot_accept_an_unrequested_nct(self):
        compiled = self.admitted("NCT01081951 ovarian cancer clinical trials in USA " + WINDOW)
        row = source_probe(["olaparib"], conditions=["Ovarian Cancer"], nct="NCT02032823")
        self.assertFalse(semantic_enforcement.record_verdict(row, compiled)["passed"])

    def test_direct_registry_preserves_raw_scope_fields_before_normalization(self):
        compiled = self.admitted("NCT01081951 PARP inhibitors ovarian cancer clinical trials in USA " + WINDOW)
        record, calls = self.lookup(compiled)
        self.assertTrue(record["items"])
        raw = snapshot("NCT01081951")["protocolSection"]
        for row in record["items"]:
            self.assertEqual(row["source_keywords"], raw["conditionsModule"]["keywords"])
            self.assertEqual(row["source_design"], raw["designModule"])
            self.assertEqual(row["source_eligibility"], raw["eligibilityModule"])
            self.assertEqual(row["source_intervention_records"], raw["armsInterventionsModule"]["interventions"])
            self.assertEqual(row["source_result_posted"], query_events.posted(raw["statusModule"]["resultsFirstPostDateStruct"]))
            if raw["statusModule"]["resultsFirstPostDateStruct"].get("type") != "ACTUAL":
                self.assertIsNone(row["source_result_posted"])
        filtered = semantic_enforcement.enforce_items(record)
        self.assertTrue(filtered["items"])
        norm = normalization_runtime.normalize_query_items(filtered["items"], NOW, decision_context.query(record, NOW))
        self.assertEqual(norm["bundle"]["raw"], filtered["items"])

    def test_source_versions_after_cutoff_are_not_relabelled_historical_evidence(self):
        compiled = self.admitted("NCT01081951 ovarian cancer clinical trials in USA during 2020-2025")
        record, calls = self.lookup(compiled)
        self.assertEqual(record["items"], [])
        self.assertEqual(record["direct_registry"]["newer_than_cutoff"], ["NCT01081951"])

    def test_event_class_country_and_period_all_remain_hard_filters(self):
        compiled = self.admitted("breast cancer clinical trials in Japan excluding China during 2020-2025")
        good = source_probe(["olaparib"], countries=["JP"])
        self.assertTrue(semantic_enforcement.record_verdict(good, compiled)["passed"])
        for change in ({"event": "regulatory"}, {"countries": ["US"]}, {"countries": ["JP", "CN"]},
                       {"date": "2019-12-31"}, {"date": "2026-01-01"}):
            self.assertFalse(semantic_enforcement.record_verdict(dict(good, **change), compiled)["passed"], change)

    def test_results_availability_and_results_posting_period_are_distinct(self):
        available = self.admitted("breast cancer trials with published results in USA during 2020-2025")
        posted = self.admitted("breast cancer trials results posted in USA during 2020-2025")
        self.assertTrue(available["retrieval"]["require_results"])
        self.assertEqual(posted["retrieval"]["date_field"], "result_posted")
        row = source_probe(["olaparib"], source_has_results=True, source_result_posted="2019-01-01")
        self.assertTrue(semantic_enforcement.record_verdict(row, available)["passed"])
        self.assertFalse(semantic_enforcement.record_verdict(row, posted)["passed"])
        self.assertFalse(semantic_enforcement.record_verdict(dict(row, source_has_results=False), available)["passed"])

    def test_excluded_class_uses_known_pinned_action_not_just_literal_class_text(self):
        compiled = self.admitted("breast cancer trials in USA excluding statins " + WINDOW)
        self.assertTrue(any(x["kind"] == "pharmacological_class" for x in compiled["retrieval"]["exclusions"]))
        row = source_probe(["Atorvastatin"])
        self.assertFalse(semantic_enforcement.record_verdict(row, compiled)["passed"])

    def test_unimplemented_age_and_unknown_subgroup_constraints_never_launch_discovery(self):
        for text in ("breast cancer trials older than 65 years in USA " + WINDOW,
                     "breast cancer trials in patients with syndrome QZX913 in USA " + WINDOW,
                     "HER2-positive breast cancer trials in patients with syndrome QZX913 in USA " + WINDOW):
            compiled = compile_query(text)
            self.assertEqual(compiled["status"], "needs_clarification")
            with Observe("unsupported_hard_filter"):
                out = integration_research.enrich_query(query_record(compiled), directory=self.directory,
                                                        adapters={}, network=False)
            self.assertEqual(out["integration_research"]["status"], "blocked_scope")
            self.assertEqual(out["integration_research"]["network_requests"], 0)

    def test_supported_biomarker_and_design_remain_enforced_on_source(self):
        compiled = self.admitted("randomized HER2-positive breast cancer trials in USA " + WINDOW)
        self.assertEqual(compiled["retrieval"]["targets"], [])
        self.assertEqual(compiled["retrieval"]["mechanisms"], [])
        qualifiers = compiled["retrieval"]["clinical_qualifiers"]
        self.assertTrue(any(q["kind"] == "biomarker" and q["value"] == "HER2_positive" for q in qualifiers))
        self.assertTrue(any(q["kind"] == "trial_design" and q["value"] == "randomized" for q in qualifiers))
        ledger = {c["value"]: c for c in compiled["constraints"] if c["kind"] == "population_or_design"}
        for value in ("biomarker:HER2_positive", "trial_design:randomized"):
            self.assertEqual(ledger[value]["enforcement"], "post_filter")
            span = ledger[value]["source"]
            self.assertEqual(compiled["question"][span["start"]:span["end"]], span["text"])
        good = source_probe(["olaparib"],
            source_design={"designInfo": {"allocation": "RANDOMIZED"}},
            source_eligibility={"eligibilityCriteria": "Inclusion criteria:\nPatients with HER2-positive breast cancer."})
        self.assertTrue(semantic_enforcement.record_verdict(good, compiled)["passed"])
        for eligibility in ({}, {"eligibilityCriteria": "Inclusion criteria:\nPatients with HER2-negative breast cancer."},
                            {"eligibilityCriteria": "Exclusion criteria:\nPatients with HER2-positive breast cancer."}):
            with self.subTest(eligibility=eligibility):
                row = dict(good, source_eligibility=eligibility)
                self.assertFalse(semantic_enforcement.record_verdict(row, compiled)["passed"])
        for design in ({}, {"designInfo": {"allocation": "NON_RANDOMIZED"}}):
            with self.subTest(design=design):
                row = dict(good, source_design=design)
                self.assertFalse(semantic_enforcement.record_verdict(row, compiled)["passed"])

    def test_negative_biomarker_is_a_cohort_not_an_imputed_target(self):
        compiled = self.admitted("HER2-negative breast cancer trials in USA " + WINDOW)
        self.assertEqual(compiled["retrieval"]["targets"], [])
        row = source_probe(["olaparib"],
            source_eligibility={"eligibilityCriteria": "Inclusion criteria:\nPatients with HER2-negative breast cancer."})
        self.assertTrue(semantic_enforcement.record_verdict(row, compiled)["passed"])
        row["source_eligibility"]["eligibilityCriteria"] = "Inclusion criteria:\nPatients with HER2-positive breast cancer."
        self.assertFalse(semantic_enforcement.record_verdict(row, compiled)["passed"])

    def test_independent_targeting_mention_survives_biomarker_projection(self):
        compiled = self.admitted("anti-HER2 trials in HER2-positive breast cancer in USA " + WINDOW)
        self.assertIn("HER2 targeting", compiled["retrieval"]["mechanisms"])
        mechanism = next(c for c in compiled["constraints"] if c["kind"] == "mechanism")
        self.assertEqual(mechanism["source"]["text"], "anti-HER2")
        row = source_probe(["olaparib"],
            source_eligibility={"eligibilityCriteria": "Inclusion criteria:\nPatients with HER2-positive breast cancer."})
        self.assertFalse(semantic_enforcement.record_verdict(row, compiled)["passed"])
        specific = source_probe(["trastuzumab"],
            title="Synthetic trial of anti-HER2 trastuzumab in breast cancer",
            source_intervention_records=[{"name": "trastuzumab", "type": "BIOLOGICAL", "description": "Anti-HER2 monoclonal antibody."}],
            source_eligibility={"eligibilityCriteria": "Inclusion criteria:\nPatients with HER2-positive breast cancer."})
        self.assertTrue(semantic_enforcement.record_verdict(specific, compiled)["passed"])
        target_query = compile_query("Найди HER2-направленные препараты при HER2-положительном раке молочной железы.")
        self.assertEqual(target_query["status"], "admitted", target_query["unresolved"])
        target = [c for c in target_query["constraints"] if c["kind"] == "target"]
        self.assertEqual(len(target), 1)
        self.assertEqual(target[0]["source"]["start"], target_query["question"].index("HER2"))
        self.assertEqual(target_query["retrieval"]["targets"], ["HER2"])

    def test_followup_preserves_biomarker_without_restoring_imputed_target(self):
        parent = self.admitted("HER2-positive breast cancer trials in USA " + WINDOW)
        follow = semantic_query.compile_query("за 2025 год", today=NOW, previous=parent, use_model=False)
        self.assertEqual(follow["status"], "admitted", follow["unresolved"])
        self.assertEqual(follow["retrieval"]["targets"], [])
        self.assertEqual(follow["retrieval"]["clinical_qualifiers"], parent["retrieval"]["clinical_qualifiers"])

    def test_ambiguous_targeting_biomarker_overlap_does_not_broaden_query(self):
        compiled = compile_query("anti-HER2-positive breast cancer trials in USA " + WINDOW)
        self.assertEqual(compiled["status"], "needs_clarification")
        self.assertTrue(any(v["reason"] == "overlapping_biomarker_and_targeting_requires_clarification"
                            for v in compiled["unresolved"]))
        self.assertIn("HER2 targeting", compiled["retrieval"]["mechanisms"])

    def test_query_engine_followup_keeps_compiled_explicit_nct_route(self):
        compiled = self.admitted("NCT01081951 ovarian cancer clinical trials in USA " + WINDOW)
        old = query_record(compiled)
        old["id"], old["state"] = "a" * 32, "done"
        new = dict(id="b" * 32, question="за 2024 год", parent=old["id"], speed="fast",
                   created="2026-12-04T00:00:00Z", state="start", pages_full=True)
        calls = []
        def empty_get(url, params=None, **kwargs):
            calls.append(deepcopy(params or {}))
            return httpx.Response(200, json={"studies": [], "totalCount": 0}, request=httpx.Request("GET", url))
        with patch.object(store, "DATA", self.directory / "ordinary-data"):
            store.init()
            query_engine.save(old)
            with patch.dict(os.environ, {"RADAR_SEMANTIC_MODELS": "0", "RADAR_RESEARCH_NETWORK": "0"}):
                with patch("query_registry_id.httpx.get", side_effect=empty_get):
                    with Observe("query_engine_explicit_nct_followup") as observer:
                        query_engine.research(new)
        self.assertEqual(new["semantic_query"]["status"], "admitted", new.get("summary"))
        self.assertEqual(new["semantic_query"]["retrieval"]["identifiers"], ["NCT01081951"])
        self.assertEqual(new["state"], "done", new.get("summary"))
        self.assertEqual([c.get("filter.ids") for c in calls], ["NCT01081951"])
        self.assertEqual(observer.calls["query_engine.py:lookup"], 0)
        self.assertGreater(observer.calls["query_registry_id.py:lookup"], 0)

    def test_adc_trial_topic_does_not_classify_a_small_molecule_candidate(self):
        compiled = self.admitted("рак молочной железы ADC в США за 2020-2025 годы")
        row = source_probe(["trastuzumab deruxtecan", "olaparib"])
        self.assertTrue(semantic_enforcement.record_verdict(row, compiled)["passed"])
        with Observe("candidate_scope_after_actual_normalization"):
            result = self.groups(row, compiled)
        self.assertEqual([g["name"].casefold() for g in result["groups"]], ["trastuzumab deruxtecan"])
        self.assertEqual([r["group"]["name"].casefold() for r in result["excluded"]], ["olaparib"])
        self.assertEqual(row["source_interventions"], ["trastuzumab deruxtecan", "olaparib"])
        self.assertTrue(result["receipt"]["comparators_preserved_in_sources"])

    def test_naked_antibody_product_query_does_not_match_an_adc_by_substring(self):
        compiled = self.admitted("trastuzumab breast cancer clinical trials in USA " + WINDOW)
        result = self.groups(source_probe(["trastuzumab", "trastuzumab deruxtecan"]), compiled)
        self.assertEqual([g["name"].casefold() for g in result["groups"]], ["trastuzumab"])

    def test_trial_parp_keyword_is_insufficient_for_each_drug_candidate(self):
        compiled = self.admitted("PARP inhibitors ovarian cancer trials in USA during 2020-2025")
        row = source_probe(["olaparib", "carboplatin"], conditions=["Ovarian Cancer"],
                           source_keywords=["PARP inhibitors"])
        self.assertTrue(semantic_enforcement.record_verdict(row, compiled)["passed"])
        result = self.groups(row, compiled)
        self.assertEqual(result["groups"], [])
        self.assertEqual(len(result["excluded"]), 2)

    def test_linked_intervention_description_can_support_only_its_candidate(self):
        compiled = self.admitted("PARP inhibitors ovarian cancer trials in USA during 2020-2025")
        row = source_probe(["olaparib", "carboplatin"], conditions=["Ovarian Cancer"],
                           source_keywords=["PARP inhibitors"])
        row["source_intervention_records"][0]["description"] = "Synthetic source assertion: olaparib is a PARP inhibitor."
        result = self.groups(row, compiled)
        self.assertEqual([g["name"].casefold() for g in result["groups"]], ["olaparib"])
        self.assertEqual([r["group"]["name"].casefold() for r in result["excluded"]], ["carboplatin"])

    def test_another_drug_in_linked_description_does_not_transfer_its_mechanism(self):
        compiled = self.admitted("PARP inhibitors ovarian cancer trials in USA during 2020-2025")
        row = source_probe(["olaparib", "carboplatin"], conditions=["Ovarian Cancer"])
        row["source_intervention_records"][1]["description"] = "Synthetic probe: carboplatin administered with olaparib, a PARP inhibitor."
        result = self.groups(row, compiled)
        self.assertEqual(result["groups"], [])
        self.assertEqual(len(result["excluded"]), 2)

    def test_candidate_exact_class_edges_do_not_transfer_across_trial_arms(self):
        compiled = self.admitted("statins breast cancer trials in USA during 2020-2025")
        result = self.groups(source_probe(["Atorvastatin", "cisplatin"]), compiled)
        self.assertEqual([g["name"].casefold() for g in result["groups"]], ["atorvastatin"])
        self.assertEqual([r["group"]["name"].casefold() for r in result["excluded"]], ["cisplatin"])

    def test_negated_class_never_swallows_a_following_country_constraint(self):
        for question in ("breast cancer trials excluding statins in USA " + WINDOW,
                         "рак молочной железы без статинов в США за 2020-2025 годы"):
            compiled = compile_query(question)
            if compiled["status"] == "admitted":
                self.assertEqual(compiled["retrieval"]["countries"], ["US"], compiled["retrieval"])
                self.assertFalse(any(v["kind"] == "country" and v["value"] == "US"
                                     for v in compiled["retrieval"]["exclusions"]))
            else:
                self.assertEqual(compiled["status"], "needs_clarification")
                self.assertTrue(compiled["unresolved"])

    def test_known_asset_archive_cannot_answer_a_new_incompatible_indication(self):
        marker = "UNSCOPED_ARCHIVED_BREAST_CANCER_CONCLUSION"
        saved = dict(id="capivasertib", name="Capivasertib", summary=marker, sources=[],
                     sections=[dict(key="clinical", title="Archived clinical section", body=marker)])
        new = dict(id="d" * 32, question="capivasertib Parkinson's Disease clinical trials in USA " + WINDOW,
                   speed="fast", created="2026-12-04T00:00:00Z", state="start", pages_full=False)
        with patch.object(store, "DATA", self.directory / "profile-data"):
            store.init()
            with store.db(write=True) as db:
                db.execute("INSERT INTO asset(id,name,payload) VALUES(?,?,?)",
                           ("capivasertib", "Capivasertib", json.dumps({"brand": "Truqap", "nct": "NCT04305496"})))
            # The stored profile is an explicit synthetic source-data boundary.
            # Compiler, routing, extension, source screening and runtime are real.
            with patch("query_asset.profile", return_value=deepcopy(saved)):
                with patch.dict(os.environ, {"RADAR_SEMANTIC_MODELS": "0", "RADAR_RESEARCH_NETWORK": "0"}):
                    with Observe("known_asset_incompatible_scope_archive_boundary") as observer:
                        query_engine.research(new)
        self.assertEqual(new["semantic_query"]["status"], "admitted", new.get("summary"))
        self.assertEqual(new["state"], "done", new.get("summary"))
        self.assertFalse(new.get("profiles"))
        self.assertNotIn(marker, new.get("summary", ""))
        self.assertNotIn(marker, new.get("analysis", ""))
        self.assertTrue(new["stored_profiles_context"]["context_only"])
        self.assertGreater(observer.calls["query_registry_id.py:extend_profiles"], 0)

    def test_candidate_exclusion_absence_remains_unresolved_and_preserves_group(self):
        compiled = self.admitted("breast cancer trials in USA excluding statins " + WINDOW)
        # Olaparib is retained as a real name but absent from the pinned
        # descriptor-only catalog; absence of a statin edge proves no negation.
        result = self.groups(source_probe(["olaparib"]), compiled)
        self.assertEqual(result["groups"], [])
        self.assertEqual(len(result["excluded"]), 1)
        self.assertTrue(any(c["reason"] == "absence_of_match_does_not_prove_exclusion"
                            for c in result["excluded"][0]["checks"]))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--receipt")
    args = parser.parse_args()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SemanticPipelineIntegration)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if args.receipt:
        files = ["semantic_query.py", "semantic_enforcement.py", "semantic_candidate_scope.py",
                 "semantic_source_verification.py", "integration_research.py", "query_engine.py",
                 "query_registry_id.py", "decision_geo.py", "normalization_runtime.py",
                 "retrieval_coverage/registries.py"]
        receipt = dict(schema="semantic-pipeline-independent-regression/1",
                       evidence_class="offline_public_snapshot_replay_and_labelled_synthetic_scope_faults",
                       network_boundary="HTTP explicitly mocked; transport receipt calls are local mocked exchanges",
                       real_network_requests=0, model_calls=0,
                       tests=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                       failed_tests=[str(t) for t, _ in result.failures + result.errors],
                       observer=OBSERVATIONS, code_sha256={f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in files},
                       test_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        Path(args.receipt).write_text(json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2))
    raise SystemExit(0 if result.wasSuccessful() else 1)
