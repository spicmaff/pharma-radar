"""Independent scope regression; synthetic fixture and a stopping fake backend.

No network, GPU, tokenizer, external model or production database is permitted.
The real selected native controller constructs its request and instruction
manifest; the fake backend records that boundary and explicitly stops. This is
contract delivery evidence, not an autonomous scientific success.
"""
from contextlib import ExitStack
from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import integration_research as bridge
import native_research as native
import science_runtime
from pharma_orchestra.adapters import request_from_card
from pharma_orchestra.backends import ModelError
from pharma_orchestra.contracts import canonical, digest, normalize_request
from pharma_orchestra.instructions import specialist_profiles
from pharma_orchestra.scope_contracts import authorize_call
from pharma_orchestra.state import StateStore
from test_integration_native_research import inputs


class StopAtBackend:
    """Record actual delivered instructions; no answer or usage is fabricated."""
    cache_identity = "WATCH_SYNTHETIC_STOPPING_BOUNDARY_V1"

    def __init__(self):
        self.calls = []

    def generate(self, role, system, context, schema, **options):
        self.calls.append(deepcopy(dict(role=role, system=system, context=context,
                                       schema=schema, options=options)))
        raise ModelError("WATCH_TEST_DOUBLE deliberately stops at the backend boundary",
                         code="model_unavailable")


