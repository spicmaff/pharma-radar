"""Identity and evidence-boundary regression tests; no clinical fixtures."""
import unittest
from retrieval_coverage.models import Query, Record
from retrieval_coverage.identity import deduplicate
from retrieval_coverage.ranking import rank
from retrieval_coverage.bridge import evidence_candidates, known_item_recall


def publication(source="pubmed", identifier="100", **kw):
    values = dict(source=source, source_id=identifier, kind="publication",
                  title="Test publication", url="https://example.test/" + identifier,
                  identifiers={"pmid": ["100"], "doi": ["10.1234/abc"]},
                  abstract="Long detailed abstract.", metadata={"retracted": False})
    values.update(kw)
    return Record(**values)


class IdentityRegressionTests(unittest.TestCase):
    def test_publication_id_stable_when_second_source_joins_same_pmid(self):
        first = publication()
        second = publication("europe_pmc", "MED:100", abstract="Short")
        before = deduplicate([first])[0]
        after = deduplicate([first, second])[0]
        self.assertEqual(before["retrieval_id"], after["retrieval_id"])
        self.assertEqual(after["identity_key"], "publication:pmid:100")
        self.assertIn("doi:10.1234/abc", after["identity_aliases"])
        self.assertIn("source:europe_pmc:MED:100", after["identity_aliases"])

    def test_source_added_in_different_order_does_not_change_id(self):
        a, b = publication(), publication("crossref", "10.1234/abc",
                                         identifiers={"doi": ["10.1234/abc"]})
        self.assertEqual(deduplicate([a, b])[0]["retrieval_id"],
                         deduplicate([b, a])[0]["retrieval_id"])

    def test_shorter_retraction_source_cannot_be_hidden_by_longer_abstract(self):
        a = publication(metadata={"retracted": False, "language": "en"},
                        dates={"updated": "2025-01-01"})
        b = publication("europe_pmc", "MED:100", abstract="Short",
                        metadata={"is_retracted": True, "language": "eng"},
                        dates={"updated": "2026-01-01"})
        merged = deduplicate([a, b])[0]
        self.assertTrue(merged["metadata"]["retracted"])
        self.assertTrue(merged["metadata"]["is_retracted"])
        self.assertEqual(len(merged["metadata"]["negative_notice_observations"]["retracted"]["observations"]), 2)
        self.assertTrue(any(x["field"] == "language" for x in merged["metadata_conflicts"]))
        self.assertEqual({x["value"] for x in merged["date_observations"]},
                         {"2025-01-01", "2026-01-01"})

    def test_false_string_is_not_a_positive_notice(self):
        a = publication(metadata={"retracted": "N", "is_pulled": "false"})
        merged = deduplicate([a])[0]
        self.assertFalse(merged["metadata"]["retracted"])
        self.assertFalse(merged["metadata"]["is_pulled"])

    def test_conflicting_strong_ids_are_exposed(self):
        a = publication()
        b = publication("crossref", "10.1234/def",
                        identifiers={"pmid": ["100"], "doi": ["10.1234/def"]})
        merged = deduplicate([a, b])[0]
        self.assertIn({"namespace": "doi", "values": ["10.1234/abc", "10.1234/def"]},
                      merged["identifier_conflicts"])

    def test_trial_mentions_do_not_merge_two_publications(self):
        a = publication(identifiers={"pmid": ["100"]},
                        metadata={"registry_identifiers": {"nct": ["NCT05030779"]}})
        b = publication("pubmed", "101", identifiers={"pmid": ["101"]},
                        metadata={"registry_identifiers": {"nct": ["NCT05030779"]}})
        self.assertEqual(len(deduplicate([a, b])), 2)

    def test_cross_registered_trial_keeps_all_national_identity_aliases(self):
        a = Record("ctgov", "NCT05030779", "trial", "Trial", "",
                   identifiers={"nct": ["NCT05030779"], "chictr": ["ChiCTR2300072200"]})
        b = Record("chictr", "ChiCTR2300072200", "trial", "Trial", "",
                   identifiers={"chictr": ["ChiCTR2300072200"]})
        records = deduplicate([a, b])
        self.assertEqual(len(records), 1)
        self.assertIn("chictr:CHICTR2300072200", records[0]["identity_aliases"])

    def test_rank_normalizes_doi_url_and_pmid_prefix(self):
        row = deduplicate([publication()])[0]
        for identifier in ("https://doi.org/10.1234/ABC", "PMID: 100"):
            self.assertTrue(rank([row], Query("", identifiers=[identifier]))[0]["exact_identifier"])

    def test_bridge_does_not_relabel_ctis_member_state_as_active_study_site(self):
        trial = Record("ctis", "2024-510272-24-00", "trial", "Trial", "",
                       countries=["France"], metadata={"country_role": "member_state_concerned"})
        merged = deduplicate([trial])[0]
        item = evidence_candidates({"records": [merged]})["candidates"][0]
        self.assertEqual(item["country_role"], "member_state_concerned")
        self.assertEqual(item["country_observations"][0]["countries"], ["France"])
        self.assertEqual(item["clinical_claims"], [])

    def test_bridge_preserves_unassigned_country_role_and_notice_provenance(self):
        row = deduplicate([publication(metadata={"is_retracted": True})])[0]
        item = evidence_candidates({"records": [row]})["candidates"][0]
        self.assertEqual(item["country_role"], "unspecified")
        self.assertTrue(item["negative_notice_observations"]["retracted"]["value"])
        self.assertFalse(item["regulatory_decision_verified"])

    def test_known_item_namespaces_normalized(self):
        row = deduplicate([publication()])[0]
        result = known_item_recall({"records": [row]}, [{"namespace": "PMID", "id": "PMID:100"}])
        self.assertEqual(result["found"], 1)


if __name__ == "__main__":
    unittest.main()
