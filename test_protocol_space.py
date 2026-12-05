"""Registry truth fixtures are separate from implementation and never contact CT.gov."""
import copy
import hashlib
import json
import sqlite3
import unittest

import protocol_space as ps
from store import dump

NCT="NCT01234567"
AID=NCT.lower()
CAPTURE="2025-02-05T00:00:00.000000+00:00"
SECOND="2025-03-05T00:00:00.000000+00:00"
THIRD="2025-04-05T00:00:00.000000+00:00"
END="2025-05-01"
PROTOCOL={
    "identificationModule":{"nctId":NCT,"briefTitle":"Synthetic registry protocol"},
    "statusModule":{"overallStatus":"TERMINATED","whyStopped":"Futility","lastUpdatePostDateStruct":{"date":"2025-01-03"}},
    "conditionsModule":{"conditions":["Type 2 Diabetes Mellitus"]},
    "designModule":{"studyType":"INTERVENTIONAL","phases":["PHASE2"],"enrollmentInfo":{"count":76,"type":"ACTUAL"},
                    "designInfo":{"allocation":"RANDOMIZED","interventionModel":"PARALLEL","primaryPurpose":"TREATMENT",
                                  "maskingInfo":{"masking":"DOUBLE","whoMasked":["PARTICIPANT","INVESTIGATOR"]}}},
    "armsInterventionsModule":{"armGroups":[{"label":"A","type":"EXPERIMENTAL","interventionNames":["Drug: QA-A"]},
                                           {"label":"B","type":"ACTIVE_COMPARATOR","interventionNames":["Drug: QA-B"]},
                                           {"label":"C","type":"PLACEBO_COMPARATOR","interventionNames":["Drug: Placebo"]},
                                           {"label":"Placebo control (unclassified)"}],
                               "interventions":[{"type":"DRUG","name":"QA-A","description":"Technical narrative sentinel"},
                                                {"type":"DRUG","name":"QA-B"},{"type":"DRUG","name":"Placebo"}]},
    "outcomesModule":{"primaryOutcomes":[{"measure":"Change in glycated hemoglobin","timeFrame":"Week 24",
                                         "description":"Unreleased measurement procedure"}],
                      "secondaryOutcomes":[{"measure":"Total body weight"}]},
    "eligibilityModule":{"minimumAge":"18 Years","maximumAge":"75 Years","sex":"ALL","healthyVolunteers":False,"stdAges":["ADULT","OLDER_ADULT"],
                         "eligibilityCriteria":"Inclusion Criteria:\n\n* Written informed consent\n* Adults aged 18 years or older\n* Technical narrative sentinel\nExclusion Criteria:\n* ECOG performance status of 4"},
}


def record(protocol=None,aid=AID,at=CAPTURE,oid="fixture-1",**overrides):
    proto=copy.deepcopy(protocol or PROTOCOL)
    raw={"protocolSection":proto,"resultsSection":{"outcomeMeasuresModule":{"outcomeMeasures":[{"value":93.9,"unitOfMeasure":"percent"}]}}}
    body=dump(raw).encode()
    row=dict(id=oid,asset=aid,url=ps.PREFIX+proto["identificationModule"]["nctId"],source="ClinicalTrials.gov",body=body,
             hash=hashlib.sha256(body).hexdigest(),mime="application/json",captured=at,version_observed_at=at,source_state="archived")
    return dict(row,**overrides)


def run(row=None,**opts):
    return ps.profile(AID,dict({"as_of":END},**opts),row or record())


