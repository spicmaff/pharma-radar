"""Independent JSON Schema admission of real specialist runtime envelopes.

The dossier fixtures are explicitly synthetic. Runtime finalizers and the
public dispatcher execute unmocked; network access is forbidden. These tests
verify interoperability and rejection paths, not medical or LLM quality.
"""
from copy import deepcopy
from pathlib import Path
import json
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator, FormatChecker

import agent_observer
import agent_research as research
import science_runtime as science
import unified_decision
from test_integration_science import prepared_card


SCHEMA = json.loads((Path(__file__).parent / "schemas" / "agent-research.schema.json").read_text())


def validator(definition=None):
    value = SCHEMA if definition is None else {
        "$schema": SCHEMA["$schema"], "$defs": SCHEMA["$defs"],
        "$ref": "#/$defs/" + definition,
    }
    return Draft202012Validator(value, format_checker=FormatChecker())


class AgentResearchSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        science.clear_cache()
        with patch("socket.socket.connect", side_effect=AssertionError("No source/model calls in schema tests")):
            cls.card = unified_decision.finalize_card(prepared_card())
            task = next(t for t in research.build_plan(cls.card)["tasks"]
                        if t["agent_id"] == "clinical" and t["kind"] == "scientific_question")
            cls.request = dict(schema=research.REQUEST, task_id=task["id"], agent_id="clinical",
                               tool_id="dossier.clinical_audit", binding=science.request_binding(cls.card), inputs={})
            cls.response = research.execute_task(
                cls.card, task["id"], "dossier.clinical_audit", {}, agent_id="clinical")

    def setUp(self):
        guard = patch("socket.socket.connect", side_effect=AssertionError("No source/model calls in schema tests"))
        guard.start()
        self.addCleanup(guard.stop)

    def assert_valid(self, value, definition=None):
        json.dumps(value, ensure_ascii=False, allow_nan=False)
        failures = list(validator(definition).iter_errors(value))
        self.assertFalse(failures, "\n".join(
            "/".join(map(str, e.absolute_path)) + ": " + e.message for e in failures[:6]))

    def assert_invalid(self, value, definition=None):
        self.assertTrue(list(validator(definition).iter_errors(value)))

    def test_schema_is_valid_and_all_references_are_local(self):
        Draft202012Validator.check_schema(SCHEMA)
        self.assertTrue({"binding", "request", "domain_audit", "task", "call", "ledger", "result"}
                        <= set(SCHEMA["$defs"]))

        def walk(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if key == "$ref":
                        self.assertTrue(child.startswith("#/$defs/"), child)
                    walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)
        walk(SCHEMA)

    def test_actual_unified_dossier_ledger_and_plan_validate(self):
        ledger = self.card["agent_research"]
        self.assert_valid(ledger)
        self.assert_valid(ledger, "ledger")
        self.assert_valid(research.build_plan(self.card), "plan")
        self.assertEqual({t["kind"] for t in ledger["tasks"]},
                         {"scientific_question", "acquisition", "calculation"})
        self.assertEqual({type(t["completion_criteria"]).__name__ for t in ledger["tasks"]}, {"str", "list"})
        self.assertFalse(ledger["completion"]["scientifically_complete"])
        self.assertGreater(ledger["completion"]["open_required"], 0)

    def test_actual_twelve_domain_audits_and_calls_validate(self):
        calls = [c for c in self.card["agent_research"]["calls"] if c["origin"] == "specialist_contract_audit"]
        self.assertEqual(len(calls), 12)
        self.assertEqual(len({c["agent_id"] for c in calls}), 12)
        for call in calls:
            with self.subTest(agent=call["agent_id"]):
                self.assert_valid(call, "call")
                self.assert_valid(call["result"], "domain_audit")
                self.assert_valid(call["result"])
                self.assertIs(call["invoked"], True)
                self.assertIs(call["result"]["independent_expert_validation"], False)

    def test_public_execute_task_result_and_bound_request_validate(self):
        self.assert_valid(self.request, "request")
        self.assert_valid(self.request)
        self.assert_valid(self.response)
        self.assert_valid(self.response, "result")
        self.assert_valid(self.response["result"], "domain_audit")
        self.assert_valid(self.response["card"]["agent_research"], "ledger")
        self.assertIs(self.response["ok"], True)
        self.assertIs(self.response["receipt"]["invoked"], True)
        self.assertIs(self.response["receipt"]["permission_granted"], True)
        self.assertEqual(self.response["receipt"]["request"], self.request)
        self.assertIs(self.response["scientifically_complete"], False)

    def test_request_rejects_unknown_fields_at_both_boundaries(self):
        for unknown in ("override", "model_role", "scientifically_complete"):
            value = deepcopy(self.request)
            value[unknown] = True
            with self.subTest(field=unknown):
                self.assert_invalid(value, "request")
                result = research.invoke(self.card, value)
                self.assertIs(result["ok"], False)
                self.assertIs(result["receipt"]["invoked"], False)
                self.assert_valid(result, "result")
                self.assert_valid(result["card"]["agent_research"], "ledger")

    def test_binding_contract_rejects_unknown_fields_bad_hash_and_date(self):
        changes = [{"scope_sha256": "not-a-hash"}, {"asset": 3}, {"as_of": "2026-02-30"},
                   {"as_of": None}, {"scope_hash": "0" * 64}]
        for change in changes:
            value = deepcopy(self.request)
            value["binding"].update(change)
            with self.subTest(change=change):
                self.assert_invalid(value, "request")
        value = deepcopy(self.request)
        del value["binding"]["asset"]
        self.assert_invalid(value, "request")
        value = deepcopy(self.request)
        value["binding"]["asset"] = "different-synthetic-dossier"
        self.assert_valid(value, "request")  # JSON Schema checks shape, not current dossier identity.
        result = research.invoke(self.card, value)
        self.assertIs(result["ok"], False)
        self.assertIs(result["receipt"]["invoked"], False)
        self.assert_valid(result, "result")
        self.assertEqual(result["receipt"]["request"]["binding"], value["binding"])

    def test_bad_request_types_produce_typed_rejection_receipts(self):
        for key, wrong in (("agent_id", 7), ("task_id", ["id"]), ("tool_id", {}), ("inputs", [])):
            value = deepcopy(self.request)
            value[key] = wrong
            with self.subTest(field=key):
                self.assert_invalid(value, "request")
                result = research.invoke(self.card, value)
                self.assertIs(result["ok"], False)
                self.assertIs(result["receipt"]["invoked"], False)
                self.assert_valid(result, "result")
                self.assert_valid(result["card"]["agent_research"], "ledger")
                if key != "inputs":
                    self.assertIsNone(result[key])

    def test_invalid_non_json_request_is_null_in_diagnostic_receipt(self):
        value = deepcopy(self.request)
        value["inputs"] = {"impossible_json": {1, 2}}
        result = research.invoke(self.card, value)
        self.assertIs(result["ok"], False)
        self.assertIsNone(result["receipt"]["request"])
        self.assertIsNone(result["receipt"]["input_sha256"])
        self.assertIsNone(result["receipt"]["attempt_sha256"])
        self.assertIsNone(result["receipt"]["evidence_revision_sha256"])
        self.assert_valid(result, "result")

    def test_contract_audit_forbids_scenario_basis_and_invented_inputs(self):
        for extra in ({"inputs": {"pretend_complete": True}},
                      {"basis": {"status": "assumption", "owner": "synthetic-test", "reason": "not a scientific fact"}}):
            value = deepcopy(self.request)
            value.update(extra)
            with self.subTest(extra=extra):
                self.assert_invalid(value, "request")

    def test_unknown_ledger_and_call_fields_are_rejected(self):
        for definition, original, field in (
            ("ledger", self.card["agent_research"], "unrecorded_agent_actions"),
            ("call", self.response["receipt"], "simulated_success"),
            ("result", self.response, "independent_expert_approval"),
        ):
            changed = deepcopy(original)
            changed[field] = True
            with self.subTest(definition=definition):
                self.assert_invalid(changed, definition)

    def test_output_types_and_unsupported_quality_claims_are_rejected(self):
        cases = [
            ("ledger", self.card["agent_research"], ("completion", "scientifically_complete"), "false"),
            ("ledger", self.card["agent_research"], ("metrics", "required"), True),
            ("ledger", self.card["agent_research"], ("metrics", "obligation_coverage"), 1.5),
            ("ledger", self.card["agent_research"], ("metrics", "calculation_accuracy"), 1.0),
            ("ledger", self.card["agent_research"], ("metrics", "model_quality_measured"), True),
            ("result", self.response, ("ok",), "yes"),
            ("call", self.response["receipt"], ("invoked",), "true"),
        ]
        for definition, original, path, wrong in cases:
            value = deepcopy(original)
            node = value
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = wrong
            with self.subTest(path=path):
                self.assert_invalid(value, definition)

    def test_actual_observer_call_metadata_validate(self):
        @agent_observer.dossier_scope
        def finalize_with_observer():
            return unified_decision.finalize_card(prepared_card())

        card = finalize_with_observer()
        calls = [c for c in card["agent_research"]["calls"] if c["origin"] == "native_pipeline_observer"]
        self.assertTrue(calls)
        self.assert_valid(card["agent_research"], "ledger")
        for call in calls:
            with self.subTest(callable=call["callable"]):
                self.assert_valid(call, "call")
                self.assertIs(call["invoked"], True)
                self.assertEqual(call["availability"], "internal_adapter_not_model_invocable")
                self.assertEqual(call["execution_type"], "native_adapter_boundary")


if __name__ == "__main__":
    unittest.main()
