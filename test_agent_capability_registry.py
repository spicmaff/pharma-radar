"""Independent competence/routing oracles, malformed contracts and source integrity.

These tests establish deterministic contract behavior, not LLM scientific quality.
No source acquisition, inference or production database access is performed.
"""
from copy import deepcopy
from pathlib import Path
import ast
import json
import unittest

import agent_capability_registry as capability


class RegistryCompetenceTests(unittest.TestCase):
    def test_twelve_specialties_are_not_five_execution_roles(self):
        value = capability.registry()
        expected = {"clinical", "biostatistics", "molecular_pharmacology", "literature",
                    "normalization", "regulatory", "patents", "manufacturing", "economics",
                    "forecasting", "strategy", "evidence_integrity"}
        self.assertEqual({a["agent_id"] for a in value["agents"]}, expected)
        self.assertEqual(value["execution_roles"], ["planner", "researcher", "verifier", "critic", "synthesizer"])
        self.assertTrue(expected.isdisjoint(value["execution_roles"]))
        self.assertEqual(len({a["obligation_id"] for a in value["agents"]}), 12)
        self.assertTrue(capability.validate_registry()["valid"])

    def test_independent_specialist_tool_selection_matrix(self):
        examples = [
            ("clinical", "trial.fetch", "clinical"),
            ("biostatistics", "clinical.binary_comparison", "biostatistics"),
            ("molecular_pharmacology", "lab.cd_02", "mechanism"),
            ("literature", "literature.search", "literature"),
            ("normalization", "trial.search", "identity"),
            ("regulatory", "lab.reg_04", "regulatory"),
            ("patents", "lab.fc_03", "rights"),
            ("manufacturing", "lab.cmc_05", "production"),
            ("economics", "commercial.evaluate", "economics"),
            ("forecasting", "commercial.forecast_backtest", "forecast"),
            ("strategy", "lab.m19", "strategy"),
            ("evidence_integrity", "evidence.audit", "provenance"),
        ]
        for specialist, name, purpose in examples:
            with self.subTest(specialist=specialist, tool=name):
                row = capability.authorize(specialist, name, purpose)
                self.assertEqual(row["tool_id"], name)
                self.assertEqual(row["availability"], "executable")

    def test_wrong_specialist_cannot_select_unrelated_calculator(self):
        for specialist, name, purpose in [
            ("manufacturing", "clinical.binary_comparison", "clinical"),
            ("patents", "clinical.survival", "clinical"),
            ("normalization", "commercial.evaluate", "economics"),
            ("literature", "lab.cmc_05", "production"),
            ("clinical", "lab.fc_03", "rights"),
        ]:
            with self.subTest(specialist=specialist, tool=name):
                with self.assertRaises(ValueError):
                    capability.authorize(specialist, name, purpose)

    def test_allowed_collaborator_still_needs_applicable_purpose(self):
        for name in ("lab.m16", "lab.m18", "lab.m19", "lab.m20"):
            self.assertEqual(capability.authorize("economics", name, "economics")["tool_id"], name)
            with self.assertRaises(ValueError):
                capability.authorize("economics", name, "patents")

    def test_planned_molecular_tools_never_become_available_by_name(self):
        for name in ("chem.resolve_and_describe", "chem.predict_admet", "bio.measured_activities",
                     "bio.target_context", "bio.tissue_cell_context", "protein.sequence_context",
                     "protein.complex_hypothesis"):
            row = capability.tool(name)
            self.assertEqual(row["availability"], "planned")
            self.assertIsNone(row["callable"])
            with self.assertRaises(ValueError):
                capability.authorize("molecular_pharmacology", name)
        self.assertEqual(capability.tool("paper.extract_evidence")["availability"], "probe_only")
        with self.assertRaises(ValueError):
            capability.authorize("literature", "paper.extract_evidence")

    def test_direct_legacy_entrypoints_are_not_implicitly_bound_tools(self):
        direct = [t for t in capability.tool_catalog() if t["backend"] == "direct"]
        self.assertTrue(direct)
        for row in direct:
            self.assertEqual(row["availability"], "catalog_only")
            with self.assertRaises(ValueError):
                capability.authorize(row["owner"], row["tool_id"])

    def test_canonical_lab_ids_and_case_preserving_aliases(self):
        expected = ({"CD-0" + str(i) for i in range(1, 7)}
                    | {"UMN-0" + str(i) for i in range(1, 6)}
                    | {"PP-0" + str(i) for i in range(1, 6)}
                    | {"FC-0" + str(i) for i in range(1, 6)}
                    | {"CMC-0" + str(i) for i in range(1, 7)}
                    | {"REG-0" + str(i) for i in range(1, 5)}
                    | {"COM-0" + str(i) for i in range(1, 5)}
                    | {"M" + str(i).zfill(2) for i in range(1, 21)})
        actual = [t for t in capability.tool_catalog() if t["backend"] == "lab_capabilities"]
        self.assertEqual({t["method_id"] for t in actual}, expected)
        for method in expected:
            row = capability.tool("lab." + method)
            self.assertEqual(row["tool_id"], "lab." + method.lower().replace("-", "_"))
            self.assertEqual(capability.authorize(row["owner"], "lab." + method)["tool_id"], row["tool_id"])

    def test_expected_scientific_and_native_tools_are_retained(self):
        clinical = {"binary_single", "binary_comparison", "published_ratio", "landmark_comparison",
                    "survival", "competing_risks", "meta_analysis", "bayesian_meta_analysis", "network_meta_analysis"}
        science = [t for t in capability.tool_catalog() if t["backend"] == "science_runtime"]
        self.assertEqual(len(science), 22)
        self.assertEqual({t["tool_id"] for t in science if t["tool_id"].startswith("clinical.")},
                         {"clinical." + n for n in clinical})
        native = {t["tool_id"] for t in capability.tool_catalog() if t["backend"] == "orchestra"}
        self.assertEqual(native, {"trial.search", "trial.fetch", "literature.search", "literature.fetch",
                                  "source.inspect", "calculation.registry_safety", "evidence.audit", "memory.recall",
                              "source.acquire", "source.review", "science.execute", "retrieval.inspect"})

    def test_domain_audits_require_explicit_task_binding_and_no_arbitrary_inputs(self):
        for a in capability.registry()["agents"]:
            row = capability.tool("dossier." + a["agent_id"] + "_audit")
            self.assertEqual(row["owner"], a["agent_id"])
            self.assertEqual(row["allowed_agents"], [a["agent_id"]])
            self.assertEqual(row["applicability"]["domains"], ["contract_audit"])
            schema = row["input_schema"]
            self.assertEqual(set(schema["required"]), {"schema", "task_id", "agent_id", "tool_id", "binding", "inputs"})
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(schema["properties"]["inputs"], {"type": "object", "properties": {}, "required": [], "additionalProperties": False})
            self.assertIn("An audit call alone cannot close a scientific question.", row["limitations"])

    def test_model_role_unknown_ids_and_unknown_purpose_are_rejected(self):
        for specialist in ("researcher", "scientist", None, [], 42):
            with self.subTest(specialist=specialist):
                with self.assertRaises(ValueError):
                    capability.authorize(specialist, "trial.fetch")
        for name in ("shell.exec", "clinical.fabricate", None, {}):
            with self.assertRaises(ValueError):
                capability.tool(name)
        for purpose in ("", "arbitrary_domain", [], 4):
            with self.assertRaises(ValueError):
                capability.authorize("clinical", "trial.fetch", purpose)

    def test_returned_objects_cannot_change_cached_authority(self):
        row = capability.tool("clinical.binary_comparison")
        row["allowed_agents"].append("manufacturing")
        row["input_schema"].clear()
        with self.assertRaises(ValueError):
            capability.authorize("manufacturing", "clinical.binary_comparison")
        a = capability.agent("clinical")
        a["domains"].append("arbitrary_domain")
        self.assertNotIn("arbitrary_domain", capability.agent("clinical")["domains"])


