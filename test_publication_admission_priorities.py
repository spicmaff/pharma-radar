"""Manufactured fixture tests for acquisition priority and PubMed related notices."""
from copy import deepcopy
import unittest
from unittest.mock import patch
import publication_evidence_runtime as publication
from test_publication_evidence_runtime import compiled,xml,snap,query,card
import clinical_intelligence as ci

def qualifier(kind="therapy_setting",value="maintenance",polarity="include"):
    return {"kind":kind,"value":value,"polarity":polarity,
            "source":{"text":value,"start":0,"end":len(value)},"source_question":"ENGINEERING ONLY"}

def candidate(pmid,title,identifier=None):
    return {"candidate_id":identifier or pmid,"record_type":"publication","title":title,
            "identifiers":{"pmid":[pmid]},"identifier_conflicts":[],
            "provenance":[{"source":"engineering source metadata","source_id":pmid}]}

def relation(kind):
    return '<CommentsCorrectionsList><CommentsCorrections RefType="'+kind+'"><RefSource>Engineering linked item</RefSource><PMID>900000099</PMID></CommentsCorrections></CommentsCorrectionsList>'

class PublicationPriorities(unittest.TestCase):
    def test_exact_product_and_indication_outside_hash_prefix_are_acquired_first(self):
        c=compiled(clinical_qualifiers=[qualifier()])
        candidates=[candidate(str(900000001+i),"Engineering unrelated research",f"{i:04d}") for i in range(12)]
        relevant=candidate("900000021","Examplemab maintenance in Example disease","zzzz")
        candidates.append(relevant)
        choice=publication.prioritize_candidate_pmids(candidates,c)
        self.assertEqual(choice["pmids"][0],"900000021")
        self.assertEqual(len(choice["pmids"]),13)
        self.assertFalse(choice["selection_is_admission"])
        self.assertEqual(choice["ranked"][0]["basis"]["qualifiers_in_title"][0]["value"],"maintenance")
        self.assertIn("source_title_sha256",choice["ranked"][0])

    def test_title_priority_is_order_independent_and_preserves_every_valid_pmid(self):
        rows=[candidate("900000003","Examplemab in Example disease"),
              candidate("900000001","Other molecule"),candidate("900000002","Examplemab maintenance in Example disease")]
        c=compiled(clinical_qualifiers=[qualifier()])
        first=publication.prioritize_candidate_pmids(rows,c)
        second=publication.prioritize_candidate_pmids(list(reversed(rows)),c)
        self.assertEqual(first["pmids"],second["pmids"])
        self.assertEqual(set(first["pmids"]),{"900000001","900000002","900000003"})

    def test_conflicting_identifiers_are_not_promoted_by_a_matching_title(self):
        a=candidate("900000001","Examplemab maintenance in Example disease")
        a["identifier_conflicts"]=[{"namespace":"pmid","values":["900000001","900000002"]}]
        choice=publication.prioritize_candidate_pmids([a],compiled())
        self.assertEqual(choice["pmids"],[])
        self.assertEqual(choice["conflicting_candidates"],["900000001"])

    def test_negative_title_scope_is_not_positive_priority(self):
        c=compiled(clinical_qualifiers=[qualifier("trial_design","randomized")])
        rows=[candidate("900000001","Examplemab in Example disease: non-randomized study"),
              candidate("900000002","Examplemab in Example disease: randomized study")]
        choice=publication.prioritize_candidate_pmids(rows,c)
        self.assertEqual(choice["pmids"][0],"900000002")
        self.assertTrue(choice["ranked"][1]["basis"]["opposed_title_qualifiers"])

    def test_bounded_normal_hook_keeps_deferred_and_still_rejects_nonprimary(self):
        q=query(compiled(clinical_qualifiers=[qualifier()]))
        q["speed"]="full"
        q["retrieval_evidence"]["candidates"]=[candidate(str(900000010+i),"Engineering unrelated paper") for i in range(12)]
        q["retrieval_evidence"]["candidates"].append(candidate("900000001","Examplemab maintenance in Example disease"))
        calls=[]
        def acquire(ids):
            calls.append(ids)
            return xml(pubtype="Review")
        out=publication.enrich_query_record(q,acquire=acquire)
        self.assertEqual(len(calls[0]),8)
        self.assertEqual(calls[0][0],"900000001")
        receipt=out["publication_evidence"]["acquisition"]
        self.assertEqual(len(receipt["deferred_pmids"]),5)
        self.assertEqual(out["publication_evidence"]["accepted"],[])
        self.assertEqual(q.get("publication_evidence"),None)

