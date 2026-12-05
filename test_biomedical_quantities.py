"""Adversarial value-normalization contract tests; no network or data store used."""
from copy import deepcopy
from decimal import Decimal
import json
import unittest

from biomedical_normalization.quantities import (
    normalize_date, normalize_dose, normalize_effect, normalize_identifier,
    normalize_money, normalize_population, normalize_quantity,
)


class Quantities(unittest.TestCase):
    def test_micrograms_decimal_comma_and_exact_mass_conversion(self):
        value = normalize_quantity("1,5 мкг", locale="ru", target_unit="mg")
        self.assertEqual((value["status"], value["value"], value["unit"]), ("normalized", "0.0015", "mg"))
        self.assertEqual(value["raw"], "1,5 мкг")
        self.assertEqual(normalize_quantity("250 µg", target_unit="mg")["value"], "0.25")
        self.assertEqual(normalize_quantity("250 μg", target_unit="ug")["value"], "250")

    def test_unit_symbols_are_case_sensitive(self):
        for symbol in ("Mg", "MG", "mG", "ML"):
            with self.subTest(symbol=symbol):
                value = normalize_quantity("5", symbol)
                self.assertEqual(value["status"], "unsupported")
                self.assertIsNone(value["unit"])
        self.assertEqual(normalize_quantity("5", "mL")["status"], "normalized")
        self.assertEqual(normalize_quantity("5", "milliliters")["unit"], "mL")

    def test_decimal_and_thousands_cannot_silently_change_magnitude(self):
        for text in ("1,000", "1.000", "12,345"):
            with self.subTest(text=text):
                out = normalize_quantity(text, "mg")
                self.assertEqual(out["status"], "ambiguous")
                self.assertIsNone(out["value"])
                self.assertEqual(len(out["alternatives"]), 2)
        self.assertEqual(normalize_quantity("1,000", "mg", locale="en")["value"], "1000")
        self.assertEqual(normalize_quantity("1,000", "mg", locale="ru")["value"], "1")
        self.assertEqual(normalize_quantity("0,003", "mg")["value"], "0.003")
        self.assertEqual(normalize_quantity(1.234, "mg")["value"], "1.234")

    def test_grouping_is_validated_and_unicode_spaces_retained(self):
        for text in ("1 234,50", "1\u00a0234,50", "1\u202f234,50", "1,234.50", "1.234,50"):
            with self.subTest(text=text):
                out = normalize_quantity(text, "mg")
                self.assertEqual((out["status"], out["value"]), ("normalized", "1234.5"))
                self.assertEqual(out["raw"], text)
        for text in ("1 23", "1,23,456", "1.23.456", "1 234 56"):
            self.assertNotEqual(normalize_quantity(text, "mg")["status"], "normalized")

    def test_unknown_zero_and_nonfinite_are_different(self):
        for raw in (None, "NR", "NE", "not reached", "не достигнуто", "нет данных"):
            out = normalize_quantity(raw, "mo")
            self.assertEqual(out["status"], "unsupported")
            self.assertIsNone(out["value"])
            self.assertEqual(out["raw"], raw)
        self.assertEqual(normalize_quantity(0, "mg")["value"], "0")
        for raw in (True, float("inf"), float("nan"), "1e309", {"x": 1}):
            self.assertEqual(normalize_quantity(raw)["status"], "invalid")

    def test_ranges_censoring_and_scientific_notation_preserve_meaning(self):
        scalar = normalize_quantity("≤ 0,01 mg", target_unit="ug")
        self.assertEqual((scalar["comparator"], scalar["value"]), ("<=", "10"))
        band = normalize_quantity("0.5–2 mg", target_unit="ug")
        self.assertEqual((band["kind"], band["lower"], band["upper"]), ("range", "500", "2000"))
        self.assertIsNone(band["value"])
        self.assertIsNone(band["lower_inclusive"])
        self.assertEqual(normalize_quantity("20–10 mg")["status"], "invalid")
        self.assertEqual(normalize_quantity("2 × 10^6 cells/kg")["value"], "2000000")
        self.assertEqual(normalize_quantity("2e-6 g", target_unit="ug")["value"], "2")

    def test_body_mass_surface_molar_and_activity_dimensions_stay_separate(self):
        for source, target in (("mg/kg", "mg"), ("mg/m2", "mg/kg"), ("mmol/L", "mg/L"),
                               ("IU", "mg"), ("U", "[IU]"), ("mg/kg", "%"), ("mg", "mL"),
                               ("{participants}", "{events}")):
            with self.subTest(source=source, target=target):
                self.assertEqual(normalize_quantity("5", source, target_unit=target)["status"], "invalid")
        self.assertEqual(normalize_quantity("5", "mg/kg", target_unit="ug/kg")["value"], "5000")
        self.assertEqual(normalize_quantity("1", "mmol/L", target_unit="umol/L")["value"], "1000")
        self.assertEqual(normalize_quantity("1000", "mIU", target_unit="[IU]")["value"], "1")

    def test_concentrations_and_fixed_duration_conversion_are_exact(self):
        self.assertEqual(normalize_quantity("5 mg/mL", target_unit="g/L")["value"], "5")
        self.assertEqual(normalize_quantity("120 ug/kg/min", target_unit="mg/kg/h")["value"], "7.2")
        self.assertEqual(normalize_quantity("120 ug/(kg.min)", target_unit="mg/h/kg")["value"], "7.2")
        self.assertEqual(normalize_quantity("1 h", target_unit="min")["value"], "60")
        out = normalize_quantity("1 mg/h", target_unit="mg/min")
        self.assertIn("rounding", out)
        self.assertEqual(out["rounding"]["value"]["denominator"], "60")
        self.assertEqual(out["rounding"]["value"]["numerator"], "1")
        self.assertGreater(len(out["value"]), 20)

    def test_calendar_duration_is_not_mean_ucum_duration(self):
        month = normalize_quantity("1 month")
        self.assertEqual((month["unit"], month["unit_semantics"]), ("mo", "calendar_unspecified"))
        self.assertEqual(normalize_quantity("1 month", target_unit="d")["status"], "invalid")
        self.assertEqual(normalize_quantity("1 year", target_unit="d")["status"], "invalid")
        self.assertEqual(normalize_quantity("1 mo", target_unit="d")["value"], "30.4375")
        self.assertEqual(normalize_quantity("1 a", target_unit="d")["value"], "365.25")

    def test_explicit_and_inline_units_must_agree(self):
        self.assertEqual(normalize_quantity("5 mg", "g")["status"], "invalid")
        self.assertEqual(normalize_quantity("5 mg", "milligrams")["status"], "normalized")
        self.assertEqual(normalize_quantity("5 mg/kg)")["status"], "unsupported")
        self.assertEqual(normalize_quantity("5 mg/mL", target_unit="not_a_unit")["status"], "unsupported")

    def test_percentage_points_are_not_relative_percent(self):
        self.assertEqual(normalize_quantity("5 %", target_unit="1")["value"], "0.05")
        self.assertEqual(normalize_quantity("5 percentage points")["dimension"], "percentage_point")
        self.assertEqual(normalize_quantity("5 percentage points", target_unit="%")["status"], "invalid")


