"""Synthetic end-to-end adapters, contract/schema, optional pipeline and offline transport."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from biomedical_normalization.adapters import normalize_ctgov, normalize_record, normalize_dossier
from biomedical_normalization.contract import VERSION, SCHEMA, empty_context, validate_bundle
from biomedical_normalization.contexts import effect_scope_guard, normalize_therapy_line
from biomedical_normalization.service import NormalizationService
from biomedical_normalization.search_bridge import identify_items
from test_biomedical_normalization import catalog


def source():
    return dict(id="raw-fixture", url="urn:radar:raw-fixture", version="2024-06-01",
                available_at="2024-06-01", license="synthetic", status="verified",
                synthetic=True, scope="test_fixture_only")


def snapshot():
    return dict(protocolSection=dict(
        identificationModule=dict(nctId="NCT00000001", briefTitle="Synthetic adapter specimen"),
        conditionsModule=dict(conditions=["Unmapped condition"]),
        eligibilityModule=dict(minimumAge="18 Years", eligibilityCriteria="Line-specific eligibility text retained"),
        designModule=dict(enrollmentInfo=dict(count=20, type="ACTUAL")),
        armsInterventionsModule=dict(
            interventions=[dict(name="Alpha/Beta", type="DRUG", otherNames=["Scheme A"]),
                           dict(name="Cell-X", type="BIOLOGICAL"), dict(name="Cell-X", type="BIOLOGICAL")],
            armGroups=[dict(label="A", type="EXPERIMENTAL", interventionNames=["Drug: Alpha/Beta"]),
                       dict(label="B", type="ACTIVE_COMPARATOR", interventionNames=["Biological: Cell-X"])]
        )),
        resultsSection=dict(
            outcomeMeasuresModule=dict(outcomeMeasures=[dict(
                title="Progression-free survival", timeFrame="12 Months", unitOfMeasure="Months",
                groups=[dict(id="G1", title="A"), dict(id="G2", title="B")],
                analyses=[dict(groupIds=["G1", "G2"], paramType="Hazard Ratio", paramValue="0.7",
                               ciLowerLimit="0.5", ciUpperLimit="0.9", ciPctValue="95",
                               ciNumSides="TWO_SIDED", pValue="0.02")])]),
            adverseEventsModule=dict(eventGroups=[dict(id="G1", title="Different safety group",
                seriousNumAffected=3, seriousNumAtRisk=10)], timeFrame="1 Year")),
        unrecognizedSection=dict(nested=["retain", {"all": "content"}]))


class AdapterIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.service = NormalizationService(catalog(), allow_synthetic=True)

    def test_ctgov_raw_roundtrip_duplicates_and_slash_preserved(self):
        raw = snapshot()
        before = deepcopy(raw)
        bundle = normalize_ctgov(raw, source=source(), service=self.service)
        self.assertEqual(raw, before)
        self.assertEqual(bundle["raw"], before)
        interventions = [m for m in bundle["mentions"] if "/interventions/" in m["locator"] and "/otherNames/" not in m["locator"]]
        self.assertEqual([m["text"] for m in interventions], ["Alpha/Beta", "Cell-X", "Cell-X"])
        self.assertEqual(len({m["id"] for m in interventions}), 3)
        self.assertEqual(bundle, normalize_ctgov(raw, source=source(), service=self.service))
        self.assertTrue(validate_bundle(bundle)["valid"])

    def test_json_schema_accepts_actual_bundle_and_rejects_missing_dimension(self):
        import jsonschema
        jsonschema.Draft202012Validator.check_schema(SCHEMA)
        bundle = normalize_ctgov(snapshot(), source=source(), service=self.service)
        jsonschema.validate(bundle, SCHEMA)
        del bundle["contexts"][0]["slots"]["therapy_line"]
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(bundle, SCHEMA)
        self.assertFalse(validate_bundle(bundle)["valid"])

    def test_result_group_ids_are_table_local_and_not_protocol_arm_identity(self):
        bundle = normalize_ctgov(snapshot(), source=source(), service=self.service)
        arms = [e for e in bundle["entities"] if e["kind"] == "study_arm" and e["attributes"].get("arm_id") == "G1"]
        self.assertEqual(len(arms), 2)
        self.assertEqual(len({e["attributes"]["table_id"] for e in arms}), 2)
        self.assertTrue(all(c["admission_ready"] is False for c in bundle["claims"]))
        effect = next(c["normalized"] for c in bundle["claims"] if c["kind"] == "contrast")
        self.assertEqual(effect["unit"], "1")
        self.assertEqual(effect["context"]["outcome_unit"], "Months")
        self.assertIsNone(effect["benefit"])

    def test_safety_affected_not_events_and_denominator_validated(self):
        raw = snapshot()
        raw["resultsSection"]["adverseEventsModule"]["eventGroups"][0]["seriousNumAffected"] = 20
        bundle = normalize_ctgov(raw, source=source(), service=self.service)
        value = next(c["normalized"] for c in bundle["claims"] if c["kind"] == "safety_counts")
        self.assertEqual(value["status"], "invalid")
        self.assertIn("affected_exceeds_at_risk", value["issues"])

    def test_duplicate_table_groups_stay_ambiguous(self):
        raw = snapshot()
        row = raw["resultsSection"]["outcomeMeasuresModule"]["outcomeMeasures"][0]
        row["groups"].append(dict(id="G1", title="Duplicate"))
        bundle = normalize_ctgov(raw, source=source(), service=self.service)
        value = next(c["normalized"] for c in bundle["claims"] if c["kind"] == "contrast")
        self.assertEqual(value["attribution_status"], "ambiguous_table_groups")

    def test_record_for_agents_and_calculations_keeps_unknown_fields(self):
        raw = dict(molecule="Альфа", therapy_lines=["1L", "relapsed/refractory"],
                   quantities=[dict(value="0,5", unit="mg", locale="ru")],
                   money=[dict(value="100", currency="RUB")],
                   extra=dict(secret_is_kept_local=True))
        with patch("socket.socket", side_effect=AssertionError("network forbidden")):
            out = normalize_record(raw, source=source(), service=self.service)
        self.assertEqual(out["raw"], raw)
        self.assertEqual(out["contexts"][0]["slots"]["molecule"]["entity_ids"], ["mol:a"])
        self.assertIn("extra", out["uninterpreted_fields"])
        self.assertEqual(len(out["claims"]), 4)

    def test_legacy_dossier_cannot_gain_admission_from_numeric_normalization(self):
        raw = dict(name="Alpha", evidence=dict(claims=[dict(id="legacy", kind="contrast", scope="regimen",
            value=dict(measure="HR", estimate="0.7"), source=dict(url="https://example.test/record",
            date="2024-01-01", locator="/table/0"))]))
        out = normalize_dossier(raw, source=source(), service=self.service)
        self.assertEqual(out["raw"], raw)
        self.assertEqual(out["claims"][0]["upstream_scope_preserved"], "regimen")
        self.assertFalse(out["claims"][0]["admission_ready"])

    def test_search_does_not_merge_unresolved_cell_products_or_split_slash(self):
        items = [dict(kind="cell", name="CD19/CD22 CAR-T", nct=nct) for nct in ("NCT00000001", "NCT00000002")]
        out = identify_items(items, self.service)
        self.assertEqual(len(out["groups"]), 2)
        self.assertEqual(out["retained_mentions"], 2)
        self.assertTrue(out["all_input_events_accounted_for"])
        self.assertEqual(out["mentions"][0]["raw"], "CD19/CD22 CAR-T")

    def test_pipeline_injection_uses_same_checked_contract(self):
        import decision_hub
        items = [dict(kind="molecule", name=name, nct="NCT00000001") for name in ("Alpha", "Альфа")]
        groups, skipped, links = decision_hub.identify(items, as_of="2024-06-01", normalizer=self.service)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["canonical_id"], "mol:a")
        self.assertEqual(groups[0]["indices"], [0, 1])
        self.assertEqual(len(links), 2)
        self.assertFalse(skipped)

    def test_jsonl_service_handles_errors_and_continues(self):
        requests = [
            {"request_id": "bad", "operation": "not-supported", "payload": {}},
            {"request_id": "good", "operation": "resolve", "payload": {"text": "unknown", "kind": "molecule"}},
        ]
        run = subprocess.run([sys.executable, "-B", "-m", "biomedical_normalization", "--jsonl"],
            input="\n".join(json.dumps(r) for r in requests) + "\n", text=True, capture_output=True,
            cwd=Path(__file__).parent, check=True)
        replies = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertFalse(replies[0]["ok"])
        self.assertTrue(replies[1]["ok"])
        self.assertIsNone(replies[1]["result"]["canonical_id"])


class ScopeTests(unittest.TestCase):
    def context(self):
        c = empty_context("synthetic")
        for kind in ("molecule", "indication", "cohort", "therapy_line", "protocol", "study_arm", "outcome"):
            c["slots"][kind] = dict(status="known", entity_ids=[kind + ":1"], source_ids=["synthetic"])
        c["source_admission_ready"] = True
        return c

    def test_complete_same_scope_does_not_prove_benefit_or_pooling(self):
        c = self.context()
        result = effect_scope_guard(c, deepcopy(c))
        self.assertTrue(result["compatible"])
        self.assertFalse(result["proves_benefit"])
        self.assertFalse(result["may_pool_populations"])

    def test_combination_and_line_prevent_effect_transfer(self):
        a = self.context()
        b = deepcopy(a)
        a["slots"]["combination"] = dict(status="known", entity_ids=["combo:1"], source_ids=["synthetic"])
        self.assertFalse(effect_scope_guard(a, b)["compatible"])
        a = self.context()
        b["slots"]["therapy_line"]["entity_ids"] = ["therapy_line:2"]
        self.assertFalse(effect_scope_guard(a, b)["compatible"])

    def test_unknown_and_missing_original_gate_prevent_effect_transfer(self):
        a = self.context()
        b = deepcopy(a)
        b["slots"]["cohort"]["status"] = "unknown"
        self.assertFalse(effect_scope_guard(a, b)["compatible"])
        a["source_admission_ready"] = False
        self.assertFalse(effect_scope_guard(a, self.context())["compatible"])

    def test_therapy_line_vs_setting(self):
        self.assertEqual(normalize_therapy_line("1L")["value"]["line_min"], 1)
        self.assertIsNone(normalize_therapy_line("adjuvant")["value"]["line_min"])
        self.assertEqual(normalize_therapy_line("relapsed/refractory")["status"], "ambiguous")


if __name__ == "__main__":
    unittest.main()
