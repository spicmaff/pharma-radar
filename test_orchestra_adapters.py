"""Contract and safety regressions for pure orchestra adapters.

All fixtures below are synthetic. URLs are identifiers used to test projection;
these tests do not fetch records or assert that a scientific conclusion is true.
"""
import copy
import importlib.util
import math
import sys
import unittest
from unittest.mock import patch

from pharma_orchestra import adapters as a
from pharma_orchestra.contracts import normalize_request


def sample_card():
    return {
        "key": "candidate-fixture", "name": "A + B", "modality": "molecule",
        "conditions": ["Broad disease label"],
        "context": {"comparator": True},
        "metrics": {"clinical": 0.9, "economics": None},
        "policy": {"score": 99, "evidence_gates": {
            "rights": {"status": "unknown"}, "benefit": {"status": "conditional"}}},
        "economics": {"status": "illustrative", "scenarios": [{"revenue": 123}]},
        "research_scope": {
            "query": {"question": "PRIVATE_STRATEGY: acquire the company",
                      "indication": "Broad disease label", "end": "2026-12-04",
                      "countries": ["US"]},
            "candidate": {"key": "candidate-fixture", "name": "A + B",
                          "kind": "molecule", "identity_class": "regimen"},
            "ncts": ["NCT00000001"],
            "cohort_status": {"NCT00000001": "mixed_indications"},
            "study_conditions": {"NCT00000001": ["Broad disease label", "Other disease"]},
            "protocol_names": {"NCT00000001": ["A + B"]},
            "unknowns": [{"code": "mixed_indications", "text": "No separated cohort outcome",
                          "nct": "NCT00000001"}],
            "sources": [{
                "id": "public-source-fixture",
                "url": "https://clinicaltrials.gov/study/NCT00000001",
                "classification": "public", "source_snapshot_sha256": "a" * 64,
                "captured_at": "2026-12-03T10:00:00+00:00",
                "available_at": "2026-12-03T09:00:00+00:00",
                "publication_time": "2026-12-02",
                "event_time": "2026-12-01",
                "date": "2026-12-01", "source_version": "2026-12-02",
                "status": "verified", "body": "PRIVATE_SOURCE_BODY",
            }],
        },
        "research_plan": {"remaining": [{"code": "safety_evidence", "nct": "NCT00000001",
                                         "text": "No arm-matched safety result"}]},
    }