class RegistryAdversarialTests(unittest.TestCase):
    def invalid(self, change):
        row = capability.registry()
        change(row)
        result = capability.validate_registry(row)
        self.assertFalse(result["valid"])
        self.assertTrue(result["errors"])

    def test_missing_specialist_is_invalid(self):
        self.invalid(lambda r: r["agents"].pop())

    def test_unknown_owner_is_invalid(self):
        self.invalid(lambda r: r["tools"][0].update(owner="all_knowing_agent"))

    def test_claimed_execution_is_not_a_registry_field(self):
        self.invalid(lambda r: r["tools"][0].update(invoked=True))

    def test_alias_collision_is_invalid(self):
        self.invalid(lambda r: r["tools"][0]["aliases"].append(r["tools"][1]["tool_id"]))

    def test_unbound_executable_claim_is_rejected(self):
        def mutate(r):
            row = next(t for t in r["tools"] if t["availability"] == "planned")
            row["availability"] = "executable"
        self.invalid(mutate)

    def test_arbitrary_callable_in_science_backend_is_rejected(self):
        self.invalid(lambda r: next(t for t in r["tools"] if t["backend"] == "science_runtime").update(callable="subprocess.run"))

    def test_owner_permission_and_agent_tool_refs_are_checked(self):
        self.invalid(lambda r: r["tools"][0].update(allowed_agents=[]))
        self.invalid(lambda r: r["agents"][0]["tool_ids"].append("fabricated.tool"))

    def test_source_traversal_and_bad_hash_are_rejected(self):
        self.invalid(lambda r: r["tools"][0]["source"].update(module="../../production.db"))
        self.invalid(lambda r: r["tools"][0]["source"].update(sha256="claimed_checked"))

    def test_nonfinite_and_non_json_inputs_fail_closed(self):
        self.invalid(lambda r: r.update(version=float("nan")))
        for value in (None, [], "registry", 12, {"agents": None}):
            if value is None:
                continue  # None deliberately means the installed registry.
            self.assertFalse(capability.validate_registry(value)["valid"])
        self.invalid(lambda r: r["tools"][0].update(owner=["clinical"]))
        self.invalid(lambda r: r["tools"][0].update(availability={"executable": True}))

    def test_fingerprint_mismatch_is_explicit(self):
        r = capability.registry()
        r["modules"][0]["sha256"] = "0" * 64
        result = capability.verify_source_files(r)
        self.assertFalse(result["valid"])
        self.assertTrue(any("hash changed " + r["modules"][0]["module"] in e for e in result["errors"]))

    def test_catalog_snapshots_match_actual_bound_input_contracts(self):
        import lab_capabilities
        import science_runtime
        from pharma_orchestra.tools import default_registry
        for source in lab_capabilities.catalog()["methods"]:
            row = capability.tool(source["tool"])
            self.assertEqual(row["input_schema"]["properties"]["inputs"], source["input_schema"])
        for source in science_runtime.tool_catalog()["tools"]:
            row = capability.tool(source["tool"])
            self.assertEqual(set(row["input_schema"]["properties"]["inputs"]["required"]), set(source["required"]))
        for source in default_registry().catalog():
            self.assertEqual(capability.tool(source["name"])["input_schema"], source["input_schema"])

    def test_actual_lab_output_envelopes_match_declared_schemas(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("Independent output-schema gate requires test-only jsonschema")
        import decision_lab
        import lab_capabilities as lab
        card = {"key": "explicit-schema-fixture", "name": "SYNTHETIC SCHEMA FIXTURE",
                "conditions": ["SYNTHETIC"], "ncts": [], "evidence": {"as_of": "2026-12-04"}}
        basis = {"status": "assumption", "owner": "independent_schema_test",
                 "reason": "Explicit synthetic contract fixture; not a clinical or economic observation."}
        cases = []
        for mid, method in decision_lab.METHODS.items():
            cases.append((mid, lab.make_request(card, mid, deepcopy(method["example"]), basis)))
        cases.append(("CD-01", lab.make_request(card, "CD-01",
                     {"successes": [8], "mature_totals": [10], "complete": False}, basis)))
        bad = lab.make_request(card, "CD-01", {"successes": [8], "mature_totals": [10], "complete": True}, basis)
        bad["binding"]["asset"] = "FOREIGN DOSSIER"
        cases.append(("CD-01", bad))
        statuses = set()
        for mid, request in cases:
            row = capability.tool("lab." + mid)
            response = lab.execute_request(card, request)
            statuses.add(response["status"])
            with self.subTest(method=mid, status=response["status"]):
                errors = list(jsonschema.Draft202012Validator(row["output_schema"]).iter_errors(response))
                self.assertFalse(errors, mid + " status=" + response["status"] + ": " + (errors[0].message[:220] if errors else ""))
                self.assertFalse(response["implementation_allowed"])
        self.assertEqual(len(cases), 57)
        self.assertEqual(statuses, {"calculated", "documentary", "abstained", "blocked"})

    def test_actual_science_and_native_output_envelopes(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("Independent output-schema gate requires test-only jsonschema")
        from types import SimpleNamespace
        import science_runtime as runtime
        from test_integration_science import prepared_card
        from pharma_orchestra.tools import default_registry
        runtime.clear_cache()
        card = prepared_card()  # explicitly labelled synthetic existing fixture
        claim = next(c for c in card["clinical_intelligence"]["claims"]
                     if c["kind"] in {"endpoint_proportion", "safety_counts"})
        clinical = {"schema": runtime.SCHEMA, "tool": "clinical.binary_single",
                    "binding": runtime.request_binding(card),
                    "inputs": {"input_claim_ids": [claim["id"]], "parameters": {"ci_level": 0.9}}}
        commercial = {"schema": runtime.SCHEMA, "tool": "commercial.count_forecast",
                      "binding": runtime.request_binding(card),
                      "inputs": {"counts": [1, 2, 3], "future_exposure": 1},
                      "basis": {"status": "assumption", "owner": "independent_schema_test",
                                "reason": "Synthetic output-format fixture; not a validated forecast."}}
        blocked = deepcopy(clinical)
        blocked["binding"]["asset"] = "FOREIGN DOSSIER"
        for request, expected_ok in ((clinical, True), (commercial, True), (blocked, False)):
            response = runtime.dispatch_request(card, request)
            with self.subTest(tool=request["tool"], expected_ok=expected_ok):
                self.assertEqual(response["ok"], expected_ok, response)
                errors = list(jsonschema.Draft202012Validator(capability.tool(request["tool"])["output_schema"]).iter_errors(response))
                self.assertFalse(errors, errors[0].message[:220] if errors else "")
        ctx = SimpleNamespace(
            state={"scope_key": "synthetic_exact_scope", "run_id": "synthetic_contract_test",
                   "request": {"classification": "private", "historical": False}},
            store=SimpleNamespace(recall=lambda scope, run: []))
        response = default_registry().invoke("memory.recall", {}, ctx)
        errors = list(jsonschema.Draft202012Validator(capability.tool("memory.recall")["output_schema"]).iter_errors(response))
        self.assertFalse(errors, errors[0].message[:220] if errors else "")
        self.assertEqual(response["network_requests"], 0)

    def test_formal_json_schema_independently_validates_snapshot(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("Independent JSON Schema gate requires the test-only jsonschema package")
        path = Path(__file__).parent / "schemas" / "agent-capability-registry.schema.json"
        schema = json.loads(path.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
        self.assertEqual(list(validator.iter_errors(capability.registry())), [])
        changed = capability.registry()
        changed["tools"][0]["availability"] = "simulated_success"
        self.assertTrue(list(validator.iter_errors(changed)))
        for row in capability.tool_catalog():
            jsonschema.Draft202012Validator.check_schema(row["input_schema"])
            jsonschema.Draft202012Validator.check_schema(row["output_schema"])


class CatalogSemanticOwnershipTests(unittest.TestCase):
    def test_mixed_mcp_owners_follow_actual_callees_not_the_wrapper_name(self):
        expected = {
            "get_clinical_profile": ("clinical", "science_api.clinical_view"),
            "bound_clinical_cohort": ("biostatistics", "clinical_space.cohort_analysis"),
            "calculate_calendar_case": ("economics", "economics_ext.economic_case"),
            "compare_feasible_portfolios": ("strategy", "economics_ext.portfolio_case"),
            "evaluate_decision_method": ("strategy", "decision_lab.execute"),
            "describe_decision_methods": ("strategy", "decision_lab.catalogue"),
            "search_archived_trials": ("clinical", "public_research_tools.archived_trials"),
            "get_validation_results": ("evidence_integrity", "public_research_tools.validation_results"),
            "project_price_calendar": ("economics", "public_research_tools.price_calendar"),
        }
        tree = ast.parse((Path(__file__).parent / "science_mcp.py").read_text())
        imported = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    imported[alias.asname or alias.name] = node.module + "." + alias.name
        functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
        for name, (owner, callee) in expected.items():
            with self.subTest(wrapper=name):
                row = capability.tool("direct.legacy_science_mcp." + name)
                actual_callees = {imported.get(n.func.id, n.func.id) for n in ast.walk(functions[name])
                                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
                self.assertIn(callee, actual_callees)
                self.assertEqual(row["owner"], owner)
                self.assertEqual(row["callable"], "science_mcp." + name)
                self.assertEqual(row["availability"], "catalog_only")
        for name in ("calculate_calendar_case", "compare_feasible_portfolios", "project_price_calendar", "evaluate_decision_method"):
            self.assertNotIn("direct.legacy_science_mcp." + name, capability.agent("clinical")["tool_ids"])

    def test_specialized_catalog_owners_and_collaborators_are_explicit(self):
        expected = {
            "direct.legacy_science_mcp.bound_clinical_cohort": ("biostatistics", {"biostatistics", "clinical", "economics"}),
            "direct.registry.ClinicalTrialsGovAdapter.search": ("clinical", {"clinical", "literature", "normalization"}),
            "direct.clinical_intelligence.calculate_request": ("biostatistics", {"biostatistics", "clinical"}),
            "direct.clinical_intelligence.validate_contract": ("evidence_integrity", {"evidence_integrity", "clinical", "biostatistics"}),
            "direct.clinical_requirements.requirements": ("strategy", {"strategy", "clinical", "evidence_integrity"}),
            "direct.clinical_requirements.research_plan": ("strategy", {"strategy", "clinical", "evidence_integrity"}),
        }
        for name in ("OpenFDAAdapter", "EMAAdapter", "PMDAAdapter", "FDACBERAdapter"):
            expected["direct.registry." + name + ".search"] = ("regulatory", {"regulatory", "literature"})
        for name, (owner, collaborators) in expected.items():
            with self.subTest(tool=name):
                row = capability.tool(name)
                self.assertEqual(row["owner"], owner)
                self.assertEqual(set(row["allowed_agents"]), collaborators)
                for agent in collaborators:
                    self.assertIn(name, capability.agent(agent)["tool_ids"])
                    with self.assertRaises(ValueError):
                        capability.authorize(agent, name)

    def test_regulatory_adapters_do_not_claim_every_scientific_domain(self):
        for name in ("OpenFDAAdapter", "EMAAdapter", "PMDAAdapter", "FDACBERAdapter"):
            row = capability.tool("direct.registry." + name + ".search")
            self.assertEqual(set(row["applicability"]["domains"]), {"regulatory", "retrieval"})
            self.assertNotIn("clinical", row["applicability"]["domains"])
            self.assertNotIn("economics", row["applicability"]["domains"])

    def test_dispatcher_ownership_never_grants_cross_domain_execution(self):
        value = capability.registry()
        for name in ("evaluate_decision_method", "describe_decision_methods"):
            row = capability.tool("direct.legacy_science_mcp." + name)
            self.assertEqual(row["owner"], "strategy")
            self.assertEqual(row["availability"], "catalog_only")
            self.assertEqual(row["backend"], "direct")
            self.assertIn("delegate to its subject owner", " ".join(row["limitations"]))
            with self.assertRaises(ValueError):
                capability.authorize("strategy", row["tool_id"])
        for module in ("science_mcp.py", "clinical_criterion_requirements.py"):
            self.assertEqual(next(m["owner"] for m in value["modules"] if m["module"] == module), "strategy")
        self.assertEqual(len(value["tools"]), 180)
        self.assertEqual(sum(t["availability"] == "executable" for t in value["tools"]), 101)
        self.assertEqual(sum(t["availability"] == "catalog_only" for t in value["tools"]), 71)


if __name__ == "__main__":
    unittest.main()
