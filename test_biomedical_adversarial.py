"""Independent adversarial regressions. All entities and observations are synthetic.

Assertions specify no-loss and no-false-link boundaries; these fixtures are not
clinical evidence or a performance benchmark. No live database or API is used.
"""
from copy import deepcopy
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from biomedical_normalization.contract import VERSION, empty_context, validate_catalog, validate_bundle
from biomedical_normalization.service import NormalizationService
from biomedical_normalization.adapters import normalize_ctgov, normalize_record
from biomedical_normalization.contexts import effect_scope_guard
from biomedical_normalization.search_bridge import identify_items
from biomedical_normalization.__main__ import dispatch
from biomedical_normalization.quantities import normalize_dose, normalize_effect, normalize_quantity


def source(sid="vocabulary", **changes):
    out = dict(id=sid, url="urn:synthetic:" + sid, version="test-1", available_at="2020-01-01",
               license="synthetic-test-fixture", status="verified", synthetic=True, scope="test_fixture_only")
    out.update(changes)
    return out


def entity(eid, label, kind="molecule", *, attributes=None, identifiers=None, aliases=None):
    return dict(id=eid, label=label, kind=kind, source_ids=["vocabulary"], attributes=attributes or {},
                identifiers=identifiers or [], aliases=aliases or [])


def catalog(entities=(), *, sources=None, relations=None):
    return dict(schema_version=VERSION, entities=list(entities), sources=sources or [source()], relations=relations or [])


def service(entities=(), *, sources=None, relations=None):
    return NormalizationService(catalog(entities, sources=sources, relations=relations), allow_synthetic=True)


def identifier(namespace="rxnorm", value="123456", **changes):
    out = dict(namespace=namespace, value=value, status="verified", source_ids=["vocabulary"])
    out.update(changes)
    return out


def context(cid="c", intervention_kind="product", intervention_ids=("p",)):
    out = empty_context(cid)
    for kind in ("indication", "cohort", "therapy_line", "protocol", "study_arm", "outcome"):
        out["slots"][kind] = dict(status="known", entity_ids=[kind + ":1"], source_ids=["vocabulary"])
    out["slots"][intervention_kind] = dict(status="known", entity_ids=list(intervention_ids), source_ids=["vocabulary"])
    out["source_admission_ready"] = True  # Explicit fixture assertion, never real evidence.
    return out


def ctgov():
    return {
        "protocolSection": {
            "identificationModule": {"nctId": "NCT00001234"},
            "conditionsModule": {"conditions": ["Synthetic condition"]},
            "armsInterventionsModule": {
                "interventions": [{"type": "DRUG", "name": "Drug A", "otherNames": ["Research A"]},
                                  {"type": "DRUG", "name": "Drug B"}],
                "armGroups": [{"label": "Arm A", "type": "EXPERIMENTAL", "interventionNames": ["Drug: Drug A"]},
                              {"label": "Arm B", "type": "ACTIVE_COMPARATOR", "interventionNames": ["Drug: Drug B"]}],
            },
        },
        "resultsSection": {"outcomeMeasuresModule": {"outcomeMeasures": [{
            "type": "PRIMARY", "title": "Synthetic time outcome", "timeFrame": "12 months", "unitOfMeasure": "months",
            "groups": [{"id": "A", "title": "Arm A"}, {"id": "B", "title": "Arm B"}],
            "analyses": [{"groupIds": ["A", "B"], "paramType": "Hazard Ratio", "paramValue": "0.7",
                          "ciLowerLimit": "0.5", "ciUpperLimit": "0.9", "ciPctValue": "95", "ciNumSides": "TWO_SIDED"}],
        }]}},
        "unrecognized_provider_field": {"precise_value": "not silently discarded"},
    }


def trial_bundle(raw):
    return normalize_ctgov(raw, source=source("trial-snapshot"), service=service())


