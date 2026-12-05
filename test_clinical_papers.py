"""Numerical, scope and admission tests. No abstract text or external requests."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import clinical_papers as papers
import store

FOLDER=Path(__file__).parent
ORF="nct05051579"
RET="nct04881760"
CIN="nct03318523"
CUTOFF="2024-01-03T00:00:00+00:00"


def encoded(doc,aid):
    body=store.dump(doc).encode()
    return dict(body=body,hash=hashlib.sha256(body).hexdigest(),source="PubMed",asset=aid,url="https://pubmed.ncbi.nlm.nih.gov/"+papers.PAPERS[aid]["pmid"]+"/",
                id="fixture-"+aid,captured=CUTOFF)


def archived(aid):
    spec=papers.PAPERS[aid]
    # The reference file pins the result digest independently of the fresh
    # serialization. Reproduction from actual EFetch is clinical_paper_source_check.
    projection=papers._projection(aid,spec["tokens"].split())
    return dict(schema="pubmed.bibliography.v1",asset=aid,pmid=spec["pmid"],doi=spec["doi"],
                nct=aid.upper(),trial_accessions=[aid.upper()],clinical_projection=projection,
                publication_types=["Clinical Trial"],notices=[])


def observed(aid):
    p=papers.profile(aid,{},encoded(archived(aid),aid))
    return {row["id"]:row for row in p["observations"]}


class PaperTest(unittest.TestCase):
    def test_index_chronology_checked_separately_from_print_issue(self):
        for indexed in ("2099-01-03","2099-01","2099"):
            publication=dict(archived(RET),indexed_date=indexed)
            row=encoded(publication,RET)
            self.assertEqual(papers.trusted_facts(row),[])
            self.assertFalse(papers.profile(RET,{},row)["observations"])
        earlier=dict(archived(RET),indexed_date="2023-06-30",journal_issue_date="2025-01")
        self.assertTrue(papers.trusted_facts(encoded(earlier,RET)))

    def test_real_efetch_projection_receipts(self):
        fixture=json.loads((FOLDER/"clinical_paper_factual_fixtures.json").read_text())
        self.assertFalse(fixture["raw_retained"])
        self.assertEqual(len(fixture["documents"]),3)
        for ref in fixture["documents"]:
            aid=ref["asset"]
            p=archived(aid)["clinical_projection"]
            self.assertEqual(hashlib.sha256(papers._dump(p)).hexdigest(),ref["projection_sha256"])
            self.assertEqual(p["results_sha256"],ref["results_sha256"])
            self.assertEqual(p["methods_sha256"],ref["methods_sha256"])
            for expected,actual in zip(ref["observations"],p["observations"],strict=True):
                self.assertEqual(expected,{k:actual[k] for k in expected})
            out=papers.profile(aid,{},encoded(archived(aid),aid))
            self.assertEqual(out["status"],"documented")
            self.assertEqual(out["approval_status"],"unknown_from_this_publication")
            self.assertEqual(out["bindings"],[])
            self.assertIsNone(out["regulatory_action_date"])
            self.assertEqual(len(papers.trusted_facts(encoded(archived(aid),aid))),ref["count"])

    def test_orforglipron_cross_dose_range_is_not_confidence_interval(self):
        obs=observed(ORF)
        row=obs["weight-active-26"]
        self.assertEqual(row["value"],[-12.6,-8.6])
        self.assertEqual(row["range_type"],"across_doses")
        self.assertNotIn("ci95",row)
        self.assertEqual(row["role"],"primary")
        self.assertEqual(obs["weight-placebo-26"]["value"],-2.)
        self.assertEqual(obs["weight-active-36"]["role"],"secondary")
        self.assertEqual(obs["gi-discontinuation"]["value"],[10,17])
        self.assertIsNone(obs["gi-discontinuation"]["week"])

    def test_retatrutide_ls_means_combined_arms_and_responders(self):
        obs=observed(RET)
        primary=[o for o in obs.values() if o["role"]=="primary"]
        self.assertEqual([o["value"] for o in primary],[-7.2,-12.9,-17.3,-17.5,-1.6])
        self.assertTrue(all(o["week"]==24 and o["statistic"]=="least_squares_arm_mean" for o in primary))
        self.assertIsNone(obs["weight-4mg_combined-24"]["comparator"])
        self.assertEqual(obs["weight-12mg-48"]["value"],-24.2)
        self.assertEqual(obs["responders-8mg_combined-10"]["value"],91)
        self.assertEqual(obs["heart-rate-peak"]["value"],24)
        self.assertIsNone(obs["weight-12mg-48"]["denominator"])

    def test_cinpanemab_contrasts_and_stopping(self):
        obs=observed(CIN)
        self.assertEqual(sum(obs["randomized-"+arm]["value"] for arm in ("placebo","250mg","1250mg","3500mg")),357)
        self.assertEqual(obs["score-250mg-52"]["value"],10.5)
        self.assertEqual(obs["contrast-250mg-52"]["value"],-.3)
        self.assertEqual(obs["contrast-250mg-52"]["ci95"],[-4.9,4.3])
        self.assertEqual(obs["contrast-250mg-52"]["p_value"],.90)
        self.assertEqual(obs["contrast-1250mg-72"]["ci95"],[-3.3,4.4])
        self.assertEqual(obs["contrast-3500mg-72"]["value"],-.8)
        self.assertEqual(obs["contrast-3500mg-72"]["comparator"],"pooled_delayed_start_cinpanemab_at_week_52")
        self.assertEqual(obs["study-stop"]["week"],72)
        self.assertEqual(obs["study-stop"]["value"],"stopped_for_lack_of_efficacy")

    def test_negative_identity_notices_digest_and_future(self):
        base=archived(CIN)
        invalid=[]
        for key,value in (("asset",ORF),("pmid","37351564"),("doi","10.1000/wrong"),("trial_accessions",[ORF.upper()]),
                          ("notices",[{"type":"ErratumIn"}]),("notices",[{"type":"ExpressionOfConcernIn"}]),
                          ("publication_types",["Retracted Publication"])):
            invalid.append(dict(base,**{key:value}))
        for key,val in (("results_sha256","0"*64),("methods_sha256","1"*64),("trial",RET.upper())):
            x=deepcopy(base)
            x["clinical_projection"][key]=val
            invalid.append(x)
        x=deepcopy(base);x["clinical_projection"]["observations"][0]["value"]=1;invalid.append(x)
        for b in invalid:
            row=encoded(b,CIN)
            with self.subTest(key=b.get("pmid")):
                self.assertEqual(papers.trusted_facts(row),[])
                self.assertEqual(papers.profile(CIN,{},row)["observations"],[])
        row=encoded(base,CIN)
        self.assertEqual(papers.profile(CIN,{"as_of":"2023-01-01"},row)["status"],"unavailable_as_of")
        self.assertEqual(papers.trusted_facts(dict(row,hash="0"*64)),[])
        self.assertEqual(papers.trusted_facts(dict(row,url="https://pubmed.ncbi.nlm.nih.gov/37351564/")),[])

    def test_false_xml_cannot_self_attest_by_declaring_expected_hash(self):
        spec=papers.PAPERS[CIN]
        root=ET.fromstring(f"""<PubmedArticle><MedlineCitation><PMID>{spec['pmid']}</PMID><Article>
            <DataBankList><DataBank><DataBankName>ClinicalTrials.gov</DataBankName><AccessionNumberList>
            <AccessionNumber>{CIN.upper()}</AccessionNumber></AccessionNumberList></DataBank></DataBankList>
            <Abstract><AbstractText Label="METHODS">{spec['methods']}</AbstractText><AbstractText Label="RESULTS">
            {spec['results']}: outcome changed</AbstractText></Abstract></Article></MedlineCitation>
            <PubmedData><ArticleIdList><ArticleId IdType="doi">{spec['doi']}</ArticleId></ArticleIdList></PubmedData></PubmedArticle>""")
        self.assertEqual(papers.extract_projection(CIN,root)["reason"],"section_version_mismatch")
        self.assertEqual(papers.extract_projection(RET,root)["reason"],"identifier_mismatch")
        ET.SubElement(root.find("./MedlineCitation"),"CommentsCorrectionsList").append(ET.Element("CommentsCorrections",RefType="RetractionIn"))
        self.assertEqual(papers.extract_projection(CIN,root)["reason"],"publication_notice_requires_review")

    def test_historical_source_uses_eligible_version(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(store,"DATA",Path(temp)):
            store.init()
            with store.db(True) as c:
                c.execute("INSERT INTO asset(id,name,payload) VALUES(?,?,?)",(CIN,"Cinpanemab","{}"))
                initial=archived(CIN)
                for day,p in ((1,initial),(4,dict(initial,notices=[{"type":"RetractionIn"}]))):
                    row=encoded(p,CIN)
                    oid,_=store.snapshot(c,CIN,row["source"],row["url"],row["body"],"application/json",{})
                    c.execute("UPDATE observation SET captured=? WHERE id=?",(f"2024-01-0{day}T08:00:00+00:00",oid))
                prev=papers.latest_observation(c,CIN,"2024-01-02")
                self.assertEqual(papers.profile(CIN,{"as_of":"2024-01-02"},prev)["status"],"documented")
                latest=papers.latest_observation(c,CIN)
                self.assertEqual(papers.profile(CIN,{},latest)["status"],"publication_notice_requires_review")


if __name__=="__main__":
    unittest.main()