class ProtocolTruth(unittest.TestCase):
    def test_registered_counts_and_measures_are_not_observed_effects(self):
        for kind in ("ACTUAL","ESTIMATED"):
            proto=copy.deepcopy(PROTOCOL)
            proto["designModule"]["enrollmentInfo"]["type"]=kind
            out=run(record(proto))
            self.assertEqual(out["status"],"protocol_documented")
            enr=next(f for f in out["protocol_facts"] if f["role"]=="enrollment_count")
            self.assertEqual((enr["value"],enr["enrollment_type"],enr["unit"]),(76,kind,"participants"))
            self.assertTrue(enr["source"]["locator"].endswith("/enrollmentInfo/count"))
            self.assertEqual([(o["category"],o["time_frame"],o["value"]) for o in out["planned_outcomes"]],[("primary","Week 24",None),("secondary",None,None)])
            self.assertFalse(out["observations"] or out["bindings"] or out["replay_eligible"])
            self.assertEqual(out["semantic_binding"]["status"],"abstained")
            self.assertNotIn("93.9",json.dumps(out))
            self.assertIsNone(out["semantic_binding"]["estimand"])
            self.assertIsNone(out["semantic_binding"]["line_of_therapy"])

    def test_all_arms_kept_without_inventing_a_control_or_exposure(self):
        out=run()
        self.assertEqual([x["role"] for x in out["arms"]],["experimental","active_comparator","placebo_comparator","unknown"])
        self.assertEqual(len(out["interventions"]),3)
        self.assertIsNone(out["arms"][3]["type_source"])
        self.assertFalse(out["arms"][3]["intervention_names"])
        self.assertTrue(out["arms"][1]["type_source"]["locator"].endswith("armGroups/1/type"))
        self.assertNotIn("regimen_duration",out["scope"])
        self.assertEqual(out["scope"]["conditions"],["Type 2 Diabetes Mellitus"])
        self.assertNotIn("overall_survival",str(out["scope"]))

    def test_eligibility_limits_exact_excerpts_and_rule_source(self):
        out=run()["eligibility"]
        self.assertEqual([e["text"] for e in out["original_excerpts"]],["Written informed consent","Adults aged 18 years or older","ECOG performance status of 4"])
        self.assertEqual([e["section"] for e in out["original_excerpts"]],["inclusion","inclusion","exclusion"])
        self.assertEqual(out["original_excerpts"][0]["line"],3)
        self.assertEqual(next(i["value"] for i in out["structured_rules"] if i["field"]=="healthyVolunteers"),False)
        self.assertFalse(out["complete"])
        self.assertEqual(out["patient_eligibility"],"unassessed")
        self.assertNotIn("narrative sentinel",json.dumps(out))

    def test_fail_closed_on_unverified_clock_bytes_linkage_or_raw_format(self):
        intact=record()
        for change in ({"body":intact["body"]+b" "},{"source":"Other"},{"asset":"other"},{"source_state":"withdrawn"},
                       {"version_observed_at":"2026-01-03T00:00:00+00:00"},{"url":"https://clinicaltrials.gov/study/NCT99999999"},
                       {"mime":"application/xml"},{"captured":"2025-02-05T00:00:00"},{"source_state":"contested"},
                       {"version_observed_at":"2024-01-01T00:00:00+00:00"}):
            result=run(dict(intact,**change))
            self.assertNotEqual(result["status"],"protocol_documented")
            self.assertFalse(result["protocol_facts"] or result["provenance"])
        fake=copy.deepcopy(PROTOCOL);fake["identificationModule"]["nctId"]="NCT99999999"
        self.assertEqual(run(record(fake))["status"],"source_linkage_mismatch")
        self.assertEqual(run(as_of="2010-01-01")["status"],"unavailable_as_of")
        self.assertEqual(run(study_id="NCT01234568")["status"],"source_linkage_mismatch")
        uncanonical=b" "+intact["body"]
        self.assertEqual(run(dict(intact,body=uncanonical,hash=hashlib.sha256(uncanonical).hexdigest()))["status"],"noncanonical_snapshot")
        for field in ("lastUpdatePostDateStruct","resultsFirstPostDateStruct"):
            fake=copy.deepcopy(PROTOCOL);fake["statusModule"][field]={"date":"2025-06-05"}
            self.assertEqual(run(record(fake))["status"],"source_time_unverified")
        with self.assertRaises(ValueError):run(as_of="2024-01-01T00:00:00")

    def test_nominal_fields_only_and_no_unscoped_criterion_or_nested_prose(self):
        proto=copy.deepcopy(PROTOCOL)
        proto["eligibilityModule"]["eligibilityCriteria"]="Inclusion Criteria:\nOnly for part C:\n* Written informed consent\nExclusion Criteria:\n* Patient: address\n  - Adults aged 18 years or older"
        proto["armsInterventionsModule"]["interventions"].extend([{"type":"DRUG","name":"Instructions; second sentence"},
                              {"type":"PROCEDURE","name":"See https://invalid.example/path"}])
        proto["outcomesModule"]["primaryOutcomes"].append({"measure":"Technical prose; continue","description":"Narrative withheld"})
        proto["contactsLocationsModule"]={"centralContacts":[{"name":"Private person sentinel"}]}
        out=run(record(proto))
        self.assertFalse(out["eligibility"]["original_excerpts"])
        for text in ("https://invalid.example","Narrative withheld","Technical prose","Private person sentinel","Unreleased measurement","Technical narrative sentinel"):
            self.assertNotIn(text,json.dumps(out))

    def test_negative_status_and_registered_reason_without_effect_estimate(self):
        signals=run()["registry_signals"]
        self.assertEqual([s["code"] for s in signals],["terminated","futility_reported"])
        self.assertEqual(signals[1]["source"]["locator"],"/protocolSection/statusModule/whyStopped")
        for reason in ("not stopped for futility","A long unreviewed narrative",None):
            proto=copy.deepcopy(PROTOCOL);proto["statusModule"]["whyStopped"]=reason
            self.assertEqual([x["code"] for x in run(record(proto))["registry_signals"]],["terminated"])
        proto=copy.deepcopy(PROTOCOL);proto["statusModule"]["overallStatus"]="COMPLETED"
        self.assertFalse(run(record(proto))["registry_signals"])

    def test_missing_and_invalid_fields_remain_unknown(self):
        proto={"identificationModule":{"nctId":NCT},"eligibilityModule":{"minimumAge":"eighteen", "healthyVolunteers":"false"},
               "designModule":{"enrollmentInfo":{"count":True,"type":"ACTUAL"}},"outcomesModule":{}}
        out=run(record(proto))
        self.assertEqual(out["status"],"protocol_documented")
        self.assertFalse(out["protocol_facts"] or out["planned_outcomes"] or out["eligibility"]["structured_rules"])
        self.assertEqual(out["approval_status"],"unknown_from_registry_protocol")
        self.assertIsNone(out["semantic_binding"]["treatment_effect"])
        self.assertGreaterEqual(len(out["unknowns"]),4)

    def test_long_formal_measure_can_retain_registry_scope(self):
        label=("Number of participants with one or more reported events during the prespecified "
               "follow-up period in either of the two randomized groups, summarized by visit and by group")
        self.assertGreater(len(label.split()),24)
        p=copy.deepcopy(PROTOCOL)
        p["outcomesModule"]["primaryOutcomes"]=[dict(measure=label),dict(measure=label.replace("Number of participants","Unclassified free text"))]
        rows=[x for x in run(record(p))["planned_outcomes"] if x["category"]=="primary"]
        self.assertEqual([x["measure"] for x in rows],[label])
        self.assertIsNone(rows[0]["value"])

    def test_all_pointers_resolve_in_verified_snapshot(self):
        row=record()
        data=json.loads(row["body"]);out=run(row)
        def walk(v):
            if isinstance(v,list):
                for ch in v:yield from walk(ch)
            elif isinstance(v,dict):
                if "locator" in v and "hash" in v:yield v
                for ch in v.values():yield from walk(ch)
        refs=list(walk(out));self.assertGreater(len(refs),25)
        for ref in refs:
            self.assertEqual((ref["hash"],ref["id"]),(row["hash"],row["id"]))
            cur=data
            for part in ref["locator"][1:].split("/"):cur=cur[int(part)] if isinstance(cur,list) else cur[part]
            self.assertIsNotNone(cur)

    def test_temporal_source_selection_uses_reobservation_and_withdrawal(self):
        c=sqlite3.connect(":memory:")
        self.addCleanup(c.close);c.row_factory=sqlite3.Row
        c.executescript("""
          CREATE TABLE observation(id TEXT,asset TEXT,source TEXT,url TEXT,hash TEXT,captured TEXT);
          CREATE TABLE snapshot(hash TEXT,body BLOB,mime TEXT);
          CREATE TABLE discovery_visit(observation_id TEXT,at TEXT);
          CREATE TABLE knowledge_source_state(observation TEXT,at TEXT,status TEXT);
        """)
        def add(row):
            c.execute("INSERT INTO observation VALUES(?,?,?,?,?,?)",tuple(row[k] for k in ("id","asset","source","url","hash","captured")))
            c.execute("INSERT INTO snapshot VALUES(?,?,?)",(row["hash"],row["body"],row["mime"]))
        x=record(aid="research-group");p=copy.deepcopy(PROTOCOL);p["statusModule"]["overallStatus"]="COMPLETED"
        y=record(p,aid="research-group",oid="fixture-2",at=SECOND)
        add(x);add(y)
        c.execute("INSERT INTO discovery_visit VALUES(?,?)",(x["id"],THIRD))
        for at,expected in ((CAPTURE,"terminated"),(SECOND,None),(THIRD,"terminated")):
            out=ps.protocol_profile(c,"research-group",{"as_of":at})
            self.assertEqual(next((s["code"] for s in out["registry_signals"]),None),expected)
        c.execute("INSERT INTO knowledge_source_state VALUES(?,?,?)",(x["id"],"2025-04-12T00:00:00.000000+00:00","superseded"))
        self.assertEqual(ps.protocol_profile(c,"research-group",{"as_of":END})["status"],"source_inactive_at_cutoff")
        self.assertEqual(ps.protocol_profile(c,"research-group",{"as_of":"2015-01-01"})["status"],"source_unavailable")
        p["identificationModule"]["nctId"]="NCT00000012";add(record(p,aid="research-group",oid="third"))
        multi=ps.protocol_profile(c,"research-group",{"as_of":SECOND})
        self.assertEqual(multi["status"],"study_selection_required")
        self.assertEqual(multi["available_studies"],["NCT00000012",NCT])
        single=ps.protocol_profile(c,"research-group",{"as_of":SECOND,"study_id":"NCT00000012"})
        self.assertEqual((single["status"],single["study_id"]),("protocol_documented","NCT00000012"))

if __name__=="__main__":
    unittest.main()
