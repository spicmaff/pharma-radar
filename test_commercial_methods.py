"""Independent arithmetic, boundary and counterexample tests for methods.

All monetary examples and MC distributions below are explicitly synthetic.
Historical observations are loaded from a separately sourced public fixture.
"""
import copy
from decimal import Decimal
import itertools
import json
import math
from pathlib import Path
import statistics
import unittest

from commercial_methods import (
    joint_draws, summarize_samples, gamma_poisson_forecast,
    rolling_origin_backtest, finite_information_value, real_option_tree,
    exact_portfolio, finite_game, reference_experiments,
)


class DrawContracts(unittest.TestCase):
    def parameters(self):
        return {
            "price": {"distribution": "triangular", "low": 10, "mode": 20,
                      "high": 60, "unit": "RUB/pack"},
            "access": {"distribution": "uniform", "low": .1, "high": .9, "unit": "fraction"},
            "cost": {"distribution": "lognormal", "log_mu": math.log(3),
                     "log_sigma": .2, "unit": "RUB/pack"},
            "months": {"distribution": "fixed", "value": 12, "unit": "month"},
        }

    def test_replay_order_independence_and_common_random_comparison(self):
        spec = self.parameters()
        before = copy.deepcopy(spec)
        a = joint_draws(spec, 6000, 917)
        b = joint_draws(dict(reversed(list(spec.items()))), 6000, 917)
        self.assertEqual(a, b)
        self.assertEqual(spec, before)
        self.assertNotEqual(a["draws_sha256"], joint_draws(spec, 6000, 918)["draws_sha256"])
        self.assertTrue(all(x["months"] == 12 and 10 <= x["price"] <= 60
                            and .1 <= x["access"] <= .9 and x["cost"] > 0
                            for x in a["draws"]))
        self.assertAlmostEqual(statistics.fmean(x["price"] for x in a["draws"]), 30, delta=.5)
        self.assertAlmostEqual(statistics.fmean(x["access"] for x in a["draws"]), .5,
                               delta=5*(.8/math.sqrt(12))/math.sqrt(len(a["draws"])))
        self.assertAlmostEqual(statistics.fmean(x["cost"] for x in a["draws"]),
                               3*math.exp(.2**2/2), delta=.04)
        baseline = [(x["price"]-x["cost"])*x["access"] for x in a["draws"]]
        reduced = [(x["price"]*.75-x["cost"])*x["access"] for x in a["draws"]]
        differences = [new-old for old, new in zip(baseline, reduced)]
        self.assertLess(summarize_samples(differences)["max"], 0)

    def test_latent_correlation_reordering_and_singular_psd(self):
        spec = {k: {"distribution": "uniform", "low": 0, "high": 1, "unit": "fraction"}
                for k in ("a", "b", "c")}
        c = {"order": ["c", "a", "b"], "matrix": [[1,-1,-1],[-1,1,1],[-1,1,1]]}
        rows = joint_draws(spec, 200, 1, c)["draws"]
        for row in rows:
            self.assertAlmostEqual(row["a"], row["b"])
            self.assertAlmostEqual(row["a"]+row["c"], 1)
        # Independence is a visible assumption, not the absence of an assumption.
        self.assertEqual(joint_draws(spec, 2)["dependence"], "independence_assumed")

    def test_bad_covariance_and_parameters_are_rejected(self):
        spec = {k: {"distribution": "uniform", "low": 0, "high": 1, "unit": "fraction"}
                for k in ("a", "b", "c")}
        for matrix in (
            [[1, .9, .9], [.9,1,-.9], [.9,-.9,1]],  # symmetric but indefinite
            [[1,.2,0],[.3,1,0],[0,0,1]],  # asymmetric
            [[2,0,0],[0,1,0],[0,0,1]],
            [[1,0],[0,1]], [[1,float("nan"),0],[0,1,0],[0,0,1]],
        ):
            with self.assertRaises(ValueError):
                joint_draws(spec, 2, correlation={"order":["a","b","c"], "matrix":matrix})
        for bad in (
            {"distribution":"uniform","low":1,"high":1,"unit":"RUB"},
            {"distribution":"triangular","low":0,"mode":2,"high":1,"unit":"RUB"},
            {"distribution":"lognormal","log_mu":2,"log_sigma":-.1,"unit":"RUB"},
            {"distribution":"fixed","value":True,"unit":"RUB"},
            {"distribution":"fixed","value":2},
        ):
            with self.assertRaises(ValueError):
                joint_draws({"x":bad}, 5)
        with self.assertRaises(ValueError):
            joint_draws(spec, True)
        with self.assertRaises(ValueError):
            summarize_samples([float("inf")])
        self.assertEqual(summarize_samples([0])["fraction_positive"], 0)


