import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import export_rights
import public_research_tools as tools
import store
from price_bridge import example


class PublicResearchTools(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        for key in ("DATA","BASE"):
            p=patch.object(store,key,root);p.start();self.addCleanup(p.stop)
        store.init();export_rights.initialize()
        self.nct="NCT00000001";self.secret="PRIVATE_REVIEW_NOTE_019"
        with store.db(True) as c:
            c.execute("INSERT INTO asset(id,name,payload) VALUES(?,?,?)",(self.nct.lower(),self.secret,store.dump({"note":self.secret})))
            c.execute("CREATE TABLE discovery_visit(observation_id TEXT,at TEXT)")
            c.execute("CREATE TABLE knowledge_source_state(observation TEXT,status TEXT,at TEXT)")
    def add(self,day,ver,phase="PHASE2",nct=None):
        nct=nct or self.nct
        at=f"2025-01-{day:02d}T12:00:00.000000+00:00"
        raw=store.dump({"protocolSection":{"identificationModule":{"nctId":nct,"briefTitle":"Study "+ver},
               "statusModule":{"overallStatus":"RECRUITING","lastUpdatePostDateStruct":{"date":at[:10]}},
               "designModule":{"phases":[phase]},"contactsLocationsModule":{"locations":[{"country":"Japan","city":self.secret}],"centralContacts":[{"name":self.secret}]},
               "conditionsModule":{"conditions":["Cancer"]},"armsInterventionsModule":{"interventions":[{"name":"Example Drug"}]}}}).encode()
        digest=hashlib.sha256(raw).hexdigest()
        with store.db(True) as c:
            if nct!=self.nct:c.execute("INSERT OR IGNORE INTO asset(id,name,payload) VALUES(?,?,?)",(nct.lower(),self.secret,"{}"))
            c.execute("INSERT INTO snapshot(hash,body,mime) VALUES(?,?,'application/json')",(digest,raw))
            c.execute("INSERT INTO observation(id,asset,source,url,hash,captured,summary) VALUES(?,?,?,?,?,?,?)",
                      (ver,nct.lower(),"ClinicalTrials.gov","https://clinicaltrials.gov/study/"+nct,digest,at,store.dump({"private":self.secret})))
        return digest
    def test_archive_identity_date_filter_and_private_projection(self):
        old=self.add(1,"v1");new=self.add(10,"v2","PHASE3")
        r=tools.archived_trials("example drug","Japan","phase2","2025-01-05",1)
        self.assertEqual(r["studies"][0]["source"]["snapshot_sha256"],old)
        self.assertEqual(tools.archived_trials(self.nct,"Japan","PHASE3","2025-01-10")["studies"][0]["source"]["snapshot_sha256"],new)
        self.assertNotIn(self.secret,json.dumps(r))
        self.assertEqual(tools.archived_trials("cancer",phase="PHASE2",as_of="2025-01-10")["studies"],[])
        self.assertEqual(tools.archived_trials(as_of="1999-01-01")["coverage"]["visible_archived_studies"],0)
        with store.db(True) as c:c.execute("INSERT INTO discovery_visit VALUES('v1','2025-01-15T12:00:00.000000+00:00')")
        self.assertEqual(tools.archived_trials(as_of="2025-01-16")["studies"][0]["source"]["snapshot_sha256"],old)
    def test_denied_or_inactive_latest_cannot_fall_back(self):
        self.add(1,"v1");new=self.add(2,"v2")
        with store.db(True) as c:c.execute("INSERT INTO knowledge_source_state VALUES('v2','withdrawn','2025-01-03T12:00:00.000000+00:00')")
        self.assertFalse(tools.archived_trials(as_of="2025-01-04")["studies"])
        export_rights.deny_snapshot(new,"test","public export withdrawn")
        restricted=tools.archived_trials(as_of="2025-01-02")
        self.assertEqual(restricted["coverage"]["visible_archived_studies"],0)
        self.assertNotIn(new,json.dumps(restricted))
        (store.DATA/"export_policy.sqlite3").unlink()
        with self.assertRaises(export_rights.PolicyUnavailable):tools.archived_trials()
    def test_bounded_paging_hash_integrity_and_empty_filters(self):
        first=self.add(1,"first");self.add(2,"second",nct="NCT00000002")
        result=tools.archived_trials(limit=1)
        self.assertEqual(result["coverage"],dict(visible_archived_studies=2,matching_studies=2,returned=1,truncated=True,worldwide_denominator=None))
        with store.db(True) as c:c.execute("UPDATE snapshot SET body=? WHERE hash=?",(b"{}",first))
        self.assertEqual(tools.archived_trials()["studies"][0]["study_id"],"NCT00000002")
        self.assertFalse(tools.archived_trials(site_country="France")["studies"])
        for kwargs in [{"phase":"PHASE12"},{"limit":51},{"limit":True},{"query":"x"*161},{"as_of":"2025-01-01 00:00:00"}]:
            with self.assertRaises(ValueError):tools.archived_trials(**kwargs)
    def test_price_known_unknown_and_db_reference(self):
        src=example();saved=copy.deepcopy(src)
        p=tools.price_calendar(src,{"start_year":2027},src["sku"])
        self.assertEqual(p["status"],"blocked")
        self.assertEqual(tools.price_calendar(src,{"start_year":2027},src["sku"],True)["calendar_revenue_interval_rub"],[51300,51300])
        self.assertEqual(src,saved)
        src["rebate"]=None
        self.assertEqual(tools.price_calendar(src,{"start_year":2025},src["sku"])["status"],"blocked")
        src["price"]={"basis":"market_observation","observation_id":"hidden-id","asset_id":"capivasertib"}
        with patch.object(store,"db",side_effect=AssertionError("database call forbidden")):
            with self.assertRaises(ValueError):tools.price_calendar(src,{},src["sku"])
        with self.assertRaises(ValueError):tools.price_calendar({"example":True},{},"PRICE-FIXTURE")
    def test_qualification_provenance_counts_and_private_markers(self):
        base=store.BASE/"cycle_results";base.mkdir()
        coverage={"acceptance":[{"id":"AT-UNIT","full_status":"partial","full_qualification":False,"notes":self.secret}],"acceptance_counts":{"partial":1}}
        numeric={"january":{"packs_y1":570,"revenue_y1_rub":22800000},"july":{"packs_y1":210,"revenue_y1_rub":8400000}}
        bench={"operator_actions":[{"status":"pass","notes":self.secret}],"user_acceptance":[{"status":"blocked","reason":self.secret}],"cases":{"A":numeric}}
        for name,doc in [("IMPLEMENTATION_COVERAGE.json",coverage),("BENCHMARK_RESULTS.json",bench)]: (base/name).write_text(json.dumps(doc))
        result=tools.validation_results("AT-UNIT")
        self.assertEqual(result["criterion"]["status"],"partial")
        self.assertEqual(result["acceptance_exercises"]["by_status"],{"blocked":1})
        self.assertNotIn(self.secret,json.dumps(result))
        self.assertFalse(tools.validation_results("AT-MISSING")["requested_criterion_found"])
        for name,digest in result["artifacts"].items(): self.assertEqual(hashlib.sha256((base/name).read_bytes()).hexdigest(),digest)
        coverage["acceptance_counts"]={"pass":1}
        (base/"IMPLEMENTATION_COVERAGE.json").write_text(json.dumps(coverage))
        with self.assertRaises(ValueError):tools.validation_results()
        with self.assertRaises(ValueError):tools.validation_results("../private")


if __name__=="__main__":unittest.main()
