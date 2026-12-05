"""Synthetic registry fixtures: response polarity must survive clinical projection."""
from copy import deepcopy
import unittest

import clinical_intelligence as ci
from test_clinical_intelligence import secondary_raw, from_raw


class RegistryResponseDirection(unittest.TestCase):
    @staticmethod
    def projected(title, category=None):
        raw = secondary_raw()
        endpoint = raw["resultsSection"]["outcomeMeasuresModule"]["outcomeMeasures"][-1]
        endpoint["title"] = title
        if category is not None:
            endpoint["classes"][0]["categories"][0]["title"] = category
        card, study = from_raw(raw)
        before = deepcopy((card, study))
        contract = ci.analyze(card, {study["nct"]: study})
        claims = [c for c in contract["claims"] if c["value"].get("endpoint") == title]
        ids = {c["id"] for c in claims}
        calculations = [c for c in contract["calculations"] if ids.intersection(c["input_claim_ids"])]
        return card, study, before, contract, claims, calculations

    def test_explicit_positive_response_counts_remain_calculable(self):
        for title in (
            "Objective Response Rate",
            "Number of Responders",
            "Number of Participants With Confirmed Complete Response",
            "Number of Participants With Pathologic Complete Response",
            "Number of Participants With Pathological Complete Response",
            "Objective Responses",
            "Number of Participants With Complete Responses",
            "Number of Participants With Pathologic Complete Responses",
        ):
            with self.subTest(title=title):
                _, _, _, contract, claims, calculations = self.projected(title)
                self.assertEqual(len(claims), 2)
                self.assertTrue(all(c["kind"] == "endpoint_proportion" for c in claims))
                self.assertTrue(all(c["value"]["event_type"] == "benefit" for c in claims))
                self.assertEqual(sum(c["operation"] == "binary_single" and c["status"] == "calculated"
                                     for c in calculations), 2)
                self.assertTrue(ci.validate_contract(contract, recompute=True)["valid"])

    def test_negative_or_ambiguous_titles_do_not_gain_positive_direction(self):
        for title in (
            "Number of Nonresponders",
            "Number of Non-Responders",
            "Number of Non Responders",
            "Number of Non\u2011Responders",
            "Number of Participants With No Complete Response",
            "Number of Participants With Incomplete Response",
            "Number of Participants With Loss of Complete Response",
            "Number of Participants With Pathologic Non-Response",
            "Number of Participants Who Failed to Achieve Objective Response",
            "Number of Participants Without Objective Response",
            "Number of Participants With Complete Response Failure",
            "Number of Participants With Objective Response Not Maintained",
            "Number of Participants Who Fail to Achieve Objective Response",
            "Number of Participants Unable to Achieve Objective Response",
            "Number of Participants Who Never Achieved Complete Response",
            "Number of Participants Lacking Complete Response",
            "Number of Participants Losing Complete Response",
        ):
            with self.subTest(title=title):
                _, _, _, contract, claims, calculations = self.projected(title)
                self.assertEqual(len(claims), 2)
                self.assertTrue(all(c["kind"] == "published_endpoint" for c in claims))
                self.assertTrue(all(c["value"].get("event_type") is None for c in claims))
                self.assertFalse(calculations)
                self.assertTrue(ci.validate_contract(contract, recompute=True)["valid"])

    def test_positive_category_does_not_override_conflicting_title(self):
        for category in ("Responders", "Complete Response"):
            with self.subTest(category=category):
                _, _, _, _, claims, calculations = self.projected(
                    "Number of Participants With No Complete Response", category)
                self.assertTrue(all(c["kind"] == "published_endpoint" for c in claims))
                self.assertFalse(calculations)

    def test_negative_count_is_preserved_without_inversion_or_source_loss(self):
        card, study, before, contract, claims, calculations = self.projected("Number of Nonresponders")
        self.assertEqual((card, study), before)
        self.assertEqual({c["value"]["numeric_value"] for c in claims}, {12.0, 4.0})
        self.assertTrue(all(c["value"]["unit"] == "Participants" for c in claims))
        self.assertTrue(all(c["source"]["locator"].endswith("measurements[0]") or
                            c["source"]["locator"].endswith("measurements[1]") for c in claims))
        self.assertFalse(calculations)
        self.assertTrue(ci.validate_contract(contract, recompute=True)["valid"])

    def test_unknown_title_is_retained_and_never_treated_as_response(self):
        _, _, _, _, claims, calculations = self.projected("Number of Participants With an Unclassified Finding")
        self.assertEqual(len(claims), 2)
        self.assertTrue(all(c["kind"] == "published_endpoint" for c in claims))
        self.assertFalse(calculations)


if __name__ == "__main__":
    unittest.main()