class EffectContextAudit(unittest.TestCase):
    def test_equal_complete_synthetic_scope_is_compatible_without_claiming_benefit(self):
        out = effect_scope_guard(context(), context("requested"))
        self.assertTrue(out["compatible"])
        self.assertFalse(out["proves_benefit"])
        self.assertFalse(out["may_pool_populations"])

    def test_same_product_cannot_hide_a_different_formulation(self):
        observed, requested = context(), context("requested")
        observed["slots"]["formulation"] = dict(status="known", entity_ids=["tablet-5-mg"], source_ids=[])
        requested["slots"]["formulation"] = dict(status="known", entity_ids=["injection-10-mg"], source_ids=[])
        self.assertFalse(effect_scope_guard(observed, requested)["effect_transfer_allowed"])

    def test_ambiguous_combination_is_not_monotherapy_even_with_known_product(self):
        observed, requested = context(), context("requested")
        requested["slots"]["combination"] = dict(status="ambiguous", entity_ids=["possible-combo"], source_ids=[])
        self.assertFalse(effect_scope_guard(observed, requested)["effect_transfer_allowed"])

    def test_same_combination_does_not_override_contradictory_known_components(self):
        observed, requested = context(intervention_kind="combination"), context("requested", intervention_kind="combination")
        observed["slots"]["molecule"] = dict(status="known", entity_ids=["m1", "m2"], source_ids=[])
        requested["slots"]["molecule"] = dict(status="known", entity_ids=["m1", "m3"], source_ids=[])
        self.assertFalse(effect_scope_guard(observed, requested)["effect_transfer_allowed"])

    def test_required_argument_cannot_weaken_core_clinical_scope(self):
        observed, requested = context(), context("requested")
        requested["slots"]["cohort"]["entity_ids"] = ["cohort:other"]
        self.assertFalse(effect_scope_guard(observed, requested, required=("protocol",))["effect_transfer_allowed"])

    def test_molecule_and_combination_effects_stay_separate(self):
        self.assertFalse(effect_scope_guard(context(intervention_kind="molecule"),
                                          context("requested", intervention_kind="combination"))["effect_transfer_allowed"])


class IdentityAudit(unittest.TestCase):
    def test_verified_combination_identifier_cannot_override_conflicting_schedule(self):
        row = entity("r", "Regimen X", "combination", attributes={"components": ["m1", "m2"], "schedule": ["day1", "day8"]},
                     identifiers=[identifier()])
        result = service([row]).resolve(dict(text="Regimen X", kind="combination", identifiers=[identifier()],
            attributes={"components": ["m1", "m2"], "schedule": ["day1", "day15"]}), as_of="2024-01-01")
        self.assertIsNone(result["canonical_id"])

    def test_verified_combination_identifier_cannot_override_conflicting_ratio(self):
        row = entity("r", "Regimen X", "combination", attributes={"components": ["m1", "m2"], "ratio": {"m1": 1, "m2": 1}},
                     identifiers=[identifier()])
        result = service([row]).resolve(dict(text="Regimen X", kind="combination", identifiers=[identifier()],
            attributes={"components": ["m1", "m2"], "ratio": {"m1": 2, "m2": 1}}), as_of="2024-01-01")
        self.assertIsNone(result["canonical_id"])

    def test_pubchem_without_cid_or_sid_namespace_does_not_default_to_compound(self):
        row = entity("m", "Molecule X", identifiers=[identifier("pubchem.cid", "2244")])
        result = service([row]).resolve(dict(text="Molecule X", kind="molecule",
                                             identifiers=[dict(namespace="pubchem", value="2244")]))
        self.assertIsNone(result["canonical_id"])

    def test_known_name_and_different_known_id_conflict(self):
        svc = service([entity("a", "Molecule A", identifiers=[identifier(value="100")]),
                       entity("b", "Molecule B", identifiers=[identifier(value="200")])])
        out = svc.resolve(dict(text="Molecule A", kind="molecule", identifiers=[identifier(value="200")]))
        self.assertEqual(out["status"], "conflict")
        self.assertIsNone(out["canonical_id"])

    def test_salt_graph_relation_does_not_assert_same_identity(self):
        svc = service([entity("base", "Base X"), entity("salt", "X hydrochloride", attributes={"salt": "hydrochloride"})],
                      relations=[dict(subject="salt", predicate="salt_of", object="base", source_ids=["vocabulary"])])
        out = svc.compare(dict(text="Base X", kind="molecule"), dict(text="X hydrochloride", kind="molecule"))
        self.assertNotEqual(out["decision"], "same")
        self.assertFalse(out["effect_transfer_allowed"])

    def test_withdrawn_unknown_and_imprecise_future_sources_cannot_authorize_links(self):
        for changes in ({"status": "withdrawn"}, {"available_at": None}, {"available_at": "2024"}):
            svc = service([entity("a", "Molecule A")], sources=[source(**changes)])
            with self.subTest(changes=changes):
                self.assertIsNone(svc.resolve(dict(text="Molecule A", kind="molecule"), as_of="2024-06-01")["canonical_id"])

    def test_synthetic_catalog_is_not_evidence_in_default_production_mode(self):
        svc = NormalizationService(catalog([entity("a", "Molecule A")]))
        self.assertIsNone(svc.resolve(dict(text="Molecule A", kind="molecule"))["canonical_id"])


