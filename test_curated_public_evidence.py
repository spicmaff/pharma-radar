"""Public MCP/HTTP projection tests with independent pinned regulator and registry fixtures."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
import catalog
import evidence_chain as chain
import export_rights
import mcp_server
import research
import server
import store


class PublicEvidence(unittest.TestCase):
    aid="capivasertib"
    drug=catalog.CATALOG[aid]

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for target,key,value in [(store,"DATA",Path(temp.name)),(server,"TOKEN","fixture")]:
            patched=patch.object(target,key,value);patched.start();self.addCleanup(patched.stop)
        research.seed()
        export_rights.initialize()
        pins=[]
        self.ids={}
        self.raw={}
        with store.db(True) as c:
            chain.init(c)
            c.execute("CREATE TABLE watch(id,enabled,config,last_day)")
            c.execute("INSERT INTO watch VALUES(1,0,'{}','')")
            for claim in self.drug["claims"]:
                url=claim["url"]
                raw=("%PDF-1.7 "+claim["label"]).encode()
                self.raw[url]=raw
                self.ids[url]=store.snapshot(c,self.aid,catalog.DOCS[url],url,raw,"application/pdf",{"locator":claim["locator"]})[0]
                pins.append(dict(url=url,statement_hash=store.sha(store.dump(claim).encode()),source_hash=store.sha(raw)))
            p={"identificationModule":{"nctId":self.drug["nct"],"briefTitle":"Registry study"},
               "statusModule":{"overallStatus":"RECRUITING","lastUpdatePostDateStruct":{"date":"2020-01-02"}},
               "designModule":{"phases":["PHASE3"]},"contactsLocationsModule":{"locations":[{"country":"Japan"}]}}
            _,_,self.trial,_,_=research.ingest(c,{"protocolSection":p},self.aid)
        fixture=patch.object(store,"curated_source_manifest",return_value={self.aid:pins})
        fixture.start();self.addCleanup(fixture.stop)

    def public(self):
        result=asyncio.run(mcp_server.mcp.call_tool("get_public_evidence",{"asset_id":self.aid}))
        return json.loads(result[0].text)

    def http(self,path,post=False):
        async def request():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),
                       base_url=f"http://127.0.0.1:{server.UI_PORT}",
                       headers={"authorization":"Bearer fixture","x-radar-ui":"1"}) as client:
                return await client.post(path,json={"asset_id":self.aid}) if post else await client.get(path)
        response=asyncio.run(request())
        self.assertEqual(response.status_code,200,response.text[:300])
        return response.json()

    def withdraw(self,oid):
        with store.db(True) as c:
            chain.invalidate(c,"s:"+oid,"fixture withdrawal",root_state="withdrawn")

    def test_actual_public_tools_preserve_independent_claims_and_registry(self):
        names={t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
        self.assertEqual(names,{"get_public_evidence","list_public_assets","search_public_trials","get_public_trial",
                                "calculate_scenario","calculate_portfolio"})
        original=self.public()
        self.assertEqual({c["url"] for c in original["evidence"]},{catalog.CAP,catalog.RU})
        self.assertEqual({s["url"] for s in original["sources"]},{catalog.CAP,catalog.RU,"https://clinicaltrials.gov/study/"+self.drug["nct"]})
        self.assertEqual(original["studies"][0]["countries"],["Japan"])
        self.withdraw(self.ids[catalog.CAP])
        current=self.public()
        self.assertEqual([c["url"] for c in current["evidence"]],[catalog.RU])
        self.assertNotIn(catalog.CAP,{s["url"] for s in current["sources"]})
        self.assertEqual(current["studies"],original["studies"])
        self.withdraw(self.trial)
        remaining=self.public()
        self.assertEqual(remaining["studies"],[])
        self.assertEqual([r["url"] for r in remaining["sources"]],[catalog.RU])

    def test_http_summary_peer_claims_and_legacy_export_after_withdrawal(self):
        positive=self.http("/api/dossier/"+self.aid)
        self.assertEqual({c["url"] for c in positive["evidence"]},{catalog.CAP,catalog.RU})
        self.withdraw(self.ids[catalog.CAP])
        self.withdraw(self.trial)
        dossier=self.http("/api/dossier/"+self.aid)
        state=self.http("/api/state")
        peer=next(asset for asset in state["assets"] if asset["id"]==self.aid)
        exported=self.http("/api/science/export",post=True)["dossier"]
        for records in (peer["claims"],dossier["claims"],dossier["evidence"],exported["claims"],exported["evidence"]):
            self.assertEqual([c["url"] for c in records],[catalog.RU])
        self.assertEqual(dossier["studies"],[])
        self.assertEqual(exported["studies"],[])
        self.assertEqual(state["countries"],[])
        self.assertEqual(state["counts"]["studies"],0)
        self.assertIn(self.ids[catalog.CAP],{s["id"] for s in dossier["sources"]})

    def test_export_denial_is_granular_and_local_free_text_is_never_published(self):
        private="INTERNAL-LOCATOR-NOT-PUBLIC"
        with store.db(True) as c:
            row=json.loads(c.execute("SELECT payload FROM asset WHERE id=?",(self.aid,)).fetchone()[0])
            row["indication"]=private
            row["claims"].append(dict(label=private,text=private,url=catalog.RU,locator=private))
            c.execute("UPDATE asset SET name=?,payload=? WHERE id=?",(private,store.dump(row),self.aid))
            c.execute("UPDATE observation SET summary=?",(store.dump({"locator":private}),))
            store.snapshot(c,self.aid,"private source","https://example.invalid/"+private,b"private","text/plain",{})
        export_rights.deny_snapshot(store.sha(self.raw[catalog.CAP]),"fixture","fixture rights")
        result=self.public()
        self.assertNotIn(private,store.dump(result))
        self.assertEqual([c["url"] for c in result["evidence"]],[catalog.RU])
        self.assertNotIn(catalog.CAP,{s["url"] for s in result["sources"]})
        self.assertEqual(len(result["studies"]),1)

    def test_corrupt_superseded_and_missing_state_never_restore_catalog_prose(self):
        with store.db(True) as c:
            c.execute("UPDATE snapshot SET body=? WHERE hash=?",(b"altered",store.sha(self.raw[catalog.CAP])))
            store.snapshot(c,self.aid,catalog.DOCS[catalog.RU],catalog.RU,b"unpinned revision","application/pdf",{})
        self.assertEqual(self.public()["evidence"],[])
        self.assertEqual(self.http("/api/dossier/"+self.aid)["claims"],[])
        with store.db(True) as c:
            c.execute("DROP TABLE knowledge_source_state")
        no_state=self.public()
        self.assertEqual((no_state["sources"],no_state["studies"],no_state["evidence"]),([],[],[]))


if __name__=="__main__":
    unittest.main()
