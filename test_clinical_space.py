"""Public-document and original-material oracles; all case histories below are synthetic."""
import json
import math
import unittest

import clinical_space as c


class CohortTests(unittest.TestCase):
    def test_partial_identification(self):
        r=c.cohort_analysis(dict(total=1000,tested=500,positive=150,perfect_test=True))
        self.assertEqual(r["bounds"],[150,650])
        self.assertEqual(r["positive_among_tested"],.30)
        self.assertEqual(r["known_positive_fraction"],.15)
        self.assertIsNone(r["universal_prevalence"])

    def test_assay_and_unknown_denominators(self):
        self.assertEqual(c.cohort_analysis(dict(total=1000,tested=500,positive=150))["bounds"],[0,1000])
        r=c.cohort_analysis(dict(total=0,tested=0,positive=0,perfect_test=True))
        self.assertEqual(r["bounds"],[0,0])
        self.assertIsNone(r["positive_among_tested"])
        self.assertIsNone(r["known_positive_fraction"])
        self.assertEqual(c.cohort_analysis(dict(total=25,tested=25,positive=3,perfect_test=True))["bounds"],[3,3])

    def test_order_and_type(self):
        for args in [dict(total=10,tested=11,positive=1),dict(total=10,tested=1,positive=2),
                     dict(total=True,tested=1,positive=1),dict(total=1,tested=1,positive=.5),
                     dict(total=1,tested=0,positive=0,perfect_test="true"),{}]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                c.cohort_analysis(args)

    def test_correlated_logical_histories(self):
        rule={"op":"and","args":[{"op":"eq","field":k,"value":True} for k in ("marker","prior")]}
        records=[dict(id="disjoint",histories=[{"marker":True,"prior":False},{"marker":False,"prior":True}]),
                 dict(id="confirmed",histories=[{"marker":True,"prior":True}]),
                 dict(id="uncertain",histories=[{"marker":True}]),
                 dict(id="inconsistent",histories=[])]
        result=c.cohort_analysis(dict(criteria=rule,records=records))["membership"]
        self.assertEqual([x["state"] for x in result["members"]],["excluded","confirmed","possible","conflict"])
        self.assertEqual(result["lower"],1)
        self.assertIsNone(result["upper"])
        other=c.cohort_analysis(dict(criteria=rule,records=records[:-1]))["membership"]
        self.assertEqual(other["upper"],2)

    def test_temporal_and_incomplete_negative(self):
        rule={"op":"and","args":[{"op":"before","field":"progressed","value":"2024-06-01"},
                                 {"op":"not","arg":{"op":"eq","field":"prior","value":True}}]}
        r=c.cohort_analysis(dict(criteria=rule,records=[
            {"id":"a","histories":[{"progressed":"2024-05-01"}]},
            {"id":"b","histories":[{"progressed":"2024-06-01","prior":False}]}]))
        self.assertEqual([v["state"] for v in r["membership"]["members"]],["possible","excluded"])
        with self.assertRaises(ValueError):
            c.cohort_analysis(dict(criteria={"op":"eval","value":"a"},records=[]))


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.source=dict(population="protocol-cohort",intervention="A",denominator="starts",
                         endpoint="treatment_duration",time_zero="start",horizon="fixed protocol",
                         summary_measure="fixed_course",unit="day",url="registry:study",
                         locator="protocol, schedule table",value=42)
        self.target={k:self.source[k] for k in c._BIND_SCOPE}

    def check(self,**kwargs):
        return c.binding_check(dict(source=self.source,target=self.target,**kwargs))

    def test_hr_and_median_ratio_cannot_be_substituted(self):
        self.source.update(value=.5,unit="ratio",summary_measure="scalar")
        self.target.update(unit="ratio",summary_measure="scalar")
        for a,b in [("hazard_ratio","median_ratio"),("ratio of medians","HR"),
                    ("PFS-HR","ratio of median survival"),("отношение медиан","hazard ratio"),
                    ("median ratio (PFS)","PFS HR")]:
            with self.subTest(source=a,target=b):
                self.source["endpoint"],self.target["endpoint"]=a,b
                result=self.check(transformation="proxy",scenario_id="s",assumption="what-if")
                self.assertEqual(result["execution_status"],"blocked")
                self.assertIn("unsupported_substitution",result["record_reasons"])
                self.assertIsNone(result["value"])
        self.source["endpoint"]=self.target["endpoint"]="hazard_ratio"
        self.assertEqual(self.check()["value"],.5)
        self.source["endpoint"],self.target["endpoint"]="reported_score","scenario_score"
        self.assertEqual(self.check(transformation="proxy",scenario_id="s",assumption="what-if")["execution_status"],"conditional")

    def test_identity_and_conversion(self):
        r=self.check(operator="fixed_course")
        self.assertEqual(r["execution_status"],"compatible")
        self.assertEqual(r["value"],42)
        self.assertEqual(r["approval_status"],"not_granted")
        self.target["unit"]="week"
        self.assertEqual(self.check(transformation="days_to_weeks")["value"],6)
        self.assertIsNone(self.check(transformation="exact")["value"])

    def test_colocation_and_summary(self):
        self.target["population"]="RU all"
        self.assertIn("scope_mismatch:population",self.check()["record_reasons"])
        self.target["population"]=self.source["population"]
        self.source["summary_measure"]=self.target["summary_measure"]="median"
        r=self.check(operator="fixed_course")
        self.assertEqual(r["record_status"],"well_formed")
        self.assertIn("operator_requires_fixed_course",r["operator_reasons"])
        self.assertIsNone(r["value"])

    def test_pfs_proxy_and_undefined(self):
        for endpoint in ["pfs","PFS","investigator_assessed_pfs"]:
            self.source["endpoint"]=endpoint
            self.assertIsNone(self.check(operator="fixed_course",transformation="proxy",
                                         scenario_id="s",assumption="what-if")["value"])
        self.source["endpoint"]=self.target["endpoint"]
        self.source.update(state="unknown",value=None)
        r=self.check()
        self.assertEqual(r["record_status"],"well_formed")
        self.assertEqual(r["execution_status"],"blocked")
        self.source["value"]=0
        with self.assertRaises(ValueError):
            self.check()

    def test_assumption_and_infinite(self):
        self.source["state"]="assumed"
        self.assertIsNone(self.check()["value"])
        self.assertEqual(self.check(scenario_id="declared")["execution_status"],"conditional")
        self.source["value"]=float("nan")
        with self.assertRaises(ValueError):
            self.check()


