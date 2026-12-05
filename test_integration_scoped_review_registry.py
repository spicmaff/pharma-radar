"""Offline capability composition checks; no tool/model/clinical execution."""
from contextlib import contextmanager
from copy import deepcopy
import unittest
from unittest.mock import patch

import agent_capability_registry as capability
from pharma_orchestra.contracts import ContractError, digest, validate
from pharma_orchestra import scope_contracts
from pharma_orchestra.tools import default_registry


class ScopedReviewRegistryTests(unittest.TestCase):
    def setUp(self):
        self.original_bytes = capability.REGISTRY_PATH.read_bytes()
        self.legacy = capability.registry()
        self.legacy["tools"] = [t for t in self.legacy["tools"] if t["tool_id"] != "source.review"]
        for rows in (self.legacy["agents"], self.legacy["modules"]):
            for row in rows:
                row["tool_ids"] = [key for key in row["tool_ids"] if key != "source.review"]
        self.draft = capability.build_scoped_source_review(self.legacy)
        self.review = next(t for t in self.draft["tools"] if t["tool_id"] == "source.review")

    @contextmanager
    def draft_registry(self):
        capability._indices.cache_clear()
        with patch.object(capability, "registry", return_value=deepcopy(self.draft)), \
             patch.object(scope_contracts, "_registry_digest", return_value=digest(self.draft)):
            try:
                yield
            finally:
                capability._indices.cache_clear()

    def test_composition_is_explicit_scoped_pure_and_idempotent(self):
        self.assertEqual(self.review["callable"], "native_research.ScopedTools.review_source")
        self.assertEqual(self.review["kind"], "scoped_native_tool")
        self.assertEqual(self.review["aliases"], [])
        self.assertEqual(self.review["source"]["module"], "native_research.py")
        self.assertIn("scoped_native_executor_required", self.review["applicability"]["prerequisites"])
        self.assertEqual(capability.build_scoped_source_review(self.draft), self.draft)
        self.assertFalse(any(t["tool_id"] == "source.review" for t in self.legacy["tools"]))
        self.assertEqual(capability.REGISTRY_PATH.read_bytes(), self.original_bytes)
        self.assertTrue(capability.validate_registry(self.draft)["valid"])

    def test_authority_equals_component_intersection_and_backlinks_agree(self):
        tools = {t["tool_id"]: t for t in self.legacy["tools"]}
        acquire, inspect = tools["source.acquire"], tools["source.inspect"]
        agents = set(acquire["allowed_agents"]) & set(inspect["allowed_agents"])
        domains = set(acquire["applicability"]["domains"]) & set(inspect["applicability"]["domains"])
        self.assertEqual(set(self.review["allowed_agents"]), agents)
        self.assertEqual(set(self.review["applicability"]["domains"]), domains)
        for agent in self.draft["agents"]:
            self.assertEqual("source.review" in agent["tool_ids"], agent["agent_id"] in agents)

    def test_unknown_component_shapes_and_aliases_are_rejected(self):
        variants = []
        changed = deepcopy(self.legacy)
        next(t for t in changed["tools"] if t["tool_id"] == "source.acquire")["availability"] = "catalog_only"
        variants.append(changed)
        changed = deepcopy(self.legacy)
        next(t for t in changed["tools"] if t["tool_id"] == "source.acquire")["callable"] = "unknown.executor"
        variants.append(changed)
        changed = deepcopy(self.legacy)
        next(t for t in changed["tools"] if t["tool_id"] == "source.inspect")["input_schema"]["additionalProperties"] = True
        variants.append(changed)
        changed = deepcopy(self.legacy)
        next(t for t in changed["tools"] if t["tool_id"] == "source.inspect")["aliases"].append("source.review")
        variants.append(changed)
        for value in variants:
            with self.subTest(value=value["version"]):
                with self.assertRaises(ValueError):
                    capability.build_scoped_source_review(value)

    def test_existing_different_composite_requires_explicit_review(self):
        changed = deepcopy(self.draft)
        next(t for t in changed["tools"] if t["tool_id"] == "source.review")["limitations"].append("Unreviewed change")
        with self.assertRaises(ValueError):
            capability.build_scoped_source_review(changed)

    def test_wrong_specialist_domain_and_stale_authority_are_not_broadened(self):
        request = {"scope": {"agent_capability_registry": {
            "enforcement": "required", "registry_sha256": digest(self.draft)}}}
        stale = deepcopy(request)
        stale["scope"]["agent_capability_registry"]["registry_sha256"] = digest(self.legacy)
        with self.draft_registry():
            result = scope_contracts.authorize_call(request, "source.review", "clinical")
            self.assertEqual(result["authorization"], "registry_authorized")
            self.assertEqual(result["agent_id"], "clinical")
            for domain in ("economics", "manufacturing", "unknown_domain"):
                with self.subTest(domain=domain):
                    with self.assertRaises(ValueError):
                        scope_contracts.authorize_call(request, "source.review", domain)
            with self.assertRaisesRegex(ValueError, "differs from the pinned"):
                scope_contracts.authorize_call(stale, "source.review", "clinical")
        self.assertEqual(stale["scope"]["agent_capability_registry"]["registry_sha256"], digest(self.legacy))

    def test_scoped_schema_rejects_unbound_subject_fields_and_wider_sections(self):
        valid = {"source_id": "SYN:bound-source", "section": "protocol", "offset": 0}
        validate(valid, self.review["input_schema"])
        for bad in (dict(valid, subject="OTHER"), dict(valid, url="https://example.invalid"),
                    dict(valid, section="all"), dict(valid, offset=-1)):
            with self.subTest(bad=bad):
                with self.assertRaises(ContractError):
                    validate(bad, self.review["input_schema"])
        # Exact source ID / subject membership is additionally tested by the
        # native executor fixtures, not inferred from this static catalog schema.

    def test_catalog_entry_does_not_register_a_generic_model_tool(self):
        self.assertNotIn("source.review", default_registry().tools)
        self.assertTrue(any("no arbitrary URL/path or subject" in s for s in self.review["limitations"]))
        self.assertTrue(any("qualification requires separate current receipts" in s
                            for s in self.review["limitations"]))


if __name__ == "__main__":
    unittest.main()
