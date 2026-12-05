"""Intersection of preserved parent authority and the saved operational task.

Uses the owner's saved task with explicit synthetic source identity bindings.
The inherited setup denies network/models and stops at the backend boundary;
no successful model answer or scientific conclusion is fabricated.
"""
from copy import deepcopy
import unittest
from unittest.mock import patch

import native_research as native
import test_native_parent_authority as authority_fixture
import test_native_task_contract as task_fixture


class NativeAuthorityTaskContract(unittest.TestCase):
    # Reuse setup helpers without inheriting either existing test suite.
    setUp = authority_fixture.NativeParentAuthority.setUp
    tearDown = authority_fixture.NativeParentAuthority.tearDown
    run_selected = authority_fixture.NativeParentAuthority.run_selected
    saved = authority_fixture.NativeParentAuthority.saved

    def test_selected_operational_task_requires_and_preserves_original_authority(self):
        selected = task_fixture.NativeTaskContract.actual_task(self)
        selected["candidate_id"] = self.card["key"]
        selected["source_task"]["candidate"] = {
            "id": self.card["key"], "name": self.card["name"]}
        selected["source_task"]["cohort"] = deepcopy(self.card["conditions"])
        selected["as_of"] = selected["source_task"]["as_of"] = (
            self.record["semantic_query"]["retrieval"]["end"])
        self.card["unified_decision"] = {"research_tasks": [selected]}
        self.card.pop("scientific_tool_requests", None)
        original_request = deepcopy(self.request)
        original_card = deepcopy(self.card)

        for authority in ("stale", "missing"):
            with self.subTest(authority=authority):
                request = deepcopy(self.request)
                if authority == "stale":
                    request["scope"]["agent_capability_registry"]["registry_sha256"] = "0" * 64
                else:
                    del request["scope"]["agent_capability_registry"]
                unchanged_request = deepcopy(request)
                with patch.object(native, "prepare_sources", wraps=native.prepare_sources) as prepare:
                    with self.assertRaises(ValueError):
                        self.run_selected(request)
                    prepare.assert_not_called()
                self.assertEqual(self.backend.calls, [])
                self.assertEqual(self.budget.status()["native_model_attempts"], 0)
                self.assertFalse(self.native_directory.exists())
                self.assertEqual(request, unchanged_request)

        with self.subTest(authority="valid"):
            _, receipt = self.run_selected()
            store, state = self.saved(receipt)
            self.assertEqual(len(self.backend.calls), 1)
            context = self.backend.calls[0]["context"]
            self.assertEqual(context["question"], selected["question"])
            self.assertEqual(context["research_task"]["required_value_fields"],
                             selected["source_task"]["required_value_fields"])
            self.assertEqual(context["research_task"]["cohort"], selected["source_task"]["cohort"])
            self.assertEqual(state["request"]["question"], selected["question"])
            persisted_scope = state["request"]["scope"]
            self.assertEqual({key: persisted_scope[key] for key in original_request["scope"]},
                             original_request["scope"])
            full_contract = store.read_artifact(receipt["full_contract_hash"])
            self.assertEqual(full_contract["selected_research_task"], selected)
            self.assertEqual(full_contract["request"], original_request)
            self.assertFalse(receipt["changes_decision"])
            self.assertEqual(receipt["clinical_claims_added"], 0)

        self.assertEqual(self.request, original_request)
        self.assertEqual(self.card, original_card)


if __name__ == "__main__":
    unittest.main()