class Counterexamples(unittest.TestCase):
    def test_all_original_controls(self):
        result=c.counterexamples()
        self.assertEqual([v["id"] for v in result["cases"]],[f"F{i:02}" for i in range(1,10)])
        self.assertEqual(len(json.loads(json.dumps(result,allow_nan=False))["cases"]),9)
        rs=[x["result"] for x in result["cases"]]
        self.assertEqual(rs[0]["se"],.2)
        self.assertAlmostEqual(rs[0]["incorrect_independent_se"],.2/math.sqrt(3))
        self.assertAlmostEqual(rs[1]["posterior"],.25)
        self.assertAlmostEqual(rs[1]["incorrect_double_counted_posterior"],.5)
        self.assertAlmostEqual(rs[2]["conditional_or"],2)
        self.assertAlmostEqual(rs[2]["marginal_or"],98/57)
        self.assertAlmostEqual(rs[2]["treated_marginal"],14/33)
        for actual, expected in zip([rs[3]["risk_bounds"],rs[4]["bounds"],rs[5]["bounds"],rs[7]["bounds"]],
                                    [[.1,.3],[-.12,.28],[-.6,.4],[.4,.6]]):
            for x,y in zip(actual,expected):self.assertAlmostEqual(x,y)
        self.assertAlmostEqual(rs[6]["individual_correlation"],15/17)
        self.assertEqual(rs[6]["clinical_mean_effect"],-1)
        self.assertEqual(rs[8]["full_mean"],[6.5,33])
        self.assertEqual(rs[8]["restricted_mean"],[6.5,9])
        self.assertEqual(rs[8]["binding"]["execution_status"],"blocked")

    def test_scope_and_support(self):
        r=c.counterexamples()["audit_controls"][0]
        self.assertAlmostEqual(r["crude_rd"],.6)
        self.assertEqual(r["adjusted"]["value"],0)
        self.assertIsNone(r["unadjusted_gate"]["value"])
        scope={k:"consistent" for k in c._SAME_SCOPE}
        args=dict(source_scope=scope,target_scope=scope,evidence={k:True for k in c._METHODS["transport"]},
                  strata=[dict(target_weight=1,n1=2,n0=0,y1=1,y0=0)])
        self.assertEqual(c.scientific_calculation("transport_rd",args)["status"],"not_identified")
        args["target_scope"]={**scope,"endpoint":"other endpoint"}
        self.assertIn("scope_mismatch:endpoint",c.scientific_calculation("transport_rd",args)["reasons"])
        self.assertEqual(c.method_gate({"method":"direct","source_scope":scope,"target_scope":scope,
                                        "evidence":{"randomized":True}})["status"],"abstain")

    def test_h11_strict_and_per_stratum(self):
        def run(risk,cover,loss,cost,paid=True):
            return c.comparison_policy(risk,cover,loss,cost,max_risk_increase=.02,min_coverage=.6,
                                       max_coverage_loss=.1,min_savings=.05,full_cost=paid,aligned=True)
        self.assertEqual(run([(.02,.02)],(.6,.6),(.1,.1),(.1,.1)),"refuted")
        self.assertEqual(run([(0,0)],(.6,.6),(.1,.1),(.05,.05)),"refuted")
        self.assertEqual(run([(0,.02)],(.6,.6),(.1,.1),(.1,.1)),"inconclusive")
        self.assertEqual(run([(0,0)],(.6,.6),(.1,.1),(.051,.052)),"supported")
        self.assertEqual(run([(0,0),(0,0)],[(.9,.9),(.7,.7)],[(.01,.01),(.29,.29)],(.1,.2)),"refuted")
        self.assertEqual(run([(0,0),(0,0)],(.9,.9),(.05,.05),(.1,.2)),"invalid")
        self.assertEqual(run([(0,0)],(.9,.9),(.01,.01),(.1,.2),False),"invalid")

    def test_h12(self):
        r=c.counterexamples()["audit_controls"][2]
        self.assertEqual(r["result"]["value"],.5)
        self.assertAlmostEqual(r["unequal_pi"]["value"],5/7)
        self.assertIsNone(c.weighted_recall([dict(frame="hit",pi=0,verified_positives=0)])["value"])
        self.assertIsNone(c.weighted_recall([])["value"])

    def test_numeric_domains_and_variable_fixtures(self):
        for method,params in [("single_arm",{"response":1.1}),("support_bounds",{"supported_fraction":-1,"supported_rd":1}),
                              ("noncollapsibility",{"weights":[.4],"control_risks":[.2],"conditional_or":2}),
                              ("missing_outcomes",{"missing_fraction":.2,"observed_risk":False}),
                              ("joint_distribution",{"px":0,"py":0,"intercept":1,"interaction":.2})]:
            with self.subTest(method=method),self.assertRaises(ValueError):
                c.scientific_calculation(method,params)
        self.assertEqual(c.scientific_calculation("support_bounds",{"supported_fraction":0,"supported_rd":.1})["bounds"],[-1,1])
        self.assertEqual(c.scientific_calculation("missing_outcomes",{"missing_fraction":0,"observed_risk":.4})["bounds"],[.4,.4])


