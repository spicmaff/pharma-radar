"""Independent fault-injection/controller checks, NOT a real-model quality benchmark."""
from copy import deepcopy
from pathlib import Path
import os
import tempfile
import unittest

from pharma_orchestra.engine import Orchestra, CANONICAL_EVIDENCE_DOMAINS, _new_gap
from pharma_orchestra.tools import ToolContext, source_record, registry_safety
from pharma_orchestra.contracts import ContractError, canonical
from pharma_orchestra.scope_contracts import classify_question, trial_scope, authorize_call, capability_context


def trial(candidate="Candidate A", nct="NCT00000001", condition="Condition X", enrollment=90):
    return {"protocolSection": {
        "identificationModule": {"nctId": nct},
        "statusModule": {"overallStatus": "TERMINATED"},
        "conditionsModule": {"conditions": [condition]},
        "designModule": {"enrollmentInfo": {"type": "ACTUAL", "count": enrollment}},
        "armsInterventionsModule": {
            "interventions": [{"name": candidate, "armGroupLabels": ["Arm A"]},
                              {"name": "Comparator B", "armGroupLabels": ["Arm B"]},
                              {"name": "Comparator C", "armGroupLabels": ["Arm C"]}],
            "armGroups": [{"label": "Arm A", "type": "EXPERIMENTAL", "interventionNames": ["Drug: " + candidate]},
                          {"label": "Arm B", "type": "ACTIVE_COMPARATOR", "interventionNames": ["Drug: Comparator B"]},
                          {"label": "Arm C", "type": "ACTIVE_COMPARATOR", "interventionNames": ["Drug: Comparator C"]}]}},
        "resultsSection": {"adverseEventsModule": {"timeFrame": "12 months", "eventGroups": [
            {"id": "EG1", "title": "Arm A", "seriousNumAffected": 40, "seriousNumAtRisk": 100},
            {"id": "EG2", "title": "Arm B", "seriousNumAffected": 5, "seriousNumAtRisk": 100},
            {"id": "EG3", "title": "Arm C", "seriousNumAffected": 10, "seriousNumAtRisk": 100}]}}}