class PubmedRelationsAndDates(unittest.TestCase):
    def extract(self,body,c=None):
        return publication.extract_publications([snap(body)],c or compiled())

    def test_comment_links_do_not_become_corrections_and_are_preserved(self):
        for kind in ("CommentIn","CommentOn"):
            with self.subTest(kind=kind):
                result=self.extract(xml(extra=relation(kind)))
                self.assertEqual(len(result["accepted"]),1)
                article=result["accepted"][0]
                self.assertEqual(article["record"]["source_related_notices"][0]["reference_type"],kind)
                self.assertEqual(len(article["observations"]),1)

    def test_correction_retraction_concern_update_and_unknown_links_remain_held(self):
        for kind in ("ErratumIn","RetractionIn","RetractionOf","ExpressionOfConcernIn",
                     "UpdateIn","CorrectedandRepublishedIn","UnknownRelation",""):
            with self.subTest(kind=kind):
                result=self.extract(xml(extra=relation(kind)))
                self.assertEqual(result["accepted"],[])
                self.assertEqual(result["held"][0]["reason"],"primary_uncorrected_trial_not_established")
                self.assertEqual(result["held"][0]["blocking_related_notices"][0]["reference_type"],kind)

    def test_comment_article_type_is_not_a_primary_trial(self):
        body=xml(pubtype="Comment",extra=relation("CommentOn"))
        self.assertEqual(self.extract(body)["accepted"],[])

    def test_epub_precedes_print_without_becoming_historical_http_bytes(self):
        body=xml(month="Apr",day="12",extra=relation("CommentIn"))
        body=body.replace(b"</Article>",b'<ArticleDate DateType="Electronic"><Year>2012</Year><Month>03</Month><Day>27</Day></ArticleDate></Article>')
        out=self.extract(body,compiled(end="2012-04-01"))
        self.assertEqual(len(out["accepted"]),1)
        record=out["accepted"][0]["record"]
        self.assertEqual(record["source_publication_date"],"2012-03-27")
        self.assertEqual(record["publication_date_bounds"],["2012-03-27","2012-03-27"])
        self.assertFalse(record["historical_snapshot"])

    def test_print_only_after_cutoff_is_still_held(self):
        out=self.extract(xml(month="Apr",day="12",extra=relation("CommentIn")),compiled(end="2012-04-01"))
        self.assertEqual(out["accepted"],[])
        self.assertEqual(out["held"][0]["reason"],"publication_date_outside_or_ambiguous")

    def test_comment_exception_does_not_bypass_explicit_population_or_country(self):
        c=compiled(clinical_qualifiers=[qualifier("histology","serous")])
        out=self.extract(xml(extra=relation("CommentIn")),c)
        self.assertEqual(out["accepted"],[])
        self.assertEqual(out["held"][0]["reason"],"explicit_scope_not_verified")
        self.assertFalse(out["held"][0]["verdict"]["passed"])

    def test_source_claims_replay_after_benign_comment_relation(self):
        c=compiled()
        envelope=snap(xml(extra=relation("CommentIn")))
        evidence=publication.extract_publications([envelope],c)
        evidence["snapshots"]=[envelope]
        a=publication.attach_publications(card(c),evidence,c)
        self.assertTrue(publication.verify_attached(a)["valid"])
        self.assertTrue(ci.validate_contract(a["clinical_intelligence"],recompute=True)["valid"])
        self.assertEqual(a["clinical_intelligence"]["calculations"][0]["operation"],"published_ratio")
        self.assertIsNone(a["clinical_intelligence"]["claims"][0]["value"]["benefit"])

if __name__=="__main__":unittest.main()
