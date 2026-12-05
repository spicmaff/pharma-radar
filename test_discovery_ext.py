"""Regression cases for archive replay, discovery access boundaries and scoped decision gates."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import discovery_ext as d


def study(nct="NCT01234567", status="RECRUITING", updated="2025-01-03", country="Japan", title="Study of X"):
    return {"protocolSection": {
        "identificationModule": {"nctId": nct, "briefTitle": title},
        "statusModule": {"overallStatus": status, "studyFirstPostDateStruct": {"date": "2025-01-01"},
                         "lastUpdatePostDateStruct": {"date": updated}},
        "designModule": {"phases": ["PHASE1", "PHASE2"]},
        "conditionsModule": {"conditions": ["A rare disease"]},
        "armsInterventionsModule": {"interventions": [{"name": "AB-01", "type": "DRUG", "otherNames": ["別名"]}]},
        "contactsLocationsModule": {"locations": [{"country": country}]},
        "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Test sponsor"}},
    }}


class DatedRadar(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(":memory:")
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE snapshot(hash TEXT PRIMARY KEY,body BLOB,mime TEXT);
            CREATE TABLE observation(id TEXT PRIMARY KEY,asset TEXT,source TEXT,url TEXT,hash TEXT,captured TEXT,summary TEXT);
        """)
        self.counter = 0

    def add(self, raw, captured, source=d.CTG, asset=None, url=None, summary=None):
        self.counter += 1
        oid = "obs-" + str(self.counter)
        if isinstance(raw, dict):
            nct = raw["protocolSection"]["identificationModule"]["nctId"]
            asset = asset or nct.lower()
            url = url or "https://clinicaltrials.gov/study/" + nct
            body = json.dumps(raw, sort_keys=True).encode()
            mime = "application/json"
        else:
            body, mime = raw, "application/pdf"
        digest = hashlib.sha256(body).hexdigest()
        self.c.execute("INSERT OR IGNORE INTO snapshot VALUES(?,?,?)", (digest, body, mime))
        self.c.execute("INSERT INTO observation VALUES(?,?,?,?,?,?,?)", (oid, asset, source, url, digest,
                                                                        captured, json.dumps(summary or {})))
        return oid

    def test_historical_source_dates_never_reconstruct_knowledge_before_capture(self):
        self.add(study(), "2025-01-07T10:00:00Z")
        negative = study(status="TERMINATED", updated="2025-01-09")
        negative["protocolSection"]["statusModule"]["whyStopped"] = "Funding"
        self.add(negative, "2025-01-14T10:00:00Z")
        self.assertEqual(d.radar_query(self.c, {"as_of":"2025-01-05"})["total"], 0)
        self.assertEqual(d.radar_query(self.c, {"as_of":"2025-01-10"})["records"][0]["status"], "RECRUITING")
        r = d.radar_query(self.c, {"as_of":"2025-01-14", "event":"terminated"})["records"][0]
        self.assertTrue(r["first_observed"].startswith("2025-01-07"))
        self.assertEqual(r["adverse_state"], "not_extracted_or_unreported")
        self.assertNotIn("safety_notice", r["events"])
        self.assertIsNone(next(e for e in r["event_details"] if e["type"]=="terminated")["event_date"])
        issue = d.radar_issue(self.c, {"before":"2025-01-10", "after":"2025-01-14"})
        self.assertEqual(issue["summary"]["changed"], 1)
        self.assertEqual(issue["changed"][0]["changed_fields"]["status"]["before"], "RECRUITING")
        self.assertEqual(issue["changed"][0]["before_provenance"]["observation_id"], "obs-1")
        delta = d.radar_issue(self.c, {"before":"2025-01-10", "after":"2025-01-14","status":"TERMINATED"})
        self.assertEqual(delta["added"][0]["change"], "entered_filter")
        delta = d.radar_issue(self.c, {"before":"2025-01-10", "after":"2025-01-14","status":"RECRUITING"})
        self.assertEqual(delta["left"][0]["change"], "left_filter")

    def test_published_record_can_have_future_trial_dates(self):
        projected = study(updated="2025-01-03")
        projected["protocolSection"]["statusModule"].update(
            startDateStruct={"date": "2025-10-01","type":"ESTIMATED"},
            completionDateStruct={"date": "2027-01","type":"ESTIMATED"})
        self.add(projected,"2025-01-03T11:00:00Z")
        self.assertEqual(d.radar_query(self.c,{"as_of":"2025-01-03T10:59:59Z"})["total"],0)
        self.assertEqual(d.radar_query(self.c,{"as_of":"2025-01-03T12:00:00Z"})["total"],1)

    def test_future_posting_excluded_and_latest_eligible_version_survives(self):
        self.add(study(), "2025-01-07T10:00:00Z")
        self.add(study(updated="2025-02-01"), "2025-01-08T10:00:00Z")
        new = study()
        new["protocolSection"]["statusModule"]["resultsFirstPostDateStruct"] = {"date":"2025-06-03"}
        self.add(new, "2025-01-08T10:25:00Z")
        r = d.radar_query(self.c, {"as_of":"2025-01-09"})
        self.assertEqual(r["records"][0]["observation_id"], "obs-1")
        self.assertEqual(r["exclusions"]["source_version_after_cutoff"], 2)

    def test_reobservation_restores_old_hash_with_correct_time(self):
        oid = self.add(study(), "2025-01-05T00:00:00Z")
        self.add(study(status="SUSPENDED"), "2025-01-08T12:00:00Z")
        d.record_reobservation(self.c, oid, "2025-01-10T12:00:00Z")
        self.assertEqual(d.radar_query(self.c, {"as_of":"2025-01-09"})["records"][0]["status"], "SUSPENDED")
        r = d.radar_query(self.c, {"as_of":"2025-01-10"})["records"][0]
        self.assertEqual(r["status"], "RECRUITING")
        self.assertEqual(r["first_observed"], "2025-01-05T00:00:00+00:00")
        self.assertEqual(r["version_observed_at"], "2025-01-10T12:00:00+00:00")

    def test_regulator_role_does_not_follow_study_sites_or_label(self):
        self.add(study(), "2025-01-07T10:00:00Z")
        self.add(b"%PDF-1.6 test", "2025-01-07T11:00:00Z", "PMDA", "x", "https://www.pmda.go.jp/files/000267068.pdf")
        self.add(b"%PDF-1.6 test", "2025-01-07T12:00:00Z", "FDA", "x", "https://www.accessdata.fda.gov/drugsatfda_docs/label/xx.pdf")
        self.add(b"title Lecanemab Injection Approved for Marketing", "2025-01-08T00:00:00Z", "NMPA", "y", d.NMPA_NOTICE)
        self.add(b"%PDF-1.6 test", "2025-01-08T02:00:00Z", "NMPA", "z", "https://other.invalid/doc")
        params = {"as_of": "2025-01-10"}
        non_government = d.radar_query(self.c, dict(params, site_country="JP"))["records"]
        self.assertEqual([r["source"] for r in non_government], [d.CTG])
        self.assertIsNone(non_government[0]["jurisdiction"])
        self.assertEqual(d.radar_query(self.c, dict(params, jurisdiction="JP"))["records"][0]["events"], ["review_document"])
        approvals = d.radar_query(self.c, dict(params, event="approval_reported"))["records"]
        self.assertEqual([r["source"] for r in approvals], ["NMPA"])
        self.assertIsNone(approvals[0]["event_date"])
        self.assertEqual(approvals[0]["public_available_at"], "2024-01-09")
        self.assertEqual(d.radar_query(self.c, dict(params, jurisdiction="CN"))["total"],1)

    def test_aggregate_on_full_filtered_selection_and_drilldown(self):
        for i in range(1,8):
            rec = study(nct=f"NCT{i:08d}",country="China" if i%2 else "Japan")
            rec["resultsSection"]={"adverseEventsModule":{"seriousEvents":[{"term":"Term A"}]}}
            self.add(rec, "2025-01-07T10:00:00Z")
        r = d.radar_query(self.c, {"as_of":"2025-01-08","phase":"PHASE1","q":"別名","limit":2})
        self.assertEqual((r["total"], len(r["records"])), (7,2))
        self.assertCountEqual([(x["value"],x["count"]) for x in r["aggregates"]["site_country"]], [("Japan",3),("China",4)])
        self.assertIn("adverse_events_reported",r["records"][0]["events"])
        self.assertEqual(d.radar_query(self.c,{"record_id":r["records"][0]["id"]})["total"],1)
        self.assertEqual(len(d.radar_issue(self.c, {"before":"2025-01-01","after":"2025-01-08"})["selected"]),5)
        self.assertEqual(d.radar_query(self.c,{"observed_from":"2025-01-08"})["total"],0)

    def test_aggregation_unknown_and_technical_revision(self):
        doc = study()
        del doc["protocolSection"]["designModule"]
        self.add(doc,"2025-01-04T00:00:00Z")
        doc["protocolSection"]["identificationModule"]["briefTitle"]="Editorial title"
        self.add(doc,"2025-01-05T00:00:00Z")
        result=d.radar_query(self.c,{"phase":"unknown"})
        self.assertEqual(result["total"],1)
        self.assertIn("phases",result["records"][0]["missing"])
        issue=d.radar_issue(self.c,{"before":"2025-01-04","after":"2025-01-05"})
        self.assertEqual((issue["summary"]["technical"],issue["summary"]["changed"]),(1,0))

    def test_issued_empty_period_and_bad_date_or_filter(self):
        issue = d.radar_issue(self.c,{"before":"2025-01-01","after":"2025-01-02"})
        self.assertEqual(issue["selected"],[])
        national=next(c for c in issue["coverage"] if c["source"]=="jRCT/JPRN")
        self.assertIsNone(national["denominator"])
        for bad in [{"q":["x"]},{"phase":["PHASE1",7]},{"phase":[]},{"as_of":"yesterday"},{"phaseX":"all"},{"limit":False}]:
            with self.assertRaises((ValueError,TypeError)):
                d.radar_query(self.c,bad)

    def test_malformed_snapshot_excluded(self):
        self.add(study(),"2025-01-04T00:00:00Z",url="https://other.invalid/study/NCT01234567")
        result=d.radar_query(self.c)
        self.assertEqual(result["exclusions"],{"malformed":1})
        self.assertEqual(result["total"],0)

    def test_date_precision_and_timezone(self):
        self.add(b"%PDF-1.6 test","2025-01-07T10:00:00+05:00","FDA","x","https://www.fda.gov/doc",
                 {"source_date":"2025-01"})
        self.assertEqual(d.radar_query(self.c,{"as_of":"2025-01-14"})["total"],0)
        self.assertEqual(d.radar_query(self.c,{"as_of":"2025-01-31","published_from":"2025-01-15"})["total"],0)
        self.assertEqual(d.radar_query(self.c,{"as_of":"2025-01-31","published_from":"2025-01-01"})["total"],1)

    def test_identity_conflicts_and_no_merges_from_strings(self):
        a,b = {"kind":"product","name":"AB-01","form":"A"},{"kind":"product","name":"AB-01","form":"B"}
        self.assertEqual(d.resolve_identity(a,b)["relation"],"conflict")
        del b["form"]
        self.assertFalse(d.resolve_identity(a,b)["merge"])
        self.assertEqual(d.resolve_identity(dict(kind="trial",nct="NCT00000001"),dict(kind="trial",nct="NCT00000001"))["relation"],"same_registry_record")


