"""Native import fixtures and explicit real-snapshot acceptance.
Synthetic permission documents below are isolated test fixtures, never actual authorization.
"""
import csv,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import universal_native as n
import universal_asia_links as a
from universal_scope import compile_plan
from universal_regulatory_context import source_summary,context
from universal_engine import validate

class NativeImportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.patch=patch.object(n,"ROOT",self.root)
        self.patch.start();self.addCleanup(self.patch.stop)
        reserve=patch.object(n,"RESERVE",0);reserve.start();self.addCleanup(reserve.stop)
        self.permission=self.root/"fixture-permission.txt"
        self.permission.write_text("SYNTHETIC TEST ONLY: no authorization in the real world")
        self.file=self.root/"fixture.csv"
        self.manifest=self.root/"manifest.json"
    def prepare(self,source="jrct",rows=None,**changes):
        sources={"jrct":("jRCT2031260001","https://jrct.mhlw.go.jp/en-top","前立腺癌"),
                 "umin":("UMIN000000001","https://www.umin.ac.jp/ctr/index.htm","前立腺癌"),
                 "cde":("CTR20260001","https://www.chinadrugtrials.org.cn/index.html","前列腺癌"),
                 "chictr":("ChiCTR2600000001","https://www.chictr.org.cn/indexEN.html","前列腺癌")}
        id,url,condition=sources[source]
        with self.file.open("w",encoding="utf-8",newline="") as f:
            w=csv.writer(f);w.writerow(["id","title","condition","drug","date","secondary_ids"])
            w.writerows(rows if rows is not None else [[id,"Synthetic protocol",condition,"Test drug","2026-10-01","NCT00000001"]])
        m={"source":source,"rights_authorized":True,"intended_use":"internal_commercial_research","permission_document":str(self.permission),"export":str(self.file),"origin_url":url,"captured_at":"2026-12-05T00:00:00+00:00",
           "field_map":{"source_id":"id","title":"title","conditions":"condition","interventions":"drug","registered":"date","secondary_ids":"secondary_ids"}}
        m.update(changes);self.manifest.write_text(json.dumps(m))
    def plan(self,source="jrct"):
        return compile_plan("Все препараты для лечения рака предстательной железы из реестров Японии и Китая за последние три месяца",today="2026-12-05")
    def test_import_each_native_format_and_select(self):
        for source in ("jrct","umin","cde","chictr"):
            with self.subTest(source=source):
                self.prepare(source);r=n.install(self.manifest)
                self.assertEqual(r["status"],"authorized_export_imported")
                s=n.select(source,self.plan())
                self.assertEqual(len(s["records"]),1)
                self.assertEqual(s["events"][0]["type"],"registered")
                self.assertEqual(s["records"][0]["source_sha256"],r["sha256"])
    def test_permission_required(self):
        self.prepare(rights_authorized=False)
        with self.assertRaises(ValueError):n.install(self.manifest)
        self.assertEqual(n.status("jrct")["status"],"authorization_or_export_required")
    def test_bad_host_rejected(self):
        self.prepare(origin_url="https://example.com/export")
        with self.assertRaises(ValueError):n.install(self.manifest)
    def test_duplicate_rejected(self):
        row=["CTR20260001","Synthetic protocol","前列腺癌","Test drug","2026-10-01",""]
        self.prepare("cde",rows=[row,row])
        with self.assertRaises(ValueError):n.install(self.manifest)
    def test_partial_date_not_in_exact_window(self):
        self.prepare(rows=[["jRCT2031260001","Synthetic protocol","前立腺癌","Test drug","2026-10",""]])
        n.install(self.manifest)
        self.assertEqual(n.select("jrct",self.plan())["events"],[])
    def test_after_cutoff(self):
        self.prepare();n.install(self.manifest)
        p=self.plan();p["as_of"]="2026-11-30"
        self.assertEqual(n.select("jrct",p)["coverage"][0]["status"],"after_cutoff")
    def test_id_only_reference_extraction(self):
        rows=a.links({"orgStudyIdInfo":{"id":"jRCT2031260001","type":"OTHER"},"secondaryIdInfos":[{"id":"CTR20260001","type":"OTHER","domain":"Japan"}],"briefTitle":"UMIN000000001"})
        self.assertEqual({x["source"] for x in rows},{"jrct","cde"})

@unittest.skipUnless(os.environ.get("RADAR_REAL_ACCEPTANCE")=="1","Explicit warehouse acceptance")
class RealTests(unittest.TestCase):
    def test_index(self):
        x=a.status()
        self.assertEqual(x["status"],"indexed")
        self.assertEqual(x["invalid"],0)
        self.assertEqual(x["scanned"],614857)
        self.assertEqual(x["links"],1068)
        self.assertEqual(x["ctgov_protocols"],1024)
    def test_asia_only_not_counted_as_native(self):
        root=Path(os.environ["RADAR_ACCEPTANCE_DATA"])
        r=json.loads((root/"ur-demo-asia-only/report.json").read_text())
        self.assertTrue(validate(r)["valid"])
        self.assertEqual(r["summary"]["asia_reference_context_protocols"],124)
        self.assertEqual(r["summary"]["asia_explicit_native_id_protocols"],10)
        self.assertEqual(r["summary"]["national_metadata_records"],0)
        self.assertFalse(r["cards"])
        self.assertEqual({x["source"] for x in r["source_coverage"]},{"jrct","umin","cde","chictr"})
    def test_regulatory(self):
        r=source_summary()
        self.assertEqual(r["pmda_drugs"],457)
        self.assertEqual(r["pmda"],35)
        c=context("semaglutide",[],"2026-12-05")
        self.assertGreater(c["orange_patent_count"],0)
        self.assertTrue(all(x["jurisdiction"]=="US" for x in c["orange_patents"]))
    def test_publication(self):
        root=Path(os.environ["RADAR_ACCEPTANCE_DATA"])
        r=json.loads((root/"ur-demo-select-primary/report.json").read_text())
        self.assertTrue(validate(r)["valid"])
        self.assertGreater(r["summary"]["primary_articles_recovered"],0)
        self.assertGreater(r["summary"]["publication_calculations"],0)
        self.assertTrue(all(x["score"] is None for x in r["cards"][0]["metrics_v1"]["rows"]))
        offline=json.loads((root/"ur-demo-select-replay/report.json").read_text())
        self.assertTrue(validate(offline)["valid"])
        self.assertFalse(offline["execution"]["network_enrichment"])
        self.assertGreater(offline["summary"]["publication_calculations"],0)
        self.assertTrue(any(x.get("cache_hit") for x in offline["cards"][0]["publication_recovery"]["attempts"]))

if __name__=="__main__":unittest.main()
