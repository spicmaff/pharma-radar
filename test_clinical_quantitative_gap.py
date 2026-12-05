"""Synthetic transport fixtures: source admission reconciles one derived gap.

No clinical effect, score, gold answer or independent validation is invented.
"""
from copy import deepcopy
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
import clinical_intelligence_report
import publication_evidence_runtime as publication
from quality_check import digest
from test_publication_evidence_runtime import admitted, card, compiled, xml


GAP = "no_admissible_quantitative_data"


class QuantitativeGapReconciliation(unittest.TestCase):
    def setUp(self):
        network = patch.object(socket.socket, "connect", side_effect=AssertionError("Offline regression"))
        self.network = network.start()
        self.addCleanup(network.stop)

    def assert_gap(self, contract, present):
        self.assertEqual(GAP in contract["gap_codes"], present)
        self.assertEqual(any(g["code"] == GAP for g in contract["gaps"]), present)

    def test_primary_admission_removes_only_stale_absence_without_establishing_benefit(self):
        c = compiled()
        original = card(c)
        ci._gap(original["clinical_intelligence"], "normalized_study_snapshot_required")
        original["clinical_intelligence"] = ci._finish(original["clinical_intelligence"], original)
        before = deepcopy(original)
        attached = publication.attach_publications(original, admitted(c), c)
        contract = attached["clinical_intelligence"]
        self.assertEqual(original, before)
        self.assert_gap(before["clinical_intelligence"], True)
        self.assert_gap(contract, False)
        self.assertEqual([g for g in before["clinical_intelligence"]["gaps"] if g["code"] != GAP], contract["gaps"])
        self.assertTrue(publication.verify_attached(attached)["valid"])
        self.assertTrue(ci.validate_contract(contract, recompute=True)["valid"])
        self.assertEqual((len(contract["claims"]), len(contract["calculations"])), (1, 1))
        self.assertEqual(contract["claims"][0]["value"]["orientation"], "not_verified")
        self.assertFalse(contract["decision_projection"]["candidate_benefit_established"])
        self.assertFalse(contract["decision_projection"]["implementation_allowed"])
        self.assertFalse(contract["decision_projection"]["changes_strategy_scores"])
        self.assertFalse(contract["criterion_research"]["scores_generated"])
        self.assertNotIn(ci.GAP_TEXT[GAP], clinical_intelligence_report.render(contract))

    def test_no_primary_admission_keeps_absence_and_original_card(self):
        c = compiled()
        original = card(c)
        before = deepcopy(original)
        for body in (xml(pubtype="Review"), xml(year="2013"),
                     xml(extra='<CommentsCorrectionsList><CommentsCorrections RefType="RetractionIn"/></CommentsCorrectionsList>')):
            evidence = admitted(c, body)
            self.assertEqual(evidence["accepted"], [])
            attached = publication.attach_publications(original, evidence, c)
            self.assertEqual(attached, before)
            self.assert_gap(attached["clinical_intelligence"], True)
        self.assertEqual(original, before)

    def test_primary_article_without_admitted_numeric_claim_keeps_absence(self):
        c = compiled()
        evidence = admitted(c, xml(results="No numerical results were reported."))
        self.assertEqual(len(evidence["accepted"]), 1)
        self.assertEqual(evidence["accepted"][0]["observations"], [])
        attached = publication.attach_publications(card(c), evidence, c)
        self.assert_gap(attached["clinical_intelligence"], True)
        self.assertEqual(attached["clinical_intelligence"]["claims"], [])
        self.assertEqual(attached["clinical_intelligence"]["calculations"], [])

    def test_invalid_claim_cannot_clear_absence_even_with_nonempty_list(self):
        c = compiled()
        accepted = publication.attach_publications(card(c), admitted(c), c)
        claim = accepted["clinical_intelligence"]["claims"][0]
        for kind in ("unvalidated", "identity", "future_source", "missing_population"):
            with self.subTest(kind=kind):
                contract = deepcopy(card(c)["clinical_intelligence"])
                invalid = deepcopy(claim)
                if kind == "unvalidated":
                    invalid["validated"] = False
                elif kind == "identity":
                    invalid["id"] = "0" * 64
                elif kind == "future_source":
                    invalid["source"]["date"] = "2013-01-01"
                    invalid["source"]["version"] = "2013-01-01"
                    invalid["source"]["public_by"] = "2013-01-01"
                else:
                    invalid["population"] = []
                if kind != "identity":
                    invalid["id"] = digest([contract["asset"], {k: v for k, v in invalid.items() if k != "id"}])
                contract["claims"] = [invalid]
                result = ci._finish(contract)
                self.assertFalse(result["evidence_validation"]["valid"])
                self.assert_gap(result, True)
                self.assertFalse(result["decision_projection"]["candidate_benefit_established"])

    def test_repeat_attachment_does_not_duplicate_claims_calculations_or_reopen_absence(self):
        c = compiled()
        evidence = admitted(c)
        first = publication.attach_publications(card(c), evidence, c)
        second = publication.attach_publications(first, evidence, c)
        self.assert_gap(second["clinical_intelligence"], False)
        self.assertEqual(first["clinical_intelligence"], second["clinical_intelligence"])
        self.assertEqual(second["publication_evidence"]["receipt"]["new_claims"], 0)
        self.assertEqual(second["publication_evidence"]["receipt"]["new_calculations"], 0)
        self.assertTrue(publication.verify_attached(second)["valid"])

    def test_historical_read_is_immutable_and_explicit_rebuild_changes_only_copy(self):
        c = compiled()
        evidence = admitted(c)
        legacy = publication.attach_publications(card(c), evidence, c)
        ci._gap(legacy["clinical_intelligence"], GAP)
        legacy["clinical_intelligence"]["contract_hash"] = digest(ci._content(legacy["clinical_intelligence"]))
        raw = json.dumps(legacy, ensure_ascii=False, sort_keys=True).encode()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "historical.json"
            path.write_bytes(raw)
            loaded = json.loads(path.read_bytes())
            before = deepcopy(loaded)
            self.assertTrue(publication.verify_attached(loaded)["valid"])
            self.assertTrue(ci.validate_contract(loaded["clinical_intelligence"])["valid"])
            self.assertEqual(loaded, before)
            rebuilt = publication.attach_publications(loaded, evidence, c)
            self.assert_gap(rebuilt["clinical_intelligence"], False)
            self.assert_gap(loaded["clinical_intelligence"], True)
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(loaded, before)
        self.assertEqual(self.network.call_count, 0)


if __name__ == "__main__":
    unittest.main()
