"""Synthetic controller regression tests; no model, network or clinical data.

Run against the semantic-gates patch. These fixtures test evidence admission and
termination invariants, not scientific truth or model quality.
"""
import tempfile
import unittest

from pharma_orchestra.engine import Orchestra, _new_gap
from pharma_orchestra.tools import ToolContext, source_record
from pharma_orchestra.contracts import canonical


class SemanticGateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="orchestra_semantic_gates_")
        self.engine = Orchestra(self.directory.name)
        self.run_id = self.engine.create({
            "question": "Synthetic semantic admission fixture, not a medical study",
            "candidate": "SYNTHETIC FIXTURE",
            "scope": {"as_of": "2026-12-04", "nct_ids": ["NCT00000001"]},
            "required_domains": ["protocol"], "classification": "public", "mode": "DEEP",
        })["run_id"]
        self.state = self.engine.store.load(self.run_id)
        self.first = self.add_source("first")

    def tearDown(self):
        self.directory.cleanup()

    def add_source(self, label):
        raw = {"synthetic_test_fixture": label, "protocolSection": {
            "identificationModule": {"nctId": "NCT00000001"},
            "armsInterventionsModule": {"interventions": [{"name": "SYNTHETIC FIXTURE"}]},
            "designModule": {"enrollmentInfo": {"type": "ACTUAL", "count": 90 if label == "first" else 91}}}}
        source = source_record(
            ToolContext(self.engine.store, self.state, self.engine.network),
            url="https://example.test/" + label, title="SYNTHETIC " + label,
            source_type="trial_registry", content=canonical(raw),
            raw=raw, date="2026-01-01", ncts=["NCT00000001"],
        )
        self.state["sources"][source["id"]] = source
        return source

    def assess(self, domain="protocol", source=None, finding_ids=None):
        source = source or self.first
        self.engine._review(self.state, {"assessments": [{
            "domain": domain, "source_id": source["id"], "quote": source["content"],
            "status": "supported", "reason": "Synthetic contract test only", "finding_ids": finding_ids or [],
        }], "new_gaps": []})

    def criticize(self, domain="protocol"):
        self.engine._critique(self.state, {"findings": [{
            "domain": domain, "severity": "critical", "source_ids": [self.first["id"]],
            "reason": "SYNTHETIC unresolved enrollment objection", "next_question": "What is the actual enrollment?",
        }], "continue_research": False, "reason": "Synthetic contract test only"})
        return self.state["criticisms"][-1]

    def synthesize(self):
        conclusions = [{"domain": key, "text": "Bounded synthetic fixture result", "source_ids": [e["source_id"] for e in gap["evidence"]]}
                       for key, gap in self.state["gaps"].items() if gap["status"] == "supported_bounded" and gap["evidence"]]
        self.engine._synthesize(self.state, {"conclusions": conclusions, "limitations": ["Synthetic test only"]})

    def test_discovered_rights_question_cannot_close_from_clinical_quote(self):
        domain = "discovered_0123456789"
        self.state["gaps"][domain] = _new_gap(domain, "Who owns the rights?", origin="verifier")
        self.assess(domain)
        gap = self.state["gaps"][domain]
        self.assertEqual(gap["status"], "open")
        self.assertEqual(gap["admission_status"], "untyped_requires_review")
        self.assertFalse(gap["evidence"])
        self.assertFalse(self.state["assessments"][-1]["admitted"])
        self.assertIn("untyped_requires_review", self.state["assessments"][-1]["admission_reason"])

    def test_custom_planner_domain_also_requires_a_typed_contract(self):
        domain = "patent_analysis"
        self.state["gaps"][domain] = _new_gap(domain, "Determine patent expiry", origin="planner")
        allowed, reason = self.engine._source_admissible(self.state, self.first, domain)
        self.assertFalse(allowed)
        self.assertIn("untyped_requires_review", reason)
        self.assess(domain)
        self.assertNotEqual(self.state["gaps"][domain]["status"], "supported_bounded")

    def test_canonical_protocol_and_provenance_only_checks_still_work(self):
        self.assertTrue(self.engine._source_admissible(self.state, self.first)[0])
        self.assess()
        self.assertEqual(self.state["gaps"]["protocol"]["status"], "supported_bounded")

    def test_canonical_rights_still_rejects_clinical_source(self):
        self.state["gaps"]["rights"] = _new_gap("rights", "Establish ownership")
        self.assess("rights")
        self.assertEqual(self.state["gaps"]["rights"]["status"], "open")
        self.assertIn("typed domain-specific source", self.state["assessments"][-1]["admission_reason"])

    def test_critical_overflow_is_preserved_in_deferred_and_report(self):
        for i in range(23):
            domain = "discovered_" + str(i)
            self.state["gaps"][domain] = _new_gap(domain, "Synthetic question " + str(i))
        finding = self.criticize("rights")
        self.assertEqual(len(self.state["gaps"]), 24)
        self.assertNotIn("rights", self.state["gaps"])
        self.assertEqual(finding["resolution_status"], "open")
        self.assertIn(finding["deferred_marker"], self.state["deferred_gaps"])
        self.synthesize()
        self.assertEqual(self.state["stop_reason"], "unresolved_criticism")
        report = self.engine.report(self.state)
        self.assertEqual(report["unresolved_critical_findings"][0]["finding_id"], finding["finding_id"])

    def test_invalid_critical_domain_cannot_disappear_at_termination(self):
        self.assess()
        finding = self.criticize("invalid domain")
        self.assertIn(finding["deferred_marker"], self.state["deferred_gaps"])
        self.synthesize()
        self.assertEqual(self.state["status"], "limited")
        self.assertEqual(self.state["stop_reason"], "unresolved_criticism")

    def test_terminal_critical_gate_is_independent_of_deferred_display_list(self):
        self.assess()
        self.criticize("invalid domain")
        # Fault injection: losing the human-readable list must not erase the ledger blocker.
        self.state["deferred_gaps"].clear()
        self.synthesize()
        self.assertNotEqual(self.state["stop_reason"], "bounded_plan_satisfied")
        self.assertEqual(self.state["stop_reason"], "unresolved_criticism")

    def test_unrelated_new_source_does_not_resolve_deferred_criticism(self):
        self.assess()
        finding = self.criticize("invalid domain")
        second = self.add_source("second")
        self.assess(source=second)
        self.assertEqual(finding["resolution_status"], "open")
        self.synthesize()
        self.assertEqual(self.state["stop_reason"], "unresolved_criticism")

    def test_active_criticism_requires_new_admitted_evidence(self):
        self.assess()
        finding = self.criticize()
        self.assess()
        self.assertEqual(finding["resolution_status"], "open")
        self.assertEqual(self.state["gaps"]["protocol"]["status"], "contradicted")
        second = self.add_source("second")
        self.assess(source=second, finding_ids=[finding["finding_id"]])
        self.assertEqual(finding["resolution_status"], "resolved")
        self.assertEqual(finding["resolution_basis"]["source_id"], second["id"])
        self.synthesize()
        self.assertEqual(self.state["stop_reason"], "bounded_plan_satisfied")
        self.assertFalse(self.engine.report(self.state)["unresolved_critical_findings"])

    def test_repeated_objection_after_resolution_is_a_new_open_finding(self):
        self.assess()
        first_finding = self.criticize()
        self.assess(source=self.add_source("second"), finding_ids=[first_finding["finding_id"]])
        self.assertEqual(first_finding["resolution_status"], "resolved")
        repeated = self.criticize()
        self.assertNotEqual(first_finding["finding_id"], repeated["finding_id"])
        self.assertEqual(repeated["resolution_status"], "open")
        self.synthesize()
        self.assertEqual(self.state["stop_reason"], "unresolved_criticism")


if __name__ == "__main__":
    unittest.main()