class ProductRoutes(unittest.TestCase):
    def setUp(self):
        self.asset = dict(id="asset1",indication="I",history=[],sources=[])
        self.params = dict(company="C",territory="RU",indication="I",as_of="2025-03-15")
        self.base = dict(asset="asset1",company="C",territory="RU",indication="I",route_id="license",
                         requirement="rights",assessment="supported",locator="p. 7",expert="reviewer",role="counsel",
                         effective_from="2025-02-01",expires="2025-08-01",note="Scoped review",source_hash="a"*64,
                         source_ref="memo-7")

    def add(self, id, date="2025-02-05T10:30:00Z", **fields):
        self.asset["history"].append(dict(id=id,at=date,kind="route_evidence",data=dict(self.base, **fields)))

    def route(self, rid, **params):
        return next(x for x in d.product_routes(self.asset,dict(self.params,**params))["routes"] if x["id"]==rid)

    def test_no_assumptions_as_clearance_no_cross_border_or_company_leakage(self):
        self.add("foreign",territory="JP")
        self.add("other",company="Z")
        self.add("future",date="2025-03-16T00:00:00Z")
        self.add("old",expires="2025-03-14")
        r=self.route("license",capabilities=["licensing"],evidence=[self.base])
        self.assertEqual(r["state"],"review_required")
        self.assertTrue(all(g["state"]=="missing" for g in r["requirements"]))
        self.assertEqual(r["declared_capabilities"],["licensing"])
        self.assertEqual(self.route("license",company="Z")["requirements"][0]["state"],"attested")

    def test_scope_and_conflict_with_explicit_supersession(self):
        self.add("good")
        self.add("denial",date="2025-03-04T01:00:00Z",assessment="adverse")
        self.assertEqual(self.route("license")["requirements"][0]["state"],"conflict")
        self.assertEqual(self.route("license")["state"],"blocked")
        self.assertEqual(self.route("own")["state"],"review_required")
        self.add("replacement",date="2025-03-10T01:00:00Z",supersedes="denial",expires="2025-03-30")
        self.assertEqual(self.route("license")["requirements"][0]["state"],"attested")
        self.assertEqual(self.route("license",as_of="2025-04-10")["requirements"][0]["state"],"attested")

    def test_all_requirements_do_not_create_automatic_clearance(self):
        for gate in d.ROUTES["license"][1]:
            self.add(gate,requirement=gate)
        self.assertEqual(self.route("license")["state"],"documented_for_review")
        self.assertEqual(d.product_routes(self.asset,self.params)["coverage"]["rights_clearance"],"expert_decision_required")

    def test_distinct_site_evidence_must_not_be_combined(self):
        for gate in d.ROUTES["own"][1]:
            self.add(gate,route_id="own",requirement=gate,site="A" if gate!="capacity" else "B")
        self.assertEqual(self.route("own")["state"],"review_required")
        self.assertTrue(self.route("own")["mixed_site"])
        self.assertIn("capacity",self.route("own",site="A")["missing"])

    def test_source_reference_integrity(self):
        self.asset["sources"]=[dict(id="oid",hash="b"*64,url="https://example.invalid",captured="2025-01-10T00:00:00Z")]
        with self.assertRaises(ValueError):
            d.validate_route_evidence(self.asset,dict(self.base,source_id="oid"))
        result=d.validate_route_evidence(self.asset,dict(self.base,source_id="oid",source_hash="b"*64))
        self.assertEqual(result["source_ref"],"https://example.invalid")
        for bad in [dict(self.base,asset="another"),dict(self.base,source_hash="invalid"),dict(self.base,requirement="irrelevant")]:
            with self.assertRaises(ValueError):d.validate_route_evidence(self.asset,bad)


