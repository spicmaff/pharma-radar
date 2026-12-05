"""Regression probes for data loss and prohibited cell/salt links in the legacy overlay."""
import unittest
import test_entity_workbench as legacy_tests
import entity_workbench as e
import store


class WorkbenchNormalizationTests(unittest.TestCase):
    def record(self, name="Cell-X", **attrs):
        return e._record("synthetic:" + str(attrs), "component", name, "synthetic",
                         "2024-01-01", modality="cell_therapy", attributes=attrs)

    def test_conflicting_cell_generations_cannot_be_confirmed(self):
        relation = e._same_assertion(self.record(generation="1"), self.record(generation="2"))
        self.assertTrue(relation[3], relation)

    def test_salt_not_automatically_same_product(self):
        relation = e._same_assertion(self.record(salt="hydrochloride"), self.record(salt="mesylate"))
        self.assertTrue(relation[3], relation)

    def test_line_scope_mismatch_cannot_be_confirmed(self):
        relation = e._same_assertion(self.record(therapy_line="1"), self.record(therapy_line="2"))
        self.assertTrue(relation[3], relation)

    def test_duplicate_source_rows_preserve_both_locators(self):
        helper = legacy_tests.EntitiesTest()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        with store.db(True) as c:
            helper.study(c, legacy_tests.SCOPE_A, "NCT00000099", None, legacy_tests.DATE_B, names=["Cell-X", "Cell-X"])
        with store.db() as c:
            rows = e._source_records(c, "2024-12-31T23:59:59+00:00")
        parts = [r for r in rows.values() if r["scope"] == "NCT00000099"]
        self.assertEqual(len(parts), 2)
        self.assertEqual(len({r["id"] for r in parts}), 2)
        locators = {ref["locator"] for row in parts for ref in row["source_refs"]}
        self.assertEqual(locators, {
            "/protocolSection/armsInterventionsModule/interventions/0",
            "/protocolSection/armsInterventionsModule/interventions/1",
        })
        with store.db() as c:
            again = e._source_records(c, "2024-12-31T23:59:59+00:00")
        self.assertEqual(rows, again)


if __name__ == "__main__":
    unittest.main()