class ForecastContracts(unittest.TestCase):
    def test_conjugate_posterior_matches_hand_calculation(self):
        p = gamma_poisson_forecast([2,4], [1,2], prior_shape=3, prior_rate=2,
                                   future_exposure=2, interval_mass=.9)
        self.assertEqual(p["posterior"], {"shape":9, "rate":5})
        self.assertAlmostEqual(p["mean"], 3.6)
        self.assertAlmostEqual(p["variance"], 5.04)
        self.assertLessEqual(p["interval"][0], p["mean"])
        self.assertGreaterEqual(p["interval"][1], p["mean"])

    def test_predictive_interval_against_independent_geometric_cdf(self):
        # Gamma(shape=1, rate=1) -> geometric failures with success p=1/2.
        p = gamma_poisson_forecast([0], prior_shape=1, prior_rate=.5,
                                   exposures=[.5], interval_mass=.9)
        self.assertEqual(p["posterior"], {"shape":1,"rate":1})
        self.assertEqual(p["interval"], [0,4])  # F(3)=.9375, F(4)=.96875
        # Test recurrence around a large nonzero mode without Gaussian substitution.
        huge = gamma_poisson_forecast([600000,601000,599000])
        self.assertIn("negative_binomial", huge["interval_status"])
        self.assertTrue(598000 < huge["interval"][0] < 600000)
        self.assertTrue(600000 < huge["interval"][1] < 602000)

    def test_no_temporal_leakage_and_simple_linear_baseline(self):
        history = [{"period":2000+i,"value":10+2*i} for i in range(8)]
        a = rolling_origin_backtest(history, min_train=3)
        perturbed = copy.deepcopy(history)
        perturbed[-1]["value"] = 1000000
        b = rolling_origin_backtest(perturbed, min_train=3)
        self.assertEqual(a["folds"][:-1], b["folds"][:-1])
        self.assertEqual(a["folds"][-1]["predictions"], b["folds"][-1]["predictions"])
        self.assertEqual(a["metrics"]["drift"]["mae"], 0)
        self.assertEqual(a["metrics"]["naive"]["mae"], 2)
        self.assertEqual(a["metrics"]["naive"]["bias"], -2)
        for fold in a["folds"]:
            self.assertLess(max(fold["train_periods"]), fold["test_period"])
        self.assertEqual(a["validation_status"], "retrospective_rolling_origin_diagnostic")

    def test_exposure_scaling_and_rounded_counts_need_consent(self):
        # Stable rate 10 with changing exposure should not look like market growth.
        history = [{"period":i,"value":10*(i+1),"exposure":i+1} for i in range(5)]
        r = rolling_origin_backtest(history)
        self.assertEqual(r["metrics"]["naive"]["mae"], 0)
        self.assertEqual(r["metrics"]["drift"]["mae"], 0)
        rounded = [{"period":i,"value":.4+.1*i} for i in range(5)]
        a = rolling_origin_backtest(rounded, observation_kind="rounded_count",
                                   count_scale=1000, rounding_resolution=.1)
        self.assertNotIn("gamma_poisson", a["metrics"])
        b = rolling_origin_backtest(rounded, observation_kind="rounded_count",
                                   count_scale=1000, rounding_resolution=.1,
                                   allow_rounded_proxy=True)
        self.assertTrue(b["folds"][0]["predictions"]["gamma_poisson"]["rounded_count_proxy"])

    def test_invalid_times_units_and_counts_fail_closed(self):
        base = [{"period":i,"value":1} for i in range(5)]
        with self.assertRaises(ValueError):
            gamma_poisson_forecast([1.5])
        with self.assertRaises(ValueError):
            gamma_poisson_forecast([True])
        with self.assertRaises(ValueError):
            gamma_poisson_forecast([1], exposures=[0])
        with self.assertRaises(ValueError):
            rolling_origin_backtest(base[:3])
        with self.assertRaises(ValueError):
            rolling_origin_backtest(list(reversed(base)))
        with self.assertRaises(ValueError):
            rolling_origin_backtest(base, rounding_resolution=.1)
        with self.assertRaises(ValueError):
            rolling_origin_backtest([{"period":i,"value":1.1} for i in range(5)])
        zeros = rolling_origin_backtest([{"period":i,"value":0} for i in range(5)])
        self.assertIsNone(zeros["metrics"]["naive"]["wape"])


    def test_negative_binomial_quantiles_against_direct_probability_sum(self):
        for shape, rate in ((.5, .5), (1.3, 2), (9, .7)):
            r = gamma_poisson_forecast([0], exposures=[rate/2], prior_shape=shape,
                                       prior_rate=rate/2, interval_mass=.9)
            p, q = rate/(rate+1), 1/(rate+1)
            total, expected = 0.0, []
            for k in range(5000):
                total += math.exp(math.lgamma(k+shape)-math.lgamma(shape)-math.lgamma(k+1)
                                  + shape*math.log(p)+k*math.log(q))
                while len(expected)<2 and total >= (.05,.95)[len(expected)]:
                    expected.append(k)
                if len(expected)==2:
                    break
            self.assertEqual(r["interval"],expected)

    def test_public_fixture_and_experiment_boundary(self):
        fixture = json.loads((Path(__file__).parent/"fixtures/commercial_history.json").read_text())
        result = reference_experiments(fixture)
        self.assertEqual(len(result["public_history"]["series"]),2)
        for series in fixture["series"]:
            self.assertEqual([x["period"] for x in series["history"]],list(range(2014,2025)))
            self.assertEqual(series["unit"],"neoplasm_cases")
            self.assertTrue(all(x["available_at"] is None for x in series["history"]))
        for row in result["public_history"]["series"].values():
            self.assertEqual(len(row["folds"]),8)
            self.assertEqual(row["validation_status"],"retrospective_rolling_origin_diagnostic")
        self.assertEqual(result["synthetic_only"]["status"],"mathematical_examples_not_drug_evidence")
        self.assertEqual(result["deployment_decision"],"not_validated_for_candidate_sales_or_investment")
        self.assertEqual(result,reference_experiments(fixture))