class LegacyRequestContracts(unittest.TestCase):
    def test_large_source_inventory_is_preserved_while_engine_seeds_stay_bounded(self):
        from pharma_orchestra.contracts import ContractError, MAX_SEED_SOURCES, digest
        card=sample_card()
        many=[{"id":"paper-"+str(i),"url":"https://papers.invalid/"+str(i),"classification":"public"}
              for i in range(MAX_SEED_SOURCES+3)]
        card["papers"]={"sources":many}
        card["industry"]={"rights":{"sources":[{"id":"rights","url":"https://rights.invalid/1"},
                   {"id":"restricted","url":many[0]["url"],"classification":"private"}]}}
        original=copy.deepcopy(card)
        request=a.request_from_card(card)
        inventory=request["seed_source_inventory"];seeds=request["seed_sources"]
        self.assertEqual(inventory["total"],len(many)+3)
        self.assertEqual(inventory["source_sha256"],digest(inventory["references"]))
        self.assertEqual(inventory["selected_sha256"],digest(seeds))
        self.assertEqual(len(seeds),MAX_SEED_SOURCES)
        self.assertIn("rights",{row["id"] for row in seeds})
        self.assertNotIn(many[0]["id"],{row["id"] for row in seeds})
        self.assertEqual(request,a.request_from_card(card))
        self.assertEqual(original,card)
        normalized=normalize_request(request)
        self.assertNotIn("seed_source_inventory",normalized)
        self.assertEqual(normalized["scope"],request["scope"])
        with self.assertRaises(ContractError):
            normalize_request(dict(request,seed_sources=inventory["references"]))


    def test_scoped_projection_is_nonmutating_and_not_a_decision(self):
        card = sample_card()
        before = copy.deepcopy(card)
        request = a.request_from_card(card)
        self.assertEqual(card, before)
        self.assertEqual(request["mode"], "DEEP")
        self.assertEqual(request["classification"], "private")
        self.assertEqual(request["candidate"]["name"], "A + B")
        self.assertEqual(request["candidate"]["identity_class"], "regimen")
        self.assertEqual(request["scope"]["intervention"], "A + B")
        self.assertNotIn("metrics", request)
        self.assertNotIn("policy", request)
        request["scope"]["protocols"][0]["conditions"].append("Changed")
        self.assertEqual(card, before)

    def test_no_population_or_comparator_guessed_from_disease_or_boolean_role(self):
        request = a.request_from_card(sample_card())
        self.assertIsNone(request["scope"]["population"])
        self.assertIsNone(request["scope"]["comparator"])
        self.assertEqual(request["scope"]["outcomes"], [])
        self.assertEqual(request["scope"]["indication"], "Broad disease label")
        codes = {g["code"] for g in request["initial_gaps"]}
        self.assertTrue({"scope_population", "scope_comparator", "scope_outcomes"} <= codes)

    def test_explicit_scope_is_preserved_including_hybrid_names(self):
        card = sample_card()
        card["scope"] = {"population": "Adults in a prespecified cohort",
                         "intervention": "CD19/CD22 CAR-T",
                         "comparator": "Specified control", "outcomes": ["OS", "PFS"]}
        request = a.request_from_card(card, "full")
        self.assertEqual(request["scope"]["population"], card["scope"]["population"])
        self.assertEqual(request["scope"]["intervention"], "CD19/CD22 CAR-T")
        self.assertEqual(request["scope"]["comparator"], "Specified control")
        self.assertEqual(request["scope"]["outcomes"], ["OS", "PFS"])
        self.assertEqual(request["mode"], "FULL")

    def test_requires_explicit_day_cutoff_without_silently_broadening_instant(self):
        card = sample_card()
        del card["research_scope"]["query"]["end"]
        with self.assertRaises(ValueError):
            a.request_from_card(card)
        card["as_of"] = "2026-12-04T12:00:00"
        with self.assertRaises(ValueError):
            a.request_from_card(card)
        card["as_of"] = "2026-12-04T12:00:00+03:00"
        with self.assertRaises(ValueError):
            a.request_from_card(card)

    def test_adapter_request_is_accepted_by_actual_engine_contract(self):
        for mode in ("FAST", "FULL", "DEEP"):
            request = a.request_from_card(sample_card(), mode)
            normalized = normalize_request(request)
            self.assertEqual(normalized["mode"], mode)
            self.assertEqual(normalized["scope"]["nct_ids"], ["NCT00000001"])
            self.assertEqual(normalized["initial_gaps"], request["initial_gaps"])
            self.assertEqual(normalized["seed_sources"], request["seed_sources"])

    def test_identifier_only_candidate_is_marked_not_invented_scientific_name(self):
        request = a.request_from_card({"key": "opaque-record", "as_of": "2026-12-04"})
        self.assertEqual(request["candidate"]["name"], "opaque-record")
        self.assertEqual(request["candidate"]["name_origin"], "identifier_only_not_scientific_name")
        self.assertEqual(normalize_request(request)["candidate"], request["candidate"])

    def test_malformed_nct_remains_a_gap_without_becoming_a_query_identifier(self):
        card = sample_card()
        card["research_scope"]["ncts"].append("NCT123")
        request = a.request_from_card(card)
        self.assertEqual(request["scope"]["nct_ids"], ["NCT00000001"])
        self.assertTrue(any(g["code"] == "protocol_identifier_invalid"
                            and g["protocol_id"] == "NCT123" for g in request["initial_gaps"]))

    def test_question_above_engine_limit_is_rejected_without_truncation(self):
        card = sample_card()
        card["research_scope"]["query"]["question"] = "x" * 5001
        with self.assertRaises(ValueError):
            a.request_from_card(card)

    def test_bad_mode_bad_candidate_and_nonfinite_data_fail_closed(self):
        with self.assertRaises(ValueError):
            a.request_from_card(sample_card(), "MONITOR")
        with self.assertRaises(ValueError):
            a.request_from_card({"as_of": "2026-12-04"})
        card = sample_card()
        card["metrics"]["clinical"] = math.nan
        with self.assertRaises(ValueError):
            a.request_from_card(card)

    def test_all_required_domains_have_explicit_unverified_work(self):
        request = a.request_from_card(sample_card())
        self.assertEqual(set(request["required_domains"]), set(a.REQUIRED_DOMAINS))
        self.assertEqual({g["domain"] for g in request["initial_gaps"]}, set(a.REQUIRED_DOMAINS))
        self.assertTrue(all(g["status"] == "unverified" for g in request["initial_gaps"]))
        self.assertTrue(any(g["code"] == "illustrative_economics" for g in request["initial_gaps"]))
        self.assertTrue(any(g.get("legacy_status") == "conditional" for g in request["initial_gaps"]))

    def test_source_dates_are_not_conflated_and_legacy_status_is_not_admission(self):
        source = a.request_from_card(sample_card())["seed_sources"][0]
        self.assertEqual(source["available_at"], "2026-12-03T09:00:00+00:00")
        self.assertEqual(source["captured_at"], "2026-12-03T10:00:00+00:00")
        self.assertEqual(source["published_at"], "2026-12-02")
        self.assertEqual(source["event_at"], "2026-12-01")
        self.assertEqual(source["legacy_date"], "2026-12-01")
        self.assertEqual(source["status"], "unverified")
        self.assertEqual(source["source_state"], "verified")
        self.assertEqual(source["sha256"], "a" * 64)
        self.assertNotIn("body", source)

    def test_bare_legacy_date_never_becomes_source_availability(self):
        card = sample_card()
        row = card["research_scope"]["sources"][0]
        del row["available_at"]
        del row["captured_at"]
        source = a.request_from_card(card)["seed_sources"][0]
        self.assertNotIn("available_at", source)
        self.assertNotIn("captured_at", source)
        self.assertEqual(source["legacy_date"], "2026-12-01")

    def test_source_classification_stays_private_or_unclassified(self):
        card = sample_card()
        source = card["research_scope"]["sources"][0]
        source["classification"] = "private"
        source["access"] = "public"
        self.assertEqual(a.request_from_card(card)["seed_sources"][0]["classification"], "private")
        del source["classification"]
        del source["access"]
        self.assertEqual(a.request_from_card(card)["seed_sources"][0]["classification"], "unclassified")

    def test_two_versions_at_same_url_are_not_merged(self):
        card = sample_card()
        second = copy.deepcopy(card["research_scope"]["sources"][0])
        second.update(source_snapshot_sha256="b" * 64, source_version="2026-12-03")
        card["research_scope"]["sources"].append(second)
        self.assertEqual(len(a.request_from_card(card)["seed_sources"]), 2)

    def test_attach_result_changes_only_orchestra_and_requires_review(self):
        card = sample_card()
        original = copy.deepcopy(card)
        report = {"run_id": "test-run", "admission": "accepted",
                  "clinical": {"value": "UNTRUSTED_PROPOSAL"},
                  "_adapter": {"business_decision_updated": True}}
        attached = a.attach_result(card, report)
        self.assertEqual(card, original)
        self.assertEqual({k: v for k, v in attached.items() if k != "orchestra"}, original)
        self.assertEqual(attached["orchestra"]["_adapter"]["admission"], "context_only")
        self.assertFalse(attached["orchestra"]["_adapter"]["business_decision_updated"])
        attached["orchestra"]["clinical"]["value"] = "changed"
        self.assertEqual(report["clinical"]["value"], "UNTRUSTED_PROPOSAL")

    def test_run_core_sidecar_does_not_create_accepted_records(self):
        report = {"run_id": "r", "claims": [{"status": "proposed"}]}
        exported = a.run_core_attachment(report)
        self.assertEqual(exported["admission"], "context_only")
        self.assertFalse(exported["creates_tasks"])
        self.assertFalse(exported["accepts_claims"])
        self.assertEqual(len(exported["report_sha256"]), 64)
        exported["report"]["claims"].clear()
        self.assertTrue(report["claims"])

    def test_packet_adapter_excludes_private_assumptions_and_reviews(self):
        packet = {"asset_id": "asset", "title": "Private product title",
                  "indication": "Condition", "access": "private",
                  "source_mode": "stored_dossier", "historical_cutoff": "2026-12-04",
                  "sources": [{"id": "s", "url": "https://pubmed.ncbi.nlm.nih.gov/123/",
                               "hash": "c" * 64, "access": "private", "integrity": "verified"}],
                  "assumptions": {"private_price": 123}, "reviews": [{"reviewer": "Secret"}],
                  "records": [{"kind": "gate_review", "value": True, "status": "accepted"}]}
        request = a.request_from_packet(packet)
        self.assertEqual(request["seed_sources"][0]["classification"], "private")
        self.assertEqual(request["seed_sources"][0]["status"], "unverified")
        self.assertNotIn("records", request)
        self.assertNotIn("assumptions", request)
        self.assertNotIn("reviews", request)
        with self.assertRaises(ValueError):
            a.request_from_packet(packet, {"scope": {"asset_id": "other"}})
        del packet["historical_cutoff"]
        with self.assertRaises(ValueError):
            a.request_from_packet(packet)


