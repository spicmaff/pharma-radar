"""Regression for combining dossier binding with quantitative-gap reconciliation.

Existing synthetic source transport fixtures; no new clinical observations.
"""
from copy import deepcopy
import socket
import sqlite3
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
import publication_evidence_runtime as publication
import science_runtime
from test_publication_evidence_runtime import admitted, card, compiled

GAP = "no_admissible_quantitative_data"


class ClinicalMergeContracts(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(socket.socket, "connect", side_effect=AssertionError("Offline test")))
        self.enterContext(patch.object(sqlite3, "connect", side_effect=AssertionError("No database")))
        science_runtime.clear_cache()

    def test_admission_refreshes_gap_and_preserves_enforced_dossier_binding(self):
        query = compiled()
        original = card(query)
        before = deepcopy(original)
        self.assertIn(GAP, original["clinical_intelligence"]["gap_codes"])
        updated = publication.attach_publications(original, admitted(query), query)
        contract = updated["clinical_intelligence"]
        self.assertNotIn(GAP, contract["gap_codes"])
        self.assertTrue(ci.validate_dossier_binding(contract, updated)["valid"])
        self.assertTrue(ci.validate_contract(contract, recompute=True)["valid"])
        self.assertEqual(original, before)
        updated_before = deepcopy(updated)
        changed = deepcopy(updated)
        changed["conditions"] = ["Changed synthetic cohort"]
        self.assertFalse(ci.validate_dossier_binding(contract, changed)["valid"])
        with self.assertRaisesRegex(ValueError, "clinical_dossier_context_changed"):
            ci._finish(deepcopy(contract), changed)
        self.assertEqual(updated, updated_before)

    def test_invalid_claim_cannot_clear_gap_in_a_bound_dossier(self):
        query = compiled()
        original = card(query)
        accepted = publication.attach_publications(original, admitted(query), query)
        invalid = deepcopy(accepted["clinical_intelligence"]["claims"][0])
        invalid["validated"] = False
        candidate = deepcopy(original["clinical_intelligence"])
        candidate["claims"] = [invalid]
        result = ci._finish(candidate, original)
        self.assertTrue(ci.validate_dossier_binding(result, original)["valid"])
        self.assertFalse(result["evidence_validation"]["valid"])
        self.assertIn(GAP, result["gap_codes"])
        self.assertFalse(result["decision_projection"]["candidate_benefit_established"])


if __name__ == "__main__":
    unittest.main()
