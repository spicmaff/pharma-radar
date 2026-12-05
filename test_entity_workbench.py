"""Reversible identity overlay and dated local-novelty tests; all records stay in disposable SQLite."""
import concurrent.futures
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import discovery_ext as discovery
import entity_workbench as e
import store

DATE_A="2024-01-02T03:04:05+00:00"
DATE_B="2024-02-02T03:04:05+00:00"
SCOPE_A="lecanemab"
SCOPE_B="donanemab"


class EntitiesTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=patch.object(store,"DATA",Path(self.temp.name))
        self.path.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.path.stop)
        store.init()
        with store.db(True) as c:
            for aid in (SCOPE_A,SCOPE_B):
                c.execute("INSERT INTO asset(id,name,payload) VALUES(?,?,?)",(aid,aid,"{}"))
                s=discovery.PAPERS[aid]
                body=dict(schema="pubmed.bibliography.v1",asset=aid,pmid=s["pmid"],doi=s["doi"],trial_accessions=[s["nct"]],nct=s["nct"],notices=[])
                self.store(c,aid,"PubMed","https://pubmed.ncbi.nlm.nih.gov/"+s["pmid"]+"/",body,DATE_A)
                self.study(c,aid,s["nct"],aid,DATE_A)

    def store(self,c,asset,src,url,body,at):
        oid,_=store.snapshot(c,asset,src,url,store.dump(body).encode(),"application/json",{})
        c.execute("UPDATE observation SET captured=? WHERE id=?",(at,oid))
        return oid

    def study(self,c,aid,nct,name,at,arms=None,names=None):
        interventions=[dict(type="BIOLOGICAL",name=v) for v in (names or [name])]
        body={"protocolSection":{"identificationModule":{"nctId":nct,"briefTitle":"Test "+nct},
              "sponsorCollaboratorsModule":{"leadSponsor":{"name":"Fixture Sponsor"}},
              "armsInterventionsModule":{"interventions":interventions,"armGroups":arms or []}}}
        return self.store(c,aid,"ClinicalTrials.gov","https://clinicaltrials.gov/study/"+nct,body,at)

    def proposal(self,name,kind="component",**opts):
        v=e.list_entities()["revision"]
        descriptor=dict(name=name,kind=kind,asset_id=SCOPE_A,**opts)
        return e.propose(dict(descriptor=descriptor,previous_revision=v,request_id=store.uid(),reason="Synthetic reviewer proposal"))["entity_id"]

    def review(self,l,r,action):
        return e.review(dict(left_id=l,right_id=r,decision=action,request_id=store.uid(),
                             previous_revision=e.list_entities()["revision"],reason="Scoped synthetic adjudication"))

    def revoke(self,assertion):
        return e.revert(dict(review_id=assertion["review_id"],previous_revision=e.list_entities()["revision"],
                             request_id=store.uid(),reason="Synthetic corrected adjudication"))

    def test_trial_and_product_counts_independent(self):
        report=e.list_entities()
        self.assertEqual(report["counts"]["trial"],2)
        self.assertEqual(report["counts"]["product"],2)
        left="trial:ctgov:NCT03887455";right="trial:pmid:36449413"
        self.assertEqual(e.compare(dict(left_id=left,right_id=right))["relation"],"same_trial")
        v=e.compare(dict(left_id=left,right_id="trial:ctgov:NCT04437511"))
        self.assertEqual(v["relation"],"distinct_protocols")
        self.assertTrue(v["hard_conflict"])
        with self.assertRaises(ValueError):self.review(left,"trial:ctgov:NCT04437511","confirm")
        with self.assertRaises(ValueError):self.review(left,"product:lecanemab","confirm")
        with self.assertRaises(ValueError):self.review("product:donanemab","product:lecanemab","confirm")

    def test_different_trial_single_active_is_counted_once_after_review(self):
        with store.db(True) as c:self.study(c,SCOPE_A,"NCT00000001","lecanemab",DATE_B)
        report=e.list_entities()
        other=next(r["id"] for r in report["records"] if r["scope"]=="NCT00000001")
        self.assertEqual(report["counts"]["trial"],3)
        self.assertEqual(report["counts"]["product"],3)
        self.review("product:lecanemab",other,"confirm")
        report=e.list_entities()
        self.assertEqual(report["counts"]["trial"],3)
        self.assertEqual(report["counts"]["product"],2)
        nov=e.novelty({"entity_id":other,"before":"2024-01-15"})
        self.assertEqual(nov["new_molecules_local"],0)
        self.assertEqual(nov["world_novelty"],"unknown")

    def test_alias_unicode_and_namespaces(self):
        left=self.proposal("ABC–7",namespace="issuer-A",native_id="AB-7",sponsor="Firm A",
                           aliases=[{"language":"ja","text":"候補Ａ"},{"language":"zh","text":"候选甲"},{"language":"en","text":"ABC-7"}])
        right=self.proposal("別の候補",namespace="issuer-B",native_id="AB-7",sponsor="Firm B",
                            aliases=[{"language":"ja","text":"候補A"}])
        rel=e.compare({"left_id":left,"right_id":right})
        self.assertEqual(rel["relation"],"ambiguous_identifier")
        self.assertEqual(rel["effective"],"separate")
        alias=self.proposal("unrelated spelling",aliases=[{"language":"zh","text":"候选甲"}])
        self.assertEqual(e.compare({"left_id":left,"right_id":alias})["relation"],"candidate_alias")

    def test_reversible_pair_and_historical_view(self):
        left=self.proposal("Study drug",namespace="one",native_id="code")
        right=self.proposal("Study drug",namespace="one",native_id="code")
        before=store.now()
        joined=self.review(left,right,"confirm")
        self.assertEqual(e.compare({"left_id":left,"right_id":right})["effective"],"linked")
        linked_at=store.now()
        split=self.review(left,right,"split")
        self.assertEqual(e.compare({"left_id":left,"right_id":right})["effective"],"separate")
        self.assertEqual(e.compare({"left_id":left,"right_id":right,"as_of":linked_at})["effective"],"linked")
        self.assertEqual(e.compare({"left_id":left,"right_id":right,"as_of":before})["state"],"unreviewed")
        with self.assertRaises(store.Conflict):self.revoke(joined)
        undo=self.revoke(split)
        self.assertEqual(undo["state"],"confirm")
        self.assertEqual(e.compare({"left_id":left,"right_id":right})["effective"],"linked")
        self.assertEqual(self.revoke(undo)["state"],"split")
        with store.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM observation").fetchone()[0],4)

    def test_indirect_split_cannot_be_bypassed(self):
        a,b,c=[self.proposal(i) for i in ("Molecule X","Study X","Issuer X")]
        self.review(a,b,"confirm");self.review(b,c,"confirm")
        self.assertEqual(e.compare({"left_id":a,"right_id":c})["effective"],"linked")
        self.review(a,c,"split")
        self.assertEqual(e.compare({"left_id":a,"right_id":c})["effective"],"separate")
        self.assertTrue(any(x["requires_review"] for x in e.list_entities()["pairs"]))
        decl=self.review(a,b,"decline")
        self.assertEqual(e.compare({"left_id":a,"right_id":b})["state"],"decline")
        self.assertEqual(self.revoke(decl)["state"],"confirm")

    def test_stale_review_and_idempotent_concurrent_writes(self):
        left=self.proposal("X")
        right="product:lecanemab"
        v=e.list_entities()["revision"]
        req=dict(left_id=left,right_id=right,decision="confirm",reason="Test",previous_revision=v,request_id="one")
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            outs=list(pool.map(lambda i:e.review(req),range(8)))
        self.assertEqual(len({o["review_id"] for o in outs}),1)
        with self.assertRaises(store.Conflict):e.review(dict(req,reason="different"))
        with self.assertRaises(store.Conflict):e.review(dict(req,request_id="new"))
        with store.db(True) as c:
            s=discovery.PAPERS[SCOPE_A]
            self.store(c,SCOPE_A,"PubMed","https://pubmed.ncbi.nlm.nih.gov/"+s["pmid"]+"/",
                       dict(schema="pubmed.bibliography.v1",asset=SCOPE_A,pmid=s["pmid"],doi=s["doi"],
                            trial_accessions=[s["nct"]],nct=s["nct"],notices=[],journal="metadata revised"),store.now())
        self.assertEqual(e.compare(dict(left_id=left,right_id=right))["state"],"stale")
        self.assertEqual(e.compare(dict(left_id=left,right_id=right))["effective"],"separate")

    def test_regimen_of_old_products_and_unknown_component(self):
        before=store.now()
        new=self.proposal("A+B",kind="regimen",component_ids=["product:lecanemab","product:donanemab"])
        n=e.novelty(dict(entity_id=new,before=before,own_capacity="blocked"))
        self.assertEqual((n["new_molecules_local"],n["regimen_events"]),(0,1))
        self.assertTrue(n["operator_assertion"])
        self.assertTrue(n["competitive_monitoring"])
        self.assertIn("licensing_review",n["feasible_review_routes"])
        self.assertNotIn("own_manufacturing_review",n["feasible_review_routes"])
        unverified=self.proposal("Cell-X",modality="cell_therapy")
        combo=self.proposal("Unknown combination",kind="regimen",component_ids=[unverified,"product:lecanemab"])
        n=e.novelty(dict(entity_id=combo,before=before))
        self.assertIsNone(n["new_molecules_local"])
        self.assertEqual(n["unresolved_components"],[unverified])
        self.assertEqual(n["world_novelty"],"unknown")

    def test_two_arms_do_not_imply_a_combination(self):
        nct="NCT00000009"
        with store.db(True) as c:
            self.study(c,SCOPE_A,nct,None,DATE_B,names=["Drug A","Drug B"])
        first=e.list_entities()
        self.assertFalse(any(r["kind"]=="regimen" for r in first["records"]))
        with store.db(True) as c:
            self.study(c,SCOPE_A,nct,None,"2024-04-04T00:00:00+00:00",names=["Drug A","Drug B"],
                       arms=[dict(label="documented combination",interventionNames=["Drug: Drug A","Drug: Drug B"])])
        rec=e.list_entities()["records"];reg=next(r for r in rec if r["kind"]=="regimen")
        self.assertEqual(len(reg["component_ids"]),2)
        n=e.novelty(dict(entity_id=reg["id"],before="2024-03-01"))
        self.assertIsNone(n["new_molecules_local"])
        self.assertEqual(n["regimen_events"],1)

    def test_matched_placebo_is_not_a_component_or_an_active_regimen(self):
        names=["Drug A","Placebo matching Drug B","安慰剂","プラセボ"]
        with store.db(True) as c:
            self.study(c,SCOPE_A,"NCT00000054",None,DATE_B,names=names,
                       arms=[dict(label="A plus placebo",interventionNames=["Drug: "+n for n in names])])
        parts=[r for r in e.list_entities()["records"] if r["scope"]=="NCT00000054"]
        self.assertEqual([(r["kind"],r["name"]) for r in parts],[("component","Drug A")])

    def test_comparison_does_not_count_two_drafts_as_ground_truth(self):
        start=store.now()
        a=self.proposal("two names");b=self.proposal("two other names")
        self.review(a,b,"confirm")
        n=e.novelty(dict(entity_id=a,before=start))
        self.assertIsNone(n["new_molecules_local"])
        c=self.proposal("Cell product",modality="cell_therapy")
        self.assertTrue(e.novelty(dict(entity_id=c,before=start))["competitive_monitoring"])

    def test_registered_regimen_can_link_known_components_across_trials(self):
        baseline=store.now()
        names=["donanemab","lecanemab"]
        with store.db(True) as c:
            self.study(c,SCOPE_A,"NCT00000012",None,store.now(),names=names,
                       arms=[dict(label="documented combination",interventionNames=["Biological: "+n for n in names])])
        parts=[r for r in e.list_entities()["records"] if r["scope"]=="NCT00000012"]
        regimen=next(r for r in parts if r["kind"]=="regimen")
        for r in parts:
            if r["kind"]=="component":
                self.review("product:"+r["name"],r["id"],"confirm")
        novelty=e.novelty(dict(entity_id=regimen["id"],before=baseline,own_capacity="blocked"))
        with store.db() as c:
            issue=e.issue_projection(c,baseline,store.now(),dict(before=baseline,after=store.now()))
        self.assertEqual((novelty["new_molecules_local"],novelty["regimen_events"]),(0,1))
        self.assertFalse(novelty["operator_assertion"])
        self.assertEqual((issue["new_local_product_identities"],issue["regimen_events"],issue["distinct_trial_events"]),(0,1,1))
        self.assertEqual(len(issue["local_review_changes"]),2)

    def test_period_summary_separates_record_kinds_and_analyst_events(self):
        then=store.now()
        self.proposal("B and A",kind="regimen",component_ids=["product:donanemab","product:lecanemab"])
        with store.db() as c:
            out=e.issue_projection(c,then,store.now())
        self.assertEqual(out["regimen_events"],0)
        self.assertEqual(out["operator_proposed_regimens"],1)
        self.assertEqual(out["new_local_product_identities"],0)


if __name__=="__main__":
    unittest.main()