class Provider(unittest.TestCase):
    def test_fixed_query_has_no_name_prerequisite(self):
        params, limit, mode=d.early_query(dict(posted_from="2025-01-01",posted_to="2025-01-31",country="CN"))
        self.assertIn('AREA[LocationCountry]"China"',params["query.term"])
        self.assertIn("AREA[Phase]PHASE1",params["query.term"])
        self.assertIn("ArmGroupLabel",params["fields"].split(","))
        self.assertIn("ArmGroupInterventionName",params["fields"].split(","))
        self.assertNotIn("query.intr",params)
        self.assertNotIn("query.cond",params)
        self.assertEqual(mode,"FAST")
        self.assertEqual(limit,10)
        any_phase, _, _=d.early_query({"phase":"ALL"})
        self.assertNotIn("AREA[Phase]",any_phase["query.term"])
        for bad in [{"country":'JP" OR x'},{"phase":"phase100"},{"private_note":"do not send"},{"limit":0}]:
            with self.assertRaises(ValueError):d.early_query(bad)

    def test_archive_pages_fail_atomically_and_retry_idempotently(self):
        import store
        import research
        class Answer:
            def __init__(self,val):self.val=val
            def json(self):return self.val

        second = study(nct="NCT00000002")
        first = study(nct="NCT00000001")
        broken = study(nct="invalid")
        with tempfile.TemporaryDirectory() as tmp, patch.object(store,"DATA",Path(tmp)):
            research.seed()
            replies=[Answer(dict(studies=[first],nextPageToken="x",totalCount=12)),
                     Answer(dict(studies=[second,broken]))]
            collect=dict(mode="DEEP",limit=12)
            r=d.discover_early(collect,fetch=lambda url,p:replies.pop(0))
            self.assertEqual((r["state"],r["requests"],r["found"]),("failed",2,1))
            self.assertEqual(r["coverage"],"partial")
            with store.db() as c:
                self.assertEqual(c.execute("select count(*) from observation").fetchone()[0],1)
                self.assertEqual(c.execute("select count(*) from members where run_id=?",(r["id"],)).fetchone()[0],1)
            retry=d.discover_early(collect,fetch=lambda url,p:Answer(dict(studies=[first,second],totalCount=2)))
            self.assertEqual(retry["state"],"complete")
            self.assertEqual(retry["snapshots"],1)
            with store.db() as c:self.assertEqual(c.execute("select count(*) from observation").fetchone()[0],2)


