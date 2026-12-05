"""Controlled engineering fixtures; no clinical/model quality measurements."""
from copy import deepcopy
import builtins
import json
import socket
import unittest
from unittest.mock import patch
import dossier_next_steps as mod


def binding():
    return {"asset": "candidate-fixture", "as_of": "2026-12-04", "scope_sha256": "a" * 64}


def task(index=0):
    return {
        "id": "task:" + str(index), "domain": "clinical",
        "question": "Проверить определение исхода в протоколе.",
        "missing_input": "population_estimand",
        "acceptance": ["Источник и локатор доступны.", "Параметры относятся к нужной популяции."],
        "target_sources": ["ClinicalTrials.gov", "Protocol/SAP"],
        "priority_basis": "unresolved_evidence", "candidate_id": binding()["asset"],
        "as_of": binding()["as_of"], "automatic_external_action": False,
        "source_task": {"private_nested": "NEVER_EXPORT_RAW"},
        "expected_information_value_rub": 999999, "acquisition_cost_rub": 1234,
    }


def card(tasks=None):
    return {"key": binding()["asset"], "unified_decision": {
        "schema": "unified-decision/1", "binding": binding(),
        "research_tasks": [task()] if tasks is None else tasks,
        "clinical": {"contract_valid": True},
    }}


def project(value, **kwargs):
    return mod.build_next_steps(value, binding=kwargs.get("binding", binding()),
                                clinical_status=kwargs.get("clinical_status", {"present": True, "valid": True}))