class InformationAndOptions(unittest.TestCase):
    def setUp(self):
        self.states = {"good":.6, "bad":.4}
        self.actions = {"invest":{"good":100,"bad":-80},
                        "stop":{"good":0,"bad":0}}

    def test_finite_voi_matches_independent_two_state_arithmetic(self):
        r = finite_information_value(
            self.states, self.actions,
            {"positive":{"good":.8,"bad":.2},"negative":{"good":.2,"bad":.8}},
            information_cost=10)
        self.assertAlmostEqual(r["baseline_value"], 28)
        self.assertAlmostEqual(r["perfect_information_value"], 60)
        self.assertAlmostEqual(r["evpi"], 32)
        self.assertAlmostEqual(r["post_signal_value"], 41.6)
        self.assertAlmostEqual(r["evsi"], 13.6)
        self.assertAlmostEqual(r["enbs"], 3.6)
        self.assertAlmostEqual(r["information_cost_break_even"], 13.6)

    def test_uninformative_perfect_and_missing_signal_models(self):
        unknown = finite_information_value(self.states, self.actions)
        self.assertIsNone(unknown["evsi"])
        perfect = finite_information_value(
            self.states, self.actions,
            {"positive":{"good":1,"bad":0},"negative":{"good":0,"bad":1}})
        self.assertEqual(perfect["evsi"], perfect["evpi"])
        null = finite_information_value(
            self.states, self.actions,
            {"a":{"good":.5,"bad":.5},"b":{"good":.5,"bad":.5}})
        self.assertAlmostEqual(null["evsi"], 0)
        self.assertLess(finite_information_value(
            self.states, self.actions,
            {"a":{"good":.5,"bad":.5},"b":{"good":.5,"bad":.5}},
            information_cost=1)["enbs"], 0)

    def test_bad_probabilities_unknown_payoffs_and_signal_orientation(self):
        for states in ({"good":.7,"bad":.4}, {"good":float("nan"),"bad":.4},
                       {"good":-.1,"bad":1.1}):
            with self.assertRaises(ValueError):
                finite_information_value(states, self.actions)
        with self.assertRaises(ValueError):
            finite_information_value(self.states, {"invest":{"good":100}})
        with self.assertRaises(ValueError):
            finite_information_value(self.states, self.actions,
                                     {"test":{"good":.6,"bad":.4}})
        with self.assertRaises(ValueError):
            finite_information_value(self.states, self.actions, information_cost=-1)

    def test_option_tree_discounted_cashflows_and_state_contingent_abandonment(self):
        def terminal(month, flow):
            return {"type":"terminal","month":month,"cashflow":flow}
        def decision(good):
            return {
                "type":"decision","month":12,"cashflow":0,
                "options":{
                    "stop":terminal(12,0),
                    "invest":{"type":"decision","month":12,"cashflow":-40,
                              "options":{"proceed":terminal(24,120 if good else 0)}}}}
        chance = {
            "type":"chance","month":12,"cashflow":0,
            "observed_before_decision":True,
            "information_basis":"synthetic one-year technical study reveals state",
            "branches":[
                {"state":"good","probability":.5,"node":decision(True)},
                {"state":"bad","probability":.5,"node":decision(False)}]}
        tree = {"type":"decision","month":0,"cashflow":-5,"options":{"study":chance}}
        result = real_option_tree(tree,.1)
        expected = -5 + .5*(-40/1.1+120/1.1**2)
        self.assertAlmostEqual(result["value"], expected)
        bad = result["policy"]["options"]["study"]["branches"][1]["node"]
        self.assertEqual(bad["optimal_options"], ["stop"])
        wrong = copy.deepcopy(tree)
        del wrong["options"]["study"]["observed_before_decision"]
        with self.assertRaises(ValueError):
            real_option_tree(wrong,.1)
        with self.assertRaises(ValueError):
            real_option_tree(tree,-1)
        wrong = copy.deepcopy(tree)
        wrong["options"]["study"]["branches"][0]["node"]["month"] = 1
        with self.assertRaises(ValueError):
            real_option_tree(wrong,.1)