class CapabilityBoundaryTests(unittest.TestCase):
    def setUp(self):
        parent = Path(os.environ.get("RADAR_DATA", tempfile.gettempdir()))
        parent.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="agent-scope-", dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.o = Orchestra(Path(self.temp.name))
        request = {"question": "Audit this exact candidate", "candidate": {"name": "Candidate A"},
                   "scope": {"as_of": "2026-12-04", "conditions": ["Condition X"]},
                   "mode": "DEEP", "required_domains": ["safety"], "classification": "private"}
        self.run_id = self.o.create(request)["run_id"]
        self.s = self.o.store.load(self.run_id)
        self.ctx = ToolContext(self.o.store, self.s, self.o.network)

    def source(self, raw=None, source_type="trial_registry", content=None):
        raw = raw if raw is not None else trial()
        record = source_record(self.ctx, url="https://clinicaltrials.gov/study/" + raw.get("protocolSection", {}).get("identificationModule", {}).get("nctId", "NCT00000001"),
                               title="Synthetic fault-injection source", source_type=source_type,
                               content=content or canonical(raw), raw=raw, date="2026-01-01",
                               ncts=[raw.get("protocolSection", {}).get("identificationModule", {}).get("nctId", "NCT00000001")])
        self.s["sources"][record["id"]] = record
        return record

    def supported(self, source):
        self.s["gaps"]["safety"].update(status="supported_bounded", evidence=[{"source_id": source["id"], "quote": "Candidate A", "source_hash": source["raw_hash"], "content_hash": source["content_hash"]}])

    def test_empty_synthesis_cannot_complete(self):
        self.supported(self.source())
        self.o._synthesize(self.s, {"conclusions": [], "limitations": []})
        self.assertEqual(self.s["status"], "limited")
        self.assertEqual(self.s["stop_reason"], "missing_task_results")

    def test_whitespace_result_is_not_sufficient(self):
        src = self.source();self.supported(src)
        self.o._synthesize(self.s, {"conclusions": [{"domain": "safety", "text": " ", "source_ids": [src["id"]]}], "limitations": []})
        self.assertNotEqual(self.s["status"], "completed")

    def test_finish_cannot_bypass_open_scientific_ledger(self):
        src=self.source();self.supported(src)
        self.s["conclusions"]=[{"domain":"safety","text":"Bounded result","source_ids":[src["id"]]}]
        self.s["request"]["scope"]["agent_research"]={"completion":{"scientifically_complete":False},"ledger_sha256":"a"*64}
        self.o._finish(self.s,"bounded_plan_satisfied","model says done")
        self.assertEqual(self.s["stop_reason"],"research_obligations_open")
        self.assertFalse(self.s["scientifically_complete"])

    def test_missing_completion_boolean_fails_closed(self):
        src=self.source();self.supported(src)
        self.s["conclusions"]=[{"domain":"safety","text":"Bounded result","source_ids":[src["id"]]}]
        self.s["request"]["scope"]["agent_research"]={"completion":{}}
        self.o._finish(self.s,"bounded_plan_satisfied","done")
        self.assertEqual(self.s["status"],"limited")

    def test_competition_has_typed_domain(self):
        self.assertIn("competition",CANONICAL_EVIDENCE_DOMAINS)
        g=_new_gap("competition","Check competitors")
        self.assertEqual(g["owner"],"strategy")

    def test_unambiguous_discovered_task_has_specialist(self):
        g=_new_gap("discovered_abc","Check patent ownership",origin="verifier")
        self.assertEqual(g["evidence_domain"],"rights");self.assertEqual(g["owner"],"patents")
        self.assertEqual(g["assignment_status"],"assigned")

    def test_ambiguous_gap_stays_open_for_classification(self):
        g=_new_gap("discovered_abc","Check clinical safety and price",origin="verifier")
        self.assertIsNone(g["evidence_domain"]);self.assertEqual(g["assignment_status"],"needs_classification")
        self.assertEqual(g["status"],"open")

    def test_wrong_candidate_without_nct_is_rejected(self):
        src=self.source(trial("Foreign Drug"))
        allowed,reason=self.o._source_admissible(self.s,src,"clinical")
        self.assertFalse(allowed);self.assertIn("intervention",reason)

    def test_wrong_candidate_with_same_nct_is_rejected(self):
        self.s["request"]["scope"]["nct_ids"]=["NCT00000001"]
        self.assertFalse(self.o._source_admissible(self.s,self.source(trial("Foreign Drug")),"safety")[0])

    def test_wrong_cohort_rejected(self):
        src=self.source(trial(condition="Other condition"))
        self.assertFalse(self.o._source_admissible(self.s,src,"clinical")[0])

    def test_exact_candidate_and_cohort_allowed(self):
        self.assertTrue(self.o._source_admissible(self.s,self.source(),"safety")[0])

    def test_missing_cohort_not_silently_complete(self):
        self.s["request"]["scope"].pop("conditions")
        self.assertFalse(self.o._source_admissible(self.s,self.source(),"clinical")[0])

    def test_candidate_name_in_publication_does_not_replace_trial_binding(self):
        src=self.source({},"publication_abstract","Candidate A efficacy is discussed.")
        self.assertFalse(self.o._source_admissible(self.s,src,"clinical")[0])

    def test_two_foreign_safety_arms_rejected(self):
        src=self.source()
        with self.assertRaises(ContractError):
            registry_safety({"source_id":src["id"],"treatment_group":"EG2","comparator_group":"EG3","category":"serious"},self.ctx)

    def test_candidate_contrast_computed_from_real_operator(self):
        src=self.source()
        result=registry_safety({"source_id":src["id"],"treatment_group":"EG1","comparator_group":"EG2","category":"serious"},self.ctx)
        self.assertAlmostEqual(result["data"]["risk_difference"],0.35)
        self.assertEqual(result["data"]["arm_contract"]["candidate_group_id"],"EG1")
        self.assertEqual(result["data"]["arm_contract"]["scope"],"product")

    def test_reversed_contrast_retains_explicit_candidate_orientation(self):
        src=self.source()
        result=registry_safety({"source_id":src["id"],"treatment_group":"EG2","comparator_group":"EG1","category":"serious"},self.ctx)["data"]
        self.assertAlmostEqual(result["risk_difference"],-0.35)
        self.assertAlmostEqual(result["candidate_minus_other_risk_difference"],0.35)
        self.assertEqual(result["arm_contract"]["candidate_orientation"],"comparator")

    def test_critic_findings_require_separate_answers(self):
        prior=self.source(trial(enrollment=89))
        self.supported(prior)
        findings=[{"domain":"safety","severity":"critical","source_ids":[prior["id"]],"reason":"missing denominator","next_question":"What are the safety denominators?"},
                  {"domain":"safety","severity":"critical","source_ids":[prior["id"]],"reason":"missing enrollment","next_question":"What is the actual enrollment?"}]
        self.o._critique(self.s,{"findings":findings,"continue_research":True,"reason":"Need two different facts"})
        ids=[f["finding_id"]for f in self.s["criticisms"]]
        src=self.source(trial(enrollment=90));q='"count":90'
        self.assertIn(q,src["content"])
        self.o._review(self.s,{"assessments":[{"domain":"safety","source_id":src["id"],"quote":q,"status":"supported","reason":"Enrollment exists; it is not a safety denominator.","finding_ids":ids}],"new_gaps":[]})
        byid={f["finding_id"]:f for f in self.s["criticisms"]}
        self.assertEqual(byid[ids[0]]["resolution_status"],"open")
        self.assertEqual(byid[ids[1]]["resolution_status"],"resolved")
        self.assertEqual(self.s["gaps"]["safety"]["status"],"contradicted")

    def test_new_quote_without_finding_id_closes_nothing(self):
        src=self.source();self.supported(src)
        self.o._critique(self.s,{"findings":[{"domain":"safety","severity":"critical","source_ids":[src["id"]],"reason":"Missing enrollment","next_question":"What is actual enrollment?"}],"continue_research":True,"reason":"Check"})
        src2=self.source(trial(enrollment=91))
        self.o._review(self.s,{"assessments":[{"domain":"safety","source_id":src2["id"],"quote":'"count":91',"status":"supported","reason":"New fact"}],"new_gaps":[]})
        self.assertEqual(self.s["criticisms"][0]["resolution_status"],"open")

    def test_new_dossier_disallows_unregistered_tool(self):
        r=deepcopy(self.s["request"]);r["scope"]["agent_capability_registry"]={"enforcement":"required"}
        with self.assertRaises(ValueError):authorize_call(r,"fixture.unqualified","clinical")

    def test_stale_registry_scope_rejects_even_available_tool(self):
        r=deepcopy(self.s["request"])
        r["scope"]["agent_capability_registry"]={"enforcement":"required","registry_sha256":"0"*64}
        with self.assertRaisesRegex(ValueError,"pinned research scope"):
            authorize_call(r,"source.inspect","clinical")

    def test_fresh_registry_scope_authorizes_only_registered_owner(self):
        r=deepcopy(self.s["request"]);r["scope"]["agent_capability_registry"]=capability_context()
        allowed=authorize_call(r,"source.inspect","clinical")
        self.assertEqual(allowed["agent_id"],"clinical")
        self.assertEqual(allowed["authorization"],"registry_authorized")

    def test_legacy_fixture_not_labelled_production_qualified(self):
        receipt=authorize_call(self.s["request"],"fixture.unqualified","clinical")
        self.assertIn("not_production_qualified",receipt["authorization"])


if __name__ == "__main__":
    unittest.main()
