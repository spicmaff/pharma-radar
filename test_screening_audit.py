from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import screening_audit as audit
import research
import store


def frame_data(ns,nr):
    return [{"record_id":f"{prefix}-{k:03}","stratum":s} for s,prefix,N in
            (("selected","s",ns),("rejected","r",nr)) for k in range(N)]


def assess(ns,nr,ss,sr,ys,yr):
    frame=frame_data(ns,nr)
    strata,draw=audit.design_sample(frame,dict(selected=ss,rejected=sr),"frozen-seed",audit.digest(frame))
    labels={}
    for s,values in (("selected",ys),("rejected",yr)):
        group=[r for r in draw if r["stratum"]==s]
        labels.update({r["record_id"]:v for r,v in zip(group,values)})
    return audit.estimates(frame,strata,draw,labels)


class ExactDesign(unittest.TestCase):
    def test_sa03_positive_and_sampling_only(self):
        ys=["relevant"]*5+["irrelevant"]*5
        a=assess(100,100,10,10,ys,ys)
        self.assertEqual(a["totals"]["true_positive"]["estimate"],50)
        self.assertEqual(a["totals"]["false_negative"]["estimate"],50)
        self.assertEqual(a["recall"]["estimate"],.5)
        self.assertEqual(a["precision"]["estimate"],.5)
        self.assertAlmostEqual(a["totals"]["false_negative"]["sampling_se"],(250.)**.5)
        self.assertAlmostEqual(a["recall"]["sampling_se"],(.0125)**.5)
        self.assertIsNone(a["method"]["population_outside_frame"])

    def test_unequal_inclusion_probabilities_weight_both_sides(self):
        a=assess(100,200,10,10,["relevant"]*8+["irrelevant"]*2,["relevant"]*2+["irrelevant"]*8)
        self.assertEqual(a["totals"]["true_positive"]["estimate"],80)
        self.assertEqual(a["totals"]["false_negative"]["estimate"],40)
        self.assertAlmostEqual(a["recall"]["estimate"],2/3)
        self.assertAlmostEqual(a["precision"]["estimate"],.8)

    def test_census_immutable_labels_and_unidentifiable_variance(self):
        a=assess(2,2,2,2,["relevant","irrelevant"],["relevant","irrelevant"])
        self.assertEqual(a["recall"]["sampling_se"],0)
        self.assertEqual(a["recall"]["bounds"],dict(lower=.5,upper=.5,denominator_may_be_zero=False))
        small=assess(3,3,1,1,["relevant"],["irrelevant"])
        self.assertEqual(small["recall"]["estimate"],1)
        self.assertIsNone(small["recall"]["sampling_se"])

    def test_sharp_bounds_verified_against_all_binary_completions(self):
        for ns,nr,xs,xr in [(4,3,["relevant","unresolved"],["irrelevant"]), (0,3,[],[]),
                              (3,0,[],[]),(0,0,[],[]),(2,2,["irrelevant"]*2,["irrelevant"]*2)]:
            a=assess(ns,nr,len(xs),len(xr),xs,xr)
            observed=xs.count("relevant"),xr.count("relevant")
            unknown=(ns-observed[0]-xs.count("irrelevant"),nr-observed[1]-xr.count("irrelevant"))
            vals=[];zero=False
            for u,v in product(range(unknown[0]+1),range(unknown[1]+1)):
                tp,fn=observed[0]+u,observed[1]+v
                if tp+fn:vals.append(tp/(tp+fn))
                else:zero=True
            self.assertEqual(a["recall"]["bounds"],dict(lower=min(vals) if vals else None,
                             upper=max(vals) if vals else None,denominator_may_be_zero=zero))

    def test_nonresponse_zero_support_and_zero_denominator(self):
        a=assess(5,5,2,0,["relevant","irrelevant"],[])
        self.assertEqual(a["recall"]["state"],"zero_support")
        self.assertIsNone(a["recall"]["estimate"])
        a=assess(5,5,2,2,["relevant","unresolved"],["irrelevant"])
        self.assertEqual(a["recall"]["state"],"incomplete_or_unresolved")
        self.assertEqual(a["totals"]["true_positive"]["unresolved"],1)
        self.assertEqual(a["totals"]["false_negative"]["pending"],1)
        self.assertIsNone(a["recall"]["estimate"])
        a=assess(5,5,2,2,["irrelevant"]*2,["irrelevant"]*2)
        self.assertEqual(a["recall"]["state"],"zero_estimated_relevant_denominator")
        self.assertIsNone(a["recall"]["estimate"])

    def test_replay_and_weight_integrity(self):
        f=frame_data(11,17)
        sizes={"selected":4,"rejected":6}
        h=audit.digest(f)
        s,draw=audit.design_sample(f,sizes,"B",h)
        self.assertEqual((s,draw),audit.design_sample(f[::-1],sizes,"B",h))
        self.assertNotEqual(draw,audit.design_sample(f,sizes,"C",h)[1])
        self.assertEqual(len(set(x["record_id"] for x in draw)),10)
        self.assertEqual(s["rejected"]["probability_fraction"],[6,17])
        for k,v in (("weight",1),("stratum","rejected"),("probability_fraction",[2,9])):
            mod=deepcopy(draw)
            mod[0][k]=v
            with self.assertRaises(ValueError):audit.estimates(f,s,mod,{})
        bad_strata=deepcopy(s)
        bad_strata["selected"]["weight"]=3
        with self.assertRaises(ValueError):audit.estimates(f,bad_strata,draw,{})
        with self.assertRaises(ValueError):audit.design_sample(f,{"selected":12,"rejected":1},"B",h)