class ClassificationBoundaryContracts(unittest.TestCase):
    @staticmethod
    def packet(source_labels, packet_access="public"):
        return {
            "asset_id": "synthetic-classification-regression",
            "source_mode": "stored_dossier", "access": packet_access,
            "historical_cutoff": "2026-12-04",
            "sources": [{"url": "https://pubmed.ncbi.nlm.nih.gov/123/", **source_labels}],
        }

    def test_public_packet_never_promotes_absent_or_unknown_source_labels(self):
        labels = [{}, {"classification": "unknown"}, {"classification": "unclassified"},
                  {"access": "unknown"}, {"access": "unclassified"},
                  {"classification": None}, {"classification": False},
                  {"classification": {"label": "public"}}]
        for source_labels in labels:
            with self.subTest(source_labels=source_labels):
                request = a.request_from_packet(self.packet(source_labels))
                self.assertEqual(request["seed_sources"][0]["classification"], "unclassified")
                self.assertEqual(a.external_handoff(request)["sources"], [])

    def test_conflicting_or_malformed_explicit_labels_fail_closed(self):
        labels = [
            {"classification": "unclassified", "access": "public"},
            {"classification": "public", "access": "unknown"},
            {"classification": None, "access": "public"},
            {"classification": "public", "access": None},
        ]
        for source_labels in labels:
            with self.subTest(source_labels=source_labels):
                request = a.request_from_packet(self.packet(source_labels))
                self.assertEqual(request["seed_sources"][0]["classification"], "unclassified")
                self.assertEqual(a.external_handoff(request)["sources"], [])
                # Direct handoff must enforce the same rule, even without the packet adapter.
                request["seed_sources"] = self.packet(source_labels)["sources"]
                self.assertEqual(a.external_handoff(request)["sources"], [])

    def test_private_packet_conservatively_restricts_unknown_sources(self):
        for labels in ({}, {"classification": "unclassified"}, {"access": "unknown"}):
            with self.subTest(source_labels=labels):
                request = a.request_from_packet(self.packet(labels, "private"))
                self.assertEqual(request["seed_sources"][0]["classification"], "private")
                self.assertEqual(a.external_handoff(request)["sources"], [])

    def test_public_requires_consistent_explicit_source_labels(self):
        for packet_access in ("public", "private"):
            for labels in ({"classification": "public"}, {"access": "public"},
                           {"classification": "public", "access": "public"}):
                with self.subTest(packet_access=packet_access, source_labels=labels):
                    request = a.request_from_packet(self.packet(labels, packet_access))
                    self.assertEqual(request["seed_sources"][0]["classification"], "public")
                    self.assertEqual(len(a.external_handoff(request)["sources"]), 1)

    def test_private_source_label_wins_over_any_public_label(self):
        for restricted in ("private", "confidential", "restricted"):
            for labels in ({"classification": restricted, "access": "public"},
                           {"classification": "public", "access": restricted}):
                with self.subTest(source_labels=labels):
                    request = a.request_from_packet(self.packet(labels))
                    self.assertEqual(request["seed_sources"][0]["classification"], "private")
                    self.assertEqual(a.external_handoff(request)["sources"], [])