class PortfolioAndGame(unittest.TestCase):
    def item(self, key, value, cost, **more):
        return {"id":key,"value":value,"cost":cost,"eligible":True,**more}

    def test_exact_solution_beats_density_greedy(self):
        items = [self.item("A",12,6), self.item("B",9.5,5), self.item("C",9.5,5)]
        result = exact_portfolio(items,10)
        self.assertEqual(result["optimal"]["selected"], ["B","C"])
        self.assertEqual(result["optimal"]["value"], 19)
        self.assertEqual(result["greedy_baseline"]["selected"], ["A"])
        self.assertEqual(result["optimal_minus_greedy"], 7)
        self.assertEqual(exact_portfolio(list(reversed(items)),10),result)

    def test_multiresource_dependencies_and_shared_alternative(self):
        items = [
            self.item("platform",-10,2,resources={"sterile":2}),
            self.item("license",50,3,resources={"sterile":1,"staff":3},
                      requires=["platform"],exclusive_groups=["candidate"]),
            self.item("own",60,4,resources={"staff":5},
                      requires=["platform"],exclusive_groups=["candidate"]),
            self.item("excluded",1000,0,eligible=False),
        ]
        r = exact_portfolio(items,6,{"sterile":3,"staff":4})
        self.assertEqual(r["optimal"]["selected"],["license","platform"])
        self.assertEqual(r["optimal"]["value"],40)
        self.assertEqual(r["greedy_baseline"]["value"],0)
        self.assertTrue({"capacity","prerequisite","mutual_exclusion","ineligible"} <= set(r["rejection_counts"]))

    def test_joint_shocks_cvar_and_atom_tail_weight(self):
        items = [
            {"id":"A","cost":5,"eligible":True,"scenario_values":{"up":100,"down":-40}},
            {"id":"B","cost":5,"eligible":True,"scenario_values":{"up":100,"down":-40}},
            {"id":"C","cost":5,"eligible":True,"scenario_values":{"up":10,"down":30}},
        ]
        p = {"up":.5,"down":.5}
        unconstrained = exact_portfolio(items,10,state_probabilities=p)
        constrained = exact_portfolio(items,10,state_probabilities=p,max_cvar_loss=20)
        self.assertEqual(unconstrained["optimal"]["selected"],["A","B"])
        self.assertEqual(constrained["optimal"]["selected"],["A","C"])
        self.assertAlmostEqual(constrained["optimal"]["cvar_loss"],10)
        rare = [{"id":"risky","cost":1,"eligible":True,
                 "scenario_values":{"normal":100,"crisis":-1000}}]
        r = exact_portfolio(rare,1,state_probabilities={"normal":.99,"crisis":.01})
        self.assertAlmostEqual(r["optimal"]["cvar_loss"],120)
        blocked = exact_portfolio(rare,1,state_probabilities={"normal":.99,"crisis":.01},
                                  max_cvar_loss=100)
        self.assertEqual(blocked["optimal"]["selected"],[])

    def test_resource_precision_and_invalid_input(self):
        exact = exact_portfolio([self.item("a",1,.1),self.item("b",1,.2)],.3)
        self.assertEqual(exact["optimal"]["selected"],["a","b"])
        self.assertEqual(exact_portfolio([self.item("a",-1,0)],0)["optimal"]["selected"],[])
        for bad in (
            [self.item("a",1,1,requires=["missing"])],
            [self.item("a",1,1,requires=["b"]),self.item("b",1,1,requires=["a"])],
            [self.item("a",1,1,eligible=None)],
            [self.item("a",float("nan"),1)],
            [self.item("a",1,1,resources={"undefined":1})],
        ):
            with self.assertRaises(ValueError):
                exact_portfolio(bad,10)
        with self.assertRaises(ValueError):
            exact_portfolio([self.item("a",1,1)],10,max_cvar_loss=1)

    def test_independent_combinations_oracle(self):
        items = [self.item("A",4,3,resources={"line":2}),
                 self.item("B",6,4,resources={"line":1}),
                 self.item("C",7,5,resources={"line":3}),
                 self.item("D",2,1,resources={"line":1})]
        valid = []
        for n in range(len(items)+1):
            for chosen in itertools.combinations(items,n):
                cost = sum(Decimal(str(x["cost"])) for x in chosen)
                use = sum(x["resources"]["line"] for x in chosen)
                if cost <= 8 and use <= 4:
                    valid.append((sum(x["value"] for x in chosen),
                                  tuple(sorted(x["id"] for x in chosen))))
        best = max(v for v, _ in valid)
        actual = exact_portfolio(items,8,{"line":4})
        self.assertEqual(actual["optimal"]["value"],best)
        self.assertEqual(actual["feasible_count"],len(valid))

    def test_nash_stackelberg_and_absent_pure_equilibrium(self):
        game = {
            "high":{"high":[4,4],"low":[1,5]},
            "low":{"high":[5,1],"low":[2,2]},
        }
        r = finite_game(game)
        self.assertEqual(r["pure_nash"],[
            {"our_action":"low","competitor_action":"low","payoffs":[2,2]}])
        self.assertEqual(r["stackelberg"]["leader_actions"],["low"])
        pennies = {"H":{"H":[1,-1],"T":[-1,1]},
                   "T":{"H":[-1,1],"T":[1,-1]}}
        self.assertEqual(finite_game(pennies)["pure_nash"],[])
        ties = {"risky":{"a":[10,5],"b":[1,5]},
                "safe":{"a":[3,5],"b":[3,5]}}
        self.assertEqual(finite_game(ties)["stackelberg"]["leader_actions"],["safe"])
        with self.assertRaises(ValueError):
            finite_game({"a":{"x":[1,2]},"b":{"y":[1,2]}})


if __name__ == "__main__":
    unittest.main()
