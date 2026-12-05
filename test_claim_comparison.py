from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import claim_comparison as cmp
import clinical_papers as papers
import evidence_chain as chain
import store

A="nct04881760"
B="nct05051579"
C="nct03318523"
FIRST="2025-01-03T11:00:00.000000+00:00"
SECOND="2025-01-04T11:00:00.000000+00:00"
AFTER="2025-01-05T00:00:00.000000+00:00"


class StoredClaimTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        loc=patch.object(store,"DATA",Path(tmp.name));loc.start();self.addCleanup(loc.stop)
        store.init()
        self.c=sqlite3.connect(Path(tmp.name)/"radar.sqlite3",isolation_level=None)
        self.c.row_factory=sqlite3.Row
        self.addCleanup(self.c.close)
        chain.init(self.c)
        self.atoms={}

    def add(self,asset,source,url,doc):
        self.c.execute("INSERT OR IGNORE INTO asset(id,name,payload) VALUES(?,?,?)",(asset,asset,"{}"))
        body=store.dump(doc).encode()
        digest=hashlib.sha256(body).hexdigest()
        oid="obs-"+digest
        self.c.execute("INSERT OR IGNORE INTO snapshot VALUES(?,?,?)",(digest,body,"application/json"))
        self.c.execute("INSERT INTO observation VALUES(?,?,?,?,?,?,?)",(oid,asset,source,url,digest,FIRST,"{}"))
        row=dict(id=oid,asset=asset,source=source,url=url,hash=digest,captured=FIRST,body=body)
        self.atoms[oid]={a["fact"]["metric"]:a for a in chain.trusted_facts(row)}
        return row

    def paper(self,aid,**dates):
        p=papers.PAPERS[aid]
        projection=papers._projection(aid,p["tokens"].split())
        doc=dict(schema=papers.BIBLIO,asset=aid,pmid=p["pmid"],doi=p["doi"],nct=aid.upper(),trial_accessions=[aid.upper()],
                 publication_types=["Clinical Trial"],notices=[],clinical_projection=projection,**dates)
        return self.add(aid,"PubMed",f"https://pubmed.ncbi.nlm.nih.gov/{p['pmid']}/",doc)

    def registry(self,status="COMPLETED",posted="2025-01-01",post_type=None):
        nct="NCT01234567"
        posting={"date":posted}
        if post_type:posting["type"]=post_type
        return self.add(nct.lower(),"ClinicalTrials.gov","https://clinicaltrials.gov/study/"+nct,
                        {"protocolSection":{"identificationModule":{"nctId":nct},
                         "statusModule":{"overallStatus":status,"lastUpdatePostDateStruct":posting}}})

    def claim(self,doc,metric,at=FIRST,relation="support",value=None,state="accepted",key=None,wrong_locator=False):
        a=deepcopy(self.atoms[doc["id"]][metric])
        f=a["fact"]
        link=dict(observation_id=doc["id"],relation=relation,quote=a["quote"],locator="wrong locator" if wrong_locator else a["locator"])
        if value is not None:f["value"]=value
        data=dict(fact=f,scope=f["scope"],text=a["text"] if relation=="support" else "Recorded competing structured assertion",
                  valid_from=at,links=[link])
        return chain.node(self.c,doc["asset"],"ClaimVersion",key or metric,data["text"],data,state,[("s:"+doc["id"],relation)],timestamp=at)

    def compare(self,l,r,at=AFTER):
        return cmp.dispatch("compare",{"left_id":l,"right_id":r,"as_of":at})

    def test_hash_pinned_real_paper_follow_up_and_primary_locator(self):
        p=self.paper(A)
        left=self.claim(p,"weight-12mg-24")
        right=self.claim(p,"weight-12mg-48",SECOND)
        v=self.compare(left,right)
        self.assertEqual(v["classification"],"incomparable")
        self.assertIn("time",v["mismatches"])
        self.assertEqual(v["dependency"]["status"],"same_snapshot")
        self.assertIsNone(v["numeric_difference"])
        ref=v["left"]["source_refs"][0]
        self.assertEqual(ref["primary_sections_sha256"]["results"],"0e2e1bca6226f95f51e8a9a7231e960c973d1fa3c8dd1b7c7a0833bcc6492ef0")
        self.assertIn("weight-12mg-24",ref["locators"][0])
        self.assertIn("PMID 37366315",ref["locators"][0])
        self.assertEqual(ref["sha256"],p["hash"])
        self.assertEqual(len(cmp.dispatch("list",{"asset_id":A,"as_of":FIRST})["candidates"]),1)
        with self.assertRaises(KeyError):self.compare(left,right,FIRST)
        with self.assertRaises(ValueError):self.compare(left,left)

    def test_different_dossiers_and_dose_range_is_not_a_ci(self):
        a,b=self.paper(A),self.paper(B)
        l=self.claim(a,"weight-12mg-24")
        r=self.claim(b,"weight-active-26")
        v=self.compare(l,r)
        self.assertEqual(v["classification"],"incomparable")
        self.assertEqual(v["dimensions"]["uncertainty_kind"]["right"],"across_dose_range")
        self.assertIn("estimand",v["mismatches"])
        self.assertIn("intervention",v["mismatches"])
        self.assertIn("population",v["mismatches"])
        self.assertEqual(v["dependency"]["independence"],"not_established")
        self.assertEqual(v["refutation_proof"],[])

    def test_no_horizon_or_full_model_no_numeric_comparison(self):
        a=self.paper(C)
        left=self.claim(a,"contrast-250mg-52")
        right=self.claim(a,"contrast-250mg-52",SECOND)
        v=self.compare(left,right)
        self.assertEqual(v["classification"],"insufficient")
        self.assertIn("model",v["unknowns"])
        self.assertIn("intercurrent_strategy",v["unknowns"])
        self.assertFalse(v["head_to_head"])
        self.assertIsNone(v["pooled_effect"])
        other=self.claim(a,"contrast-250mg-72")
        v=self.compare(left,other)
        self.assertEqual(v["classification"],"incomparable")
        self.assertIn("comparator",v["mismatches"])
        self.assertIn("time",v["mismatches"])

    def test_real_reported_count_two_saved_versions_and_explicit_refutation(self):
        p=self.paper(B)
        l=self.claim(p,"trial-n")
        r=self.claim(p,"trial-n",SECOND)
        result=self.compare(l,r)
        self.assertEqual(result["classification"],"same_reported_fact")
        self.assertEqual((result["left"]["version"],result["right"]["version"]),(1,2))
        r=self.claim(p,"trial-n",SECOND,relation="refute",value=279,state="conflict")
        v=self.compare(l,r)
        self.assertEqual(v["classification"],"dispute")
        self.assertEqual(v["refutation_proof"][0]["evidence"]["value"],272)
        self.assertEqual(v["refutation_proof"][0]["refuted_claim"],r)
        self.assertEqual(v["refutation_proof"][0]["evidence"]["snapshot"],p["hash"])
        r=self.claim(p,"trial-n",SECOND,relation="refute",value=272,state="conflict")
        self.assertEqual(self.compare(l,r)["classification"],"insufficient")

    def test_registry_dispute_requires_exact_verified_refutation(self):
        d=self.registry()
        left=self.claim(d,"recruitment_status")
        for value,state,wrong,expect in [("TERMINATED","conflict",False,"dispute"),("UNKNOWN","conflict",False,"insufficient"),
                                         ("TERMINATED","conflict",True,"insufficient"),("TERMINATED","withdrawn",False,"insufficient")]:
            right=self.claim(d,"recruitment_status",SECOND,relation="refute",value=value,state=state,wrong_locator=wrong)
            self.assertEqual(self.compare(left,right)["classification"],expect)
        self.assertEqual(cmp.dispatch("list",{})["total"],0)
        self.assertEqual(cmp.dispatch("list",{"include_registry":True,"limit":1})["total"],5)

    def test_as_of_excludes_future_challenge_source_immutability(self):
        d=self.registry()
        l=self.claim(d,"recruitment_status")
        r=self.claim(d,"recruitment_status",SECOND)
        self.c.execute("INSERT INTO knowledge_state VALUES(?,?,?,?)",(r,AFTER,"withdrawn","independent review"))
        self.assertEqual(self.compare(l,r,SECOND)["classification"],"same_reported_fact")
        self.assertEqual(self.compare(l,r,AFTER)["classification"],"insufficient")
        self.c.execute("UPDATE snapshot SET body=? WHERE hash=?",(b"replacement",d["hash"]))
        v=self.compare(l,r,SECOND)
        self.assertEqual(v["classification"],"insufficient")
        self.assertEqual(v["left"]["source_refs"][0]["source_state"],"source_integrity_failed")

    def test_noisy_estimates_and_family_dependency(self):
        a=self.paper(C)
        l=self.claim(a,"contrast-250mg-52")
        r=self.claim(a,"contrast-250mg-52",SECOND,relation="refute",value=1.5,state="conflict")
        x=self.compare(l,r)
        self.assertNotEqual(x["classification"],"dispute")
        self.assertEqual(x["refutation_proof"],[])
        left,right=x["left"],x["right"]
        for side in (left,right):
            d=side["semantics"]["dimensions"]
            for field in cmp.DIMENSIONS:
                if d[field] is None:d[field]="same explicitly specified estimand term"
        self.assertNotEqual(cmp.classify(left,right)["classification"],"dispute")
        # A second snapshot of a linked trial or shared DOI remains dependent even if the estimates differ.
        right["support"]=[dict(left["support"][0],snapshot="f"*64)]
        right["refute"]=[]
        self.assertEqual(cmp.classify(left,right)["dependency"]["status"],"shared_trial_family")
        right["semantics"]["study_id"]="NCT12345678"
        self.assertEqual(cmp.classify(left,right)["dependency"]["status"],"shared_report_identifier")
        right["semantics"]["doi"]="different-doi"
        self.assertEqual(cmp.classify(left,right)["dependency"]["independence"],"not_established")

    def test_same_day_changed_source_status_is_not_an_exclusive_refutation(self):
        old,new=self.registry("RECRUITING"),self.registry("COMPLETED")
        l=self.claim(old,"recruitment_status")
        r=self.claim(new,"recruitment_status",SECOND)
        x=self.compare(l,r)
        self.assertNotEqual(x["classification"],"dispute")
        self.assertEqual(x["dependency"]["status"],"shared_trial_family")
        bad=self.claim(new,"recruitment_status",SECOND,relation="refute",value="WITHDRAWN",state="conflict")
        self.assertNotEqual(self.compare(l,bad)["classification"],"dispute")

    def test_legacy_registry_claim_rechecks_native_posting_against_capture(self):
        for day,typ in (("2099-12-31",None),("2025-01-04",None),("2025-01",None),("2025-02-31",None),
                        ("2025-01-02","ESTIMATED"),(None,None)):
            doc=self.registry("SUSPENDED",day,typ)
            # Reconstruct the historical v1 admission exactly; a current validator may already reject it.
            nct="NCT01234567"
            scope=dict(study=nct,population="registered study",as_reported=day)
            self.atoms[doc["id"]]["recruitment_status"]=dict(
                fact=dict(metric="recruitment_status",value="SUSPENDED",unit="category",scope=scope),
                text=f"{nct} · статус реестра SUSPENDED",quote="SUSPENDED",locator="protocolSection.statusModule.overallStatus")
            good=self.claim(doc,"recruitment_status")
            attack=self.claim(doc,"recruitment_status",SECOND,relation="refute",value="COMPLETED",state="conflict")
            pair=self.compare(good,attack)
            self.assertEqual(pair["classification"],"insufficient")
            self.assertEqual(pair["left"]["source_refs"][0]["source_state"],"unverified_registry_post_chronology")

    def test_input_rejects_operator_facts_or_computed_rank(self):
        with self.assertRaises(ValueError):cmp.dispatch("compare",dict(left_id="a",right_id="b",scope={"population":"corrected"}))
        with self.assertRaises(ValueError):cmp.dispatch("list",{"include_registry":"true"})
        self.assertEqual(cmp.dispatch("list",{"asset_id":"absent"})["candidates"],[])

    def test_paper_index_chronology_separate_from_planned_print_issue(self):
        for indexed,expected in (("2024-01-15","same_reported_fact"),("2099-12-31","insufficient")):
            doc=self.paper(B,indexed_date=indexed,journal_issue_date="2099-12")
            if expected=="same_reported_fact":
                original=deepcopy(self.atoms[doc["id"]])
                self.assertIn("trial-n",original)
            else:
                self.assertEqual(self.atoms[doc["id"]],{})
                # Previously admitted legacy versions must still be rejected when their pinned source is re-read.
                self.atoms[doc["id"]]=deepcopy(original)
            l=self.claim(doc,"trial-n")
            r=self.claim(doc,"trial-n",SECOND)
            self.assertEqual(self.compare(l,r)["classification"],expected)
