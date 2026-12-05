"""Regression checks for the paired benchmark, independent of actual model winners."""
import json
import unittest

from checks import quality_pair_benchmark as b


class PairedSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = b.read(b.PACK)
        cls.tasks = {t["task_id"]:t for t in cls.pack["tasks"]}
        cls.rubric = b.read(b.GOLD)["records"]

    def score_field(self, task_id, key, value, source):
        data = {"task_id":task_id, "answers":{key:{"value":value, "source":source}}}
        scores = b.score_case(self.tasks[task_id], json.dumps(data), self.rubric[task_id])
        return next(v for v in scores["fields"] if v["key"] == key)

    def test_prompts_frozen_and_distinct_from_gold(self):
        digests = ["97ccaf7db992d6b5035b3fc75beb0ade2d25e280d2e2d6c6ace48494065738a9",
                   "e548cbb27fa7bbd504f1c6cf3dc6b46e494ccd445fac9d4f0b67093c1bf90079",
                   "e9340213da3c2500187d06e01012ac9a245c0deb01d4479e1f782756218a155b",
                   "8a19dc29034e6c8529de4deee56095dba803c53bd3b1aa51934659ebf32b60ef"]
        self.assertEqual(digests,[b.sha(b.prompt(self.pack["instructions"],t).encode()) for t in self.pack["tasks"]])
        self.assertEqual("c8bba798e63999698017b48d824191b40542ffa48ed2f083be60ae58a93c746d", b.sha(b.GOLD.read_bytes()))
        self.assertTrue(all("answers" not in t and "expected" not in t for t in self.tasks.values()))

    def test_empty_answers_count_all_twenty_as_missing(self):
        score = b.score_answers(self.pack, {})
        self.assertEqual((score["total"],score["correct"],score["missing"],score["confirmed_absence"]), (20,0,20,0))

    def test_framing_can_change_format_without_changing_fact(self):
        val = {"value":"RECRUITING","source":"protocolSection/statusModule/overallStatus"}
        raw = "Ответ\n" + json.dumps({"task_id":"T3","answers":{"status":val}}) + "\nГотово"
        score = b.score_case(self.tasks["T3"], raw, self.rubric["T3"])
        self.assertEqual((score["correct"],score["strict_correct"],score["initial_correct"],score["format_ok"]),(1,1,0,False))
        x = b.score_case(self.tasks["T3"], raw + raw, self.rubric["T3"])
        self.assertEqual(x["correct"],0)

    def test_missing_result_requires_source_for_the_missing_field(self):
        bad = self.score_field("T3","results_date",None,"resultsSection")
        correct = self.score_field("T3","results_date",None,"protocolSection.statusModule")
        self.assertFalse(bad["correct"])
        self.assertTrue(correct["confirmed_absence"])
        self.assertTrue(bad["value_ok"])

    def test_named_pair_is_ordered_and_verified(self):
        path = self.rubric["T4"]["safety_test"]["sources"][0]
        good = self.score_field("T4","safety_test",{"affected":8,"at_risk":32},path)
        self.assertTrue(good["semantic_correct"])
        self.assertFalse(good["strict_correct"])
        self.assertFalse(self.score_field("T4","safety_test",{"affected":32,"at_risk":8},path)["correct"])

    def test_scope_validation_rejects_correct_label_with_wrong_composition(self):
        path = self.rubric["T1"]["scope_a"]["sources"][0]
        a = self.score_field("T1","scope_a",{"type":"single_asset","group":"OG001"},path)
        c = self.score_field("T1","scope_a",{"type":"single_asset","composition":["Placebo"]},path)
        self.assertFalse(a["value_ok"])
        self.assertFalse(c["value_ok"])

    def test_whole_table_requires_named_member_and_two_relevant_groups(self):
        path = "resultsSection.outcomeMeasuresModule.outcomeMeasures[0].groups"
        self.assertTrue(self.score_field("T2","scope","regimen",path)["semantic_table_source"])
        self.assertFalse(self.score_field("T1","scope_b","regimen",path)["source_ok"])


if __name__ == "__main__":
    unittest.main()