class AdapterAudit(unittest.TestCase):
    def test_raw_unknown_fields_duplicate_interventions_and_locators_are_preserved(self):
        raw = ctgov()
        raw["protocolSection"]["armsInterventionsModule"]["interventions"].append(
            {"type": "DRUG", "name": "Drug A", "otherNames": ["Distinct row alias"]})
        before = deepcopy(raw)
        out = trial_bundle(raw)
        self.assertEqual(out["raw"], before)
        self.assertEqual(raw, before)
        self.assertEqual(out["coverage"]["intervention_occurrences"], 3)
        product_occurrences = [e for e in out["entities"] if e["kind"] == "product" and e["label"] == "Drug A"]
        self.assertEqual(len(product_occurrences), 2)
        self.assertNotEqual(product_occurrences[0]["id"], product_occurrences[1]["id"])
        self.assertFalse(any(c["admission_ready"] for c in out["claims"]))

    def test_string_group_ids_are_not_treated_as_two_one_letter_groups(self):
        raw = ctgov()
        raw["resultsSection"]["outcomeMeasuresModule"]["outcomeMeasures"][0]["analyses"][0]["groupIds"] = "AB"
        out = trial_bundle(raw)
        contrast = next(c for c in out["claims"] if c["kind"] == "contrast")
        ctx = next(c for c in out["contexts"] if c["id"] == contrast["context_id"])
        self.assertNotEqual(ctx["slots"]["study_arm"]["status"], "known")
        self.assertEqual(out["raw"], raw)

    def test_null_result_group_id_is_not_a_valid_bound_group(self):
        raw = ctgov()
        row = raw["resultsSection"]["outcomeMeasuresModule"]["outcomeMeasures"][0]
        row["groups"][0]["id"] = None
        row["analyses"][0]["groupIds"] = [None, "B"]
        out = trial_bundle(raw)
        contrast = next(c for c in out["claims"] if c["kind"] == "contrast")
        ctx = next(c for c in out["contexts"] if c["id"] == contrast["context_id"])
        self.assertNotEqual(ctx["slots"]["study_arm"]["status"], "known")

    def test_duplicate_result_ids_remain_ambiguous_and_retained(self):
        raw = ctgov()
        row = raw["resultsSection"]["outcomeMeasuresModule"]["outcomeMeasures"][0]
        row["groups"][1]["id"] = "A"
        out = trial_bundle(raw)
        contrast = next(c for c in out["claims"] if c["kind"] == "contrast")
        ctx = next(c for c in out["contexts"] if c["id"] == contrast["context_id"])
        self.assertNotEqual(ctx["slots"]["study_arm"]["status"], "known")
        self.assertEqual(len(out["raw"]["resultsSection"]["outcomeMeasuresModule"]["outcomeMeasures"][0]["groups"]), 2)

    def test_duplicate_safety_group_ids_are_explicitly_flagged(self):
        raw = ctgov()
        raw["resultsSection"]["adverseEventsModule"] = {"eventGroups": [
            {"id": "S", "title": "Arm A", "seriousNumAffected": 1, "seriousNumAtRisk": 10},
            {"id": "S", "title": "Arm B", "seriousNumAffected": 2, "seriousNumAtRisk": 10},
        ]}
        out = trial_bundle(raw)
        safety_contexts = {c["context_id"] for c in out["claims"] if c["kind"] == "safety_counts"}
        ambiguous = any(c["slots"]["study_arm"]["status"] != "known" for c in out["contexts"] if c["id"] in safety_contexts)
        diagnostics = any("duplicate" in d.get("code", "") for d in out["diagnostics"])
        self.assertTrue(ambiguous or diagnostics)

    def test_money_adapter_preserves_amount_date_and_price_basis(self):
        raw = {"money": [{"amount": 100, "currency": "USD", "as_of": "2024-06", "price_basis": "per package"}]}
        out = normalize_record(raw, source=source("record"), service=service())
        value = next(c["normalized"] for c in out["claims"] if c["kind"] == "money")
        self.assertEqual(value["status"], "normalized")
        self.assertEqual(value["value"], "100")
        self.assertEqual(value["as_of"]["value"], "2024-06")
        self.assertEqual(value["price_basis"], "per package")

    def test_request_cutoff_reaches_record_resolver(self):
        svc = service([entity("a", "Molecule A")], sources=[source(available_at="2025-01-01")])
        request = dict(operation="record", as_of="2024-01-01", payload={"molecule": "Molecule A"},
                       source=source("record", available_at="2026-01-01"))
        out = dispatch(request, svc)
        resolution = next(m["resolution"] for m in out["mentions"] if m["kind"] == "molecule")
        self.assertIsNone(resolution["canonical_id"])