class NativeParentAuthority(unittest.TestCase):
    def setUp(self):
        configured = os.environ.get("RADAR_DATA")
        if not configured or Path(configured).resolve() == (Path(__file__).parent / "var").resolve():
            raise RuntimeError("An explicit isolated RADAR_DATA is required")
        parent = Path(configured)
        parent.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix="watch-native-scope-", dir=parent)
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.forbidden = []

        def deny(*args, **kwargs):
            self.forbidden.append("forbidden network/model/subprocess attempt")
            raise AssertionError(self.forbidden[-1])

        for target in ("socket.socket.connect", "socket.create_connection", "socket.getaddrinfo",
                       "urllib.request.OpenerDirector.open", "httpx.Client.send",
                       "httpx.AsyncClient.send", "subprocess.Popen", "ask_runtime.infer",
                       "pharma_orchestra.backends.NodeLlamaBackend.generate",
                       "pharma_orchestra.backends.OllamaBackend.generate"):
            self.stack.enter_context(patch(target, side_effect=deny))
        self.card, self.record, self.studies = inputs()
        science_runtime.clear_cache()
        # An explicit obligation in a labelled synthetic fixture supplies no
        # revenue or patient inputs and never claims this method was executed.
        self.card["lab_required_methods"] = ["COM-01"]
        self.request = normalize_request(request_from_card(self.card, mode="DEEP"))
        self.request["scope"]["lab_binding"] = {"synthetic_binding": "WATCH_ONLY", "as_of": self.request["scope"]["as_of"]}
        self.request["scope"]["lab_required_packets"] = [{"method_id": "COM-01", "packet_sha256": "d" * 64}]
        self.request["scope"]["agent_research"] = {"completion": {"scientifically_complete": False}, "ledger_sha256": "e" * 64}
        self.budget = bridge.ResearchBudget(self.directory / "budget", "DEEP")
        self.backend = StopAtBackend()
        self.native_directory = self.directory / "selected-native"
        native.select_candidate(self.budget, [{"key": self.card["key"]}],
                                {self.card["key"]: self.card["research_scope"]}, self.studies)

    def tearDown(self):
        self.assertEqual(self.forbidden, [])

    def run_selected(self, request=None):
        return native.run_native(
            self.card, self.record, request or self.request, self.studies,
            directory=self.native_directory, data_root=self.directory,
            budget=self.budget, backend=self.backend)

    def saved(self, receipt):
        store = StateStore(self.native_directory / "state")
        return store, store.load(receipt["run_id"])

    def test_selected_scope_retains_original_authority_obligations_and_input(self):
        before = deepcopy(self.request)
        card_before = deepcopy(self.card)
        _, receipt = self.run_selected()
        _, state = self.saved(receipt)
        actual = state["request"]["scope"]
        for key in ("agent_capability_registry", "lab_required_methods", "lab_binding",
                    "lab_required_packets", "agent_research", "conditions", "protocols"):
            self.assertEqual(actual.get(key), before["scope"][key], key)
        self.assertEqual(self.request, before)
        self.assertEqual(self.card, card_before)
        actual["agent_capability_registry"]["registry_sha256"] = "changed-local-copy"
        self.assertEqual(self.request, before)

    def test_selected_backend_and_persisted_manifest_receive_required_instructions(self):
        _, receipt = self.run_selected()
        store, state = self.saved(receipt)
        self.assertEqual(len(self.backend.calls), 1, receipt)
        call = self.backend.calls[0]
        self.assertEqual(call["role"], "researcher")
        manifest_rows = state["instruction_calls"]
        self.assertEqual(len(manifest_rows), 1)
        artifact = store.read_artifact(manifest_rows[0]["request_hash"])
        manifest = artifact["instruction_manifest"]
        self.assertEqual(manifest["specialist_registry_sha256"],
                         self.request["scope"]["agent_capability_registry"]["registry_sha256"])
        self.assertTrue(manifest["specialist_ids"])
        self.assertEqual(manifest["required_methods"], ["COM-01"])
        profiles, pinned = specialist_profiles(state["request"], "researcher", compact=True)
        self.assertEqual(pinned, manifest["specialist_registry_sha256"])
        self.assertIn(canonical(profiles), call["system"])
        self.assertEqual(artifact["system"], call["system"])
        self.assertEqual(digest(manifest), manifest_rows[0]["instruction_manifest_sha256"])
        self.assertEqual(receipt["clinical_claims_added"], 0)
        self.assertFalse(receipt["changes_decision"])

    def test_unknown_native_tool_cannot_use_legacy_authorization(self):
        _, receipt = self.run_selected()
        _, state = self.saved(receipt)
        request = state["request"]
        self.assertEqual(authorize_call(request, "source.inspect", "protocol")["authorization"],
                         "registry_authorized")
        with self.assertRaises(ValueError):
            authorize_call(request, "watch.unregistered_scope_probe", "protocol")

    def test_stale_original_pin_is_rejected_before_sources_or_backend(self):
        request = deepcopy(self.request)
        request["scope"]["agent_capability_registry"]["registry_sha256"] = "0" * 64
        before = deepcopy(request)
        with patch.object(native, "prepare_sources", wraps=native.prepare_sources) as source:
            with self.assertRaises(ValueError):
                self.run_selected(request)
            self.assertEqual(source.call_count, 0)
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(request, before)
        self.assertEqual(self.budget.status()["native_model_attempts"], 0)

    def test_missing_authority_cannot_silently_create_a_legacy_native_run(self):
        request = deepcopy(self.request)
        del request["scope"]["agent_capability_registry"]
        with patch.object(native, "prepare_sources", wraps=native.prepare_sources) as source:
            with self.assertRaises(ValueError):
                self.run_selected(request)
            self.assertEqual(source.call_count, 0)
        self.assertEqual(self.backend.calls, [])

    def test_invalid_mandatory_method_and_packet_are_rejected_before_work(self):
        cases = []
        first = deepcopy(self.request)
        first["scope"]["lab_required_methods"] = ["WATCH_UNKNOWN_METHOD"]
        cases.append(first)
        second = deepcopy(self.request)
        second["scope"]["lab_required_packets"][0]["packet_sha256"] = "not-a-hash"
        cases.append(second)
        for request in cases:
            with self.subTest(scope=request["scope"]):
                with patch.object(native, "prepare_sources", wraps=native.prepare_sources) as source:
                    with self.assertRaises(ValueError):
                        self.run_selected(request)
                    self.assertEqual(source.call_count, 0)
                self.assertEqual(self.backend.calls, [])

    def test_unknown_or_missing_parent_domains_cannot_be_replaced_by_a_native_purpose(self):
        for domains in (["unknown_scientific_purpose"], [], None, [7]):
            with self.subTest(domains=domains):
                request = deepcopy(self.request)
                request["required_domains"] = domains
                with patch.object(native, "prepare_sources", wraps=native.prepare_sources) as source:
                    with self.assertRaises(ValueError):
                        self.run_selected(request)
                    source.assert_not_called()
                self.assertEqual(self.backend.calls, [])
                self.assertEqual(self.budget.status()["native_model_attempts"], 0)

    def test_disabled_parent_enforcement_is_rejected_before_source_preparation(self):
        request = deepcopy(self.request)
        request["scope"]["agent_capability_registry"]["enforcement"] = "optional"
        with patch.object(native, "prepare_sources", wraps=native.prepare_sources) as source:
            with self.assertRaises(ValueError):
                self.run_selected(request)
            source.assert_not_called()
        self.assertEqual(self.backend.calls, [])
        self.assertFalse(self.native_directory.exists())

    def test_unselected_dossier_has_no_backend_call(self):
        budget = bridge.ResearchBudget(self.directory / "unselected-budget", "DEEP")
        before = deepcopy(self.request)
        report, receipt = native.run_native(
            self.card, self.record, self.request, self.studies,
            directory=self.directory / "not-selected", data_root=self.directory,
            budget=budget, backend=self.backend)
        self.assertIsNone(report)
        self.assertEqual(receipt["status"], "not_selected")
        self.assertEqual(receipt["model_calls"], 0)
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(self.request, before)

    def test_full_keeps_existing_compact_review_route_and_budget_gates(self):
        card = deepcopy(self.card)
        before = deepcopy(card)
        with patch.object(native, "run_native", side_effect=AssertionError("FULL must not enter native")) as continuation:
            with patch.object(bridge, "_local_review", wraps=bridge._local_review) as review:
                result = bridge.research_card(
                    card, query_record={"id": "watch-full", "speed": "full"},
                    directory=self.directory / "full", backend=self.backend, allow_model=True)
        continuation.assert_not_called()
        self.assertEqual(review.call_count, 1)
        request = review.call_args.args[2]
        self.assertEqual(request["scope"]["agent_capability_registry"],
                         self.request["scope"]["agent_capability_registry"])
        self.assertEqual(request["scope"]["lab_required_methods"], ["COM-01"])
        self.assertNotEqual(result["integration_research"]["model_review"]["status"], "replaced_by_native")
        self.assertEqual(result["integration_research"]["budget"]["limits"]["max_tokens"], 8000)
        self.assertEqual(card, before)


if __name__ == "__main__":
    unittest.main()
