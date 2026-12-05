"""Pinned public-source wiring tests; backend doubles are not LLM-quality evidence.

The production adapter, instruction packing, persistent reservation and review
entry points execute unchanged. No network, tokenizer, GPU or model is launched.
Context/GPU failures below are explicitly labelled engineering fault injection.
"""
from contextlib import ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import decision_hub as hub
import integration_research as integration
import store
from pharma_orchestra import backends
from pharma_orchestra.adapters import request_from_card
from pharma_orchestra.contracts import canonical, normalize_request, digest
from pharma_orchestra.instructions import specialist_profiles
from pharma_orchestra.state import StateStore
from test_agent_research_integration import public_make


class BoundaryDouble:
    """Capture delivery; returned text is explicitly synthetic engineering data."""
    def __init__(self, fail_code=None):
        self.calls = []
        self.fail_code = fail_code

    def generate(self, role, system, context, schema, **options):
        self.calls.append(deepcopy(dict(role=role, system=system, context=context,
                                       schema=schema, options=options)))
        if self.fail_code:
            raise backends.ModelError("Explicit boundary fault injection", code=self.fail_code)
        return SimpleNamespace(
            content={"gaps": ["BOUNDARY_TEST_DOUBLE: no scientific review performed"],
                     "summary": "Engineering delivery check only; not a model response."},
            backend="explicit_test_double", model="not_a_model",
            input_tokens=None, output_tokens=None, elapsed_ms=0)


class OrdinarySpecialistBudgetAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured = os.environ.get("RADAR_DATA")
        if not configured or Path(configured).resolve() == (Path(__file__).parent / "var").resolve():
            raise RuntimeError("An explicit isolated RADAR_DATA is mandatory")
        parent = Path(configured)
        parent.mkdir(parents=True, exist_ok=True)
        cls.folder = tempfile.TemporaryDirectory(prefix="specialist-budget-", dir=parent)
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = Path(cls.folder.name)
        cls.stack = ExitStack()
        cls.addClassCleanup(cls.stack.close)
        cls.forbidden = []

        def deny(*args, **kwargs):
            cls.forbidden.append("forbidden real model or network call")
            raise AssertionError(cls.forbidden[-1])

        for target in ("socket.socket.connect", "socket.create_connection", "httpx.get",
                       "urllib.request.OpenerDirector.open", "ask_runtime.infer",
                       "pharma_orchestra.backends.NodeLlamaBackend.generate",
                       "pharma_orchestra.backends.OllamaBackend.generate"):
            cls.stack.enter_context(patch(target, side_effect=deny))
        cls.stack.enter_context(patch.object(store, "DATA", cls.root / "source-data"))
        cls.stack.enter_context(patch.object(hub, "ROOT", cls.root / "source-data/decisions-v5"))
        # This constructs a real dossier from the pinned public OlympiA bytes,
        # with other source domains explicitly unavailable; no invented results.
        cls.card = public_make("olympia_registry")
        cls.request = normalize_request(request_from_card(cls.card, mode="DEEP"))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="case-", dir=self.root)
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.service = SimpleNamespace(store=StateStore(self.directory / "state"))
        self.backend = BoundaryDouble()

    def tearDown(self):
        self.assertEqual(self.forbidden, [])

    def review(self, budget, backend=None, request=None):
        return integration._local_review(
            self.card, self.service, request or self.request, budget,
            self.backend if backend is None else backend, None, None)

    def intent(self, result):
        return self.service.store.read_artifact(result["request_hash"])

    def saved_budget(self, cap):
        directory = self.directory / ("saved-" + str(cap))
        directory.mkdir()
        state = {
            "schema": "research-budget/1", "mode": "DEEP",
            "limits": {"max_tokens": 16000, "max_model_cards": 4, "per_card_tokens": cap},
            "reservations": {"preexisting-pending-reservation": {
                "card_key": "existing-card", "reserved_tokens": 1800, "charged_tokens": 1800,
                "status": "pending", "measured": False, "created_at": "2026-12-04T00:00:00+00:00"}},
        }
        path = directory / "model-budget.json"
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
        return directory, path, state

    def test_public_olympia_deep_reaches_actual_local_review_boundary_intact(self):
        original = deepcopy(self.card)
        self.assertEqual(self.card["ncts"], ["NCT02032823"])
        counts = {(claim["value"]["affected"], claim["value"]["at_risk"])
                  for claim in self.card["evidence"]["claims"] if claim["kind"] == "safety_counts"}
        self.assertEqual(counts, {(79, 911), (79, 904)})
        self.assertEqual(self.request["scope"]["agent_capability_registry"]["enforcement"], "required")
        budget = integration.ResearchBudget(self.directory / "new-deep", "DEEP")
        self.assertEqual(budget.limits, {"max_tokens": 16000, "max_model_cards": 4, "per_card_tokens": 10000})
        result = self.review(budget)
        self.assertEqual(result["status"], "context_only")
        self.assertEqual(len(self.backend.calls), 1)
        intent, call = self.intent(result), self.backend.calls[0]
        profiles, pinned = specialist_profiles(self.request, "critic", compact=True)
        self.assertIn(canonical(profiles), call["system"])
        self.assertEqual(intent["instruction_manifest"]["specialist_registry_sha256"], pinned)
        self.assertEqual(intent["instruction_manifest"]["specialist_ids"], [p["agent_id"] for p in profiles])
        self.assertEqual(intent["instruction_manifest"]["required_methods"],
                         sorted(self.request["scope"].get("lab_required_methods", [])))
        self.assertEqual(call["system"], intent["system"])
        self.assertEqual(call["context"]["scope"], self.request["scope"])
        self.assertEqual(call["context"]["candidate"], self.request["candidate"])
        self.assertEqual(call["context"]["question"], self.request["question"])
        self.assertEqual(call["schema"], integration._REVIEW_SCHEMA)
        self.assertEqual(call["options"], {"max_output_tokens": 192, "timeout_s": 30})
        self.assertEqual(intent["reserved_tokens"], intent["conservative_required_tokens"])
        self.assertLessEqual(intent["reserved_tokens"], 10000)
        self.assertFalse(result["changes_decision"])
        self.assertFalse(result["calculation_obligations_closed"])
        self.assertFalse(self.card["agent_research"]["completion"]["scientifically_complete"])
        self.assertEqual(self.card, original)
        # No measured model-token claim is fabricated by the capture double.
        self.assertEqual(budget.status()["unknown_consumption"], 1)

    def test_ordinary_deep_research_card_routes_production_scope_to_backend(self):
        # Exercise the real DEEP selection/source/role path. This replaces the
        # old assertion that DEEP must call only the former compact critic.
        import clinical_intelligence
        import native_research
        from source_snapshot_store import save_ctgov_snapshot
        from test_agent_research_integration import public_inputs, AS_OF, real
        from test_integration_native_research import ScriptedNativeModel

        group, events, studies, raw_bytes, _ = public_inputs("olympia_registry")
        nct = "NCT02032823"
        studies[nct]["source_snapshot"] = save_ctgov_snapshot(
            raw_bytes, nct=nct, registry_version=studies[nct]["updated"],
            as_of=AS_OF, data_root=self.directory)
        sections, papers = real.missing_sections(AS_OF)
        card = hub.make(group, events, studies, AS_OF, batch_papers=papers,
                        adaptive=False, source_sections=sections)
        record = dict(id="public-olympia-budget-boundary", speed="DEEP",
            question="Inspect the saved OlympiA population and estimand limitations",
            semantic_query=dict(status="admitted", interpretation_hash="b"*64,
                constraints=[dict(kind="identifier", value=nct),
                             dict(kind="period", start="2000-01-01", end=AS_OF)],
                retrieval=dict(text="Olaparib", conditions=card["conditions"], products=["Olaparib"],
                    countries=[], market_countries=["RU"], phases=[], event_classes=["clinical"],
                    start="2000-01-01", end=AS_OF, date_field="last_update", exclusions=[],
                    identifiers=[nct], require_results=True)))
        card["research_scope"] = dict(ncts=[nct], cohort_status={nct:"in_scope"},
            conditions=deepcopy(card["conditions"]),
            query=dict(question=record["question"], end=AS_OF, countries=[], mode="deep",
                semantic_query=deepcopy(record["semantic_query"]), semantic_query_hash="b"*64),
            candidate=dict(key=card["key"], name=card["name"], kind=card["kind"]))
        clinical_intelligence.attach(card, studies)
        # Finalize the fixture once after its scope is built, as ordinary make does.
        from unified_decision import finalize_card
        card = finalize_card(card)
        original = deepcopy(card)
        budget = integration.ResearchBudget(self.directory / "ordinary-budget", "DEEP")
        native_research.select_candidate(budget, [dict(key=card["key"])],
                                        {card["key"]:card["research_scope"]}, studies)

        class NativeBoundaryDouble(ScriptedNativeModel):
            def __init__(self):
                super().__init__()
                self.calls=[]
            def generate(self, role, system, context, schema, **options):
                self.calls.append(deepcopy(dict(role=role, system=system, context=context,
                                               schema=schema, options=options)))
                return super().generate(role, system, context, schema, **options)

        backend=NativeBoundaryDouble()
        result=integration.research_card(card, query_record=record, directory=self.directory,
            backend=backend, allow_model=True, budget=budget, studies=studies)
        integration_report=result["integration_research"]
        native=integration_report["native"]
        self.assertEqual(integration_report["model_review"]["status"], "replaced_by_native")
        self.assertFalse(integration_report["model_review"]["compact_critic_executed"])
        self.assertEqual(integration_report["route"], "scoped_native_continuation")
        self.assertEqual(native["model_calls"], len(backend.calls))
        self.assertGreaterEqual(len(backend.calls), 4)
        self.assertEqual(backend.roles[0], "researcher")
        self.assertIn("verifier", backend.roles)
        self.assertEqual(backend.roles[-2:], ["critic","synthesizer"])
        self.assertNotIn("planner", backend.roles)
        self.assertEqual(result["orchestra"]["actions"][0]["tool"], "source.acquire")
        self.assertEqual(native["utility"]["inspected_sections"], 1)
        self.assertEqual(result["orchestra"]["native_scope"]["primary_http_snapshots_verified"], 1)
        state_path=next((self.directory/"integrated-research/cards").glob("*/native/state"))
        native_store=StateStore(state_path)
        state=native_store.load(native["run_id"])
        full=native_store.read_artifact(native["full_contract_hash"])
        self.assertEqual(full["semantic_query"], record["semantic_query"])
        self.assertEqual(full["request"]["scope"]["agent_research"], request_from_card(original)["scope"]["agent_research"])
        self.assertEqual(state["request"]["scope"]["nct_ids"], [nct])
        for key,value in full["request"]["scope"].items():
            self.assertEqual(state["request"]["scope"][key], value, key)
        self.assertEqual(state["request"]["scope"]["agent_capability_registry"]["enforcement"], "required")
        self.assertEqual(state["request"]["budget"]["max_tokens"], 16000)
        self.assertEqual(state["request"]["budget"]["max_seconds"], native_research.MAX_SECONDS)
        self.assertLessEqual(budget.status()["charged_tokens"], 16000)
        self.assertEqual(len(state["instruction_calls"]), len(backend.calls))
        for delivered,receipt in zip(backend.calls,state["instruction_calls"]):
            intent=native_store.read_artifact(receipt["request_hash"])
            self.assertEqual(delivered["system"], intent["system"])
            self.assertEqual(delivered["context"], intent["context"])
            self.assertEqual(delivered["schema"], intent["schema"])
            profiles,pinned=specialist_profiles(state["request"], delivered["role"],
                delivered["context"]["focus_domain"], compact=True)
            self.assertIn(canonical(profiles), delivered["system"])
            self.assertEqual(intent["instruction_manifest"]["specialist_registry_sha256"], pinned)
            self.assertEqual(intent["instruction_manifest"]["required_methods"],
                             sorted(full["request"]["scope"].get("lab_required_methods", [])))
            self.assertEqual(delivered["context"]["scope_reference"]["artifact_hash"], digest(full))
            self.assertLessEqual(len(canonical(delivered["context"])), 6800)
        self.assertFalse(native["changes_decision"])
        self.assertEqual(native["clinical_claims_added"], 0)
        self.assertTrue(result["orchestra"]["remaining_gaps"])
        self.assertEqual(result["clinical_intelligence"], original["clinical_intelligence"])
        self.assertEqual(card, original)
        self.assertEqual(integration_report["native_ledger"]["status"], "verified_current")
        self.assertEqual(result["agent_research"]["native_execution"]["current_model_replies"],len(backend.calls))
        self.assertEqual(result["agent_research"]["completion"], original["agent_research"]["completion"])
        observed_calls=len(backend.calls)
        replayed=integration.research_card(result,query_record=record,directory=self.directory,
            backend=backend,allow_model=True,budget=budget,studies=studies)
        self.assertTrue(replayed["integration_research"]["cache_hit"])
        self.assertEqual(replayed["integration_research"]["native_ledger"]["status"],"verified_prior")
        self.assertEqual(len(backend.calls),observed_calls)
        self.assertEqual(replayed["agent_research"]["native_execution"]["current_model_attempts"],0)
        self.assertEqual(replayed["agent_research"]["completion"],result["agent_research"]["completion"])
        # An explicit new scientific packet must not hit a prior context cache.
        changed=deepcopy(result)
        changed["science_requests"]=[{"request_id":"new-scientific-input","inputs":{"events":1}}]
        with patch("native_research.run_native",return_value=(None,dict(schema="native-deep-continuation/1",status="test_boundary",model_calls=0))) as continuation:
            revised=integration.research_card(changed,query_record=record,directory=self.directory,
                backend=backend,allow_model=True,budget=budget,studies=studies)
        continuation.assert_called_once()
        self.assertFalse(revised["integration_research"]["cache_hit"])

    def test_saved_8000_and_2000_keep_bytes_pending_charge_and_complete_blocked_intent(self):
        for cap in (8000, 2000):
            with self.subTest(cap=cap):
                directory, path, saved = self.saved_budget(cap)
                before = path.read_bytes()
                budget = integration.ResearchBudget(directory, "DEEP")
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(budget.limits, saved["limits"])
                self.assertEqual(budget.status()["charged_tokens"], 1800)
                self.assertEqual(budget.status()["unknown_consumption"], 1)
                result = self.review(budget)
                self.assertEqual(result["status"], "instruction_budget")
                self.assertEqual(self.backend.calls, [])
                self.assertEqual(path.read_bytes(), before)
                intent = self.intent(result)
                profiles, _ = specialist_profiles(self.request, "critic", compact=True)
                self.assertIn(canonical(profiles), intent["system"])
                self.assertEqual(intent["context"]["scope"], self.request["scope"])
                self.assertEqual(intent["reserved_tokens"], 0)

    def test_new_pending_reservations_cannot_exceed_unchanged_deep_total(self):
        directory = self.directory / "pending"
        budget = integration.ResearchBudget(directory, "DEEP")
        self.assertIsNotNone(budget.reserve(10000, "first"))
        self.assertIsNone(budget.reserve(6001, "over-total"))
        self.assertIsNotNone(budget.reserve(6000, "second"))
        before = budget.path.read_bytes()
        restored = integration.ResearchBudget(directory, "DEEP")
        self.assertEqual(restored.limits["per_card_tokens"], 10000)
        self.assertEqual(restored.status()["charged_tokens"], 16000)
        self.assertEqual(restored.status()["unknown_consumption"], 2)
        self.assertIsNone(restored.reserve(1, "still-over-total"))
        self.assertEqual(restored.path.read_bytes(), before)

    def test_four_attempt_limit_survives_zero_charged_not_executed_receipts(self):
        budget = integration.ResearchBudget(self.directory / "attempts", "DEEP")
        for index in range(4):
            token = budget.reserve(10000, "not-executed-" + str(index))
            self.assertIsNotNone(token)
            budget.settle(token, not_executed=True)
        self.assertIsNone(budget.reserve(1, "fifth-attempt"))
        self.assertEqual(budget.status()["model_attempts"], 4)
        self.assertEqual(budget.status()["charged_tokens"], 0)

    def test_unknown_saved_limit_remains_rejected_without_rewrite(self):
        directory, path, _ = self.saved_budget(9000)
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            integration.ResearchBudget(directory, "DEEP")
        self.assertEqual(path.read_bytes(), before)

    def test_live_saved_8000_cannot_upgrade_to_10000_after_construction(self):
        directory, path, saved = self.saved_budget(8000)
        budget = integration.ResearchBudget(directory, "DEEP")
        forged = deepcopy(saved)
        forged["limits"]["per_card_tokens"] = 10000
        path.write_text(json.dumps(forged))
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            budget.status()
        self.assertEqual(budget.limits["per_card_tokens"], 8000)
        self.assertEqual(path.read_bytes(), before)

    def test_local_review_6144_context_and_provider_guard_rejections_are_retained(self):
        for code in ("context_limit", "model_busy"):
            with self.subTest(code=code):
                budget = integration.ResearchBudget(self.directory / code, "DEEP")
                double = BoundaryDouble(fail_code=code)
                runtime = self.directory / "unavailable-local-runtime"
                lock = self.directory / (code + ".model.lock")
                with patch.dict(os.environ, {"RADAR_LOCAL_RUNTIME": str(runtime), "RADAR_MODEL_LOCK": str(lock)}):
                    with patch.object(backends, "NodeLlamaBackend", return_value=double) as factory:
                        result = integration._local_review(
                            self.card, self.service, self.request, budget, None, None, None)
                factory.assert_called_once_with(str(runtime), str(lock), context_limit=6144)
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(result["error"], code)
                self.assertFalse(result["inference_performed"])
                self.assertEqual(result["model_calls"], 0)
                self.assertEqual(budget.status()["model_attempts"], 1)
                self.assertEqual(budget.status()["charged_tokens"], 0)
                self.assertEqual(len(double.calls), 1)


if __name__ == "__main__":
    unittest.main()