class PublicHandoffContracts(unittest.TestCase):
    def test_private_question_candidate_and_extra_state_cannot_leak(self):
        request = a.request_from_card(sample_card())
        request["private_cost"] = "PRIVATE_FINANCE"
        state = {"sources": [], "raw_model_output": "PRIVATE_MODEL",
                 "candidate": "PRIVATE_NAME", "session": {"token": "PRIVATE_TOKEN"}}
        result = a.external_handoff(request, state)
        serialized = str(result)
        for marker in ("PRIVATE_STRATEGY", "PRIVATE_FINANCE", "PRIVATE_MODEL",
                       "PRIVATE_NAME", "PRIVATE_TOKEN", "PRIVATE_SOURCE_BODY", "A + B"):
            self.assertNotIn(marker, serialized)
        self.assertEqual(result["state"], "ready_for_manual_review")
        self.assertEqual(result["sources"][0]["record_id"], "NCT00000001")
        self.assertFalse(result["automatic_submission"])
        self.assertEqual(result["import_policy"]["default_status"], "unverified")
        self.assertFalse(result["import_policy"]["model_conclusions_are_evidence"])

    def test_private_unclassified_synthetic_retracted_and_mutated_urls_are_blocked(self):
        request = a.request_from_card(sample_card())
        safe = "https://pubmed.ncbi.nlm.nih.gov/123/"
        request["seed_sources"] = [
            {"url": safe, "classification": "private"},
            {"url": "https://pubmed.ncbi.nlm.nih.gov/124/"},
            {"url": "https://pubmed.ncbi.nlm.nih.gov/125/", "classification": "public", "synthetic": True},
            {"url": "https://pubmed.ncbi.nlm.nih.gov/126/", "classification": "public", "source_state": "retracted"},
            {"url": "https://pubmed.ncbi.nlm.nih.gov/127/?token=PRIVATE_TOKEN", "classification": "public"},
            {"url": "https://pubmed.ncbi.nlm.nih.gov/128/#PRIVATE_TOKEN", "classification": "public"},
            {"url": "https://PRIVATE_TOKEN@pubmed.ncbi.nlm.nih.gov/129/", "classification": "public"},
            {"url": "https://pubmed.ncbi.nlm.nih.gov:443/130/", "classification": "public"},
            {"url": "https://pubmed.ncbi.nlm.nih.gov.attacker.invalid/131/", "classification": "public"},
            {"url": "http://127.0.0.1/private", "classification": "public"},
        ]
        result = a.external_handoff(request)
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["excluded_source_count"], 10)
        self.assertEqual(result["state"], "blocked_no_public_references")
        self.assertNotIn("PRIVATE_TOKEN", str(result))

    def test_known_future_or_malformed_availability_is_not_exported(self):
        request = a.request_from_card(sample_card())
        request["seed_sources"][0]["captured_at"] = "2026-12-05T00:00:00Z"
        self.assertEqual(a.external_handoff(request)["sources"], [])
        request["seed_sources"][0]["captured_at"] = "not-a-time"
        self.assertEqual(a.external_handoff(request)["sources"], [])
        del request["seed_sources"][0]["captured_at"]
        result = a.external_handoff(request)
        self.assertTrue(result["sources"])
        self.assertTrue(result["import_policy"]["historical_availability_requires_verification"])

    def test_unknown_reference_does_not_inherit_public_classification_from_request(self):
        request = a.request_from_card(sample_card())
        request["classification"] = "public"
        request["seed_sources"][0]["classification"] = "unclassified"
        self.assertEqual(a.external_handoff(request)["sources"], [])

    def test_internal_state_source_map_is_supported_without_exporting_its_private_keys(self):
        request = a.request_from_card(sample_card())
        request["seed_sources"] = []
        source = {"url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC123/",
                  "classification": "public", "retrieved_at": "2026-12-03T10:00:00Z",
                  "content": "PRIVATE_LOCAL_CONTENT"}
        state = {"sources": {"PRIVATE_INTERNAL_KEY": source}, "conclusions": ["PRIVATE_INTERPRETATION"]}
        result = a.external_handoff(request, state)
        self.assertEqual(len(result["sources"]), 1)
        self.assertNotIn("PRIVATE_", str(result))
        source["retrieved_at"] = "2026-12-05T00:00:00Z"
        self.assertEqual(a.external_handoff(request, state)["sources"], [])

    def test_conflicting_private_label_cannot_be_overridden_by_state(self):
        request = a.request_from_card(sample_card())
        url = request["seed_sources"][0]["url"]
        request["seed_sources"][0]["classification"] = "private"
        result = a.external_handoff(request, {"sources": [{"url": url, "classification": "public"}]})
        self.assertEqual(result["sources"], [])

    def test_closed_fixture_never_becomes_external_evidence(self):
        packet = {"asset_id": "synthetic", "source_mode": "closed_fixture", "access": "public",
                  "historical_cutoff": "2026-12-04",
                  "sources": [{"url": "https://clinicaltrials.gov/study/NCT00000001", "access": "public"}]}
        request = a.request_from_packet(packet)
        self.assertTrue(request["seed_sources"][0]["synthetic"])
        self.assertEqual(a.external_handoff(request)["sources"], [])

    def test_europepmc_namespace_must_match_its_identifier(self):
        request = a.request_from_card(sample_card())
        request["seed_sources"] = [
            {"url": "https://europepmc.org/article/MED/123", "classification": "public"},
            {"url": "https://europepmc.org/article/PMC/PMC123", "classification": "public"},
            {"url": "https://europepmc.org/article/MED/PMC123", "classification": "public"},
        ]
        result = a.external_handoff(request)
        self.assertEqual({s["record_id"] for s in result["sources"]}, {"123", "PMC123"})
        self.assertEqual(result["excluded_source_count"], 1)

    def test_only_known_domains_and_public_canonical_record_ids_are_exported(self):
        request = a.request_from_card(sample_card())
        request["required_domains"] += ["PRIVATE_DOMAIN", "clinical"]
        request["seed_sources"] = [
            {"url": "https://pubmed.ncbi.nlm.nih.gov/123/", "classification": "public", "id": "PRIVATE_ID"},
            {"url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC123/", "classification": "public"},
            {"url": "https://arxiv.org/abs/2503.13657", "classification": "public"},
        ]
        result = a.external_handoff(request)
        self.assertEqual(len(result["sources"]), 3)
        self.assertNotIn("PRIVATE_ID", str(result))
        self.assertNotIn("PRIVATE_DOMAIN", str(result))
        self.assertEqual(result["required_domains"].count("clinical"), 1)


