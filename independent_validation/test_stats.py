"""Edge and adversarial checks for independent statistics (stdlib unittest)."""
import math
import unittest

from independent_validation import stats


class IntervalTests(unittest.TestCase):
    def test_wilson_known_example_and_exact_extremes(self):
        result = stats.wilson(1, 2)
        self.assertAlmostEqual(result["lower"], 0.0945312057342307)
        self.assertAlmostEqual(result["upper"], 0.9054687942657693)
        self.assertEqual(stats.wilson(0, 10)["lower"], 0)
        self.assertEqual(stats.wilson(10, 10)["upper"], 1)
        self.assertIsNone(stats.wilson(0, 0)["estimate"])

    def test_wilson_bad_counts(self):
        for pair in [(True, 1), (1, False), (1.0, 2), (-1, 2), (3, 2)]:
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                stats.wilson(*pair)

    def test_family_weight_not_task_proliferation(self):
        rows = [dict(family="A", a=1, b=0)] * 30 + [dict(family="B", a=0, b=1)]
        result = stats.paired_cluster_bootstrap(rows, seed=7, repetitions=100)
        self.assertEqual(result["delta"], 0)
        self.assertEqual(result["n_clusters"], 2)
        self.assertEqual(result["n_cases"], 31)
        self.assertEqual(result["ci95"], [-1, 1])

    def test_bootstrap_seed_order_and_direction(self):
        rows = [dict(family=str(i // 2), a=i / 10, b=0.4) for i in range(8)]
        result = stats.paired_cluster_bootstrap(rows, seed=23, repetitions=301)
        self.assertEqual(result, stats.paired_cluster_bootstrap(rows[::-1], seed=23, repetitions=301))
        reversed_pairs = [dict(family=r["family"], a=r["b"], b=r["a"]) for r in rows]
        opposite = stats.paired_cluster_bootstrap(reversed_pairs, seed=23, repetitions=301)
        self.assertAlmostEqual(result["delta"], -opposite["delta"])
        self.assertAlmostEqual(result["ci95"][0], -opposite["ci95"][1])
        self.assertAlmostEqual(result["ci95"][1], -opposite["ci95"][0])

    def test_insufficient_clusters_and_missing_pairs(self):
        result = stats.paired_cluster_bootstrap([dict(family="A", a=1, b=0)])
        self.assertEqual(result["status"], "insufficient_clusters")
        self.assertEqual(result["ci95"], [None, None])
        self.assertIsNone(stats.paired_cluster_bootstrap([])["delta"])
        for row in [dict(family="", a=1, b=0), dict(family="A", a=None, b=1),
                    dict(family="A", a=math.nan, b=0), dict(family="A", a=True, b=0)]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                stats.paired_cluster_bootstrap([row])


class RetrievalTests(unittest.TestCase):
    def test_set_metrics_and_ap_denominator(self):
        result = stats.retrieval_metrics(["a", "x", "b"], {"a", "b", "c", "d"}, k=3)
        self.assertAlmostEqual(result["precision"], 2 / 3)
        self.assertEqual(result["recall"], 0.5)
        self.assertAlmostEqual(result["f1"], 4 / 7)
        self.assertAlmostEqual(result["ap_at_k"], (1 + 2 / 3) / 3)
        self.assertEqual(result["ap_denominator"], 3)

    def test_short_return_cannot_shrink_ap_denominator(self):
        result = stats.retrieval_metrics(["a"], {"a", "b", "c"}, k=3)
        self.assertEqual(result["precision"], 1)
        self.assertAlmostEqual(result["ap_at_k"], 1 / 3)

    def test_duplicate_hits_are_not_rewarded(self):
        result = stats.retrieval_metrics(["a", "a", "b"], {"a", "b"}, k=3)
        self.assertEqual(result["duplicates"], 1)
        self.assertEqual(result["hits"], 2)
        self.assertAlmostEqual(result["precision"], 2 / 3)
        self.assertAlmostEqual(result["ap_at_k"], (1 + 2 / 3) / 2)

    def test_empty_gold_is_not_perfect_recall(self):
        self.assertIsNone(stats.retrieval_metrics([], set())["recall"])
        self.assertIsNone(stats.retrieval_metrics(["x"], set())["ap_at_k"])
        result = stats.retrieval_metrics([], {"a"}, k=10)
        self.assertEqual((result["recall"], result["f1"], result["ap_at_k"]), (0, 0, 0))
        self.assertIsNone(result["precision"])

    def test_ndcg_is_graded_not_binary(self):
        grades = {"high": 3, "low": 1}
        self.assertAlmostEqual(stats.ndcg_at_k(["high", "low"], grades, 2)["ndcg"], 1)
        expected = (1 + 7 / math.log2(3)) / (7 + 1 / math.log2(3))
        self.assertAlmostEqual(stats.ndcg_at_k(["low", "high"], grades, 2)["ndcg"], expected)
        self.assertIsNone(stats.ndcg_at_k(["x"], {"x": 0}, 2)["ndcg"])

    def test_ndcg_duplicates_and_very_large_grades(self):
        self.assertLess(stats.ndcg_at_k(["a", "a", "b"], {"a": 3, "b": 2}, 3)["ndcg"], 1)
        self.assertEqual(stats.ndcg_at_k(["a"], {"a": 2000, "b": 1}, 1)["ndcg"], 1)
        for grade in [True, math.nan, math.inf, -1]:
            with self.subTest(grade=grade), self.assertRaises(ValueError):
                stats.ndcg_at_k(["a"], {"a": grade}, 1)

    def test_rank_validation(self):
        for ranking, k in [([1], 2), (["a"], True), (["a"], 0), ("abc", 2)]:
            with self.subTest(ranking=ranking, k=k), self.assertRaises(ValueError):
                stats.retrieval_metrics(ranking, {"a"}, k)


class ForecastTests(unittest.TestCase):
    def test_known_probability_scores(self):
        result = stats.probability_metrics([0.8, 0.2], [True, False])
        self.assertAlmostEqual(result["brier"], 0.04)
        self.assertAlmostEqual(result["log_loss"], -math.log(0.8))
        self.assertEqual(result["log_loss_clipped"], 0)
        self.assertIsNone(stats.probability_metrics([], [])["brier"])

    def test_probability_extremes_clipped_only_for_logloss(self):
        result = stats.probability_metrics([0, 1], [1, 0], epsilon=1e-6)
        self.assertEqual(result["brier"], 1)
        self.assertAlmostEqual(result["log_loss"], -math.log(1e-6), places=8)
        self.assertEqual(result["log_loss_clipped"], 2)

    def test_right_censoring_and_early_positive(self):
        rows = [dict(probability=0.8, event_day=15, followup_day=20, outcome=True),
                dict(probability=0.2, event_day=None, followup_day=31, outcome=False),
                dict(probability=0.9, event_day=None, followup_day=20, outcome=None),
                dict(probability=0.1, event_day=35, followup_day=40, outcome=False)]
        result = stats.horizon_probability_metrics(rows, 30)
        self.assertEqual((result["total"], result["scored"], result["censored"]), (4, 3, 1))
        self.assertAlmostEqual(result["brier"], (0.04 + 0.04 + 0.01) / 3)
        self.assertEqual(result["rows"][2]["status"], "right_censored")

    def test_horizon_boundary_is_inclusive(self):
        rows = [dict(probability=1, event_day=30, followup_day=30, horizon_day=30, outcome=True)]
        self.assertEqual(stats.horizon_probability_metrics(rows)["brier"], 0)

    def test_false_label_cannot_remove_censoring(self):
        rows = [dict(probability=0.1, event_day=None, followup_day=29, outcome=False)]
        result = stats.horizon_probability_metrics(rows, 30)
        self.assertEqual(result["censored"], 1)
        self.assertIsNone(result["brier"])

    def test_contradictions_are_invalid(self):
        rows = [dict(probability=0.8, event_day=31, followup_day=35, outcome=True),
                dict(probability=0.8, event_day=20, followup_day=35, outcome=False),
                dict(probability=0.8, event_day=20, followup_day=19),
                dict(probability=0.8, event_day=None, followup_day=19, outcome=True)]
        for row in rows:
            with self.subTest(row=row), self.assertRaises(ValueError):
                stats.horizon_probability_metrics([row], 30)

    def test_horizons_not_pooled(self):
        rows = [dict(probability=0.5, event_day=None, followup_day=60, horizon_day=h) for h in (30, 60)]
        with self.assertRaises(ValueError):
            stats.horizon_probability_metrics(rows)

    def test_numeric_bool_nan_and_invalid_binary_label(self):
        for p in [True, math.nan, math.inf, -0.1, 1.1]:
            with self.subTest(p=p), self.assertRaises(ValueError):
                stats.probability_metrics([p], [1])
        for label in [1.0, 2, None, "1"]:
            with self.subTest(label=label), self.assertRaises(ValueError):
                stats.probability_metrics([0.5], [label])
        with self.assertRaises(ValueError):
            stats.horizon_probability_metrics([dict(probability=0.5, event_day=None, followup_day=True)], 30)


class OtherMetricTests(unittest.TestCase):
    def test_abstention_denominators(self):
        result = stats.abstention_metrics([1, 1, None, 0], [1, 0, 0, 0])
        self.assertEqual(result["coverage"], 3 / 4)
        self.assertEqual(result["agreement_on_answered"], 2 / 3)
        self.assertEqual(result["correct_of_all"], 1 / 2)
        self.assertIsNone(stats.abstention_metrics([None], [1])["agreement_on_answered"])
        self.assertIsNone(stats.abstention_metrics([], [])["coverage"])

    def test_numeric_scores_zero_and_negative_actuals(self):
        result = stats.numeric_metrics([-2, 0, 2], [-1, 2, 1])
        self.assertEqual(result["mae"], 4 / 3)
        self.assertAlmostEqual(result["rmse"], math.sqrt(2))
        self.assertEqual(result["wape"], 1)
        self.assertIsNone(stats.numeric_metrics([0, 0], [0, 0])["wape"])
        self.assertIsNone(stats.numeric_metrics([], [])["rmse"])

    def test_numeric_validation(self):
        for actual, predicted in [([1], []), ([True], [1]), ([math.inf], [1]),
                                  ([1], [math.nan]), ([1e308], [-1e308])]:
            with self.subTest(actual=actual, predicted=predicted), self.assertRaises(ValueError):
                stats.numeric_metrics(actual, predicted)


if __name__ == "__main__":
    unittest.main()
