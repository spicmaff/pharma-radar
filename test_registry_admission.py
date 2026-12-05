from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest
import evidence_chain as chain
import store

class DatedRegistryAssertion(unittest.TestCase):
    def source(self, **fields):
        section={"identificationModule":{"nctId":"NCT01760005"},"statusModule":{"overallStatus":"RECRUITING","lastUpdatePostDateStruct":{"date":"2024-01-03"}}}
        section["statusModule"].update(fields)
        raw=store.dump({"protocolSection":section}).encode()
        return dict(body=raw,hash=store.sha(raw),source="ClinicalTrials.gov",url="https://clinicaltrials.gov/study/NCT01760005",captured="2025-01-20T13:15:00Z")

    def test_allowed_snapshot_and_original_locator(self):
        facts=chain.trusted_facts(self.source())
        self.assertEqual(len(facts),1)
        self.assertEqual(facts[0]["fact"]["value"],"RECRUITING")
        self.assertEqual(facts[0]["fact"]["scope"]["as_reported"],"2024-01-03")

    def test_future_malformed_or_wrong_registry_values_abstain(self):
        for field in ("lastUpdatePostDateStruct","studyFirstPostDateStruct","resultsFirstPostDateStruct"):
            for value in ("2099-01-01","unknown",None):
                with self.subTest(field=field,value=value):
                    self.assertEqual(chain.trusted_facts(self.source(**{field:{"date":value}})),[])
        self.assertEqual(chain.trusted_facts(self.source(lastUpdatePostDateStruct={"date":"2024-01-03","type":"ESTIMATED"})),[])
        for values in ({"hash":"0"*64},{"url":"https://clinicaltrials.gov/study/NCT00000000"},{"captured":"unknown"}):
            self.assertEqual(chain.trusted_facts(dict(self.source(),**values)),[])
        self.assertEqual(chain.trusted_facts(self.source(overallStatus="ACTIVE")),[])
        self.assertEqual(chain.trusted_facts(self.source(overallStatus="unfounded")),[])

    def test_existing_admission_quarantined_with_dated_replay(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(store,"DATA",Path(temp)):
            store.init()
            with store.db(True) as c:
                c.execute("INSERT INTO asset(id,name,payload) VALUES('t','t','{}')")
                chain.init(c)
                row=self.source(lastUpdatePostDateStruct={"date":"2999-01-03"})
                oid,_=store.snapshot(c,"t",row["source"],row["url"],row["body"],"application/json",{})
                atom=chain.trusted_facts(self.source())[0]
                body=dict(atom,origin="registry_projection",source_id=oid,source_hash=row["hash"])
                cid=chain.node(c,"t","ClaimVersion","legacy","test",body,"accepted",[("s:"+oid,"support")])
                dependent=chain.node(c,"t","Decision","condition","test",{},"conditional",[(cid,"informs")])
                prior=store.now()
                changed=chain.recheck_public_admissions(c)
                self.assertEqual(set(changed),{cid,dependent})
                self.assertEqual(chain.state_of(c,cid),"stale")
                self.assertEqual(chain.state_of(c,cid,prior),"accepted")
                self.assertEqual(chain.recheck_public_admissions(c),[])