class Publications(unittest.TestCase):
    def xml(self, subset=("capivasertib","donanemab","lecanemab"), wrong_asset=None):
        import xml.etree.ElementTree as ET
        tree = ET.Element("PubmedArticleSet")
        for a in subset:
            expected = d.PAPERS[a]
            article = ET.SubElement(tree,"PubmedArticle")
            med = ET.SubElement(article,"MedlineCitation")
            ET.SubElement(med,"PMID").text=expected["pmid"]
            body = ET.SubElement(med,"Article")
            ET.SubElement(body,"Language").text="eng"
            ET.SubElement(body,"ArticleTitle").text="Metadata title"
            ET.SubElement(ET.SubElement(body,"Abstract"),"AbstractText").text="must not enter storage"
            journal = ET.SubElement(ET.SubElement(body,"Journal"),"JournalIssue")
            date = ET.SubElement(journal,"PubDate")
            for k,v in (("Year","2025"),("Month","Feb"),("Day","07")):
                ET.SubElement(date,k).text=v
            databank = ET.SubElement(ET.SubElement(body,"DataBankList"),"DataBank")
            ET.SubElement(databank,"DataBankName").text="ClinicalTrials.gov"
            ET.SubElement(ET.SubElement(databank,"AccessionNumberList"),"AccessionNumber").text=(
                "NCT00099999" if a==wrong_asset else expected["nct"])
            pub=ET.SubElement(article,"PubmedData")
            ET.SubElement(ET.SubElement(pub,"ArticleIdList"),"ArticleId",IdType="doi").text=expected["doi"]
        return ET.tostring(tree)

    def test_exact_accession_doi_and_pmid_required_abstracts_dropped(self):
        assets=list(d.PIVOTAL)
        xml=self.xml(wrong_asset="donanemab")
        rows,missing=d.project_publications(xml,assets)
        self.assertEqual(missing,{"donanemab":"doi_or_trial_accession_mismatch"})
        self.assertEqual(set(rows),{"capivasertib","lecanemab"})
        self.assertNotIn("must not enter storage",json.dumps(rows))
        changed=xml.replace(b"10.1056/NEJMoa2214131",b"10.0000/aaaaabbbbbxx")
        rows,missing=d.project_publications(changed,assets)
        self.assertIn("capivasertib",missing)
        self.assertNotIn("capivasertib",rows)
        for malformed in (b"<",b"<html></html>",b"<!ENTITY invalid>"):
            with self.assertRaises(ValueError):d.project_publications(malformed,assets)

    def test_normal_ledger_repeated_refresh_and_dated_family_membership(self):
        import store
        import research
        fake=lambda u,p:self.xml()
        with tempfile.TemporaryDirectory() as tmp, patch.object(store,"DATA",Path(tmp)):
            research.seed()
            with store.db(True) as c:
                research.ingest(c,study(nct="NCT04305496"),"capivasertib")
            first=d.capture_publications({},fetch=fake)
            retry=d.capture_publications({},fetch=fake)
            partial=d.capture_publications({},fetch=lambda u,p:self.xml(subset=["lecanemab"]))
            self.assertEqual((first["state"],first["snapshots"],retry["snapshots"]),("complete",3,0))
            self.assertEqual((partial["state"],partial["found"],partial["requests"]),("partial",1,1))
            self.assertNotIn("private",first["query"])
            with store.db(True) as c:
                c.execute("UPDATE observation SET captured='2025-02-05T00:00:00Z' WHERE source=?",(d.CTG,))
                c.execute("UPDATE observation SET captured='2025-04-04T00:00:00Z' WHERE source=?",(d.PUBMED,))
                early=d.evidence_families(c,dict(asset="capivasertib",as_of="2025-03-01"))
                later=d.evidence_families(c,dict(asset="capivasertib",as_of="2025-04-05"))
                self.assertEqual(early["families"][0]["document_count"],1)
                family=later["families"][0]
                self.assertEqual((family["independent_studies"],family["document_count"]),(1,2))
                self.assertEqual(set(r["role"] for r in family["records"]),{"registry_record","primary_publication_metadata"})
                self.assertEqual(d.radar_query(c,dict(source=d.PUBMED,as_of="2025-04-05"))["total"],3)
                for (blob,) in c.execute("SELECT s.body FROM observation o JOIN snapshot s ON o.hash=s.hash WHERE o.source=?",(d.PUBMED,)):
                    self.assertNotIn(b"must not enter storage",blob)

    def test_regulator_fragment_is_hash_and_url_bound(self):
        for a,e in d.PIVOTAL.items():
            r=dict(source="FDA",asset=a,url=e["label_url"],hash=e["label_sha"])
            d._family_annotation(r)
            self.assertEqual(r["family_id"],e["nct"])
            self.assertIn(e["nct"],r["family_locator"])
            for overwrite in (dict(hash="a"*64),dict(url="https://www.fda.gov/")):
                edited=dict(source="FDA",asset=a,url=e["label_url"],hash=e["label_sha"])
                edited.update(overwrite)
                d._family_annotation(edited)
                self.assertIsNone(edited["family_id"])

    def test_actual_sparsely_saved_provider_validation(self):
        path=Path(__file__).parent/"fixtures"/"pivotal_pubmed_projection.json"
        if not path.exists():
            self.skipTest("Source-verification fixture outside installed test tree")
        doc=json.loads(path.read_text())
        self.assertEqual(doc["excluded"],{})
        self.assertEqual(set(doc["records"]),set(d.PIVOTAL))
        for a,projection in doc["records"].items():
            exp=d.PIVOTAL[a]
            self.assertEqual((projection["pmid"],projection["doi"],projection["nct"]),(exp["pmid"],exp["doi"],exp["nct"]))
            self.assertEqual(projection["languages"],["eng"])
            self.assertFalse(projection["rights"]["full_text_fetched"])