class DossierTests(unittest.TestCase):
    def test_cap_2023_oracle(self):
        v=c.clinical_profile("capivasertib",{"as_of":"2023-11-16"})
        obs={r["id"]:r for r in v["observations"]}
        self.assertEqual(obs["pfs-median"]["value"],[7.3,3.1])
        self.assertEqual(obs["pfs-hr"]["ci95"],[.38,.65])
        self.assertEqual(obs["pfs-hr"]["value"],.5)
        self.assertEqual(obs["pfs-hr"]["denominator"],[155,134])
        self.assertEqual(obs["orr"]["denominator"],[132,124])
        self.assertEqual(obs["safety-n"]["value"],[155,133])
        self.assertEqual(obs["cycle-units"]["value"],64)
        self.assertIn("§2.3",obs["cycle-units"]["source"]["locator"])
        self.assertIsNone(v["bindings"][0]["value"])
        self.assertFalse(v["replay_eligible"])
        node_ids={n["id"] for n in v["graph"]["nodes"]}
        self.assertTrue(all(e["source"] in node_ids and e["target"] in node_ids for e in v["graph"]["edges"]))

    def test_historical_and_missing_assets(self):
        for asset in ["capivasertib","lecanemab","donanemab","NCT00000000"]:
            profile=c.clinical_profile(asset)
            self.assertEqual(profile["approval_status"],"unknown_from_source")
            self.assertEqual(profile["current_regulatory_status"],"unknown")
            self.assertEqual(profile["expert_review_status"],"not_granted")
        self.assertEqual(c.clinical_profile("capivasertib")["regulatory_action_date"],"2023-11-16")
        self.assertIsNone(c.clinical_profile("capivasertib",{"as_of":"2023-01-01"})["regulatory_action_date"])
        self.assertFalse(c.clinical_profile("capivasertib",{"as_of":"2023-01-01"})["observations"])
        self.assertFalse(c.clinical_profile("NCT00000000")["observations"])
        self.assertEqual(c.clinical_profile({"id":"Lecanemab"})["observations"][1]["value"],-.45)
        self.assertEqual(c.clinical_profile("donanemab")["observations"][0]["value"],2.92)
        with self.assertRaises(ValueError):c.clinical_profile("capivasertib",{"as_of":"tomorrow"})


if __name__=="__main__":
    unittest.main()
