"""Check the ten fixed comparisons against frozen oracles and the published-run receipt."""
import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "validation" / "quality_comparison_ru.json"
ORACLES = ROOT / "checks" / "independent_examples_20261205" / "COMPARISON.json"
# Derived from the audited run's sealed query IDs, card IDs and exact answer hashes.
RUN_IDENTITY_SHA256 = "feabb15d9c13417414744ac40f8ff7a4c84b2a1fdd899087c7cd250177bbd7fd"


class FrozenQualityComparisons(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(DATA.read_bytes())
        self.cases = self.data["cases"]

    def test_questions_and_reference_answers_match_the_original_benchmark(self):
        frozen = {row["id"]: row for row in json.loads(ORACLES.read_bytes())["cases"]}
        self.assertEqual(len(self.cases), 10)
        self.assertEqual({row["id"] for row in self.cases}, set(frozen))
        for case in self.cases:
            original = frozen[case["id"]]
            with self.subTest(case=case["id"]):
                self.assertEqual(case["question"], original["question"])
                self.assertEqual(case["as_of"], original["as_of"])
                self.assertEqual(case["reference"], original["independent_answer"])
                self.assertEqual(len(case["criteria"]), original["required_criteria_count"])
                self.assertEqual(case["category"], original["domain"])

    def test_published_answers_keep_their_original_research_and_card_ids(self):
        self.assertEqual(self.data["revision"], "ba8f462d7af439e2d46904dcfc94f33315373b5d")
        identities = []
        for case in self.cases:
            keys = sorted(card["key"] for card in case["cards"])
            self.assertTrue(keys)
            self.assertTrue(all(card["label"].strip() for card in case["cards"]))
            answer_hash = hashlib.sha256(case["answer"].encode()).hexdigest()
            identities.append((case["id"], case["query_id"], keys, answer_hash))
        canonical = json.dumps(identities, ensure_ascii=False, separators=(",", ":")).encode()
        self.assertEqual(hashlib.sha256(canonical).hexdigest(), RUN_IDENTITY_SHA256)

    def test_criteria_reconcile_with_per_case_and_overall_scores(self):
        total = Counter()
        for case in self.cases:
            with self.subTest(case=case["id"]):
                counts = Counter(row["status"] for row in case["criteria"])
                self.assertEqual(counts, Counter(case["score"]))
                self.assertTrue(all(row["criterion"].strip() and row["reason"].strip()
                                    for row in case["criteria"]))
                total.update(counts)
        self.assertEqual(total, Counter(self.data["totals"]))
        self.assertEqual(dict(total), {"full": 76, "partial": 23, "unconfirmed": 1})
        self.assertTrue(self.data["known_cases"])
        self.assertEqual(sum(self.data["summary_totals"].values()), 100)

    def test_source_links_use_public_evidence_origins(self):
        hosts = {"www.nejm.org", "clinicaltrials.gov", "www.fda.gov", "www.ema.europa.eu",
                 "www.accessdata.fda.gov", "ec.europa.eu", "www.wipo.int", "pubmed.ncbi.nlm.nih.gov"}
        for case in self.cases:
            self.assertTrue(case["sources"])
            for source in case["sources"]:
                url = urlsplit(source["url"])
                self.assertEqual(url.scheme, "https")
                self.assertIn(url.hostname, hosts)
                self.assertFalse(url.username or url.password)
                self.assertTrue(source["label"].strip())


if __name__ == "__main__":
    unittest.main()