class CapturedCaseIssue(unittest.TestCase):
    def cases(self):
        rows=[]
        for case in d.EARLY_CASES.values():
            status="TERMINATED" if case["name"]=="Cinpanemab" else "COMPLETED"
            row=study(nct=case["nct"],status=status)
            p=row["protocolSection"]
            p["designModule"]["phases"]=["PHASE2"]
            p["armsInterventionsModule"]["interventions"]=[
                dict(name=case["code"],type="DRUG"),dict(name="Placebo",type="DRUG")]
            if status=="TERMINATED":p["statusModule"]["whyStopped"]="Recorded stopping reason."
            rows.append(row)
        for nct in d.CASE_SIGNAL_IDS:
            row=study(nct=nct)
            if nct=="NCT07379424":
                row["protocolSection"]["armsInterventionsModule"]["interventions"]=[dict(name="A plus B",type="COMBINATION_PRODUCT")]
            rows.append(row)
        return {"studies":rows}

    def test_batch_dossiers_dedup_negative_and_rejected_combination(self):
        import store
        import research
        fake=lambda u,p:self.cases()
        papers=lambda u,p:Publications().xml(tuple(d.EARLY_CASES))
        with tempfile.TemporaryDirectory() as tmp,patch.object(store,"DATA",Path(tmp)):
            research.seed()
            before=store.now()
            first=d.capture_case_series({},study_fetch=fake,paper_fetch=papers)
            self.assertEqual((first["state"],first["requests"]),("complete",2))
            with store.db() as c:
                selected=d.decision_issue(c,dict(before=before,after=store.now()))
                self.assertEqual(len(selected["selected"]),4)
                self.assertEqual(selected["selected"][0]["name"],"Cinpanemab")
                self.assertEqual(selected["selected"][0]["clinical_effect"],"not_adjudicated")
                self.assertEqual(selected["selected"][0]["status"],"TERMINATED")
                self.assertEqual(len(selected["selected"][0]["evidence"]),2)
                self.assertTrue(any(r["reason"]=="component_identity_unresolved" for r in selected["rejected"]))
                for aid,case in d.EARLY_CASES.items():
                    a=store.dossier(c,aid)
                    self.assertEqual(a["name"],case["name"])
                    self.assertEqual(a["identity_scope"]["nct"],case["nct"])
                start=store.now()
            duplicate=d.capture_case_series({},study_fetch=fake,paper_fetch=papers)
            self.assertEqual(duplicate["publications"]["snapshots"],0)
            with store.db() as c:
                self.assertEqual(d.decision_issue(c,dict(before=start,after=store.now()))["selected"],[])

    def test_known_region_facts_are_hash_pinned_and_geo_role_scoped(self):
        import store
        import research
        blob=b"%PDF-local synthetic confirmation"
        valid={k:dict(v,sha=hashlib.sha256(blob).hexdigest()) for k,v in d.NATIONAL_DOCS.items()}
        with tempfile.TemporaryDirectory() as tmp,patch.object(store,"DATA",Path(tmp)),patch.dict(d.NATIONAL_DOCS,valid,clear=True):
            research.seed()
            failed=d.capture_regulatory(dict(jurisdictions=["JP"]),fetch=lambda u:b"%PDF-other")
            self.assertEqual(failed["state"],"failed")
            before=store.now()
            captured=d.capture_regulatory({},fetch=lambda u:blob)
            self.assertEqual(captured["state"],"partial")
            self.assertEqual(captured["requests"],2)
            self.assertIn("CN",captured["failures"])
            with store.db() as c:
                self.assertEqual(d.national_approvals(c,dict(as_of=before))["total"],0)
                outcomes=d.national_approvals(c,{})
                self.assertEqual({r["event_date"] for r in outcomes["records"]},{"2023-09-25","2023-11-16"})
                self.assertTrue(all(not r["site_countries"] for r in outcomes["records"]))
                self.assertTrue(all(r["rights"]["raw_document_stored"] is False for r in outcomes["records"]))
                self.assertTrue(all(r["events"]==["marketing_authorization"] for r in outcomes["records"]))
                self.assertEqual(d.radar_query(c,dict(site_country="JP"))["total"],0)
                self.assertEqual(d.radar_query(c,dict(jurisdiction="JP"))["total"],1)

    def test_partial_or_unexpected_case_panel_never_commits_partial_trials(self):
        import store
        import research
        with tempfile.TemporaryDirectory() as tmp,patch.object(store,"DATA",Path(tmp)):
            research.seed()
            bad=self.cases()
            bad["studies"].pop()
            out=d.capture_case_series({},study_fetch=lambda u,p:bad,paper_fetch=lambda *a:self.fail("unexpected request"))
            self.assertEqual((out["state"],out["requests"],out["registry"]["record_ids"]),("failed",1,[]))
            with store.db() as c:self.assertEqual(c.execute("select count(*) from observation").fetchone()[0],0)


if __name__=="__main__":
    unittest.main()