class Doses(unittest.TestCase):
    def test_explicit_mapping_locale_disambiguates_dose_amount(self):
        raw = dict(value="1,000", unit="mg", locale="ru")
        out = normalize_dose(raw)
        self.assertEqual((out["status"], out["value"]), ("normalized", "1"))
        self.assertEqual(out["raw"], raw)

    def test_amount_does_not_infer_absolute_patient_dose(self):
        out = normalize_dose("5 mg/kg intravenously q3w")
        self.assertEqual((out["status"], out["value"], out["unit"], out["route"]), ("normalized", "5", "mg/kg", "intravenous"))
        self.assertEqual(out["frequency"]["value"], "3")
        self.assertEqual(out["frequency"]["unit"], "wk")
        self.assertIsNone(out["absolute_patient_dose"])

    def test_frequency_is_not_a_daily_total_dose(self):
        out = normalize_dose("5 mg orally twice daily")
        self.assertEqual(out["value"], "5")
        self.assertEqual(out["frequency"]["count"], "2")
        self.assertEqual(out["route"], "oral")
        self.assertIsNone(out["absolute_patient_dose"])
        self.assertEqual(normalize_dose("5 мг внутрь 2 раза в сутки")["status"], "normalized")

    def test_strength_is_not_an_administered_dose(self):
        out = normalize_dose("5 mg/5 mL")
        self.assertEqual((out["status"], out["value"], out["unit"], out["dose_kind"]), ("normalized", "1", "mg/mL", "strength"))
        self.assertEqual(out["strength"]["numerator"]["value"], "5")
        self.assertEqual(out["strength"]["denominator"]["value"], "5")
        self.assertIsNone(out["absolute_patient_dose"])
        self.assertEqual(normalize_dose("5 mg/0 mL")["status"], "invalid")
        repeating = normalize_dose("1 mg/3 mL")
        self.assertIn("strength_nonterminating_decimal_rounded_with_exact_fraction", repeating["issues"])
        self.assertEqual(repeating["strength"]["exact_concentration_before_unit_conversion"], {"numerator": "1", "denominator": "3"})

    def test_finite_strength_division_does_not_invent_rounding(self):
        # A boundary test for exact representation, not a clinically plausible dose.
        numerator = "12345678901234567890" * 5
        out = normalize_dose(numerator + " mg/5 mL")
        self.assertEqual(out["value"], str(int(numerator) // 5))
        self.assertNotIn("strength_nonterminating_decimal_rounded_with_exact_fraction", out["issues"])

    def test_negative_doses_invalid_and_regimens_abstain(self):
        for text in ("-5 mg", "-5–2 mg"):
            self.assertEqual(normalize_dose(text)["status"], "invalid")
        self.assertEqual(normalize_dose("5 mg + 10 mg")["status"], "ambiguous")
        self.assertEqual(normalize_dose("5 mg", route="unknown route")["status"], "unsupported")
        self.assertEqual(normalize_dose("5 mg", frequency="q0h")["status"], "invalid")

    def test_mapping_and_numeric_inputs_are_lossless(self):
        raw = {"value": 1.234, "unit": "mg/kg", "route": "IV", "frequency": "q12h", "unknown_property": {"a": 1}}
        before = deepcopy(raw)
        out = normalize_dose(raw)
        self.assertEqual(out["value"], "1.234")
        self.assertEqual(raw, before)
        self.assertEqual(out["raw"], raw)
        out["raw"]["unknown_property"]["a"] = 2
        self.assertEqual(raw, before)


class Effects(unittest.TestCase):
    def effect(self, **kw):
        return dict(measure="HR", estimate="0.70", ci_low="0.50", ci_high="0.98", ci_pct="95",
                    ci_sides="TWO_SIDED", endpoint="overall survival", candidate_group_id="G2", other_group_id="G1", **kw)

    def test_estimate_and_interval_do_not_infer_benefit_or_invert_group_order(self):
        raw = self.effect(group_ids_in_source_order=["G1", "G2"], effect_scope="regimen", line_of_therapy="third")
        out = normalize_effect(raw)
        self.assertEqual((out["status"], out["value"], out["measure"]), ("normalized", "0.7", "HR"))
        self.assertTrue(out["interval_valid"])
        self.assertIsNone(out["benefit"])
        self.assertEqual(out["context"]["candidate_group_id"], "G2")
        self.assertEqual(out["context"]["group_ids_in_source_order"], ["G1", "G2"])
        self.assertEqual(out["context"]["effect_scope"], "regimen")
        self.assertEqual(out["raw"], raw)

    def test_ratio_measures_cannot_be_collapsed(self):
        outputs = [normalize_effect(dict(measure=m, estimate="1.2")) for m in ("HR", "RR", "OR", "IRR")]
        self.assertEqual({o["measure"] for o in outputs}, {"HR", "RR", "OR", "IRR"})
        self.assertTrue(all(o["benefit"] is None for o in outputs))
        self.assertEqual(normalize_effect(dict(measure="OR", estimate="-1"))["status"], "invalid")
        self.assertEqual(normalize_effect(dict(measure="HR", estimate="0.7", unit="%"))["status"], "invalid")

    def test_reversed_impossible_and_zero_ratio_intervals_fail(self):
        for changes in ({"ci_low": "0.99", "ci_high": "0.50"}, {"estimate": "1.2"},
                        {"ci_low": "0"}, {"ci_pct": "100"}, {"ci_low": "0.7", "ci_high": "0.7"}):
            raw = self.effect()
            raw.update(changes)
            out = normalize_effect(raw)
            self.assertEqual(out["status"], "invalid")
            self.assertFalse(out["interval_valid"])

    def test_missing_interval_or_direction_is_not_fabricated(self):
        out = normalize_effect(dict(measure="HR", estimate="0.7"))
        self.assertFalse(out["interval_valid"])
        self.assertIsNone(out["confidence_interval"])
        self.assertIn("reference_group_unspecified", out["issues"])
        self.assertIsNone(out["benefit"])
        self.assertEqual(normalize_effect(dict(measure="mystery", estimate="0.7"))["status"], "unsupported")

    def test_fractional_confidence_and_censored_p_values(self):
        raw = self.effect()
        raw.pop("ci_pct")
        raw["confidence_level"] = "0.95"
        raw["p_value"] = "<0.001"
        out = normalize_effect(raw)
        self.assertEqual(out["confidence_interval"]["confidence_percent"], "95")
        self.assertEqual(out["p_value"]["comparator"], "<")
        self.assertEqual(out["status"], "normalized")
        raw["p_value"] = "1.2"
        self.assertEqual(normalize_effect(raw)["status"], "invalid")
        raw["p_value"] = "0.01-0.1"
        self.assertEqual(normalize_effect(raw)["status"], "ambiguous")

    def test_conflicting_synonymous_fields_are_not_silently_preferred(self):
        raw = self.effect()
        raw["paramValue"] = "1.4"
        self.assertEqual(normalize_effect(raw)["status"], "invalid")
        raw["paramValue"] = "0.700"
        self.assertEqual(normalize_effect(raw, locale="en")["status"], "normalized")

    def test_measure_reference_and_confidence_conflicts_are_invalid(self):
        for extra in ({"paramType": "OR"}, {"confidence_level": "0.90"}, {"reference_group_id": "G9"}):
            with self.subTest(extra=extra):
                raw = self.effect()
                raw.update(extra)
                self.assertEqual(normalize_effect(raw)["status"], "invalid")
        same = self.effect()
        same.update(paramType="hazard ratio", confidence_level="0.95", reference_group_id="G1")
        self.assertEqual(normalize_effect(same)["status"], "normalized")

    def test_confidence_has_percentage_or_fraction_units_only(self):
        for field, value in (("ci_pct", "95 mg"), ("confidence_level", "0.95 mg")):
            raw = self.effect()
            raw.pop("ci_pct")
            raw[field] = value
            with self.subTest(field=field):
                self.assertEqual(normalize_effect(raw)["status"], "invalid")


class Dates(unittest.TestCase):
    def test_partial_dates_keep_precision_and_leap_bounds(self):
        month = normalize_date("2024-02")
        self.assertEqual((month["value"], month["precision"], month["lower_bound"], month["upper_bound"]),
                         ("2024-02", "month", "2024-02-01", "2024-02-29"))
        year = normalize_date("2024")
        self.assertEqual((year["precision"], year["value"]), ("year", "2024"))
        self.assertEqual(normalize_date("2023-02-29")["status"], "invalid")
        self.assertEqual(normalize_date("0000")["status"], "invalid")

    def test_date_order_and_century_need_evidence(self):
        ambiguous = normalize_date("01/02/2024")
        self.assertEqual(ambiguous["status"], "ambiguous")
        self.assertEqual(ambiguous["alternatives"], ["2024-01-02", "2024-02-01"])
        self.assertEqual(normalize_date("01/02/2024", date_order="DMY")["value"], "2024-02-01")
        self.assertEqual(normalize_date("01/02/2024", date_order="MDY")["value"], "2024-01-02")
        self.assertEqual(normalize_date("13/02/2024")["value"], "2024-02-13")
        self.assertEqual(normalize_date("02/02/2024")["value"], "2024-02-02")
        self.assertEqual(normalize_date("01/02/24")["status"], "ambiguous")

    def test_russian_english_months_and_unrecognized_seasons(self):
        self.assertEqual(normalize_date("4 декабря 2026")["value"], "2026-12-04")
        self.assertEqual(normalize_date("December 4, 2026")["value"], "2026-12-04")
        self.assertEqual(normalize_date("December 2026")["precision"], "month")
        self.assertEqual(normalize_date("Spring 2026")["status"], "unsupported")

    def test_timestamp_timezone_and_fraction_are_not_discarded(self):
        out = normalize_date("2024-01-01T01:30:45.123456789+03:00")
        self.assertEqual(out["value"], "2023-12-31T22:30:45.123456789Z")
        self.assertEqual(out["fractional_digits"], 9)
        self.assertEqual(normalize_date("2024-01-01T01:30:45")["status"], "ambiguous")
        self.assertEqual(normalize_date("2024-01-01T01:30:45-00:00")["status"], "ambiguous")
        self.assertEqual(normalize_date("2024-99-99T99:99:99")["status"], "invalid")

    def test_date_interval_does_not_invent_point_date(self):
        out = normalize_date({"start": "2024-02", "end": "2024-04"})
        self.assertEqual((out["lower_bound"], out["upper_bound"]), ("2024-02-01", "2024-04-30"))
        self.assertIsNone(out["value"])
        self.assertEqual(normalize_date({"start": "2025", "end": "2024"})["status"], "invalid")
        self.assertEqual(normalize_date(None)["status"], "unsupported")


class Money(unittest.TestCase):
    def test_magnitudes_rubles_and_source_price_basis(self):
        out = normalize_money("1,5 млн ₽", locale="ru", as_of="2024-06", price_basis="per package")
        self.assertEqual((out["status"], out["value"], out["currency"]), ("normalized", "1500000", "RUB"))
        self.assertEqual(out["as_of"]["precision"], "month")
        self.assertEqual(out["price_basis"], "per package")
        self.assertIsNone(out["currency_conversion"])
        self.assertEqual(out["raw"], "1,5 млн ₽")

    def test_currency_symbols_need_disambiguation(self):
        self.assertEqual(normalize_money("$100")["status"], "ambiguous")
        self.assertIsNone(normalize_money("$100")["currency"])
        self.assertEqual(normalize_money("$100", "CAD")["currency"], "CAD")
        self.assertEqual(normalize_money("US$100")["currency"], "USD")
        self.assertEqual(normalize_money("¥100")["status"], "ambiguous")
        self.assertEqual(normalize_money("100")["status"], "ambiguous")

    def test_conflicting_markers_and_historical_currency_do_not_convert(self):
        for raw, currency in (("EUR 100", "USD"), ("EUR 100 EUR", "USD"), ("USD 100 EUR", None)):
            self.assertEqual(normalize_money(raw, currency)["status"], "invalid")
        old = normalize_money("100 RUR")
        self.assertEqual(old["currency"], "RUR")
        self.assertIn("historical_currency_not_converted", old["issues"])
        self.assertIsNone(old["currency_conversion"])

    def test_ranges_numeric_inputs_and_context_dates(self):
        out = normalize_money("100–200 EUR")
        self.assertEqual((out["lower"], out["upper"]), ("100", "200"))
        self.assertEqual(normalize_money(1.234, "USD")["value"], "1.234")
        self.assertEqual(normalize_money("100 USD", as_of="01/02/2024")["status"], "ambiguous")
        self.assertEqual(normalize_money("100 USD", as_of="2024-13-01")["status"], "invalid")


class Populations(unittest.TestCase):
    def test_counts_are_not_pooled_across_populations(self):
        raw = {"affected": 3, "at_risk": 12, "count_unit": "participants", "analysis_population": "safety",
               "cohort_id": "C1", "line_of_therapy": "third", "arm_id": "A1"}
        out = normalize_population(raw)
        self.assertEqual(out["status"], "normalized")
        self.assertEqual(out["counts"], {"affected": "3", "at_risk": "12"})
        self.assertEqual(out["context"]["line_of_therapy"], "third")
        self.assertIsNone(out["pooled_population"])
        self.assertIsNone(out["unique_patients"])
        self.assertEqual(out["raw"], raw)

    def test_events_can_exceed_people_but_affected_cannot(self):
        self.assertEqual(normalize_population({"events": 15, "participants": 10})["status"], "normalized")
        self.assertEqual(normalize_population({"affected": 15, "at_risk": 10})["status"], "invalid")
        self.assertEqual(normalize_population({"n": "1.5"})["status"], "invalid")
        self.assertEqual(normalize_population({"person_years": "1.5"})["counts"]["person_years"], "1.5")

    def test_zero_unknown_boolean_and_estimated_counts(self):
        out = normalize_population({"affected": 0, "at_risk": 0})
        self.assertEqual(out["status"], "normalized")
        self.assertIn("zero_denominator_no_rate", out["issues"])
        self.assertEqual(normalize_population({"n": None})["status"], "unsupported")
        self.assertEqual(normalize_population({"n": True})["status"], "invalid")
        self.assertEqual(normalize_population({"n": -1})["status"], "invalid")
        estimated = normalize_population({"enrollment": 120, "enrollment_type": "ESTIMATED"})
        self.assertEqual(estimated["context"]["enrollment_type"], "ESTIMATED")


class Identifiers(unittest.TestCase):
    def test_namespaced_identifiers_are_syntax_only(self):
        cases = (("chembl25", None, "chembl", "CHEMBL25"),
                 ("HGNC:11998", None, "hgnc", "11998"),
                 ("NCT00001234", None, "clinicaltrials.gov", "NCT00001234"),
                 ("2244", "pubchem.cid", "pubchem.cid", "2244"),
                 ("MONDO:0005148", None, "mondo", "0005148"),
                 ("DOID:9352", None, "doid", "9352"),
                 ("NCIt:C123", None, "ncit", "C123"),
                 ("MeSH:D009369", None, "mesh", "D009369"),
                 ("RxNorm:1049502", None, "rxnorm", "1049502"))
        for raw, namespace, expected_ns, expected_id in cases:
            with self.subTest(raw=raw):
                out = normalize_identifier(raw, namespace)
                self.assertEqual((out["status"], out["namespace"], out["value"]), ("normalized", expected_ns, expected_id))
                self.assertEqual(out["canonical"], expected_ns + ":" + expected_id)
                self.assertEqual(out["validation"], "syntax_only")
                self.assertIsNone(out["entity_kind"])

    def test_ambiguous_namespaces_never_default_to_a_terminology(self):
        self.assertEqual(normalize_identifier("2244")["status"], "ambiguous")
        self.assertEqual(normalize_identifier("C0004238")["status"], "ambiguous")
        self.assertEqual(normalize_identifier("PubChem:2244")["status"], "ambiguous")
        self.assertNotEqual(normalize_identifier("2244", "pubchem.cid")["canonical"],
                            normalize_identifier("2244", "pubchem.sid")["canonical"])
        self.assertEqual(normalize_identifier("HGNC:11998", "rxnorm")["status"], "invalid")
        self.assertEqual(normalize_identifier("HGNC:DOID:123")["status"], "invalid")

    def test_ids_retain_leading_zeros_isoforms_versions_and_hierarchy(self):
        self.assertEqual(normalize_identifier("NCT00001234")["value"], "NCT00001234")
        self.assertEqual(normalize_identifier("NCT1234")["status"], "invalid")
        isoform = normalize_identifier("P04637-2")
        self.assertEqual((isoform["value"], isoform["base_accession"], isoform["isoform"]), ("P04637-2", "P04637", "2"))
        self.assertNotEqual(isoform["canonical"], normalize_identifier("P04637")["canonical"])
        self.assertEqual(normalize_identifier("ENSG00000141510.18", "ensembl")["value"], "ENSG00000141510.18")
        for text, level in (("A", 1), ("A10", 2), ("A10B", 3), ("A10BA", 4), ("A10BA02", 5)):
            self.assertEqual(normalize_identifier(text, "atc")["hierarchy_level"], level)

    def test_doi_and_known_provider_urls_do_not_trigger_requests(self):
        self.assertEqual(normalize_identifier("https://doi.org/10.1000/ABC.Def")["value"], "10.1000/abc.def")
        self.assertEqual(normalize_identifier("https://pubmed.ncbi.nlm.nih.gov/12345678/")["canonical"], "pmid:12345678")
        self.assertEqual(normalize_identifier("https://pubchem.ncbi.nlm.nih.gov/substance/2244")["namespace"], "pubchem.sid")
        self.assertEqual(normalize_identifier("https://clinicaltrials.gov/study/NCT00001234")["namespace"], "clinicaltrials.gov")
        self.assertEqual(normalize_identifier("https://example.com/2244")["status"], "unsupported")

    def test_research_codes_require_issuer_scope_and_do_not_change_case(self):
        self.assertEqual(normalize_identifier("ABC-7")["status"], "unsupported")
        a = normalize_identifier("AbC-7", "research.sponsor_A")
        b = normalize_identifier("AbC-7", "research.sponsor_B")
        self.assertEqual(a["value"], "AbC-7")
        self.assertNotEqual(a["canonical"], b["canonical"])
        self.assertIn("identity_requires_evidence", a["issues"])

    def test_valid_syntax_is_not_a_licensed_dictionary_or_a_type_assertion(self):
        out = normalize_identifier("10000001", "meddra")
        self.assertTrue(out["requires_licensed_terminology"])
        self.assertIsNone(out["entity_kind"])
        self.assertIsNone(normalize_identifier("CHEMBL25")["entity_kind"])
        self.assertEqual(normalize_identifier(True, "rxnorm")["status"], "invalid")


class Serialization(unittest.TestCase):
    def test_all_public_outputs_are_json_serializable_for_json_inputs(self):
        cases = [normalize_quantity("1,000 mg"), normalize_quantity("1 mg/h", target_unit="mg/min"),
                 normalize_dose("5 mg/kg intravenously q3w"), normalize_effect({"measure": "HR", "estimate": "0.7"}),
                 normalize_date("2024-02"), normalize_money("1,5 млн ₽"), normalize_population({"n": None}),
                 normalize_identifier("MONDO:0005148")]
        for out in cases:
            with self.subTest(out=out):
                restored = json.loads(json.dumps(out, ensure_ascii=False, allow_nan=False))
                self.assertEqual(restored, out)


if __name__ == "__main__":
    unittest.main()
