"""Exact geometry and deduplicated observational bounds, checked independently."""
import itertools
import json
import math
import unittest

from cohort_geometry import geometry_case, geometry_example


def frame():
    return dict(id="frame",index_event="baseline",count_unit="unique_patients")


def numeric_domain(lo=None,hi=None):
    return dict(type="real", unit="u", lower=lo, upper=hi, lower_closed=lo is not None, upper_closed=hi is not None)


def band(a,b,low=True,high=False):
    return dict(op="between",field="x",lower=a,upper=b,lower_closed=low,upper_closed=high)


def geometry(left,right,domains=None,**extra):
    return geometry_case(dict(frame=frame(),domains=domains or {"x":numeric_domain()},left=left,right=right,**extra))


class Geometry(unittest.TestCase):
    def test_synthetic_example_deduplicates_without_turning_geometry_into_prevalence(self):
        r=geometry_case({})
        self.assertEqual(r["relation"]["kind"],"overlap")
        self.assertIsNone(r["population_estimate"])
        observed=r["observed"]
        self.assertEqual((len(r["inputs"]["patients"]),observed["distinct_patients"]),(5,4))
        c=observed["counts"]
        self.assertEqual((c["intersection"]["lower"],c["intersection"]["upper"]),(1,2))
        self.assertEqual((c["left"]["exact"],c["union"]["exact"]),(3,4))
        self.assertEqual(c["right"]["upper"],3)
        json.dumps(r,allow_nan=False)

    def test_every_endpoint_closure_at_touching_point(self):
        for ac,bc in itertools.product((False,True),repeat=2):
            r=geometry(band(1,2,True,ac),band(2,3,bc,True))
            present=ac and bc
            self.assertEqual(r["relation"]["intersection_nonempty"],present)
            self.assertEqual(r["relation"]["disjoint"],not present)
            proj=r["intersection"]["projections"]["x"]["intervals"]
            expected=[dict(lower=2,upper=2,lower_closed=True,upper_closed=True)] if present else []
            self.assertEqual(proj,expected)

    def test_subset_open_closed_singleton_empty(self):
        r=geometry(band(1,2,False,False),band(1,2,True,True))
        self.assertEqual(r["relation"]["kind"],"left_proper_subset")
        r=geometry(band(2,2,True,True),dict(op="eq",field="x",value=2))
        self.assertEqual(r["relation"]["kind"],"equal")
        r=geometry(band(2,2,False,True),dict(op="none"))
        self.assertEqual(r["relation"],dict(kind="equal",left_subset_right=True,right_subset_left=True,
                         disjoint=True,intersection_nonempty=False,left_empty=True,right_empty=True))

    def test_reconstruct_contiguous_and_punctured_intersection(self):
        r=geometry(band(18,65),band(45,80))
        self.assertEqual(r["intersection"]["projections"]["x"]["intervals"],
                         [dict(lower=45,upper=65,lower_closed=True,upper_closed=False)])
        notzero=dict(op="not",arg=dict(op="eq",field="x",value=0))
        r=geometry(notzero,dict(op="all"))
        bounds=r["intersection"]["projections"]["x"]["intervals"]
        self.assertEqual(bounds,[dict(lower=None,upper=0,lower_closed=False,upper_closed=False),
                                 dict(lower=0,upper=None,lower_closed=False,upper_closed=False)])

    def test_gap_between_adjacent_representable_floats_is_not_empty_on_reals(self):
        a,b=1.,math.nextafter(1.,2.)
        r=geometry(band(a,b,False,False),dict(op="all"))
        self.assertTrue(r["relation"]["intersection_nonempty"])
        self.assertFalse(r["regions"]["intersection"]["witness"]["x"]["lower_closed"])
        self.assertEqual(r["intersection"]["projections"]["x"]["intervals"][0]["upper"],b)

    def test_boolean_ast_exact_against_enumeration(self):
        domains={s:dict(type="categorical",values=["a","b","c"]) for s in ["x","z"]}
        left=dict(op="or",args=[dict(op="eq",field="x",value="a"),dict(op="eq",field="z",value="a")])
        right=dict(op="not",arg=dict(op="in",field="z",values=["b","c"]))
        patients=[dict(patient_id=x+z,values=dict(x=x,z=z)) for x,z in itertools.product("abc",repeat=2)]
        r=geometry(left,right,domains,patients=patients)
        self.assertEqual(r["relation"]["kind"],"right_proper_subset")
        self.assertEqual({q:c["exact"] for q,c in r["observed"]["counts"].items()},
                         dict(left=5,right=3,intersection=3,union=5))

    def test_joint_admissibility_and_unknown_compared_against_all_joint_completions(self):
        dom={s:dict(type="categorical",values=["a","b"]) for s in ("x","z")}
        x=dict(op="eq",field="x",value="a");z=dict(op="eq",field="z",value="a")
        same=dict(op="or",args=[dict(op="and",args=[x,z]),dict(op="and",args=[dict(op="not",arg=x),dict(op="not",arg=z)])])
        r=geometry(x,z,dom,admissible=same,patients=[dict(patient_id="p",values={"x":"a"})])
        self.assertEqual(r["relation"]["kind"],"equal")
        self.assertEqual(r["observed"]["counts"]["intersection"]["exact"],1)
        both=geometry(dict(op="all"),dict(op="all"),dom,admissible=same)
        self.assertFalse(both["intersection"]["projections_are_exact_product"])
        # Both sets separately possible, simultaneous membership impossible.
        r=geometry(x,dict(op="not",arg=z),dom,admissible=same,patients=[dict(patient_id="p",values={})])
        c=r["observed"]["counts"]
        self.assertEqual(c["intersection"]["exact"],0)
        self.assertEqual(c["union"]["exact"],1)
        self.assertEqual((c["left"]["lower"],c["left"]["upper"]),(0,1))

    def test_unknown_definition_missing_sample_empty_sample_and_conflicts(self):
        s=dict(op="all")
        self.assertEqual(geometry(None,s)["status"],"unresolved")
        self.assertIsNone(geometry(s,s)["observed"])
        self.assertEqual(geometry(s,s,patients=[])["observed"]["counts"]["intersection"]["exact"],0)
        self.assertEqual(geometry(s,s,admissible=dict(op="none"))["status"],"conflict")
        patients=[dict(patient_id="p",values={"x":1}),dict(patient_id="p",values={"x":2})]
        r=geometry(s,s,patients=patients)
        self.assertEqual(r["observed"]["conflicts"],["p"])
        self.assertIsNone(r["observed"]["counts"]["intersection"]["upper"])
        self.assertEqual(r["observed"]["distinct_patients"],1)

    def test_no_observed_overlap_with_nonempty_geometry(self):
        r=geometry(band(1,3),band(2,4),patients=[dict(patient_id="p",values={"x":1})])
        self.assertTrue(r["relation"]["intersection_nonempty"])
        self.assertEqual(r["observed"]["counts"]["intersection"]["exact"],0)

    def test_invalid_facts_validate_limited_work_abstains(self):
        bad=[dict(op="between",field="x",lower=None,upper=2,lower_closed=True,upper_closed=True),
             dict(op="eq",field="x",value=float("nan")),dict(op="eq",field="other",value="a")]
        for pred in bad:
            with self.assertRaises(ValueError):
                geometry(pred,dict(op="all"))
        domains={s:dict(type="categorical",values=[str(i) for i in range(32)]) for s in "abcd"}
        r=geometry(dict(op="all"),dict(op="all"),domains)
        self.assertEqual(r["status"],"unresolved")
        self.assertIsNone(r["relation"])
        f=geometry_example();f["frame"]["count_unit"]="episodes"
        with self.assertRaises(ValueError):geometry_case(f)


if __name__=="__main__":
    unittest.main()
