from copy import deepcopy
from fractions import Fraction
from itertools import product
import json
import os
from pathlib import Path
import unittest

import bounded_outcomes as bounds
import decision_lab


def binary(total,known,events,identifier="A"):
    return dict(id=identifier,n_total=total,n_observed=known,observed_events=events,lower=0,upper=1)


def sample(*groups,scale="binary_01",mon=None):
    purpose,joint=("bounded_mean","single_group") if len(groups)==1 else ("group_mean_difference","cartesian_product")
    a=dict(joint_support=joint)
    if mon is not None:a["monotonicity"]=mon
    return dict(purpose=purpose,outcome=dict(id="fixed-outcome",unit="fraction" if scale=="binary_01" else "points",
                  time="one same visit",scale=scale),groups=list(groups),assumptions=a)


def values(total,known,events,direction=None):
    out=[]
    for missing in product((0,1),repeat=total-known):
        if direction and missing:
            if direction=="ge" and sum(missing)*known<events*len(missing):continue
            if direction=="le" and sum(missing)*known>events*len(missing):continue
        out.append(Fraction(events+sum(missing),total))
    return out


class BoundedMeans(unittest.TestCase):
    def result(self,p):
        v=decision_lab.execute("M06",p);self.assertEqual(v["status"],"calculated",v)
        return v["result"]

    def test_published_binary_oracle_and_legacy_fields(self):
        old=decision_lab.execute("M06",dict(population=100,observed=60,events=30))
        self.assertEqual(old["status"],"calculated")
        self.assertEqual(old["result"],{"risk_bounds":[.3,.7]})
        pref=bounds.contract()["examples"]["bounded_mean"]
        actual=self.result(pref)
        self.assertEqual(actual["bounds"],old["result"]["risk_bounds"])
        self.assertEqual(actual["bounds_exact"],["3/10","7/10"])
        self.assertEqual(actual["sampling_uncertainty"],dict(status="not_estimated",confidence_interval=None))
        self.assertIsNone(actual["probability_distribution"])
        self.assertIsNone(actual["causal_effect"])

    def test_exhaustive_binary_populations_and_both_monotonic_directions(self):
        checked=0
        for total in range(1,8):
            for known in range(total+1):
                for events in range(known+1):
                    for direction in (None,"ge","le"):
                        if direction and not known:continue
                        mon=None if not direction else dict(id="illustrative-selection",version=1,source_ref="external:fixture",
                                   directions={"A":"missing_mean_"+direction+"_observed"})
                        p=sample(binary(total,known,events),mon=mon)
                        r=self.result(p);all_values=values(total,known,events,direction)
                        self.assertEqual(r["bounds_exact"],[str(min(all_values)),str(max(all_values))])
                        unrestricted=values(total,known,events)
                        self.assertEqual(r["unrestricted_bounds_exact"],[str(min(unrestricted)),str(max(unrestricted))])
                        checked+=1
        self.assertEqual(checked,343)

    def test_every_joint_binary_completion_matches_contrast_and_extrema(self):
        checked=0
        for n,m in product(range(1,5),repeat=2):
            for k,j in product(range(n+1),range(m+1)):
                for a,b in product(range(k+1),range(j+1)):
                    x,y=binary(n,k,a),binary(m,j,b,"B")
                    r=self.result(sample(x,y))
                    all_delta=[u-v for u,v in product(values(n,k,a),values(m,j,b))]
                    self.assertEqual(r["bounds_exact"],[str(min(all_delta)),str(max(all_delta))])
                    self.assertEqual(r["contrast_order"],["A","B"])
                    checked+=1
        self.assertEqual(checked,1156)

    def test_same_fixed_frame_one_extra_outcome_narrows_bounds(self):
        for known,events,y in product(range(4),range(4),(0,1)):
            if events>known:continue
            old=self.result(sample(binary(4,known,events)))["bounds"]
            new=self.result(sample(binary(4,known+1,events+y)))["bounds"]
            self.assertLessEqual(old[0],new[0])
            self.assertGreaterEqual(old[1],new[1])
            self.assertAlmostEqual((old[1]-old[0])-(new[1]-new[0]),.25)

    def test_full_and_unobserved_groups_and_degenerate_support(self):
        zero=self.result(sample(dict(id="A",n_total=7,n_observed=0,lower=-3,upper=5),scale="bounded_real"))
        self.assertEqual(zero["bounds"],[-3,5])
        self.assertIsNone(zero["groups"][0]["observed_mean"])
        full=self.result(sample(dict(id="A",n_total=7,n_observed=7,observed_mean=-2.5,lower=-3,upper=5),scale="bounded_real"))
        self.assertEqual(full["bounds_exact"],["-5/2","-5/2"])
        self.assertEqual(full["identification"],"point")
        self.assertIsNone(full["groups"][0]["missing_mean_at_extrema"])
        point=self.result(sample(dict(id="A",n_total=7,n_observed=0,lower=2,upper=2),scale="bounded_real"))
        self.assertEqual(point["bounds"],[2,2])
        self.assertEqual(point["groups"][0]["n_observed"],0)

    def test_continuous_two_groups_different_support_and_unequal_denominators(self):
        a=dict(id="A",n_total=10,n_observed=4,observed_mean=-2,lower=-8,upper=3)
        b=dict(id="B",n_total=5,n_observed=3,observed_mean=1,lower=-3,upper=5)
        r=self.result(sample(a,b,scale="bounded_real"))
        # All corner assignments of every missing outcome, across BOTH groups.
        ys=[(sum(x)-8)/10 for x in product((-8,3),repeat=6)]
        zs=[(sum(x)+3)/5 for x in product((-3,5),repeat=2)]
        truth=[x-y for x,y in product(ys,zs)]
        self.assertAlmostEqual(r["bounds"][0],min(truth));self.assertAlmostEqual(r["bounds"][1],max(truth))
        self.assertEqual(r["bounds_exact"],["-41/5","8/5"])
        reversed=self.result(sample(b,a,scale="bounded_real"))
        self.assertEqual(reversed["bounds_exact"],["-8/5","41/5"])

    def test_versioned_selection_order_separates_restriction_from_default(self):
        mon=dict(id="mon-published",version=3,source_ref="assumptions:row-7",
                 directions={"A":"missing_mean_ge_observed"})
        p=sample(dict(id="A",n_total=5,n_observed=2,observed_mean=.5,lower=0,upper=1),scale="bounded_real",mon=mon)
        snapshot=deepcopy(p)
        real=self.result(p)
        self.assertEqual(p,snapshot)
        self.assertEqual(real["unrestricted_bounds"],[.2,.8])
        self.assertEqual(real["bounds"],[.5,.8])
        self.assertEqual(real["monotonicity"],mon)
        discrete=self.result(sample(binary(5,2,1),mon=mon))
        self.assertEqual(discrete["bounds_exact"],["3/5","4/5"])
        self.assertEqual(discrete["groups"][0]["missing_mean_at_extrema"],[2/3,1])
        unsupported=sample(binary(5,0,0),mon=mon)
        self.assertIn("undefined_monotonicity_reference",bounds.execute(unsupported)["reason"])

    def test_refusals_do_not_return_numeric_imputation(self):
        original=sample(binary(4,2,1))
        rows=[dict(n_total=0,n_observed=0,observed_events=0),dict(n_total=False),dict(n_observed=5),
              dict(observed_events=3),dict(observed_mean=.4),dict(lower=None),dict(upper=float("inf")),
              dict(lower=2),dict(n_total=-1),dict(n_observed=1.5)]
        for change in rows:
            p=deepcopy(original);p["groups"][0].update(change)
            v=bounds.execute(p)
            self.assertEqual((v["status"],v["result"]),("abstained",None),change)
        p=sample(dict(id="A",n_total=7,n_observed=2,lower=2,upper=3),scale="bounded_real")
        self.assertIn("unknown_observed_mean",bounds.execute(p)["reason"])
        p=sample(dict(id="A",n_total=7,n_observed=0,observed_mean=0,lower=0,upper=3),scale="bounded_real")
        self.assertIn("undefined_observed_mean",bounds.execute(p)["reason"])

    def test_no_sharp_difference_without_cartesian_support_and_no_unversioned_assumptions(self):
        p=sample(binary(3,2,1),binary(4,1,1,"B"))
        p["assumptions"]["joint_support"]="unknown_or_coupled"
        self.assertIn("unidentified_joint_support",bounds.execute(p)["reason"])
        for bad in (True,{},{"directions":{"A":"missing_mean_ge_observed"}},
                    dict(id="x",version=0,source_ref="a",directions={"A":"missing_mean_ge_observed"}),
                    dict(id="x",version=1,source_ref="a",directions={"C":"missing_mean_ge_observed"}),
                    dict(id="x",version=1,source_ref="a",directions={"A":"monotone_treatment_response"})):
            p=sample(binary(3,2,1),mon=bad)
            self.assertEqual(bounds.execute(p)["status"],"abstained")

    def test_rounded_binary_fraction_needs_exact_event_numerator(self):
        p=sample(dict(id="A",n_total=6,n_observed=3,lower=0,upper=1,observed_mean=1/3))
        self.assertIn("noninteger_observed_events",bounds.execute(p)["reason"])
        p["groups"][0].pop("observed_mean")
        p["groups"][0]["observed_events"]=1
        self.assertEqual(self.result(p)["bounds_exact"],["1/6","2/3"])

    def test_inputs_and_outputs_match_contract(self):
        c=bounds.contract()
        for p in c["examples"].values():self.assertEqual(bounds.execute(p)["status"],"calculated")
        self.assertEqual(c["version"],bounds.VERSION)
        c["examples"].clear()
        self.assertEqual(len(bounds.contract()["examples"]),2)
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            return
        c=bounds.contract()
        for p in c["examples"].values():
            Draft202012Validator(c["inputs"]).validate(p)
            Draft202012Validator(c["outputs"]).validate(self.result(p))
        bad=deepcopy(c["examples"]["bounded_mean"])
        bad["groups"].append(deepcopy(bad["groups"][0]))
        self.assertFalse(Draft202012Validator(c["inputs"]).is_valid(bad))

    def test_registered_examples_and_negative_inputs_use_the_same_science_api(self):
        import science_api
        plan=science_api.PLAN/"method_registry.json"
        record=next(r for r in json.loads(plan.read_text())["records"] if r["id"]=="M06")
        row=decision_lab.catalogue([record])[0]
        self.assertEqual((row["decision_kind"],row["admission_status"]),("PROPOSAL","bounds"))
        self.assertEqual(row["examples"]["binary_risk"],row["example"])
        expected={"binary_risk":[.3,.7],"bounded_mean":[.3,.7],"group_mean_difference":[-2.2,4.8]}
        for purpose,inputs in row["examples"].items():
            with self.subTest(purpose=purpose):
                out=science_api.dispatch("method",{"id":"M06","inputs":inputs})
                self.assertEqual(out["status"],"calculated")
                field="risk_bounds" if purpose=="binary_risk" else "bounds"
                self.assertEqual(out["result"][field],expected[purpose])
                if purpose!="binary_risk":
                    self.assertEqual(row["variants"][purpose]["units"][field],"outcome.unit")
                    self.assertEqual(out["units"][field],inputs["outcome"]["unit"])
                try:
                    from jsonschema import Draft202012Validator
                except ImportError:
                    continue
                for key,payload in [("input_schema",inputs),("result_schema",out["result"]),("response_schema",out)]:
                    Draft202012Validator(row[key]).validate(payload)
        example=row["examples"]["group_mean_difference"]
        for bad in [dict(example,assumptions={"joint_support":"unknown"}),
                    dict(example,purpose="treatment_effect"),dict(example,causal=True),
                    dict(example,groups=example["groups"][:1]),
                    dict(example,groups=[dict(example["groups"][0],upper=None),example["groups"][1]]),
                    dict(example,**row["example"])]:
            out=science_api.dispatch("method",{"id":"M06","inputs":bad})
            self.assertEqual((out["status"],out["result"]),("abstained",None))
            self.assertTrue(out["reason"])

    def test_public_label_measurable_subgroup_membership_and_rounded_response_rate(self):
        from clinical_space import clinical_profile
        profile=clinical_profile("capivasertib")
        observations={row["id"]:row for row in profile["observations"]}
        totals=observations["pfs-median"]["denominator"]
        response=observations["orr"]
        self.assertEqual(response["source"]["locator"],"§14 Table 7")
        # Endpoint = membership in the published ORR denominator, in each altered efficacy arm.
        groups=[binary(total,total,count,arm) for arm,total,count in
                zip(("active","placebo"),totals,response["denominator"])]
        inputs=sample(*groups)
        inputs["outcome"].update(id="included-in-measurable-disease-subgroup",time="baseline")
        out=self.result(inputs)
        delta=Fraction(132,155)-Fraction(124,134)
        self.assertEqual(out["bounds_exact"],[str(delta),str(delta)])
        # The published rounded ORR percentages alone do not specify integer response counts.
        for total,reported in zip(response["denominator"],response["value"]):
            group=dict(id="measurable",n_total=total,n_observed=total,observed_mean=reported,lower=0,upper=1)
            declined=decision_lab.execute("M06",sample(group))
            self.assertIn("noninteger_observed_events",declined["reason"])
