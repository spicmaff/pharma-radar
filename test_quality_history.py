from copy import deepcopy
import json
from pathlib import Path
import unittest

from quality_history import build


class CompanyRetrospectiveTest(unittest.TestCase):
    def setUp(self):
        self.history = json.loads(Path(__file__).with_name("atlas_data.json").read_text(encoding="utf-8"))["compact"]["history"]

    def test_denominators_and_examples(self):
        before=deepcopy(self.history)
        q=build(self.history)
        self.assertEqual(self.history,before)
        self.assertEqual([q[k] for k in ("total","excluded","eligible","scored","matched","mismatched","abstained")],[11,1,10,8,7,1,2])
        self.assertEqual((q["agreement"],q["coverage"],q["matched_of_eligible"]),(.875,.8,.7))
        self.assertAlmostEqual(q["ci95"][0],.5291118,6)
        self.assertAlmostEqual(q["ci95"][1],.9775825,6)
        self.assertEqual(q["examples"]["errors"],["Elevidys"])
        self.assertCountEqual(q["examples"]["abstentions"],["Aducanumab","Obeticholic acid"])
        self.assertEqual(json.loads(json.dumps(q,allow_nan=False)),q)

    def test_same_subset_baseline(self):
        b=build(self.history)["baseline"]
        self.assertEqual((b["matched"],b["n"],b["all_matched"],b["all_n"]),(5,8,6,10))
        self.assertEqual((b["wins"],b["losses"],b["ties"],b["paired_delta"],b["exact_p_two_sided"]),(3,1,4,.25,.625))

    def test_recompute_from_endpoints_and_dates(self):
        for r in self.history["company"]:
            r.update(prediction=-10, predictions={"strict":-10}, lag=0)
        self.history["metrics"]={}
        q=build(self.history)
        self.assertEqual(q["matched"],7)
        l=q["lag"]
        self.assertEqual((l["n"],l["min_days"],l["max_days"],l["median_days"]),(10,15,1302,45.5))
        self.assertEqual((l["scored_n"],l["scored_median_days"],l["matched_n"],l["matched_median_days"]),(8,35,7,32))

    def test_exclusions(self):
        rows=self.history["company"]
        for patch in [{"date":rows[0]["cutoff"]},{"date":"1900-01-01"},{"url":rows[1]["source"]+"?x=1"},{"url":"file:///tmp/doc"},{"outcome":True},{"endpoints":[True]},{"endpoints":[]},{"date":None}]:
            with self.subTest(patch=patch):
                q=build({"company":[dict(rows[0],**patch),rows[1]]})
                self.assertEqual((q["eligible"],q["excluded"],q["total"]),(1,1,2))
        q=build({"company":[rows[0],rows[0]]})
        self.assertEqual((q["eligible"],q["excluded"]),(1,1))

    def test_no_evidence(self):
        q=build({"company":[]})
        self.assertIsNone(q["agreement"])
        self.assertIsNone(q["coverage"])
        self.assertIsNone(q["lag"]["median_days"])
        self.assertEqual(q["ci95"],[None,None])
        mixed=next(r for r in self.history["company"] if r["prediction"] is None)
        q=build({"company":[mixed]})
        self.assertIsNone(q["agreement"])
        self.assertEqual(q["coverage"],0)
        self.assertIsNone(q["baseline"]["agreement"])
        self.assertEqual(q["abstained"],1)

    def test_outcome_does_not_enter_rule(self):
        r=self.history["company"][0]
        a,b=[build({"company":[dict(r,outcome=o)]}) for o in (1,-1)]
        self.assertEqual(a["rows"][0]["prediction"],b["rows"][0]["prediction"])
        self.assertEqual((a["matched"],b["matched"]),(1,0))
        self.assertEqual((a["ci95"][1],b["ci95"][0]),(1,0))


if __name__=="__main__":
    unittest.main()