class ArchiveCase(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        loc=patch.object(store,"DATA",Path(tmp.name))
        loc.start();self.addCleanup(loc.stop)
        research.seed()
        with patch.object(store,"now",return_value="2025-01-03T11:00:00+00:00"),store.db(True) as c:
            for n in range(3):
                rid=f"NCT1234567{n}"
                x={"protocolSection":{"identificationModule":{"nctId":rid,"briefTitle":f"Record {n}"},
                                      "statusModule":{"overallStatus":"RECRUITING","lastUpdatePostDateStruct":{"date":"2025-01-02"}},
                                      "designModule":{"phases":["PHASE2" if n<2 else "PHASE3"]},
                                      "armsInterventionsModule":{"interventions":[{"type":"DRUG","name":"Investigational A"}]}}}
                _,_,oid,_,_=research.ingest(c,x)
                for seq,dt in enumerate(("2025-01-03T11:02:00+00:00","2025-01-08T11:02:00+00:00")):
                    run_id=f"run{n}-{seq}"
                    c.execute("INSERT INTO run(id,kind,status,created,finished,config,cap) VALUES(?,?,?,?,?,?,?)",
                              (run_id,"synthetic-acquisition","complete",dt,dt,'{"query":"synthetic"}',1))
                    c.execute("INSERT INTO members VALUES(?,?,?,?)",(run_id,rid,rid.lower(),oid))
        self.p=dict(before="2025-01-01",after="2025-01-05",seed="test-seed",sample_sizes={"selected":1,"rejected":1},
                    rubric="Independently assess the documented study against the question.",screen_assignee="review-a",adjudicator="review-b")

    def test_routing_frame_receipt_and_phased_blind_labeling(self):
        a=audit.dispatch("create",self.p)
        self.assertEqual(a["design"]["strata"]["selected"]["N"],2)
        self.assertEqual(a["design"]["strata"]["rejected"]["N"],1)
        self.assertEqual(len(a["context"]["acquisition_receipts"]),3)
        self.assertTrue(all(x["finished"].startswith("2025-01-03") for x in a["context"]["acquisition_receipts"]))
        self.assertEqual(audit.dispatch("create",self.p)["id"],a["id"])
        self.assertEqual(len(audit.dispatch("list",{})["audits"]),1)
        self.assertEqual(a["estimates"]["recall"]["bounds"]["upper"],1)
        work=audit.dispatch("worklist",dict(id=a["id"],assignee="review-a"))["items"]
        self.assertEqual(len(work),2)
        self.assertEqual(audit.dispatch("worklist",dict(id=a["id"],assignee="review-b"))["items"],[])
        self.assertFalse(any({"stratum","weight","decision","disposition","judgments"}.intersection(x) for x in work))
        payload=dict(id=a["id"],record_id=work[0]["record_id"],role="screen",assignee="review-a",rationale="Synthetic test only.",
                     decision="irrelevant",evidence_ref="synthetic-review-note-1",evidence_sha256="a"*64,frame_sha256=a["frame_sha256"])
        second=dict(payload,role="adjudication",assignee="review-b",decision="relevant",evidence_sha256="b"*64,
                    evidence_ref="synthetic-independent-note")
        with self.assertRaises(ValueError):audit.dispatch("label",second)
        self.assertFalse(audit.dispatch("label",payload)["replayed"])
        self.assertTrue(audit.dispatch("label",payload)["replayed"])
        for update in ({"decision":"relevant"},{"stratum":"other"},{"weight":.33},{"frame_sha256":"b"*64},
                       {"record_id":"not-in-draw"},{"evidence_sha256":"invalid"}):
            with self.assertRaises(ValueError):audit.dispatch("label",dict(payload,**update))
        blind=audit.dispatch("worklist",dict(id=a["id"],assignee="review-b"))
        self.assertEqual(len(blind["items"]),1)
        self.assertNotIn("Synthetic test only.",str(blind))
        self.assertNotIn("irrelevant",str(blind))
        with self.assertRaises(ValueError):audit.dispatch("label",dict(second,evidence_sha256="a"*64))
        audit.dispatch("label",second)
        reload=audit.dispatch("status",{"id":a["id"]})
        self.assertEqual(reload["progress"],dict(sampled=2,screened=1,adjudicated=1,unresolved=0))
        with store.db(True) as c:
            for cmd in ("DELETE FROM screening_judgment","UPDATE screening_audit SET created='bad'"):
                with self.assertRaises(sqlite3.IntegrityError):c.execute(cmd)

    def test_filters_size_actor_freeze(self):
        filtered=dict(self.p,filters={"phase":"PHASE3"},sample_sizes={"selected":0,"rejected":1})
        r=audit.dispatch("create",filtered)
        self.assertEqual(len(r["frame"]),1)
        self.assertEqual(r["context"]["filters"],{"phase":"PHASE3"})
        self.assertEqual(r["estimates"]["precision"]["bounds"],[None,None])
        omitted=deepcopy(filtered)
        del omitted["seed"]
        first=audit.dispatch("create",omitted)
        second=audit.dispatch("create",omitted)
        self.assertEqual(first["design"]["seed_source"],"server_os_random")
        self.assertEqual(first,second)
        for extra in ({"assignee":"review-a"},{"expected_labels":{}},{"adjudicator":"review-a"},{"after":"2199-01-01"},
                      {"sample_sizes":{"selected":3,"rejected":0}},{"filters":{"before":"2020-01-01"}}):
            with self.assertRaises(ValueError):audit.dispatch("create",dict(self.p,**extra))

    def test_concurrent_retry_creates_one_draw_and_one_immutable_response(self):
        body=dict(self.p)
        del body["seed"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            a,b=list(pool.map(lambda _:audit.dispatch("create",body),range(2)))
            self.assertEqual(a,b)
            self.assertEqual(len(audit.dispatch("list",{})["audits"]),1)
            note=dict(id=a["id"],record_id=a["sample"][0]["record_id"],role="screen",assignee="review-a",
                      decision="unresolved",rationale="Synthetic test only.",evidence_ref="synthetic-document",
                      evidence_sha256="b"*64,frame_sha256=a["frame_sha256"])
            x,y=list(pool.map(lambda _:audit.dispatch("label",note),range(2)))
            self.assertEqual({x["replayed"],y["replayed"]},{False,True})
            self.assertEqual(audit.dispatch("status",{"id":a["id"]})["progress"]["screened"],1)

    def test_isolated_sa03_through_both_roles_and_normal_status(self):
        frame=[dict(r,name=r["record_id"],url="https://example.invalid/synthetic",
                    source_ref={"source":"synthetic"}) for r in frame_data(100,100)]
        context={"before":"2025-01-01","after":"2025-01-05","scope":"isolated_SA03_test"}
        with patch.object(audit,"freeze_frame",return_value=(frame,context)):
            a=audit.dispatch("create",dict(self.p,sample_sizes={"selected":10,"rejected":10}))
        screen=audit.dispatch("worklist",{"id":a["id"],"assignee":"review-a"})
        self.assertEqual(len(screen["items"]),20)
        self.assertNotIn("relevant",str(screen["items"]))
        for role,actor in (("screen","review-a"),("adjudication","review-b")):
            for h in audit.STRATA:
                sampled=[item["record_id"] for item in a["sample"] if item["stratum"]==h]
                for i,rid in enumerate(sampled):
                    source=["synthetic_sa03",role,rid]
                    audit.dispatch("label",dict(id=a["id"],record_id=rid,role=role,assignee=actor,
                        decision="relevant" if i<5 else "irrelevant",rationale="Isolated SA-03 synthetic oracle.",
                        evidence_ref="/".join(source),evidence_sha256=audit.digest(source),frame_sha256=a["frame_sha256"]))
        saved=audit.dispatch("status",{"id":a["id"]})
        self.assertEqual(saved["progress"],dict(sampled=20,screened=20,adjudicated=20,unresolved=0))
        self.assertEqual(saved["estimates"]["recall"]["estimate"],.5)
        self.assertEqual(saved["estimates"]["totals"]["true_positive"]["estimate"],50)
        self.assertEqual(saved["estimates"]["totals"]["false_negative"]["estimate"],50)
