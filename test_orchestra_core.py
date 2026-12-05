"""Deterministic fault/admission tests. Scripted models below are TEST DOUBLES,
not evidence of autonomous research. Live model receipts are stored separately.
"""
import copy
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from pharma_orchestra.budget import extend, exhausted
from pharma_orchestra.contracts import ContractError, digest, normalize_request, obj, scope_key, validate
from pharma_orchestra.engine import Orchestra
from pharma_orchestra.state import StateConflict, StateStore
from pharma_orchestra.tools import (PublicNetwork, ToolContext, ToolSpec, default_registry, literature_search,
                                    registry_safety, source_record, trial_fetch, trial_view)


def request(mode="DEEP", domains=None, **extra):
    value = {"question": "Synthetic unit test: inspect candidate TrialDrug in NCT00000001.", "candidate": {"name": "TrialDrug"},
             "scope": {"as_of": "2026-12-04", "nct_ids": ["NCT00000001"]}, "classification": "public",
             "mode": mode, "required_domains": domains or ["protocol"], "budget": {}}
    value.update(extra)
    return value


def trial(a=3, n=10, c=2, m=10):
    return {"hasResults": True, "protocolSection": {
        "identificationModule": {"nctId": "NCT00000001", "briefTitle": "Synthetic TrialDrug fixture"},
        "statusModule": {"lastUpdatePostDateStruct": {"date": "2026-01-01"}},
        "designModule": {"studyType": "INTERVENTIONAL"},
        "armsInterventionsModule": {"interventions": [
            {"name": "TrialDrug", "armGroupLabels": ["TrialDrug"]},
            {"name": "Placebo", "armGroupLabels": ["Placebo"]}],
            "armGroups": [{"label": "TrialDrug", "type": "EXPERIMENTAL", "interventionNames": ["Drug: TrialDrug"]},
                          {"label": "Placebo", "type": "PLACEBO_COMPARATOR", "interventionNames": ["Drug: Placebo"]}]},
        "eligibilityModule": {"eligibilityCriteria": "SYNTHETIC TEST COHORT"}},
        "resultsSection": {"adverseEventsModule": {"timeFrame": "Synthetic 12 months", "eventGroups": [
            {"id": "EG000", "title": "TrialDrug", "seriousNumAffected": a, "seriousNumAtRisk": n},
            {"id": "EG001", "title": "Placebo", "seriousNumAffected": c, "seriousNumAtRisk": m}]}}}


class FixtureNetwork:
    """Explicitly synthetic test transport; never selected by the CLI."""
    def __init__(self, value=None):
        self.value = value or trial()
        self.requests = 0

    def get_json(self, url, timeout_s=25):
        self.requests += 1
        return copy.deepcopy(self.value)


@dataclass
class FixtureReply:
    content: dict
    backend: str = "TEST_DOUBLE"
    model: str = "SCRIPTED_UNIT_FIXTURE_NOT_LLM"
    input_tokens: int = 20
    output_tokens: int = 10
    elapsed_ms: int = 1
    raw_text: str = ""