class RelayAndMcpContracts(unittest.TestCase):
    def test_relay_preserves_real_failure_and_proposal_without_invented_chatter(self):
        events = [
            {"seq": 1, "at": "2026-12-04T00:00:00Z", "kind": "action_proposed",
             "actor": "planner", "detail": {"agent": "planner", "status": "proposed", "text": "FAKE_DEBATE"}},
            {"seq": 2, "at": "2026-12-04T00:00:01Z", "kind": "tool_finished",
             "detail": {"tool": "registry", "status": "failed", "elapsed_ms": 8,
                        "input_tokens": True, "output_tokens": -1, "error": "PRIVATE_TEXT"}},
            {"kind": "planned_narrative", "text": "no actual event identifier"},
        ]
        result = a.relay_events({"events": events})
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["status"], "proposed")
        self.assertEqual(result[0]["actor"], "planner")
        self.assertEqual(result[1]["status"], "failed")
        self.assertEqual(result[1]["elapsed_ms"], 8)
        self.assertNotIn("input_tokens", result[1])
        self.assertNotIn("output_tokens", result[1])
        self.assertNotIn("FAKE_DEBATE", str(result))
        self.assertNotIn("PRIVATE_TEXT", str(result))
        self.assertFalse(any("success" in r or "done" in r for r in result))

    def test_relay_drops_malformed_timestamps_and_nonphysical_meter_values(self):
        events = [
            {"seq": 1, "at": {"private": "do not copy"}, "kind": "started"},
            {"seq": 2, "at": "2026-12-04T00:00:00Z", "kind": "tool_finished",
             "detail": {"elapsed_ms": 10**400, "requests": True},
             "usage": {"input_tokens": 1, "output_tokens": -2}},
        ]
        result = a.relay_events(events)
        self.assertEqual(len(result), 1)
        self.assertNotIn("elapsed_ms", result[0])
        self.assertNotIn("requests", result[0])
        self.assertEqual(result[0]["usage"], {"input_tokens": 1})

    def test_relay_deduplicates_replayed_events_and_rejects_conflict(self):
        event = {"seq": 1, "run_id": "r", "at": 1, "kind": "started"}
        self.assertEqual(len(a.relay_events([event, copy.deepcopy(event)])), 1)
        other = dict(event, kind="failed")
        with self.assertRaises(ValueError):
            a.relay_events([event, other])

    def test_mcp_registration_is_inert_and_annotations_match_actions(self):
        class FakeServer:
            def __init__(self):
                self.tools = {}
            def tool(self, **metadata):
                def register(fn):
                    self.tools[metadata["name"]] = (metadata, fn)
                    return fn
                return register
        class FakeService:
            def __init__(self):
                self.calls = []
            def create(self, request):
                self.calls.append(("create", request))
                return {"run_id": "run-1"}
            def advance(self, run_id, max_steps):
                self.calls.append(("advance", run_id, max_steps))
                return {"status": "paused"}
            def status(self, run_id):
                self.calls.append(("status", run_id))
                return {"status": "paused"}
            def events(self, run_id, after):
                self.calls.append(("events", run_id, after))
                return []
        server, service = FakeServer(), FakeService()
        tools = a.register_mcp(server, service)
        self.assertEqual(service.calls, [])
        self.assertEqual(set(tools), set(a.mcp_contracts()))
        for name in ("orchestra_status", "orchestra_events"):
            self.assertTrue(server.tools[name][0]["annotations"]["readOnlyHint"])
        self.assertFalse(server.tools["orchestra_create"][0]["annotations"]["readOnlyHint"])
        self.assertTrue(server.tools["orchestra_advance"][0]["annotations"]["openWorldHint"])
        original = {"question": "local"}
        self.assertEqual(tools["orchestra_create"](original)["run_id"], "run-1")
        original["question"] = "changed"
        self.assertEqual(service.calls[0][1]["question"], "local")
        tools["orchestra_advance"]("run-1", 10)
        tools["orchestra_status"]("run-1")
        tools["orchestra_events"]("run-1", 2)
        self.assertEqual(service.calls[1:], [("advance", "run-1", 10), ("status", "run-1"), ("events", "run-1", 2)])
        for bad in (True, 0, -1, 1001):
            with self.assertRaises(ValueError):
                tools["orchestra_advance"]("run-1", bad)
        with self.assertRaises(ValueError):
            tools["orchestra_status"]("../../production")
        with self.assertRaises(ValueError):
            tools["orchestra_events"]("run-1", True)

    def test_adapter_import_does_not_need_production_modules_or_mcp_sdk(self):
        spec = importlib.util.spec_from_file_location("orchestra_adapter_isolation_probe", a.__file__)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"store": None, "decision_hub": None,
                                      "run_core": None, "mcp": None, "query_engine": None}):
            spec.loader.exec_module(module)
        self.assertTrue(callable(module.request_from_card))
        self.assertTrue(callable(module.register_mcp))


if __name__ == "__main__":
    unittest.main()
