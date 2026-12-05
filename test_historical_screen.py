import json
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
import historical_screen as h


class HistoricalScreen(unittest.TestCase):
    def setUp(self):
        self.x = json.loads((h.ROOT/"historical_inputs.json").read_text(encoding="utf8"))
        self.y = json.loads((h.ROOT/"historical_labels.json").read_text(encoding="utf8"))

    def row(self, group="company"):
        return h._compare(h._prepare(self.x), self.y)[group]["rows"][0]

    def test_expected_counts(self):
        result = h.run()
        for group, expected in [
            ("company", [(10,8,7),(10,10,8),(10,10,6)]),
            ("committee", [(6,4,4),(6,6,4),(6,6,4)])]:
            for name, exp in zip(h.RULES, expected):
                m = result["groups"][group]["metrics"][name]
                self.assertEqual((m["eligible"], m["scored"], m["matched"]), exp)
                self.assertEqual(m["tp"] + m["tn"], m["matched"])
                self.assertEqual(m["fp"] + m["fn"], m["mismatched"])
                self.assertEqual(m["scored"] + m["abstained"], m["eligible"])
                self.assertEqual(m["eligible"] + m["excluded"], result["n"])

    def test_missing_or_malformed_endpoint_is_not_negative(self):
        for bad in ([],None,[0,None],[False],[1.0],[2],["1"]):
            self.x[0]["endpoints"] = bad
            self.assertEqual(self.row()["status"], "excluded")
            self.assertTrue(all(x is None for x in self.row()["predictions"].values()))

    def test_conflicting_reports(self):
        self.assertIsNone(h.predict([0,1])["strict"])
        self.assertEqual(h.predict([0,1])["any_positive"], 1)
        self.assertEqual(h.predict([0,0])["strict"], -1)

    def test_unknown_date(self):
        for value in ("2022","2022-11-31",None):
            self.x[0]["cutoff"] = value
            self.assertIn("missing_input_date", self.row()["reason"])

    def test_input_after_cutoff(self):
        self.x[0]["source"]["date"] = "2022-11-30"
        self.assertIn("input_after_cutoff",self.row()["reason"])

    def test_unknown_label_date(self):
        del self.y["company"]["LEC"]["date"]
        self.assertIn("missing_label_date",self.row()["reason"])

    def test_same_document_different_query(self):
        self.y["company"]["LEC"]["url"] = self.x[0]["source"]["url"] + "?v=1#page=1"
        self.assertIn("source_overlap", self.row()["reason"])

    def test_unknown_source_is_excluded(self):
        self.y["company"]["LEC"]["url"] = ""
        self.assertIn("missing_label_source",self.row()["reason"])

    def test_same_day_and_earlier_label(self):
        for d in ("2022-11-29","2021-11-29"):
            self.y["company"]["LEC"]["date"] = d
            self.assertIn("label_not_later",self.row()["reason"])

    def test_no_absolute_majority(self):
        self.y["committee"]["LEC"].update(yes=2,no=1,other=1)
        self.assertIsNone(self.row("committee")["outcome"])
        self.assertEqual(self.row("committee")["status"],"excluded")

    def test_missing_labels(self):
        self.y["committee"] = {}
        m = h._compare(h._prepare(self.x),self.y)["committee"]["metrics"]["strict"]
        self.assertIsNone(m["agreement"])
        self.assertIsNone(m["coverage"])
        self.assertEqual(m["eligible"],0)

    def test_no_answer_key(self):
        self.x[0]["terminal"] = "x"
        with self.assertRaises(ValueError):
            h._prepare(self.x)

    def test_no_duplicate_cases(self):
        with self.assertRaises(ValueError):
            h._prepare(self.x + [self.x[0]])
        with self.assertRaises(ValueError):
            h._unique([("a",1),("a",2)])

    def test_orphan_label(self):
        self.y["company"]["unknown"] = {}
        with self.assertRaises(ValueError):
            self.row()

    def test_replay_and_label_mutation(self):
        result = h.run()
        self.assertEqual(result,h.run())
        with TemporaryDirectory(dir=h.ROOT) as tmp:
            self.y["company"]["LEC"]["outcome"] = -1
            for name, data in [("inputs",self.x),("labels",self.y)]:
                (Path(tmp)/("historical_"+name+".json")).write_text(json.dumps(data),encoding="utf8")
            mutated = h.run(tmp)
        key = "predictions_before_labels"
        self.assertEqual(result["sha256"][key],mutated["sha256"][key])
        self.assertNotEqual(result["groups"]["company"]["metrics"],mutated["groups"]["company"]["metrics"])

    def test_scope_and_negative_cases(self):
        r = h.run()["groups"]
        self.assertEqual(r["committee"]["by_question"]["efficacy"]["strict"]["eligible"], 5)
        self.assertEqual(r["committee"]["by_question"]["benefit_risk"]["strict"]["eligible"], 1)
        self.assertEqual(r["company"]["metrics"]["strict"]["mismatch_ids"], ["ELE"])
        self.assertEqual(r["committee"]["metrics"]["strict"]["abstain_ids"],["ADU","OCA"])
        self.assertEqual(r["company"]["exclusions"], {"label_not_later,source_overlap":1})


if __name__ == "__main__":
    unittest.main()
