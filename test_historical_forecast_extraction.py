"""Synthetic literal extraction checks; no historical performance claims."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

import historical_forecast as hf
import historical_forecast_extraction as x


def packet(text=None):
    p = json.loads((Path(__file__).parent / "docs/historical_forecast_sample_packet.json").read_text())
    p["evidence"] = []
    if text is not None:
        p["sources"][0]["text"] = text
        p["sources"][0]["sha256"] = hf.sha256_text(text)
    return p


PLAN = "Example Pharma plans to submit a regulatory application for AX-1 for demo disease in 2002."


class PlanExtraction(unittest.TestCase):
    def test_literal_source_plan_without_manual_labels(self):
        p = packet()
        before = deepcopy(p)
        out = x.extract(p)
        self.assertEqual(out["receipt"]["emitted"], 1)
        self.assertEqual(hf.predict(out["packet"])["corporate_prediction"]["action"], "advance")
        self.assertEqual(p, before)
        self.assertIsNone(hf.predict(out["packet"])["corporate_prediction"]["probability"])

    def test_offsets_bind_original_full_text(self):
        prefix = "SYNTHETIC document.\n\n"
        out = x.extract(packet(prefix + PLAN + "\n\nOther section."))
        e = out["packet"]["evidence"][0]
        self.assertEqual(e["quote"], {"start": len(prefix), "end": len(prefix) + len(PLAN), "text": PLAN})

    def test_wrong_actor_asset_indication_and_negation_do_not_emit(self):
        for text in (PLAN.replace("Example Pharma", "Different Pharma"), PLAN.replace("AX-1", "AX-2"),
                     PLAN.replace("demo disease", "other disease"), PLAN.replace("plans to", "does not plan to"),
                     "It is false that\n" + PLAN, PLAN[:-1] + " if the board agrees."):
            with self.subTest(text=text):
                self.assertEqual(x.extract(packet(text))["packet"]["evidence"], [])

    def test_conditional_plan_never_fabricates_condition_outcome(self):
        out = x.extract(packet(PLAN[:-1] + " if AX101 meets its primary endpoint."))
        self.assertEqual(out["receipt"]["emitted"], 1)
        result = hf.predict(out["packet"])
        self.assertIsNone(result["corporate_prediction"]["action"])
        self.assertEqual(result["clinical_evidence"], [])

    def test_future_or_tampered_source_cannot_be_extracted(self):
        for mutate in ("future", "sha", "type"):
            p = packet()
            if mutate == "future":p["sources"][0]["available_at"] = "2002-02-01"
            elif mutate == "sha":p["sources"][0]["text"] += " changed"
            else:p["sources"][0]["source_type"] = "regulator_document"
            self.assertEqual(x.extract(p)["packet"]["evidence"], [])

    def test_supplied_evidence_is_preserved(self):
        p = packet();p["evidence"] = [{"opaque": "invalid curator input must still reach validator"}]
        out = x.extract(p)
        self.assertEqual(out["packet"], p)
        self.assertEqual(out["receipt"]["status"], "existing_evidence_preserved")

    def test_conflicting_literal_plans_remain_conflict(self):
        stop = "Example Pharma plans to withdraw its regulatory application for AX-1 for demo disease in 2002."
        out = x.extract(packet(PLAN + "\n\n" + stop))
        self.assertEqual(out["receipt"]["emitted"], 2)
        result = hf.predict(out["packet"])
        self.assertIn("conflicting_company_intentions", result["corporate_prediction"]["reason_codes"])

    def test_declared_alias_and_quarter_are_source_derived(self):
        p = packet(PLAN.replace("AX-1", "AX001").replace("in 2002", "in Q2 2002"))
        p["target"]["asset_aliases"] = ["AX001"]
        out = x.extract(p)
        self.assertEqual(out["packet"]["evidence"][0]["timeframe"]["start"], "2002-04-01")

    def test_budgets_and_malformed_inputs_hold(self):
        p = packet("x" * (x.MAX_SOURCE_CHARACTERS + 1))
        self.assertEqual(x.extract(p)["receipt"]["reason"], "source_text_budget")
        for p in (None, {}, {"sources": []}, {"sources": "bad"}):
            self.assertEqual(x.extract(p)["receipt"]["status"], "held")

    def test_repeated_extraction_is_byte_stable(self):
        p = packet()
        self.assertEqual(x.extract(p), x.extract(p))

    def test_proposal_budget_cannot_hide_later_conflicting_plan(self):
        text = "\n\n".join([PLAN] * (x.MAX_PROPOSALS + 1))
        out = x.extract(packet(text))
        self.assertEqual(out["packet"]["evidence"], [])
        self.assertEqual(out["receipt"]["reason"], "proposal_budget_abstained")
        self.assertIsNone(hf.predict(out["packet"])["corporate_prediction"]["action"])


if __name__ == "__main__":
    unittest.main()
