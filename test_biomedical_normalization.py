"""Synthetic identity and source-boundary regression tests; not clinical validation."""
from copy import deepcopy
import unittest

from biomedical_normalization.service import NormalizationService
from biomedical_normalization.contract import VERSION, validate_catalog, empty_context, validate_bundle


def catalog():
    source = dict(id="fixture", url="urn:radar:fixture", version="1", available_at="2024-01-01",
                  license="synthetic-test", status="verified", synthetic=True, scope="test_fixture_only")
    def entity(eid, kind, label, aliases=(), **attrs):
        return dict(id=eid, kind=kind, label=label, aliases=[
            dict(text=a, language="und", relation="exact", source_ids=["fixture"]) for a in aliases],
            identifiers=[], attributes=attrs, source_ids=["fixture"])
    entities = [
        entity("mol:a", "molecule", "Alpha", ["Альфа", "ALP-101"], sponsor="Issuer A"),
        entity("mol:b", "molecule", "Beta", ["Бета"]),
        entity("salt:a", "formulation", "Alpha hydrochloride", active_moiety="mol:a", salt="hydrochloride"),
        entity("combo:ab", "combination", "Alpha + Beta", components=["mol:a", "mol:b"]),
        entity("cell:one", "product", "Cell A v1", ["CD19 CAR-T"], modality="cell_therapy",
               generation="1", construct="A", donor="autologous", manufacturer="Maker"),
        entity("cell:two", "product", "Cell A v2", ["CD19 CAR-T"], modality="cell_therapy",
               generation="2", construct="B", donor="autologous", manufacturer="Maker"),
        entity("cohort:one", "cohort", "Lung cohort", protocol_id="NCT00000001", therapy_line="1",
               indication="Lung", population="ITT", cohort_id="A"),
        entity("cohort:two", "cohort", "Lung cohort", protocol_id="NCT00000001", therapy_line="2",
               indication="Lung", population="ITT", cohort_id="B"),
    ]
    entities[0]["identifiers"] = [dict(namespace="local", value="a", scope="Issuer A", status="verified")]
    return dict(schema_version=VERSION, entities=entities, sources=[source], relations=[
        dict(subject="salt:a", predicate="salt_of", object="mol:a", source_ids=["fixture"])])


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.catalog = catalog()
        self.service = NormalizationService(self.catalog, allow_synthetic=True)

    def test_exact_translated_alias_is_source_bound(self):
        result = self.service.resolve(dict(text="  АЛЬФА  ", kind="molecule"))
        self.assertEqual(result["canonical_id"], "mol:a")
        self.assertEqual(result["raw"]["text"], "  АЛЬФА  ")

    def test_fixture_sources_never_authorize_production_links(self):
        self.assertNotEqual(NormalizationService(self.catalog).resolve(
            dict(text="Alpha", kind="molecule"))["status"], "resolved")

    def test_fuzzy_search_is_not_identity(self):
        r = self.service.resolve(dict(text="Alph", kind="molecule"))
        self.assertIsNone(r["canonical_id"])
        self.assertTrue(r["candidates"])

    def test_source_time_cutoff(self):
        self.assertIsNone(self.service.resolve(dict(text="Alpha", kind="molecule"),
                                               as_of="2023-12-31")["canonical_id"])

    def test_salt_not_active_moiety(self):
        self.assertNotEqual(self.service.compare(
            dict(text="Alpha", kind="molecule"),
            dict(text="Alpha hydrochloride", kind="formulation"))["decision"], "same")

    def test_combination_never_component(self):
        self.assertIsNone(self.service.resolve(dict(text="Alpha + Beta", kind="molecule"))["canonical_id"])
        self.assertEqual(self.service.resolve(dict(text="Alpha + Beta", kind="combination",
            attributes=dict(components=["mol:a", "mol:b"])))["canonical_id"], "combo:ab")

    def test_cell_generations_remain_alternatives(self):
        r = self.service.resolve(dict(text="CD19 CAR-T", kind="product"))
        self.assertEqual(r["status"], "ambiguous")
        self.assertIsNone(r["canonical_id"])
        self.assertGreaterEqual(len(r["candidates"]), 2)

    def test_missing_qualifier_does_not_bridge_generations(self):
        left = dict(text="Cell A v1", kind="product", attributes=dict(
            modality="cell_therapy", generation="1", construct="A", donor="autologous", manufacturer="Maker"))
        right = dict(left, attributes=dict(left["attributes"], generation="2"))
        self.assertNotEqual(self.service.compare(left, right)["decision"], "same")

    def test_scoped_research_code_does_not_cross_sponsors(self):
        self.assertIsNone(self.service.resolve(dict(text="ALP-101", kind="molecule"))["canonical_id"])
        self.assertEqual(self.service.resolve(dict(text="ALP-101", kind="molecule",
            attributes=dict(sponsor="Issuer A")))["canonical_id"], "mol:a")
        self.assertIsNone(self.service.resolve(dict(text="ALP-101", kind="molecule",
            attributes=dict(sponsor="Issuer B")))["canonical_id"])

    def test_identifier_cannot_override_conflicting_name(self):
        r = self.service.resolve(dict(text="Beta", kind="molecule",
            identifiers=[dict(namespace="local", value="a", scope="Issuer A")]))
        self.assertIsNone(r["canonical_id"])
        self.assertEqual(r["status"], "conflict")

    def test_lines_and_cohorts_not_same(self):
        self.assertIsNone(self.service.resolve(dict(text="Lung cohort", kind="cohort"))["canonical_id"])

    def test_no_transitive_identity_through_graph(self):
        r = self.service.resolve(dict(text="Alpha hydrochloride", kind="molecule"))
        self.assertIsNone(r["canonical_id"])

    def test_repeat_and_reorder_are_stable(self):
        a = self.service.resolve(dict(text="Альфа", kind="molecule"))
        changed = deepcopy(self.catalog)
        changed["entities"].reverse()
        b = NormalizationService(changed, allow_synthetic=True).resolve(dict(text="Альфа", kind="molecule"))
        self.assertEqual(a["canonical_id"], b["canonical_id"])
        self.assertEqual(a, self.service.resolve(dict(text="Альфа", kind="molecule")))

    def test_duplicate_entity_id_is_rejected(self):
        c = deepcopy(self.catalog)
        c["entities"].append(deepcopy(c["entities"][0]))
        with self.assertRaises(ValueError):
            NormalizationService(c, allow_synthetic=True)

    def test_dangling_source_is_rejected(self):
        c = deepcopy(self.catalog)
        c["entities"][0]["source_ids"] = ["missing"]
        self.assertFalse(validate_catalog(c)["valid"])

    def test_different_catalog_records_are_not_proof_of_distinct_identity(self):
        c = catalog()
        duplicate = deepcopy(c["entities"][0])
        duplicate.update(id="other-source:a", label="Alpha other registry", aliases=[],
                         identifiers=[dict(namespace="local", value="other-a", scope="Registry B", status="verified")])
        c["entities"].append(duplicate)
        service = NormalizationService(c, allow_synthetic=True)
        result = service.compare(dict(text="Alpha", kind="molecule"),
                                 dict(text="Alpha other registry", kind="molecule"))
        self.assertEqual(result["decision"], "unresolved")
        self.assertIn("distinct_catalog_records_identity_not_established", result["reasons"])

    def test_distinct_catalog_structural_identity_is_supported(self):
        c = catalog()
        c["entities"][0]["attributes"]["stereochemistry"] = "R"
        c["entities"][1]["attributes"]["stereochemistry"] = "S"
        result = NormalizationService(c, allow_synthetic=True).compare(
            dict(text="Alpha", kind="molecule"), dict(text="Beta", kind="molecule"))
        self.assertEqual(result["decision"], "different")
        self.assertIn("catalog_conflicting_stereochemistry", result["reasons"])

    def test_context_has_all_requested_dimensions(self):
        context = empty_context("ctx")
        self.assertEqual(len(context["slots"]), 16)
        self.assertTrue(all(v["status"] == "unknown" for v in context["slots"].values()))


if __name__ == "__main__":
    unittest.main()