class SearchAndValidationAudit(unittest.TestCase):
    def test_distinct_explicit_isotopes_do_not_coalesce_under_an_underqualified_catalog_id(self):
        svc = service([entity("m", "Molecule X")])
        items = [dict(name="Molecule X", kind="molecule", identity_attributes={"isotope": isotope}) for isotope in ("12C", "13C")]
        out = identify_items(items, svc, as_of="2024-01-01")
        self.assertEqual(len(out["groups"]), 2)

    def test_search_projection_retains_uninterpreted_source_fields(self):
        raw = [dict(name="Molecule X", kind="molecule", source_snapshot_sha256="b" * 64,
                    source_conditions=["source-native unclassified condition"],
                    auxiliary_source_data={"sentinel": "retain-this-input-value"})]
        out = identify_items(raw, service([entity("m", "Molecule X")]))
        self.assertIn("retain-this-input-value", json.dumps(out, ensure_ascii=False))
        self.assertIn("source-native unclassified condition", json.dumps(out, ensure_ascii=False))

    def test_malformed_one_search_mention_does_not_erase_other_records(self):
        raw = [dict(name="Molecule X", kind="molecule"),
               dict(kind="molecule", interventions=[{"text": 123}])]
        out = identify_items(raw, service([entity("m", "Molecule X")]))
        self.assertTrue(out["all_input_events_accounted_for"])
        self.assertTrue(any(g["canonical_id"] == "m" for g in out["groups"]))
        self.assertTrue(any(s["index"] == 1 for s in out["skipped"]))

    def test_catalog_validator_rejects_malformed_source_and_identifier_refs(self):
        malformed = catalog([entity("m", "Molecule X")])
        malformed["sources"][0]["url"] = {"not": "a URL string"}
        self.assertFalse(validate_catalog(malformed)["valid"])
        malformed = catalog([entity("m", "Molecule X", identifiers=[identifier(source_ids="vocabulary")])])
        self.assertFalse(validate_catalog(malformed)["valid"])

    def test_bundle_validator_returns_diagnostics_for_malformed_json_shapes(self):
        for raw in ([], None, {"schema_version": VERSION, "entities": None, "sources": [], "relations": []},
                    dict(catalog(), claims=["not an object"]),
                    dict(catalog(), contexts=[dict(id="c", slots=None)])):
            with self.subTest(raw=raw):
                result = validate_bundle(raw)
                self.assertFalse(result["valid"])
                self.assertTrue(result["issues"])

    def test_offline_resolution_and_adapters_do_not_open_network_connections(self):
        with patch("socket.create_connection", side_effect=AssertionError("network forbidden")) as connect:
            with patch("urllib.request.urlopen", side_effect=AssertionError("network forbidden")) as urlopen:
                svc = service([entity("m", "Molecule X")])
                svc.resolve(dict(text="Molecule X", kind="molecule"))
                svc.expand_query(dict(text="Molecule X", kind="molecule"))
                normalize_record({"molecule": "Molecule X"}, source=source("record"), service=svc)
                trial_bundle(ctgov())
                connect.assert_not_called()
                urlopen.assert_not_called()


class JsonlBoundaryAudit(unittest.TestCase):
    def run_jsonl(self, lines):
        return subprocess.run([sys.executable, "-m", "biomedical_normalization", "--jsonl"],
                              input="\n".join(lines) + "\n", text=True, capture_output=True, timeout=15,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))

    def test_wrong_json_shape_does_not_terminate_following_valid_request(self):
        run = self.run_jsonl(["[]", json.dumps(dict(operation="schema", request_id="following"))])
        self.assertEqual(run.returncode, 0, run.stderr)
        rows = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertFalse(rows[0]["ok"])
        self.assertTrue(rows[1]["ok"])
        self.assertEqual(rows[1]["request_id"], "following")

    def test_duplicate_json_keys_are_rejected_instead_of_silently_overwritten(self):
        run = self.run_jsonl(['{"operation":"schema","request_id":"first","request_id":"second"}'])
        self.assertEqual(run.returncode, 0, run.stderr)
        rows = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["ok"])


class QuantityBoundaryAudit(unittest.TestCase):
    def test_mapping_locale_reaches_dose_parser_and_mass_does_not_become_volume(self):
        out = normalize_dose(dict(value="1,000", unit="mg", locale="ru"))
        self.assertEqual((out["status"], out["value"]), ("normalized", "1"))
        self.assertEqual(normalize_quantity("5 mg", target_unit="mL")["status"], "invalid")

    def test_conflicting_measure_or_confidence_definitions_cannot_be_chosen_silently(self):
        measure = normalize_effect(dict(measure="HR", paramType="OR", estimate="0.7"))
        self.assertEqual(measure["status"], "invalid")
        interval = normalize_effect(dict(measure="HR", estimate="0.7", ci_low="0.5", ci_high="0.9",
                                         ci_pct="95", confidence_level="0.90"))
        self.assertEqual(interval["status"], "invalid")


if __name__ == "__main__":
    unittest.main()
