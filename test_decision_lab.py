"""Independent numeric oracles for the original 35 metrics and 20 formal methods."""
import itertools
import json
import math
from pathlib import Path
import unittest

from decision_lab import METHODS, catalogue, execute


# Expected values transcribed independently from Phase 0 method_registry.json.
EXPECTED = {
    "CD-01": ("path_rate", .4), "CD-02": ("ratio", 2), "CD-03": ("historical_rr", 2),
    "CD-04": ("median_difference", 4), "CD-05": ("stop_rate", .1), "CD-06": ("tested_positive_rate", .25),
    "UMN-01": ("eligible_inflow", 100), "UMN-02": ("grade", None), "UMN-03": ("supply_status", "unknown"),
    "UMN-04": ("qaly", .4), "UMN-05": ("hours_total", 8),
    "PP-01": ("unresolved", 1), "PP-02": ("classification", "uncertain"), "PP-03": ("qed", .5),
    "PP-04": ("conditional_rnpv", 0), "PP-05": ("value", 18),
    "FC-01": ("lag_days", 28), "FC-02": ("hhi", .52), "FC-03": ("last_documented_restriction_year", 2030),
    "FC-04": ("comparator", "Y"), "FC-05": ("displacement_upper", .2),
    "CMC-01": ("dose_number", .4), "CMC-02": ("lls", 4), "CMC-03": ("pmi", 25),
    "CMC-04": ("microgram_m3", 1), "CMC-05": ("measured_ng_day", 6), "CMC-06": ("coverage", False),
    "REG-01": ("grant_status", "unknown"), "REG-02": ("comparable_precedent", False),
    "REG-03": ("eventual_rate", .8), "REG-04": ("listed", "unknown"),
    "COM-01": ("first_year", 2), "COM-02": ("inmb", 50), "COM-03": ("budget_delta", 100), "COM-04": ("interpolated", 13/7),
    "M01": ("r2", .25), "M02": ("standardized_rd", .175), "M03": ("covariance", [[2,2],[2,5]]),
    "M04": ("mean", .7), "M05": ("scenario_mean", 3.5), "M06": ("risk_bounds", [.3,.7]),
    "M07": ("posterior", .4), "M08": ("variance", .5), "M09": ("marginal_bounds", [.24,.38]),
    "M10": ("conflict", 1), "M11": ("value", 2.5), "M12": ("assurance", .35),
    "M13": ("reference_rate", .3), "M14": ("ipw_rate", .5), "M15": ("interval_score", 12),
    "M16": ("eu_actions", ["A"]), "M17": ("rank1", {"A":.5,"B":.5}), "M18": ("flexible", 5),
    "M19": ("minimax_actions", ["B"]), "M20": ("enbs", -1),
}


def modified(key, **overrides):
    args = dict(METHODS[key]["example"], **overrides)
    return execute(key,args)