class NextStepsProjectionTests(unittest.TestCase):
    def test_requires_caller_verifications(self):
        for kwargs in ({}, {"binding": binding()}, {"clinical_status": {"present": True, "valid": True}}):
            out = mod.build_next_steps(card(), **kwargs)
            self.assertEqual(out["status"], "unavailable")
            self.assertEqual(out["items"], [])
            self.assertIsNone(out["total_recorded"])

    def test_invalid_clinical_uses_constant_message_and_no_saved_text(self):
        value = card()
        value["unified_decision"]["research_tasks"][0]["question"] = "SECRET_SAVED_ASSERTION"
        out = project(value, clinical_status={"present": True, "valid": False, "reason": "SECRET_VALIDATOR_TEXT"})
        self.assertEqual(out["status"], "needs_rebuild")
        self.assertEqual(out["items"], [])
        self.assertNotIn("SECRET_", json.dumps(out))
        self.assertIsNone(out["total_recorded"])

    def test_absent_clinical_context_is_unavailable(self):
        self.assertEqual(project(card(), clinical_status={"present": False, "valid": False})["items"], [])

    def test_whitelist_and_string_acceptance(self):
        value = card()
        row = value["unified_decision"]["research_tasks"][0]
        row["acceptance"] = "Проверяемый протокол."
        row["owner"] = "research"
        row["requested_markets"] = ["RU"]
        out = project(value)
        self.assertEqual(out["status"], "available")
        item = out["items"][0]
        self.assertEqual(item["acceptance"], ["Проверяемый протокол."])
        self.assertEqual(item["requested_markets"], ["RU"])
        self.assertEqual(item["owner"], "research")
        for excluded in ("source_task", "expected_information_value_rub", "acquisition_cost_rub", "NEVER_EXPORT_RAW"):
            self.assertNotIn(excluded, json.dumps(out))
        self.assertFalse(item["automatic_external_action"])
        self.assertFalse(item["provenance"]["independent_task_verification"])

    def test_preserves_order_and_priority_without_scoring(self):
        rows = [task(i) for i in [3, 1, 2]]
        rows[1]["priority_basis"] = "blocking_condition"
        out = project(card(rows))
        self.assertEqual([x["id"] for x in out["items"]], ["task:3", "task:1", "task:2"])
        self.assertEqual(out["items"][1]["priority_basis"], "blocking_condition")
        self.assertNotIn("score", json.dumps(out))

    def test_binding_and_card_mismatch(self):
        for field in ["asset", "as_of", "scope_sha256"]:
            value = card()
            value["unified_decision"]["binding"][field] = "wrong"
            out = project(value)
            self.assertEqual(out["reason"], "decision_binding_mismatch")
            self.assertEqual(out["items"], [])
        value = card()
        value["key"] = "another"
        self.assertEqual(project(value)["reason"], "card_asset_mismatch")

    def test_task_scope_mismatch_explicit(self):
        rows = [task(i) for i in range(3)]
        rows[0]["candidate_id"] = "other"
        rows[1]["as_of"] = "2026-01-01"
        out = project(card(rows))
        self.assertEqual([x["id"] for x in out["items"]], ["task:2"])
        self.assertEqual([x["reason"] for x in out["withheld"]], ["candidate_mismatch", "as_of_mismatch"])
        self.assertEqual(out["total_recorded"], 3)
        self.assertEqual(out["omitted_count"], 2)

    def test_known_empty_not_unknown(self):
        out = project(card([]))
        self.assertEqual((out["status"], out["total_recorded"]), ("empty", 0))
        out = project({})
        self.assertIsNone(out["total_recorded"])

    def test_bounded_items_and_preview(self):
        out = project(card([task(i) for i in range(20)]))
        self.assertEqual(len(out["items"]), 12)
        self.assertEqual(out["preview_limit"], 3)
        self.assertEqual(out["omitted_count"], 8)
        self.assertTrue(out["truncated"])

    def test_bounded_scan_is_explicit(self):
        out = project(card([task(i) for i in range(150)]))
        self.assertEqual(out["inspected_count"], 128)
        self.assertEqual(out["total_recorded"], 150)
        self.assertTrue(any("не проверены" in x for x in out["limitations"]))

    def test_long_fields_are_marked(self):
        row = task()
        row["question"] = "Ж" * 10000
        row["acceptance"] = ["A" * 2000] * 20
        row["target_sources"] = ["B" * 2000] * 20
        out = project(card([row]))
        item = out["items"][0]
        self.assertLessEqual(len(item["question"]), 601)
        self.assertEqual(len(item["acceptance"]), 6)
        self.assertEqual(len(item["target_sources"]), 8)
        self.assertEqual(set(item["truncated_fields"]), {"question", "acceptance", "target_sources"})
        self.assertTrue(out["truncated"])

    def test_duplicate_ids_withheld_without_first_winner(self):
        out = project(card([task(0), task(0), task(1)]))
        self.assertEqual([x["id"] for x in out["items"]], ["task:1"])
        self.assertEqual(len(out["withheld"]), 2)
        self.assertTrue(all(x["reason"] == "duplicate_task_id" for x in out["withheld"]))

    def test_malformed_and_automatic_tasks_withheld(self):
        rows = [None, task(1), task(2), task(3), task(4)]
        rows[1]["acceptance"] = {"x": "not a string list"}
        rows[2]["automatic_external_action"] = True
        rows[3]["priority_basis"] = ["blocking_condition"]
        out = project(card(rows))
        self.assertEqual([x["id"] for x in out["items"]], ["task:4"])
        self.assertEqual(len(out["withheld"]), 4)

    def test_action_alias_is_plain_text_and_missing_fields_explicit(self):
        row = task()
        row.pop("question")
        row["action"] = '<script>alert("untrusted")</script>'
        row.pop("acceptance")
        row.pop("target_sources")
        out = project(card([row]))
        item = out["items"][0]
        self.assertEqual(item["action"], row["action"])
        self.assertIn("question", item["missing_fields"])
        self.assertIn("acceptance", item["missing_fields"])
        self.assertIn("target_sources", item["missing_fields"])
        self.assertEqual(item["acceptance"], [])

    def test_no_mutation_stable_projection_and_no_io(self):
        value = card()
        original = deepcopy(value)
        with patch.object(builtins, "open", side_effect=AssertionError("file I/O")), patch.object(socket, "create_connection", side_effect=AssertionError("network")):
            first, second = project(value), project(value)
        self.assertEqual(value, original)
        self.assertEqual(first, second)
        self.assertEqual(first["items"][0]["binding"], binding())

    def test_invalid_bindings_fail_closed(self):
        for malformed in (None, {}, {"asset": "x"}, dict(binding(), extra=True), dict(binding(), as_of="2026-02-31")):
            self.assertEqual(project(card(), binding=malformed)["reason"], "current_binding_unavailable")

    def test_malformed_parent_does_not_fall_back_to_saved_valid_flag(self):
        for key, value in (("schema", "unexpected/9"), ("research_tasks", {"id": "not a list"})):
            parent = card()
            parent["unified_decision"][key] = value
            out = project(parent)
            self.assertEqual(out["status"], "unavailable")
            self.assertEqual(out["items"], [])

    def test_json_surrogate_does_not_crash_projection(self):
        row = task()
        row["question"] = chr(0xD800)
        out = project(card([row]))
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["items"], [])
        self.assertEqual(out["withheld"][0]["reason"], "question:invalid_unicode")
        json.dumps(out).encode("utf-8")

    def test_explicit_export_limit_preserves_all_48_tasks_and_default_12(self):
        value = card([task(i) for i in range(48)])
        original = deepcopy(value)
        preview = project(value)
        self.assertEqual(preview["projected_count"], 12)
        self.assertEqual(preview["omitted_count"], 36)
        self.assertTrue(preview["truncated"])
        full = mod.build_next_steps(value, binding=binding(),
                                    clinical_status={"present": True, "valid": True}, max_items=128)
        self.assertEqual(full["status"], "available")
        self.assertEqual(full["total_recorded"], 48)
        self.assertEqual(full["projected_count"], 48)
        self.assertEqual(full["omitted_count"], 0)
        self.assertFalse(full["truncated"])
        self.assertEqual(full["preview_limit"], 3)
        self.assertEqual([x["id"] for x in full["items"]], ["task:" + str(i) for i in range(48)])
        self.assertEqual(value, original)

    def test_explicit_minimum_limit_is_bounded(self):
        full = mod.build_next_steps(card([task(0), task(1)]), binding=binding(),
                                    clinical_status={"present": True, "valid": True}, max_items=1)
        self.assertEqual(full["projected_count"], 1)
        self.assertEqual(full["omitted_count"], 1)
        self.assertTrue(full["truncated"])

    def test_invalid_export_limits_are_rejected(self):
        for limit in (True, False, -1, 0, 129, 1.0, "12", None):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                mod.build_next_steps(card(), binding=binding(),
                                     clinical_status={"present": True, "valid": True}, max_items=limit)


if __name__ == "__main__":
    unittest.main()
