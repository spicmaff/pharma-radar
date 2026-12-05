"""Offline integration/fault tests; all source/model doubles are labelled synthetic."""
import copy
from dataclasses import dataclass
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from integration_research import ResearchBudget, enrich_query, research_card, _local_review, selected_sources, RegulatoryContextAdapter
from retrieval_coverage.models import Query, Record, Page, SourceError
from retrieval_coverage.engine import Retriever
from retrieval_coverage.transport import HttpTransport
from pharma_orchestra.engine import Orchestra
from pharma_orchestra.contracts import normalize_request, ContractError
from test_orchestra_core import ScriptedModel, request, FixtureReply


class PageFixture:
    """Synthetic sequential pages. No network."""
    version = "SYNTHETIC_1"
    def __init__(self):
        self.calls = []
    def search(self, query, cursor=None):
        self.calls.append((copy.deepcopy(query.to_dict()), cursor))
        number = cursor or 0
        row = Record("fixture", str(number), "publication", "SYNTHETIC olaparib record",
                     "https://example.test/" + str(number), identifiers={"pmid": [str(number + 100)]},
                     abstract="Synthetic data, not scientific evidence")
        return Page([row], total=3, exhausted=number == 2, next_cursor=number + 1 if number < 2 else None)


class ReplyFixture:
    """Synthetic compact model reply for accounting only."""
    def __init__(self):
        self.calls = []
    def generate(self, role, system, context, schema, **kwargs):
        self.calls.append((role, copy.deepcopy(context)))
        return FixtureReply({"gaps": ["Synthetic fixture gap"], "summary": "Synthetic test summary"})


class ResponseFixture(io.BytesIO):
    status = 200
    headers = {"Content-Type": "application/json"}


class IntegrationResearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
    def tearDown(self):
        self.temp.cleanup()
    def record(self):
        return dict(id="1" * 32, speed="fast", question="PRIVATE FREE TEXT MUST NOT BE SEARCHED",
                    semantic_query=dict(status="admitted", retrieval=dict(
                        text="olaparib", countries=["Japan"], phases=["PHASE2"],
                        start="2020-01-01", end="2026-12-04", date_field="updated",
                        mechanisms=["PARP inhibitor"], exclusions=[{"kind": "population", "value": "pediatric", "source": {"text": "exclude pediatric"}}])))

    def test_compiler_constraints_and_private_question_preserved(self):
        adapter = PageFixture()
        original = self.record()
        output = enrich_query(original, directory=self.root, adapters={"fixture": adapter}, network=False)
        self.assertEqual(adapter.calls[0][0]["text"], "olaparib")
        self.assertEqual(adapter.calls[0][0]["countries"], ["Japan"])
        self.assertEqual(output["retrieval_evidence"]["scope_review"]["compiler_constraints"],
                         original["semantic_query"]["retrieval"])
        self.assertEqual(output["question"], original["question"])
        self.assertNotIn("integration_research", original)
        self.assertTrue(output["integration_research"]["memory_id"])
        self.assertTrue((self.root / "integrated-research" / "query-memory" / "orchestra.sqlite3").exists())
        for candidate in output["retrieval_evidence"]["candidates"]:
            self.assertEqual(candidate["clinical_claims"], [])
            self.assertEqual(candidate["admission_state"], "requires_source_and_scope_review")

    def test_compiler_native_date_fields_and_phase_combinations_are_preserved(self):
        record = self.record()
        spec = record["semantic_query"]["retrieval"]
        spec.update(date_field="last_update", phase_combinations=[["PHASE1", "PHASE2"]])
        adapter = PageFixture()
        output = enrich_query(record, directory=self.root, adapters={"fixture": adapter}, network=False)
        self.assertEqual(adapter.calls[0][0]["date_field"], "updated")
        self.assertEqual(output["integration_research"]["date_mapping"], {"compiler": "last_update", "provider": "updated"})
        self.assertEqual(output["retrieval_evidence"]["scope_review"]["compiler_constraints"]["phase_combinations"], [["PHASE1", "PHASE2"]])

    def test_requested_territories_select_native_or_explicitly_unavailable_sources(self):
        selected = selected_sources({"countries": ["JP", "CN", "US"], "market_countries": ["RU"]}, "FULL")
        self.assertTrue({"jrct", "umin", "pmda", "chictr", "cde", "nmpa", "openfda", "fda_cber", "grls"}.issubset(selected))
        regulatory = selected_sources({"event_classes": ["regulatory"]}, "FAST")
        self.assertIn("ema", regulatory)

    def test_regulator_projection_never_claims_trial_site_phase_match(self):
        adapter = PageFixture()
        scope = {"countries": ["Japan"], "phases": ["PHASE2"]}
        projected = RegulatoryContextAdapter("pmda", adapter, scope)
        page = projected.search(Query("olaparib", countries=["Japan"], phases=["PHASE2"]))
        self.assertEqual(adapter.calls[0][0]["countries"], [])
        self.assertEqual(adapter.calls[0][0]["phases"], [])
        self.assertEqual(page.records[0].metadata["scope_projection"]["original_constraints"], scope)
        self.assertEqual(page.records[0].metadata["scope_projection"]["admission"], "context_only_not_clinical_scope_match")

    def test_repeated_query_does_not_repeat_network_or_progress_implicitly(self):
        adapter = PageFixture()
        first = enrich_query(self.record(), directory=self.root, adapters={"fixture": adapter}, network=False)
        second = enrich_query(self.record(), directory=self.root, adapters={"fixture": adapter}, network=False)
        self.assertEqual(len(adapter.calls), 1)
        self.assertTrue(second["integration_research"]["cache_hit"])
        self.assertEqual(first["retrieval_evidence"]["candidates"], second["retrieval_evidence"]["candidates"])
        self.assertEqual(second["integration_research"]["network_requests"], 0)

    def test_require_results_is_retained_and_strictly_typed(self):
        record=self.record()
        record["semantic_query"]["retrieval"]["require_results"]=True
        adapter=PageFixture()
        output=enrich_query(record,directory=self.root,adapters={"fixture":adapter},network=False)
        self.assertTrue(output["retrieval_evidence"]["scope_review"]["compiler_constraints"]["require_results"])
        record["semantic_query"]["retrieval"]["require_results"]=1
        blocked=enrich_query(record,directory=self.root,adapters={"fixture":adapter},network=False)
        self.assertEqual(blocked["integration_research"]["status"],"blocked_scope")
        self.assertEqual(len(adapter.calls),1)

    def test_exact_identifier_search_never_expands_to_disease_only_or_eu_literal(self):
        record=self.record()
        spec=record["semantic_query"]["retrieval"]
        spec.update(identifiers=["NCT01081951"],text="Ovarian Cancer",countries=["EU"])
        adapter=PageFixture()
        output=enrich_query(record,directory=self.root,adapters={"fixture":adapter},network=False)
        query=adapter.calls[0][0]
        self.assertEqual(query["text"],'"NCT01081951"')
        self.assertTrue(query["options"]["exact_nct_ids"])
        self.assertEqual(query["options"]["original_controlled_text"],"Ovarian Cancer")
        self.assertNotIn("EU",query["countries"])
        self.assertIn("Germany",query["countries"])
        self.assertNotIn("United Kingdom",query["countries"])
        self.assertEqual(output["retrieval_evidence"]["scope_review"]["compiler_constraints"],spec)
        for code in ("DE","FR","IT","ES","CZ"):
            self.assertTrue({"ema","ctis","euctr"}.issubset(selected_sources({"countries":[code]},"FULL")))

    def test_exact_ctgov_native_filter_rejects_foreign_ids(self):
        from retrieval_coverage.registries import ClinicalTrialsGovAdapter
        from test_decision_geo import trial
        payload={"studies":[trial(42),trial(43)],"totalCount":2}
        requests=[]
        def opener(request,**kwargs):
            requests.append(request.full_url)
            return ResponseFixture(json.dumps(payload).encode())
        transport=HttpTransport(self.root/"id-cache",opener=opener,max_requests=1)
        adapter=ClinicalTrialsGovAdapter(transport)
        query=Query('"NCT00000042"',identifiers=["NCT00000042"],options={"exact_nct_ids":True})
        page=adapter.search(query)
        self.assertIn("filter.ids=NCT00000042",requests[0])
        self.assertEqual([row.source_id for row in page.records],["NCT00000042"])
        self.assertEqual(page.exclusion_reasons,{"outside_requested_identifier_scope":1})
        self.assertEqual(page.raw_count,2)

    def test_unknown_scope_and_global_query_fail_before_adapter(self):
        for status, text in [("needs_clarification", "cancer"), ("admitted", ""), ("admitted", "*")]:
            record = self.record()
            record["semantic_query"].update(status=status)
            record["semantic_query"]["retrieval"]["text"] = text
            adapter = PageFixture()
            output = enrich_query(record, directory=self.root, adapters={"fixture": adapter}, network=False)
            self.assertEqual(output["integration_research"]["status"], "blocked_scope")
            self.assertEqual(adapter.calls, [])

    def test_cancel_after_page_preserves_resume_cursor(self):
        adapter = PageFixture()
        stop = threading.Event()
        def progress(event):
            if event["pages"] == 1:
                stop.set()
        engine = Retriever({"fixture": adapter}, self.root / "retrieval")
        report = engine.run(Query("olaparib"), max_pages_per_lane=3,
                            cancelled=stop.is_set, progress=progress)
        self.assertEqual(report["status"], "cancelled")
        self.assertEqual(len(adapter.calls), 1)
        saved = list((self.root / "retrieval" / "pages").glob("*.json"))[0].read_bytes()
        stop.clear()
        continued = engine.run(Query("olaparib"), max_pages_per_lane=3, cancelled=stop.is_set)
        self.assertEqual(continued["counts"]["unique_records"], 3)
        self.assertEqual([cursor for _, cursor in adapter.calls], [None, 1, 2])
        self.assertIn(saved, [p.read_bytes() for p in (self.root / "retrieval" / "pages").glob("*.json")])

    def test_cancelled_scope_cache_does_not_poison_a_new_query(self):
        adapter = PageFixture()
        stop = threading.Event()
        record = self.record()
        record["speed"] = "deep"
        def progress(event):
            if event.get("pages") == 1:
                stop.set()
        first = enrich_query(record, directory=self.root, adapters={"fixture": adapter},
                             network=False, cancelled=stop.is_set, progress=progress)
        self.assertEqual(first["integration_research"]["status"], "cancelled")
        self.assertEqual(len(adapter.calls), 1)
        stop.clear()
        record["id"] = "2" * 32
        second = enrich_query(record, directory=self.root, adapters={"fixture": adapter},
                              network=False, cancelled=stop.is_set)
        self.assertFalse(second["integration_research"]["cache_hit"])
        self.assertEqual(second["integration_research"]["status"], "complete_for_scheduled_queries")
        self.assertEqual([cursor for _, cursor in adapter.calls], [None, 1, 2])
        self.assertEqual(second["integration_research"]["counts"]["unique_records"], 3)

    def test_pause_callback_propagates_after_durable_page_without_adapter_error(self):
        from research_jobs import Paused
        adapter = PageFixture()
        signal = Paused("Synthetic scheduler checkpoint")
        def progress(event):
            if event.get("pages") == 1:
                raise signal
        engine = Retriever({"fixture": adapter}, self.root / "retrieval")
        with self.assertRaises(Paused) as caught:
            engine.run(Query("olaparib"), max_pages_per_lane=3, progress=progress)
        self.assertIs(caught.exception, signal)
        state = json.loads((self.root / "retrieval" / "checkpoint.json").read_text())
        lane = next(iter(state["lanes"].values()))
        self.assertEqual(lane["cursor"], 1)
        self.assertEqual(lane["status"], "page_budget")
        self.assertEqual(lane["errors"], [])
        self.assertEqual(len(adapter.calls), 1)
        saved = list((self.root / "retrieval" / "pages").glob("*.json"))[0].read_bytes()
        report = engine.run(Query("olaparib"), max_pages_per_lane=3)
        self.assertEqual(report["status"], "complete_for_scheduled_queries")
        self.assertEqual([cursor for _, cursor in adapter.calls], [None, 1, 2])
        self.assertIn(saved, [p.read_bytes() for p in (self.root / "retrieval" / "pages").glob("*.json")])

    def test_bridge_explicit_resume_advances_saved_partial_cursor(self):
        adapter = PageFixture()
        first = enrich_query(self.record(), directory=self.root, adapters={"fixture": adapter}, network=False)
        self.assertEqual(first["integration_research"]["status"], "partial")
        second = enrich_query(self.record(), directory=self.root, adapters={"fixture": adapter}, network=False, resume=True)
        self.assertFalse(second["integration_research"]["cache_hit"])
        self.assertEqual([cursor for _, cursor in adapter.calls], [None, 1])
        self.assertEqual(second["integration_research"]["counts"]["unique_records"], 2)

    def test_transport_cancel_no_opener_call(self):
        def forbidden(*args, **kwargs):
            self.fail("Cancelled transport must not call network")
        transport = HttpTransport(self.root / "cache", cancelled=lambda: True, opener=forbidden)
        with self.assertRaises(SourceError) as caught:
            transport.get("https://clinicaltrials.gov/api/v2/studies", source="fixture")
        self.assertEqual(caught.exception.category, "cancelled")

    def test_transport_request_ceiling_and_frozen_cache(self):
        calls = []
        def opener(request, **kwargs):
            calls.append(request.full_url)
            return ResponseFixture(b"{}")
        transport = HttpTransport(self.root / "cache", opener=opener, max_requests=1)
        url = "https://clinicaltrials.gov/api/v2/studies"
        transport.get(url, {"a": 1}, source="fixture", min_interval=0)
        transport.get(url, {"a": 1}, source="fixture", min_interval=0)
        with self.assertRaises(SourceError) as caught:
            transport.get(url, {"a": 2}, source="fixture", min_interval=0)
        self.assertEqual(caught.exception.category, "request_budget")
        self.assertEqual(len(calls), 1)

    def test_budget_is_atomic_durable_and_not_reset_after_crash(self):
        budget = ResearchBudget(self.root / "budget", "FULL")
        with ThreadPoolExecutor(max_workers=8) as pool:
            tokens = list(pool.map(lambda i: budget.reserve(2000, str(i)), range(12)))
        self.assertEqual(sum(token is not None for token in tokens), 4)
        later = ResearchBudget(self.root / "budget", "FULL")
        self.assertEqual(later.status()["charged_tokens"], 8000)
        self.assertEqual(later.status()["unknown_consumption"], 4)
        self.assertIsNone(later.reserve(1, "new"))
        with self.assertRaises(ValueError):
            ResearchBudget(self.root / "budget", "DEEP").status()

    def test_model_consumption_measurement_separate_from_reserve(self):
        budget = ResearchBudget(self.root / "budget", "DEEP")
        token = budget.reserve(1800, "card1")
        budget.settle(token, 200, 30)
        status = budget.status()
        self.assertEqual(status["charged_tokens"], 230)
        self.assertEqual(status["measured_input_tokens"], 200)
        self.assertEqual(status["unknown_consumption"], 0)
        self.assertIsNone(budget.reserve(100, "card1"))

    def test_card_audit_and_memory_execute_without_changing_decision(self):
        card = dict(key="a" * 18, name="Olaparib", as_of="2026-12-04",
                    policy={"bucket": "review"}, metrics={"benefit": None})
        original = copy.deepcopy(card)
        output = research_card(card, directory=self.root, query_record={"speed": "FULL"})
        self.assertIn("orchestra", output)
        self.assertEqual(output["orchestra"]["usage"]["tool_calls"], 1)
        self.assertEqual(output["orchestra"]["usage"]["model_calls"], 0)
        self.assertTrue(output["integration_research"]["memory_id"])
        engine = Orchestra(self.root / "integrated-research" / "orchestra-state")
        state = engine.store.load(output["orchestra"]["run_id"])
        self.assertEqual(state["last_result"]["data"]["context_artifacts_checked"], 1)
        self.assertEqual(state["last_result"]["data"]["invalid_context_artifacts"], [])
        self.assertEqual(state["sources"], {})
        self.assertEqual(output["policy"], original["policy"])
        self.assertEqual(card, original)
        repeat = research_card(card, directory=self.root, query_record={"speed": "FULL"})
        self.assertTrue(repeat["integration_research"]["cache_hit"])
        self.assertEqual(repeat["orchestra"]["run_id"], output["orchestra"]["run_id"])

    def test_cancelled_card_audit_is_not_replayed_as_completed_work(self):
        card = dict(key="b" * 18, name="Olaparib", as_of="2026-12-04")
        checks = []
        def cancelled():
            checks.append(True)
            return len(checks) > 1
        first = research_card(card, directory=self.root, query_record={"speed": "FULL"}, cancelled=cancelled)
        self.assertEqual(first["integration_research"]["status"], "cancelled")
        second = research_card(card, directory=self.root, query_record={"speed": "FULL"})
        self.assertFalse(second["integration_research"]["cache_hit"])
        self.assertEqual(second["integration_research"]["status"], "context_only")
        self.assertEqual(second["orchestra"]["usage"]["tool_calls"], 1)
        self.assertNotEqual(second["orchestra"]["run_id"], first["orchestra"]["run_id"])

    def test_large_user_scope_is_blocked_without_truncating_constraints(self):
        service = Orchestra(self.root / "orchestra")
        req = normalize_request(request(mode="FAST", question="x" * 4000,
                                        scope={"as_of": "2026-12-04", "user_constraints": {"population": "y" * 8000}}))
        backend = ReplyFixture()
        review = _local_review({}, service, req, ResearchBudget(self.root / "budget"), backend, None, None)
        self.assertEqual(review["status"], "instruction_budget")
        self.assertEqual(backend.calls, [])

    def test_compact_critic_executes_real_backend_interface_and_records_usage(self):
        service = Orchestra(self.root / "orchestra")
        req = normalize_request(dict(question="Find gaps", candidate={"name": "X"},
                                     scope={"as_of": "2026-12-04"}, mode="FAST", required_domains=["clinical"]))
        backend = ReplyFixture()
        budget = ResearchBudget(self.root / "budget")
        review = _local_review({}, service, req, budget, backend, None, None)
        self.assertEqual(len(backend.calls), 1)
        self.assertEqual(backend.calls[0][1]["scope"], req["scope"])
        self.assertEqual(review["status"], "context_only")
        self.assertEqual(review["input_tokens"], 20)
        self.assertTrue(review["artifact_hash"])
        self.assertFalse(review["changes_decision"])

    def test_final_roles_reserved_before_research_can_exhaust_call_budget(self):
        plan = {"goals": [{"domain": "protocol", "question": "Synthetic fixture scope", "priority": 5}],
                "rationale": "Synthetic plan"}
        critic = {"findings": [], "continue_research": False, "reason": "Synthetic no evidence"}
        synthesis = {"conclusions": [], "limitations": ["Synthetic fixture"]}
        model = ScriptedModel([plan, critic, synthesis])
        engine = Orchestra(self.root / "orchestra", backend=model)
        req = request(mode="FULL", classification="private",
                      runtime_policy={"context_char_limit": 12000, "output_tokens": 700, "reserve_final_roles": True},
                      budget={"max_model_calls": 3, "max_tokens": 30000})
        rid = engine.create(req)["run_id"]
        report = engine.advance(rid, max_steps=10)
        self.assertEqual(model.roles, ["planner", "critic", "synthesizer"])
        self.assertEqual(report["usage"]["model_calls"], 3)
        self.assertIn("final_review_reserved", [event["kind"] for event in engine.events(rid)])

    def test_cancelled_orchestra_stops_before_model(self):
        model = ReplyFixture()
        engine = Orchestra(self.root / "orchestra", backend=model, cancelled=lambda: True)
        rid = engine.create(request())["run_id"]
        report = engine.advance(rid, max_steps=100)
        self.assertEqual(report["status"], "cancelled")
        self.assertEqual(model.calls, [])


if __name__ == "__main__":
    unittest.main()