class DecisionLab(unittest.TestCase):
    def assert_value(self, actual, expected):
        if isinstance(expected, list):
            self.assertEqual(len(actual), len(expected))
            for a,b in zip(actual,expected):
                self.assert_value(a,b)
        elif type(expected) in (float,int):
            self.assertTrue(math.isclose(actual, expected, abs_tol=1e-10, rel_tol=1e-10), (actual,expected))
        else:
            self.assertEqual(actual, expected)

    def test_numeric_and_gate_oracles_all_55(self):
        self.assertEqual(set(METHODS), set(EXPECTED))
        for key,(field,expected) in EXPECTED.items():
            with self.subTest(key=key):
                response=execute(key)
                self.assertIn(response["status"],("calculated","documentary"))
                self.assertEqual(response["input_basis"],"synthetic_fixture")
                self.assert_value(response["result"][field],expected)
                json.dumps(response, allow_nan=False)

    def test_catalogue_schema_and_source_binding(self):
        records=[dict(id=k, name="N"+k, sources=[{"id":"src","locator":k}],
                      independent_fixture_oracle="evaluator-only") for k in EXPECTED]
        rows=catalogue({"records":records})
        self.assertEqual(len(rows),55)
        self.assertEqual(len({r["id"] for r in rows}),55)
        self.assertNotIn("evaluator-only",json.dumps(rows))
        for r in rows:
            self.assertEqual(r["sources"][0]["locator"],r["id"])
            self.assertEqual(set(r["inputs"]["required"]),set(r["example"]))
            payload=execute(r["id"],r["example"])
            self.assertEqual(set(r["outputs"]["properties"]),set(payload["result"]))
            self.assertTrue(r["scope"])
            self.assertTrue(r["formula"])
        first=rows[0]
        first["example"].clear()
        self.assertTrue(METHODS[first["id"]]["example"])

    def test_all_methods_abstain_on_missing_or_extra_and_unknown_id(self):
        for key in METHODS:
            self.assertEqual(execute(key,{})["status"],"abstained")
            self.assertEqual(modified(key, extra=True)["status"],"abstained")
        self.assertEqual(execute("M99")["status"],"abstained")

    def test_boundary_and_unsupported_inferences(self):
        for key,overrides in [
            ("CD-01",{"complete":False}), ("CD-01",{"mature_totals":[10,7]}),
            ("CD-03",{"s0":0}), ("CD-04",{"matched_estimand":False}), ("UMN-01",{"nested":False}),
            ("M01",{"daa":0}), ("M01",{"dab":100}), ("M04",{"compatible":False}),
            ("M10",{"cluster1":"B"}), ("M10",{"independent":False}), ("M12",{"prior_justified":False}),
            ("M13",{"complete":False}), ("M14",{"inclusion":[1,0,.5]}), ("M19",{"utilities":{"A":[2],"B":[1,4]}}),
            ("M20",{"signals_given_state":[[.4,.4],[0,1]]}), ("PP-04",{"accounting_verified":False}),
            ("CMC-03",{"output_mass":1e-320}), ("CMC-04",{"mg_m3":float("inf")}),
            ("REG-02",{"matches":[True,1,True,True]}), ("UMN-02",{"validated_form":"yes"}),
        ]:
            with self.subTest(key=key,overrides=overrides):
                out=modified(key,**overrides)
                self.assertEqual(out["status"],"abstained")
                self.assertIsNone(out["result"])
                self.assertTrue(out["reason"])
        self.assertIsNone(modified("COM-02",delta_qaly=0)["result"]["icer"])
        self.assertIsNone(execute("M10")["result"]["mass"])
        self.assertIsNone(modified("M07",likelihood=0,other_likelihood=0)["result"]["posterior"])
        self.assertIsNone(execute("CD-04")["result"]["hazard_ratio"])

    def test_m02_confounded_historical_case_and_positive_control(self):
        old=execute("M02",dict(effects=[.6],target_weights=[1],observed=[True],exchangeable=True))
        self.assertEqual(old["status"],"abstained")
        # Same target/source case mix. Severe cases always experience the outcome.
        # Crude effect 40/50−10/50=.6. Correct within-severity contrasts are both 0.
        p=dict(treated_events=[40,0],treated_totals=[40,10],control_events=[10,0],
               control_totals=[10,40],target_weights=[.5,.5])
        self.assertEqual(modified("M02",**p)["result"]["standardized_rd"],0)
        gates=METHODS["M02"]["example"]["gates"]
        for gate in gates:
            failure=modified("M02",**p,gates=dict(gates,**{gate:False}))
            self.assertEqual(failure["status"],"abstained")
        self.assertEqual(modified("M02",control_totals=[10,0],control_events=[1,0])["status"],"abstained")
        allow=modified("M02",control_totals=[10,0],control_events=[1,0],target_weights=[1.,0])
        self.assertEqual(allow["result"]["standardized_rd"],.1)
        self.assertEqual(modified("M02",gates={"exchangeable":True})["status"],"abstained")

    def test_partial_identification_enumeration(self):
        for n in range(1,7):
            for tested in range(n+1):
                for observed in range(tested+1):
                    complete=[(observed+sum(w))/n for w in itertools.product((0,1), repeat=n-tested)]
                    out=execute("M06",dict(population=n,observed=tested,events=observed))
                    self.assertEqual(out["result"]["risk_bounds"],[min(complete),max(complete)])

    def test_smaa_winner_area_ties_and_shift(self):
        self.assertEqual(modified("M17",weight_bounds=[.5,1])["result"]["rank1"],{"A":1,"B":0})
        r=modified("M17",criteria={"A":[1,2],"B":[1,2]})["result"]
        self.assertEqual(r,dict(rank1={"A":.5,"B":.5},tie_probability=1.))
        x=modified("M17",criteria={"A":[2,0],"B":[0,1]})["result"]["rank1"]["A"]
        self.assertAlmostEqual(x,2/3)

    def test_distinct_decision_criteria_and_limited_information(self):
        self.assertEqual(modified("M16",probabilities=None)["result"]["maximin_actions"],["B"])
        self.assertIsNone(modified("M16",probabilities=None)["result"]["expected"])
        self.assertEqual(execute("M19")["result"]["worst_regret"],{"A":6,"B":4})
        none=modified("M20",signals_given_state=[[.5,.5],[.5,.5]])["result"]
        self.assertEqual(none,{"evpi":5,"evsi":0,"enbs":-6})
        partial=modified("M20",signals_given_state=[[.75,.25],[.25,.75]])["result"]
        self.assertEqual(partial,{"evpi":5,"evsi":2.5,"enbs":-3.5})

    def test_result_envelopes_across_variants(self):
        # Structural checker for exactly the JSON Schema subset emitted by the catalogue.
        def matches(value,schema):
            if "const" in schema and value!=schema["const"]:return False
            if "enum" in schema and value not in schema["enum"]:return False
            if "oneOf" in schema and sum(matches(value,s) for s in schema["oneOf"])!=1:return False
            if "anyOf" in schema and not any(matches(value,s) for s in schema["anyOf"]):return False
            t=schema.get("type")
            actual="null" if value is None else {bool:"boolean",list:"array",dict:"object",str:"string",int:"integer",float:"number"}[type(value)]
            accepted=t if isinstance(t,list) else [t]
            if t and actual not in accepted and not (actual=="integer" and "number" in accepted):return False
            if actual in ("number","integer"):
                return math.isfinite(value) and schema.get("minimum",value)<=value<=schema.get("maximum",value)
            if actual=="array":
                return schema.get("minItems",0)<=len(value)<=schema.get("maxItems",len(value)) and all(matches(v,schema.get("items",{})) for v in value)
            if actual=="object":
                if not set(schema.get("required",[]))<=set(value):return False
                props=schema.get("properties",{})
                for k,v in value.items():
                    sub=props.get(k,schema.get("additionalProperties",{}))
                    if sub is False or not matches(v,sub):return False
            return True

        rows=catalogue([{"id":k} for k in EXPECTED])
        branches={
            "CD-06":[dict(tested=0,positive=0)],
            "M02":[dict(treated_totals=[10,0],treated_events=[2,0],target_weights=[1,0])],
            "M07":[dict(likelihood=0,other_likelihood=0)],
            "M10":[dict(mass1=[.3,.5,.2],mass2=[.7,0,.3])],
            "M15":[dict(probability=0,event=1),dict(probability=1,event=0)],
            "M16":[dict(probabilities=None),dict(utilities={"A":[3,3],"B":[3,3]})],
            "M19":[dict(aspiration=-90)],"PP-05":[dict(budget=0)],
            "COM-02":[dict(delta_qaly=0),dict(delta_cost=-1),dict(delta_qaly=-1)],
            "COM-04":[dict(flows=[-1,-1]),dict(uniform=False),dict(flows=[0])],
        }
        for r in rows:
            key=r["id"]
            observed=[execute(key),execute(key,{}),modified(key,extra=True)]
            observed.extend(modified(key,**variant) for variant in branches.get(key,[]))
            for response in observed:
                self.assertTrue(matches(response,r["response_schema"]),(key,response))
        # Deliberately corrupt a nested field to demonstrate the checker rejects wrong variants.
        row=next(r for r in rows if r["id"]=="M02")
        wrong=execute("M02")
        wrong["result"]["stratum_rd"]=["invalid"]
        self.assertFalse(matches(wrong,row["response_schema"]))

    def test_phase_zero_file_when_present(self):
        from store import PLAN
        registry=PLAN/"method_registry.json"
        if registry.is_file():
            rows=catalogue(json.loads(registry.read_text())["records"])
            self.assertEqual({row["id"] for row in rows},set(EXPECTED))
            self.assertTrue(all(row["sources"] for row in rows))


if __name__=="__main__":
    unittest.main()
