"""Network boundary regressions. All responses come from local fixtures."""
import base64
import concurrent.futures
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import httpx
import store
import run_acquisition as net
import run_core as k

ASSET="lecanemab"
NCT="NCT03887455"
SCOPE={"asset_id":ASSET,"population":"scope","indication":"I","horizon":"2y",
       "company":"secret-company","company_version":"v1","site":"private-site"}
PAST="2001-02-02T03:04:05+00:00"


def reply(status="RECRUITING",nct=NCT):
    doc={"protocolSection":{"identificationModule":{"nctId":nct,"briefTitle":"An archived test"},
                            "statusModule":{"overallStatus":status,"lastUpdatePostDateStruct":{"date":"2024-01-02","type":"ACTUAL"}},"designModule":{"phases":["PHASE1"]}}}
    return dict(data=json.dumps(doc,indent=2).encode(),http_status=200,error=None)


class AcquisitionTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.db=patch.object(store,"DATA",Path(self.temp.name))
        self.db.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.db.stop)
        store.init()
        with store.db(True) as c:
            c.execute("INSERT INTO asset(id,name,payload) VALUES(?,?,?)",(ASSET,"Drug",store.dump({"indication":"I"})))
        k.init()

    def create(self,**params):
        options=dict(SCOPE)
        options.update(params)
        options.setdefault("acquisition","public_registry")
        ctx=k.local_context(ASSET,private=True)
        return k.create(options,ctx)

    def test_exact_bytes_and_no_external_private_fields(self):
        initial=self.create(max_requests=2)
        rid=initial["id"]
        self.assertEqual(initial["acquisition"]["status"],"pending")
        self.assertEqual(initial["tasks"],[])
        raw=reply()
        with patch.object(net,"fetch_public_record",return_value=raw) as fetch:
            first=k.advance(rid,50,request_id="read")
            fetch.assert_called_once_with(NCT,net.LEGACY)
            retry=k.advance(rid,50,request_id="read")
            self.assertEqual(first["version"],retry["version"])
            local=k.advance(rid,50,request_id="calculate")
        self.assertEqual(local["status"],"completed")
        a=local["acquisition"]
        self.assertEqual((a["requests"],a["reserved"],a["pages"],a["spent"]),(1,0,1,1))
        self.assertEqual(a["receipts"][0]["http_status"],200)
        self.assertNotEqual(a["artifact_hash"],a["normalized_snapshot_hash"])
        body=k.acquisition_artifact(rid,a["artifact_hash"])
        self.assertEqual(base64.b64decode(body["data"]),raw["data"])
        self.assertEqual(local["state"]["B"]["external_requests"],1)
        self.assertNotIn("secret",json.dumps([a["public_params"],a["url"]]))
        self.assertNotEqual(initial["state"]["K"]["manifest"],local["state"]["K"]["manifest"])
        self.assertTrue(local["result"]["domain_results"]["clinical"]["admitted_claim_ids"])

    def test_cap_immutable_across_live_update(self):
        with patch.object(net,"fetch_public_record",return_value=reply()):
            root=self.create(policy="L",max_requests=2,budget=60)
            k.advance(root["id"])
            old=k.advance(root["id"],100)
        with patch.object(net,"fetch_public_record",return_value=reply("COMPLETED")):
            child=self.create(policy="L",mode="UPDATE",max_requests=3,budget=30,verify_full=True,parent_id=old["id"])
            self.assertEqual(child["acquisition"]["cap"],1)
            k.advance(child["id"])
            updated=k.advance(child["id"],100)
        self.assertTrue(updated["result"]["comparison"]["matching_decisions"])
        self.assertIn("clinical",updated["result"]["delta"]["changed"])
        self.assertIn("rights",updated["result"]["delta"]["reused"])
        self.assertEqual(updated["acquisition"]["lineage_requests"],2)
        with self.assertRaises(ValueError):
            self.create(policy="L",mode="UPDATE",max_requests=3,parent_id=child["id"])

    def test_inflight_cancel_discards_and_charges_one_unknown(self):
        rid=self.create()["id"]
        entered=threading.Event()
        release=threading.Event()
        def fake(nct,profile):
            entered.set()
            release.wait(5)
            return reply()
        with patch.object(net,"fetch_public_record",side_effect=fake) as fetch:
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                worker=pool.submit(k.advance,rid,1,"go")
                self.assertTrue(entered.wait(2))
                self.assertEqual(k.advance(rid,1,"go")["acquisition"]["reserved"],1)
                stopped=k.cancel(rid)
                self.assertEqual(stopped["acquisition"]["spent"],1)
                release.set()
                finished=worker.result(timeout=3)
            self.assertEqual(fetch.call_count,1)
        self.assertEqual(finished["status"],"cancelled")
        self.assertEqual(stopped["acquisition"]["receipts"][0]["state"],"uncertain")
        self.assertEqual(finished["acquisition"]["receipts"][0]["state"],"discarded_late")
        self.assertEqual(finished["acquisition"]["receipts"][0]["http_status"],200)
        self.assertEqual(finished["acquisition"]["spent"],1)
        self.assertIsNone(finished["acquisition"]["artifact_hash"])
        with store.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM observation").fetchone()[0],0)

    def test_recovery_handles_unknown_dispatch_without_repeat(self):
        rid=self.create(max_requests=3)["id"]
        with store.db(True) as c:
            a=net._get(c,rid)
            token=net._reserve(c,k._get(c,rid),a,1,None,None)
            c.execute("UPDATE rk_http SET expires=? WHERE id=?",(PAST,token))
        with patch.object(net,"fetch_public_record",side_effect=AssertionError("unexpected wire call")):
            recovered=k.advance(rid,5)
            self.assertEqual(recovered["acquisition"]["status"],"uncertain")
            self.assertEqual(recovered["acquisition"]["spent"],1)
            k.advance(rid,50)
        self.assertEqual(k.status(rid)["acquisition"]["requests"],1)

    def test_failed_scope_and_unavailable_gate(self):
        cases=[(reply(nct="NCT00000001"),"record_failed_schema_or_scope"),(dict(data=b"",http_status=404,error="http_status"),"http_status"),
               (dict(data=b"{}",http_status=200,error=None),"record_failed_schema_or_scope")]
        for response,reason in cases:
            rid=self.create()["id"]
            with patch.object(net,"fetch_public_record",return_value=response) as http:
                k.advance(rid)
                done=k.advance(rid,50)
                self.assertEqual(http.call_count,1)
            self.assertEqual(done["acquisition"]["status"],"unavailable")
            self.assertEqual(done["acquisition"]["reason"],reason)
            self.assertIsNone(done["acquisition"]["artifact_hash"])
        with store.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM observation").fetchone()[0],0)

    def test_rate_limit_retry_and_duplicate_command(self):
        rid=self.create(max_requests=2)["id"]
        with patch.object(net,"fetch_public_record",side_effect=[
                dict(http_status=429,data=b"",error="http_status",retry_after=60),reply()]) as http:
            a=k.advance(rid,request_id="first")
            self.assertEqual(a["acquisition"]["status"],"retry_wait")
            k.advance(rid,request_id="second")
            self.assertEqual(http.call_count,1)
            with store.db(True) as c:
                c.execute("UPDATE rk_acquire SET next_at=? WHERE run_id=?",(PAST,rid))
            k.advance(rid,request_id="first")
            self.assertEqual(http.call_count,1)
            a=k.advance(rid,request_id="recovery")
            self.assertEqual(a["acquisition"]["requests"],2)
            self.assertEqual(a["acquisition"]["status"],"admitted")

    def test_closed_modes_private_string_and_free_url_are_rejected(self):
        for req in (dict(mode="AS-OF",cutoff="2020-01-01"),dict(mode="BENCHMARK"),dict(mode="COMPARE"),
                    dict(cutoff="2020-01-01"),dict(public_record_id="company tranche"),
                    dict(public_record_id="NCT00000001"),dict(url="https://example.test"),
                    dict(max_requests=1000),dict(max_requests=True),dict(acquisition="frozen",max_requests=1)):
            with self.subTest(req=req),self.assertRaises(ValueError):
                self.create(**req)
        with patch.object(net,"fetch_public_record",side_effect=AssertionError("frozen called")):
            rid=self.create(acquisition="frozen")["id"]
            self.assertEqual(k.advance(rid,50)["acquisition"]["status"],"disabled")

    def test_known_transport_timeout_one_receipt(self):
        rid=self.create(max_requests=1)["id"]
        with patch.object(net,"fetch_public_record",side_effect=httpx.ReadTimeout("secret private info")):
            r=k.advance(rid,1)
        self.assertEqual(r["acquisition"]["reason"],"transport_error")
        self.assertNotIn("secret private info",json.dumps(r))

    def test_fixed_http_boundary_redirect_and_size(self):
        original=httpx.Client
        received=[]
        def redirect(req):
            received.append(req)
            return httpx.Response(307,headers={"Location":"https://other.invalid"})
        def client(**kwargs):
            return original(transport=httpx.MockTransport(redirect),**kwargs)
        with patch.object(httpx,"Client",side_effect=client):
            result=net.fetch_public_record(NCT)
        self.assertEqual(result["http_status"],307)
        self.assertEqual(len(received),1)
        self.assertEqual(str(received[0].url.host),"clinicaltrials.gov")
        self.assertEqual(set(received[0].url.params),{"fields"})
        self.assertIsNone(received[0].headers.get("authorization"))

    def test_body_ceiling_preserves_partial_coverage(self):
        original=httpx.Client
        def client(**kwargs):
            def oversized(req):
                return httpx.Response(200,headers={"content-type":"application/json"},content=b"x"*(net.MAX_BYTES+1))
            return original(transport=httpx.MockTransport(oversized),**kwargs)
        rid=self.create()["id"]
        with patch.object(httpx,"Client",side_effect=client):
            r=k.advance(rid)
        self.assertEqual(r["acquisition"]["status"],"unavailable")
        self.assertEqual(r["acquisition"]["reason"],"body_too_large")
        self.assertEqual(r["acquisition"]["spent"],1)
        self.assertIsNone(r["acquisition"]["artifact_hash"])

    def test_retry_backoff_does_not_starve_other_automatic_runs(self):
        rid=self.create(max_requests=2,auto_advance=True)["id"]
        with patch.object(net,"fetch_public_record",return_value=dict(http_status=429,data=b"",error="http_status",retry_after=60)):
            k.work_once(max_runs=1)
        other=self.create(acquisition="frozen",auto_advance=True)["id"]
        k.work_once(max_runs=1)
        self.assertEqual(k.status(rid)["acquisition"]["requests"],1)
        self.assertEqual(k.status(other)["budget"]["spent"],1)


    def saved_trial(self):
        from research import ingest
        with store.db(True) as c:
            ingest(c,json.loads(reply()["data"]),ASSET)

    def test_explicit_protocol_enrichment_requires_saved_input_and_pinned_spec(self):
        with self.assertRaises(ValueError):self.create(acquisition="public_registry_protocol")
        self.saved_trial()
        parent=self.create()
        with store.db(True) as c:
            # Prior-release rows have no independent specification record.
            c.execute("DELETE FROM rk_acquire_spec WHERE run_id=?",(parent["id"],))
        old=k.status(parent["id"])["acquisition"]
        self.assertEqual(old["field_profile"],"registry_summary_v1")
        self.assertEqual(old["public_params"],{"fields":net.FIELDS})
        fresh=self.create(acquisition="public_registry_protocol",max_requests=1)
        a=fresh["acquisition"]
        self.assertEqual(a["field_profile"],"protocol_metadata_v1")
        self.assertEqual(store.sha(a["public_params"]["fields"].encode()),a["field_spec_sha256"])
        self.assertNotEqual(old["field_spec_sha256"],a["field_spec_sha256"])
        self.assertIn("ArmGroupType",a["public_params"]["fields"])
        self.assertNotIn("EligibilityCriteria",a["public_params"]["fields"])
        with patch.object(net,"fetch_public_record",return_value=reply("COMPLETED")) as http:
            done=k.advance(fresh["id"],request_id="registry-only")
            http.assert_called_once_with(NCT,net.PROTOCOL)
        self.assertEqual((done["acquisition"]["status"],done["acquisition"]["spent"]),("admitted",1))
        self.assertEqual(k.status(parent["id"])["acquisition"]["public_params"],old["public_params"])

    def test_unexpected_content_and_duplicate_keys_do_not_enter_protocol_artifact(self):
        self.saved_trial()
        bad=[]
        for module,data in (("resultsSection",{}),("protocolSection",{"descriptionModule":{"detailedDescription":"fixture"}})):
            doc=json.loads(reply()["data"])
            if module=="protocolSection":doc[module].update(data)
            else:doc[module]=data
            bad.append(json.dumps(doc).encode())
        raw=reply()["data"]
        bad.append(raw.replace(b'"briefTitle":',b'"briefTitle":"duplicate-payload","briefTitle":',1))
        for data in bad:
            rid=self.create(acquisition="public_registry_protocol")["id"]
            with patch.object(net,"fetch_public_record",return_value=dict(data=data,http_status=200,error=None)):
                a=k.advance(rid)["acquisition"]
            self.assertEqual((a["status"],a["spent"],a["artifact_hash"]),("unavailable",1,None))
        with store.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM rk_http_body").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM observation").fetchone()[0],1)

    def test_protocol_wire_params_are_strict_and_corrupted_spec_fails_closed(self):
        original=httpx.Client
        received=[]
        def client(**kwargs):
            def provider(req):
                received.append(req);return httpx.Response(200,headers={"content-type":"application/json"},content=reply()["data"])
            return original(transport=httpx.MockTransport(provider),**kwargs)
        with patch.object(httpx,"Client",side_effect=client):
            net.fetch_public_record(NCT,net.PROTOCOL)
            with self.assertRaises(ValueError):net.fetch_public_record(NCT,"anything")
        self.assertEqual(len(received),1)
        self.assertEqual(dict(received[0].url.params),{"fields":net.select_profile(net.PROTOCOL)["fields"]})
        self.saved_trial()
        rid=self.create(acquisition="public_registry_protocol")["id"]
        with store.db(True) as c:c.execute("UPDATE rk_acquire_spec SET fields='bad' WHERE run_id=?",(rid,))
        with patch.object(net,"fetch_public_record",side_effect=AssertionError("wire reached")),self.assertRaises(ValueError):
            k.advance(rid)
        with store.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM rk_http").fetchone()[0],0)
        with store.db(True) as c:c.execute("DELETE FROM rk_acquire_spec WHERE run_id=?",(rid,))
        with self.assertRaises(ValueError):k.status(rid)


if __name__=="__main__":
    unittest.main()