class ScriptedModel:
    def __init__(self, functions):
        self.functions = list(functions)
        self.roles = []

    def generate(self, role, system, context, schema, **kwargs):
        self.roles.append(role)
        value = self.functions.pop(0)
        return FixtureReply(value(context) if callable(value) else value)


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "orchestra"
        self.engine = Orchestra(self.path, network=FixtureNetwork())
        self.run_id = self.engine.create(request())["run_id"]

    def tearDown(self):
        self.tmp.cleanup()

    def state(self):
        return self.engine.store.load(self.run_id)

    def acquire(self, state=None):
        state = state or self.state()
        result = trial_fetch({"nct_id": "NCT00000001"}, ToolContext(self.engine.store, state, self.engine.network))
        source = result["sources"][0]
        state["sources"][source["id"]] = source
        return state, source

    def test_strict_schema_rejects_bool_number_extra_nonfinite(self):
        for value in [True, float("nan"), float("inf")]:
            with self.assertRaises(ContractError):
                validate(value, {"type": "number"})
        with self.assertRaises(ContractError):
            validate({"extra": 1}, obj())

    def test_nested_request_contracts(self):
        for extra in [{"initial_gaps": 5}, {"seed_sources": "invalid"}, {"historical": "yes"}]:
            with self.assertRaises(ContractError):
                normalize_request(request(**extra))

    def test_public_private_seed_mix_rejected(self):
        with self.assertRaises(ContractError):
            normalize_request(request(seed_sources=[{"classification": "private", "text": "secret"}]))
        with self.assertRaises(ContractError):
            normalize_request(request(seed_sources=[{"url": "https://example.test"}]))

    def test_memory_scope_includes_question_and_classification(self):
        a = normalize_request(request())
        b = normalize_request(request(question="Different cohort"))
        c = normalize_request(request(classification="private"))
        self.assertNotEqual(scope_key(a), scope_key(b))
        self.assertNotEqual(scope_key(a), scope_key(c))

    def test_state_creation_is_journaled_and_audited(self):
        self.assertEqual(self.state()["version"], 1)
        self.assertEqual(len(self.engine.events(self.run_id)), 1)
        self.assertTrue(self.engine.store.audit_events(self.run_id))

    def test_failed_creation_rolls_back_state_and_event(self):
        state = self.state()
        state["run_id"] = "f" * 32
        with patch("pharma_orchestra.state.digest", side_effect=RuntimeError("crash")):
            with self.assertRaises(RuntimeError):
                self.engine.store.create(state)
        with self.assertRaises(KeyError):
            self.engine.store.load("f" * 32)

    def test_cas_prevents_lost_update(self):
        first, stale = self.state(), self.state()
        self.engine.store.save(first, "test", "fixture", {})
        with self.assertRaises(StateConflict):
            self.engine.store.save(stale, "test", "fixture", {})

    def test_run_lock_prevents_parallel_execution(self):
        with self.engine.store.lock(self.run_id):
            with self.assertRaises(StateConflict):
                self.engine.advance(self.run_id)

    def test_journal_tampering_detected(self):
        with self.engine.store.connect() as db:
            db.execute("UPDATE events SET payload='{}' WHERE run_id=?", (self.run_id,))
        self.assertFalse(self.engine.store.audit_events(self.run_id))

    def test_artifact_tampering_detected(self):
        key = self.engine.store.artifact({"x": 1})
        with self.engine.store.connect() as db:
            db.execute("UPDATE artifacts SET body='{}' WHERE hash=?", (key,))
        with self.assertRaises(ContractError):
            self.engine.store.read_artifact(key)

    def test_run_id_cannot_traverse(self):
        for value in ["../../radar", "", "x"*32]:
            with self.assertRaises(ContractError):
                self.engine.status(value)

    def test_refuses_production_database_directory(self):
        target = Path(self.tmp.name) / "production"
        target.mkdir()
        (target / "radar.sqlite3").write_bytes(b"")
        with self.assertRaises(ContractError):
            StateStore(target)

    def test_absent_model_blocks_without_fake_actions(self):
        report = self.engine.advance(self.run_id)
        self.assertEqual(report["stop_reason"], "backend_unavailable")
        self.assertEqual(report["usage"]["model_calls"], 0)
        self.assertEqual(report["actions"], [])

    def test_busy_gpu_not_counted_as_inference_or_tokens(self):
        from pharma_orchestra.backends import ModelError
        class Busy:
            def generate(self, *args, **kwargs):
                raise ModelError("busy fixture", code="model_busy")
        self.engine.backend = Busy()
        report = self.engine.advance(self.run_id)
        self.assertEqual(report["usage"]["model_calls"], 0)
        self.assertEqual(report["usage"]["model_attempts"], 1)
        self.assertEqual(report["usage"]["failed_model_attempts"], 1)
        self.assertEqual(report["usage"]["charged_tokens"], 0)
        self.assertTrue(report["usage"]["usage_complete"])

    def test_unknown_failed_inference_keeps_conservative_reservation(self):
        from pharma_orchestra.backends import ModelError
        class TimedOut:
            def generate(self, *args, **kwargs):
                raise ModelError("timeout fixture", code="model_timeout")
        self.engine.backend = TimedOut()
        report = self.engine.advance(self.run_id)
        self.assertGreater(report["usage"]["charged_tokens"], 0)
        self.assertFalse(report["usage"]["usage_complete"])
        self.assertEqual(report["usage"]["model_calls"], 0)

    def test_fast_never_calls_model_or_network(self):
        engine = Orchestra(self.path / "fast", backend=ScriptedModel([]), network=FixtureNetwork())
        report = engine.advance(engine.create(request("FAST"))["run_id"])
        self.assertEqual(report["usage"]["model_calls"], 0)
        self.assertEqual(engine.network.requests, 0)
        self.assertEqual(report["execution_label"], "deterministic_screening")
        self.assertEqual(report["remaining_gaps"][0]["domain"], "protocol")

    def test_private_context_has_no_network_tools(self):
        engine = Orchestra(self.path / "private", network=FixtureNetwork())
        state = engine.store.load(engine.create(request(classification="private"))["run_id"])
        with self.assertRaises(ContractError):
            engine.registry.invoke("trial.fetch", {"nct_id": "NCT00000001"}, ToolContext(engine.store, state, engine.network))
        self.assertEqual(engine.network.requests, 0)
        self.assertTrue(all(not t["network"] for t in engine._context(state, "researcher")["tools"]))

    def test_public_network_disallows_arbitrary_and_private_addresses(self):
        network = PublicNetwork(True)
        for url in ["http://clinicaltrials.gov/api", "https://127.0.0.1/", "https://clinicaltrials.gov.evil.test/",
                    "https://a@clinicaltrials.gov/api", "https://clinicaltrials.gov:444/api"]:
            with self.assertRaises(ToolError):
                network.get_json(url)
        self.assertEqual(network.requests, 0)

    def test_historical_request_does_not_live_refetch(self):
        engine = Orchestra(self.path / "historical", network=FixtureNetwork())
        state = engine.store.load(engine.create(request(historical=True))["run_id"])
        with self.assertRaises(ContractError):
            engine.registry.invoke("trial.fetch", {"nct_id": "NCT00000001"}, ToolContext(engine.store, state, engine.network))
        self.assertEqual(engine.network.requests, 0)

    def test_unrelated_future_and_undated_source_not_admitted(self):
        state, source = self.acquire()
        for change in [{"date": "2027-01-01"}, {"date": ""}, {"date": "2026-99-99"},
                       {"type": "publication_abstract", "ncts": ["NCT00000002"]}]:
            bad = dict(source, **change)
            self.assertFalse(self.engine._source_admissible(state, bad, "clinical")[0])

    def test_trial_cannot_prove_rights_economics_or_russian_availability(self):
        state, source = self.acquire()
        for domain in ["rights", "economics", "regulatory", "ru_alternatives", "production", "market"]:
            self.assertFalse(self.engine._source_admissible(state, source, domain)[0])
        ru = dict(source, type="ru_regulatory_record", jurisdiction="US")
        self.assertFalse(self.engine._source_admissible(state, ru, "ru_alternatives")[0])

    def test_quote_must_be_exact_not_fabricated(self):
        state, source = self.acquire()
        self.engine._review(state, {"assessments": [{"domain": "protocol", "source_id": source["id"],
            "quote": "TrialDrug cures everyone", "status": "supported", "reason": "fixture"}], "new_gaps": []})
        self.assertFalse(state["assessments"][-1]["admitted"])
        self.assertEqual(state["gaps"]["protocol"]["status"], "open")

    def test_quote_options_are_actual_bounded_source_spans(self):
        state, source = self.acquire()
        state["actions"].append({"domain": "protocol"})
        options = self.engine._quote_options(state)
        self.assertTrue(options)
        self.assertLessEqual(len(options), 24)
        self.assertLessEqual(sum(len(x["quote"]) for x in options), 6000)
        for option in options:
            self.assertIn(option["quote"], state["sources"][option["source_id"]]["content"])
            self.assertEqual(option["raw_hash"], source["raw_hash"])
            self.assertNotEqual(option["status"], "verified")

    def test_exact_quote_provenance_admitted_not_clinically_validated(self):
        state, source = self.acquire()
        self.engine._review(state, {"assessments": [{"domain": "protocol", "source_id": source["id"],
            "quote": "SYNTHETIC TEST COHORT", "status": "supported", "reason": "exact fixture cohort"}], "new_gaps": []})
        self.assertEqual(state["gaps"]["protocol"]["status"], "supported_bounded")
        self.assertEqual(self.engine.report(state)["validation_status"], "engineering_prototype_not_clinically_validated")

    def test_unrelated_calculation_cannot_close_a_goal(self):
        engine = Orchestra(self.path / "calculations")
        rid = engine.create(request(domains=["economic_calculation"]))["run_id"]
        state = engine.store.load(rid)
        source = source_record(ToolContext(engine.store, state, FixtureNetwork()), url="https://clinicaltrials.gov/study/NCT00000001",
                               title="fixture", source_type="trial_registry", content="A count of three", raw=trial(), date="2026-01-01", ncts=["NCT00000001"])
        state["sources"][source["id"]] = source
        state["calculations"] = [{"domain": "safety_calculation", "source_ids": [source["id"]], "result_hash": "a"*64}]
        engine._review(state, {"assessments": [{"domain": "economic_calculation", "source_id": source["id"],
            "quote": "A count of three", "status": "supported", "reason": "fixture"}], "new_gaps": []})
        self.assertEqual(state["gaps"]["economic_calculation"]["status"], "open")

    def test_critic_can_overrule_premature_abstention(self):
        state = self.state()
        state.update(critic_requested_stop=True, stop_request_kind="abstention")
        self.engine._critique(state, {"findings": [{"domain": "protocol", "severity": "critical", "source_ids": [],
            "reason": "missing exact registry", "next_question": "fetch exact registry"}], "continue_research": True, "reason": "real next action exists"})
        self.assertEqual(state["phase"], "research")
        self.assertEqual(state["abstentions_overruled"], 1)

    def test_same_quote_cannot_vote_away_critical_finding(self):
        state, source = self.acquire()
        assessment = {"domain": "protocol", "source_id": source["id"], "quote": "SYNTHETIC TEST COHORT", "status": "supported", "reason": "fixture"}
        self.engine._review(state, {"assessments": [assessment], "new_gaps": []})
        self.engine._critique(state, {"findings": [{"domain": "protocol", "severity": "critical", "source_ids": [source["id"]],
            "reason": "additional confirmation needed", "next_question": "obtain corroboration"}], "continue_research": True, "reason": "check"})
        self.engine._review(state, {"assessments": [assessment], "new_gaps": []})
        self.assertEqual(state["gaps"]["protocol"]["status"], "contradicted")

    def test_budget_does_not_extend_for_irrelevant_documents(self):
        state = self.state()
        state["usage"]["tool_calls"] = state["budget"]["soft_tool_allowance"]
        for i in range(10):
            state["sources"][str(i)] = {"url": "https://example.test/same", "date": "2026-01-01", "content": "Unrelated item", "ncts": []}
        self.assertFalse(extend(state))

    def test_budget_extends_for_real_calculations_without_new_source(self):
        state = self.state()
        state["usage"]["tool_calls"] = state["budget"]["soft_tool_allowance"]
        state["calculations"] = [{"result_hash": "a"*64}]
        self.assertTrue(extend(state))
        self.assertEqual(state["budget"]["extensions"][-1]["calculations"], 1)

    def test_budget_hard_ceiling_is_not_extended(self):
        state = self.state()
        state["usage"]["tool_calls"] = state["budget"]["hard"]["max_tool_calls"]
        self.assertEqual(exhausted(state, "tool"), "tool_call_budget")

    def test_safety_uses_exact_groups_and_denominators(self):
        state, source = self.acquire()
        result = registry_safety({"source_id": source["id"], "treatment_group": "EG000", "comparator_group": "EG001", "category": "serious"},
                                 ToolContext(self.engine.store, state, self.engine.network))
        self.assertAlmostEqual(result["data"]["risk_ratio"], 1.5)
        self.assertAlmostEqual(result["data"]["risk_difference"], .1)
        reversed_data = registry_safety({"source_id": source["id"], "treatment_group": "EG001", "comparator_group": "EG000", "category": "serious"},
                                       ToolContext(self.engine.store, state, self.engine.network))["data"]
        self.assertAlmostEqual(reversed_data["risk_ratio"], 2/3)
        self.assertAlmostEqual(reversed_data["risk_difference"], -.1)
        self.assertEqual(reversed_data["treatment"], "Placebo")
        with self.assertRaises(ContractError):
            registry_safety({"source_id": source["id"], "treatment_group": "EG000", "comparator_group": "EG000", "category": "serious"},
                            ToolContext(self.engine.store, state, self.engine.network))

    def test_zero_event_interval_not_false_point_precision(self):
        self.engine.network = FixtureNetwork(trial(0, 10, 0, 10))
        state, source = self.acquire()
        data = registry_safety({"source_id": source["id"], "treatment_group": "EG000", "comparator_group": "EG001", "category": "serious"},
                               ToolContext(self.engine.store, state, self.engine.network))["data"]
        self.assertLess(data["risk_difference_newcombe_95_ci"][0], 0)
        self.assertGreater(data["risk_difference_newcombe_95_ci"][1], 0)
        self.assertIsNone(data["risk_ratio_katz_95_ci"])

    def test_safety_unique_title_resolution_records_saved_ids(self):
        state, source = self.acquire()
        data = registry_safety({"source_id": source["id"], "treatment_group": "TrialDrug", "comparator_group": "Placebo", "category": "serious"},
                               ToolContext(self.engine.store, state, self.engine.network))["data"]
        self.assertAlmostEqual(data["risk_ratio"], 1.5)
        self.assertEqual(data["group_resolution"]["treatment"]["id"], "EG000")
        self.assertEqual(data["group_resolution"]["treatment"]["method"], "exact_unique_title")
        self.assertIn("id=EG000", data["input_paths"][0])
        with self.assertRaises(ContractError):
            registry_safety({"source_id": source["id"], "treatment_group": "EG000", "comparator_group": "TrialDrug", "category": "serious"},
                            ToolContext(self.engine.store, state, self.engine.network))

    def test_safety_ambiguous_titles_never_fuzzily_resolved(self):
        raw = trial()
        raw["resultsSection"]["adverseEventsModule"]["eventGroups"][1]["title"] = "TrialDrug"
        self.engine.network = FixtureNetwork(raw)
        state, source = self.acquire()
        from pharma_orchestra.tools import ToolError
        for reference in ("TrialDrug", "trialdrug", "Trial"):
            with self.assertRaises(ToolError):
                registry_safety({"source_id": source["id"], "treatment_group": reference, "comparator_group": "EG001", "category": "serious"},
                                ToolContext(self.engine.store, state, self.engine.network))

    def test_review_schema_focuses_the_actual_action_obligation(self):
        rid = self.engine.create(request(domains=["protocol", "safety"]))["run_id"]
        state = self.engine.store.load(rid)
        state["phase"] = "review"
        state["actions"].append({"domain": "safety"})
        with patch.object(self.engine, "_model", return_value=None) as model:
            self.engine._step(state)
        schema = model.call_args.args[2]
        self.assertEqual(schema["properties"]["assessments"]["items"]["properties"]["domain"]["enum"], ["safety"])

    def test_research_schema_selects_unresolved_goals(self):
        rid = self.engine.create(request(domains=["protocol", "safety"]))["run_id"]
        state = self.engine.store.load(rid)
        state["phase"] = "research"
        state["gaps"]["protocol"]["status"] = "supported_bounded"
        with patch.object(self.engine, "_model", return_value=None) as model:
            self.engine._step(state)
        self.assertEqual(model.call_args.args[2]["properties"]["domain"]["enum"], ["safety"])

    def test_pagination_final_page_and_stalled_cursor(self):
        net = FixtureNetwork({"hitCount": 6, "resultList": {"result": []}})
        ctx = ToolContext(self.engine.store, self.state(), net)
        result = literature_search({"query": "fixture", "cursor": "last"}, ctx)
        self.assertTrue(result["data"]["complete"])
        net.value["nextCursorMark"] = "last"
        result = literature_search({"query": "fixture", "cursor": "last"}, ctx)
        self.assertFalse(result["data"]["complete"])
        self.assertTrue(result["data"]["pagination_stalled"])

    def test_interrupted_tool_keeps_reservation(self):
        state = self.state()
        state.update(phase="execute", proposal={"tool": "trial.fetch", "arguments": {"nct_id": "NCT00000001"}, "domain": "protocol", "reason": "fixture"},
                     pending={"kind": "tool", "tool": "trial.fetch"})
        state["usage"]["tool_calls"] = 1
        self.engine.store.save(state, "test_interrupt", "fixture", {})
        report = self.engine.advance(self.run_id)
        self.assertEqual(report["usage"]["tool_calls"], 2)
        self.assertFalse(report["usage"]["usage_complete"])
        self.assertGreater(report["usage"]["interrupted_seconds_reserve"], 0)
        self.assertEqual(report["actions"][0]["status"], "ok")

    def test_completed_model_reply_is_reused_after_crash(self):
        model = ScriptedModel([{ "goals": [{"domain": "protocol", "question": "Fetch exact trial", "priority": 5}], "rationale": "fixture"}])
        self.engine.backend = model
        original_save = self.engine._save
        def crash_after_commit(state, kind, actor, payload):
            original_save(state, kind, actor, payload)
            if kind == "model_completed":
                raise KeyboardInterrupt("simulated process death")
        with patch.object(self.engine, "_save", crash_after_commit):
            with self.assertRaises(KeyboardInterrupt):
                self.engine.advance(self.run_id)
        report = self.engine.advance(self.run_id)
        self.assertEqual(len(model.roles), 1)
        self.assertEqual(report["phase"], "research")

    def test_invalid_tool_source_is_recorded_not_crashed(self):
        def bad(args, ctx):
            return {"status": "ok", "sources": [{"id": "bad", "content": "invalid"}], "data": {}, "network_requests": 0}
        self.engine.registry.register(ToolSpec("test.bad", "synthetic corrupt fixture", obj(), bad))
        state = self.state()
        self.engine._execute(state, {"tool": "test.bad", "arguments": {}, "domain": "protocol", "reason": "fixture"})
        self.assertIsNone(state["pending"])
        self.assertEqual(state["actions"][-1]["status"], "unavailable")
        self.assertTrue(any(e["kind"] == "tool_result_rejected" for e in self.engine.events(self.run_id)))

    def test_full_allows_search_then_fetch_same_domain(self):
        model = ScriptedModel([
            {"goals": [{"domain": "protocol", "question": "Discover then fetch", "priority": 5}], "rationale": "fixture"},
            {"tool": "trial.search", "args_json": '{"query":"TrialDrug","page_token":""}', "domain": "protocol", "reason": "discover", "stop": False},
            {"tool": "trial.fetch", "args_json": '{"nct_id":"NCT00000001"}', "domain": "protocol", "reason": "fetch", "stop": False},
        ])
        engine = Orchestra(self.path / "full", backend=model, network=FixtureNetwork())
        rid = engine.create(request("FULL"))["run_id"]
        report = engine.advance(rid, 5)
        self.assertEqual([a["tool"] for a in report["actions"]], ["trial.search", "trial.fetch"])
        self.assertEqual(report["phase"], "review")

    def test_synthesis_cannot_use_unadmitted_domain(self):
        state, source = self.acquire()
        self.engine._synthesize(state, {"conclusions": [{"domain": "protocol", "text": "unsupported", "source_ids": [source["id"]]}], "limitations": []})
        self.assertEqual(state["conclusions"], [])
        self.assertEqual(state["rejected_conclusions"][0]["status"], "rejected_unadmitted_evidence")

    def test_export_contains_hashed_sources_and_journal(self):
        state, source = self.acquire()
        self.engine.store.save(state, "test_source", "fixture", {})
        path = Path(self.tmp.name) / "export"
        self.engine.store.export(self.run_id, path)
        self.assertTrue((path / "artifacts" / (source["raw_hash"] + ".json")).exists())
        self.assertTrue((path / "events.jsonl").exists())

    def test_gap_capacity_preserves_deferred_obligations(self):
        state = self.state()
        for i in range(23):
            state["gaps"]["extra_"+str(i)] = dict(state["gaps"]["protocol"], domain="extra_"+str(i), question="question "+str(i))
        self.engine._review(state, {"assessments": [], "new_gaps": ["Important remaining question"]})
        self.assertIn("Important remaining question", state["deferred_gaps"])

    def test_resume_rejects_code_revision_drift(self):
        self.engine.code_hash = "changed"
        with self.assertRaises(ContractError):
            self.engine.advance(self.run_id)

    def test_complete_search_response_is_in_export(self):
        state = self.state()
        self.engine._execute(state, {"tool": "trial.search", "arguments": {"query": "TrialDrug", "page_token": ""}, "domain": "protocol", "reason": "fixture"})
        raw_hash = state["last_result"]["data"]["raw_hash"]
        path = Path(self.tmp.name) / "search_export"
        self.engine.store.export(self.run_id, path)
        self.assertTrue((path / "artifacts" / (raw_hash+".json")).exists())

    def test_frozen_sources_reuse_does_not_inherit_model_claims(self):
        state, source = self.acquire()
        state["gaps"]["protocol"]["status"] = "supported_bounded"
        self.engine.store.save(state, "fixture", "test", {})
        target = self.engine.create(request("FAST"))["run_id"]
        self.engine.seed_from_run(target, self.run_id)
        reused = self.engine.store.load(target)
        self.assertEqual(reused["sources"][source["id"]]["retrieved_at"], source["retrieved_at"])
        self.assertEqual(reused["gaps"]["protocol"]["status"], "open")
        wrong_scope = self.engine.create(request(question="Different cohort"))["run_id"]
        with self.assertRaises(ContractError):
            self.engine.seed_from_run(wrong_scope, self.run_id)


# Import here so the network-denial test remains explicit and readers can see
# that no HTTP transport is used by the fixture research loop.
from pharma_orchestra.tools import ToolError


if __name__ == "__main__":
    unittest.main()
