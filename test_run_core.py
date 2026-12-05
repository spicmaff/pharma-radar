"""Isolated kernel tests. No network, external calls or production data."""
import concurrent.futures
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import store
import run_core as k
from run_evidence import QUALIFIED_REVIEW, lineage_key, threshold

PAST = "2024-01-01T10:00:00+00:00"
FUTURE = "2024-12-01T10:00:00+00:00"
ASSET = "test-dossier"
SCOPE = dict(asset_id=ASSET,route="license_import",territory="RU",horizon="2y",indication="I",
             population="P",company_version="v1",company="C",site="unspecified")
BASE = dict(asset_id=ASSET,horizon="2y",population="P",indication="I",company_version="v1",company="C")
SCENARIO = dict(joint_set="rectangular",currency="RUB",discounted_volume_kpacks=[13,20],
                discounted_margin_krub_per_pack=[5,7],upfront_mrub=60,other_cost_mrub=20,threshold_mrub=25)


def source():
    return dict(id="s1",hash="a"*64,captured_at=PAST,available_at=PAST,url="local:test:1",
                locator="test fixture",integrity="verified",access="public")


def fact(domain, yes=True, **changes):
    row = dict(id=domain+"-"+str(yes),domain=domain,kind="gate_review",source_id="s1",locator="fixture/1",
               lineage="family-1",status="accepted",value=yes,predicate="route_gate",polarity="supports",scope=SCOPE,
               reviewer_role=QUALIFIED_REVIEW[domain],reviewer="subject-expert",
               verifier="external-reviewer",entailment="verified",reviewed_at=PAST)
    return dict(row,**changes)


def packet(*facts, private=False):
    return dict(asset_id=ASSET,indication="I",access="private" if private else "public",
                parser_version="test1",source_mode="closed_fixture",sources=[source()],records=list(facts),reviews=[])


class CoreTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = patch.object(store,"DATA",Path(self.temp.name))
        self.data.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.data.stop)
        store.init()
        with store.db(True) as c:
            c.execute("INSERT INTO asset(id,name,payload) VALUES(?,?,?)",(ASSET,"Test",store.dump({"indication":"I"})))
        k.init()

    def create(self,p=None,**req):
        return k.create(dict(BASE,**req),p or packet())

    def done(self,p=None,**req):
        return k.advance(self.create(p,**req)["id"],steps=100)

    def positive_inputs(self):
        facts = [fact(d) for d in ("clinical","regulatory","rights","cmc","market","competition")]
        return packet(*facts, private=True), dict(SCENARIO, threshold_mrub=-100)

    def test_release_checks_references_even_with_all_other_gates_supported(self):
        p, scenario = self.positive_inputs()
        ordinary = self.done(p, threshold_assumptions=scenario)["result"]
        self.assertEqual(ordinary["disposition"], "shortlist_for_review")
        evaluate = k.evaluate
        for field, value in (("observation_ids", ["MISSING"]), ("binding_ids", ["MISSING"]),
                             ("calculation_id", "MISSING")):
            def reader(domain, data):
                artifact = evaluate(domain, data)
                if domain == "clinical":
                    artifact[field] = value
                return artifact
            with self.subTest(field=field), patch.object(k,"evaluate",side_effect=reader):
                run = self.done(p, threshold_assumptions=scenario)
                self.assertEqual(run["status"], "completed")
                result = run["result"]
                self.assertFalse(result["audit"]["passed"])
                self.assertFalse(result["audit"]["admission_ready"])
                self.assertEqual(result["disposition"], "request_expert")
                self.assertIn("clinical", result["domain_results"])

    def test_completed_unknown_gate_is_reportable_but_not_admitted(self):
        run = self.done(packet(private=True))
        self.assertEqual(run["status"], "completed")
        result = run["result"]
        self.assertTrue(result["audit"]["integrity_valid"])
        self.assertFalse(result["audit"]["admission_ready"])
        self.assertEqual(result["disposition"], "request_expert")
        self.assertIn("rights", result["domain_results"])

    def test_cancellation_before_audit_cannot_publish_shortlist(self):
        p, scenario = self.positive_inputs()
        run = self.create(p, threshold_assumptions=scenario)
        k.advance(run["id"], steps=7)
        result = k.cancel(run["id"])["result"]
        self.assertIsNone(result["audit"])
        self.assertEqual(result["disposition"], "request_expert")

    def test_withdrawn_bytes_are_auditable_and_not_current_support(self):
        import evidence_chain as chain
        with store.db(True) as c:
            oid, _ = store.snapshot(c, ASSET, "ClinicalTrials.gov", "https://clinicaltrials.gov/study/NCT00000004",
                                    b'{"protocolSection":{"identificationModule":{"nctId":"NCT00000004"}}}',
                                    "application/json", {"locator":"NCT00000004"})
            chain.init(c)
        before = store.now()
        with store.db(True) as c:
            chain.invalidate(c, "s:" + oid, "withdrawn by origin", root_state="withdrawn")
        current = k.local_context(ASSET, private=True)
        old = k.local_context(ASSET, cutoff=before, private=True)
        self.assertEqual(current["sources"][0]["integrity"], "verified")
        self.assertEqual(current["sources"][0]["status"], "withdrawn")
        self.assertEqual(self.done(current)["result"]["domain_results"]["identity"]["state"], "unknown")
        self.assertEqual(self.done(old, mode="AS-OF", cutoff=before)["result"]["domain_results"]["identity"]["state"], "supported")

    def test_unrelated_foreign_binding_does_not_change_fully_supported_route(self):
        p, scenario = self.positive_inputs()
        p["knowledge"] = [dict(id="unused",kind="ParameterBinding",status="conditional",
                               assessment_scope=dict(SCOPE,territory="US"),access="private")]
        result = self.done(p, threshold_assumptions=scenario)["result"]
        self.assertEqual(result["disposition"], "shortlist_for_review")
        self.assertNotIn("unused", result["domain_results"]["economics"]["binding_ids"])

    def test_archived_cohort_is_preserved_in_calculation_dependencies(self):
        import evidence_chain as chain
        with store.db(True) as c:
            chain.init(c)
            cohort=chain.node(c,ASSET,"ClinicalCohort","elig","Cohort",{"scope":SCOPE},"conditional")
            binding=chain.node(c,ASSET,"ParameterBinding","elig","Bound cohort",{"assessment_scope":SCOPE},
                               "conditional",[(cohort,"derived_from")])
            calc=chain.node(c,ASSET,"Calculation","calc","Scoped calculation",
                            {"summary":{"packs_y1":12},"assessment_scope":SCOPE},"conditional",[(binding,"derived_from")])
        result=self.done(k.local_context(ASSET,private=True))["result"]
        self.assertTrue(result["audit"]["integrity_valid"], result["audit"]["dangling_refs"])
        self.assertEqual(result["domain_results"]["economics"]["calculation_id"], calc)
        self.assertEqual(result["domain_results"]["economics"]["binding_ids"], [binding])

    def test_scoped_gates_require_grounded_non_refuting_evidence(self):
        p = packet(fact("rights",False,scope=dict(SCOPE,territory="US")),fact("clinical",True,polarity="refutes"),
                   fact("regulatory",True,reviewer="external-reviewer"))
        res = self.done(p)["result"]
        self.assertEqual(res["disposition"],"request_expert")
        self.assertEqual(res["blockers"],[])
        self.assertTrue(all(res["domain_results"][d]["state"]=="unknown" for d in ("rights","clinical","regulatory")))

    def test_update_and_full_reference_same_semantics(self):
        old = self.done(packet(private=True),policy="L",budget=50,threshold_assumptions=SCENARIO)
        self.assertEqual(old["result"]["domain_results"]["economics"]["calculation"]["interval"],[-15,60])
        s = dict(SCENARIO,discounted_volume_kpacks=[16,17],discounted_margin_krub_per_pack=[6.8,7])
        r = self.done(packet(private=True),mode="UPDATE",parent_id=old["id"],policy="L",verify_full=True,
                      threshold_assumptions=s,budget=50)
        self.assertEqual(r["status"],"completed")
        self.assertEqual(r["result"]["delta"]["changed"],["economics"])
        self.assertIn("clinical",r["result"]["delta"]["reused"])
        self.assertTrue(r["result"]["comparison"]["matching_decisions"])
        self.assertLess(r["result"]["comparison"]["branches"]["primary"]["budget"]["spent"],
                        r["result"]["comparison"]["branches"]["full_reference"]["budget"]["spent"])
        self.assertEqual(r["result"]["domain_results"]["economics"]["calculation"]["max_guaranteed_upfront_mrub"],63.8)
        self.assertEqual(old["budget"]["lineage_cap"]-old["budget"]["spent"]-r["budget"]["spent"],
                         r["budget"]["lineage_remaining_including_audit"])
        self.assertEqual(k.status(old["id"])["result"],old["result"])

    def test_parent_scope_and_current_threshold_access(self):
        parent = self.done()
        with self.assertRaises(ValueError):
            k.create(dict(BASE,territory="US",mode="UPDATE",parent_id=parent["id"]),packet())
        with self.assertRaises(ValueError):
            self.create(threshold_assumptions=SCENARIO)
        with self.assertRaises(ValueError):
            self.create(packet(private=True),mode="AS-OF",cutoff="2024-04-04",threshold_assumptions=SCENARIO)
        with self.assertRaises(ValueError):
            self.create(mode="AS-OF")

    def test_w_o_l_d_h_execute_different_schedules_with_same_admission(self):
        p = packet(fact("rights",False),fact("clinical",True))
        r = self.done(p,mode="COMPARE",budget=100)["result"]
        branches = r["comparison"]["branches"]
        self.assertEqual(set(branches),set(k.POLICIES))
        self.assertTrue(all(v["disposition"] == "defer_route" for v in branches.values()))
        self.assertLess(len(branches["D"]["executed"]),len(branches["W"]["executed"]))
        self.assertEqual([x["argument"] for x in branches["H"]["arguments"]],["for_route","against_or_unresolved"])
        self.assertEqual({v["budget"]["cap"] for v in branches.values()},{20})

    def test_organizational_dispute_reconciliation_and_scope(self):
        r=self.done(packet(fact("rights",False),fact("rights",True)),policy="O")
        self.assertEqual(r["result"]["domain_results"]["rights"]["state"],"disputed")
        extra = next(t for t in r["tasks"] if t["domain"] == "reconcile.rights")
        self.assertEqual(extra["result"]["resolution"],"requires_independent_expert")
        self.assertIn("scoped_dispute_opened",[e["kind"] for e in r["events"]])

    def test_budget_audit_and_ledger_invariants(self):
        for cap in (1,2,4,9,20):
            r=self.done(budget=cap)
            b=r["budget"]
            self.assertEqual(b["spent"]+b["reserved"]+b["available"]+b["audit_reserve"],cap)
            self.assertIsNotNone(r["result"]["audit"])
            self.assertEqual(r["status"],"budget_exhausted" if cap<8 else "completed")
            if cap==1:
                self.assertEqual(r["result"]["executed"],["audit"])

    def test_pause_resume_idempotency_and_stale_control(self):
        r=self.create(request_id="key")
        duplicate=self.create(request_id="key")
        self.assertEqual(duplicate["id"],r["id"])
        with self.assertRaises(store.Conflict):
            self.create(policy="H",request_id="key")
        run=k.advance(r["id"],1,"one")
        self.assertEqual(k.advance(r["id"],1,"one")["version"],run["version"])
        with self.assertRaises(store.Conflict):
            k.advance(r["id"],2,"one")
        with self.assertRaises(store.Conflict):
            k.pause(r["id"],expected_version=0)
        paused=k.pause(r["id"])
        self.assertEqual(k.advance(r["id"],50)["version"],paused["version"])
        k.resume(r["id"])
        self.assertEqual(k.advance(r["id"],50)["status"],"completed")

    def test_leases_expire_after_restart_and_stale_results_cannot_commit(self):
        rid=self.create()["id"]
        lease=k.claim_next(rid,"a")
        self.assertTrue(k.start_work(rid,lease["lease_token"]))
        stale=k.execute_lease(rid,lease["lease_token"])
        with store.db(True) as c:
            c.execute("UPDATE rk_attempt SET expires=? WHERE id=?",(PAST,lease["attempt_id"]))
        reassigned=k.claim_next(rid,"b")
        self.assertEqual(reassigned["task_id"],lease["task_id"])
        self.assertFalse(k.submit(rid,lease["lease_token"],stale)["accepted"])
        self.assertTrue(k.start_work(rid,reassigned["lease_token"]))
        data=k.execute_lease(rid,reassigned["lease_token"])
        self.assertTrue(k.submit(rid,reassigned["lease_token"],data)["accepted"])
        self.assertTrue(k.submit(rid,reassigned["lease_token"],data)["repeat"])
        self.assertEqual(k.status(rid)["budget"]["spent"],2)

    def test_rejected_artifact_cannot_publish(self):
        rid=self.create()["id"]
        for i in range(3):
            lease=k.claim_next(rid,"worker")
            self.assertEqual(lease["domain"],"identity")
            k.start_work(rid,lease["lease_token"])
            self.assertFalse(k.submit(rid,lease["lease_token"],{"state":"supported"})["accepted"])
        completed=k.advance(rid,50)
        self.assertEqual(completed["status"],"failed")
        self.assertNotIn("identity",completed["result"]["domain_results"])

    def test_cancel_releases_only_unstarted_reservations(self):
        for started in (False,True):
            rid=self.create()["id"]
            lease=k.claim_next(rid,"w")
            if started:
                k.start_work(rid,lease["lease_token"])
            r=k.cancel(rid)
            self.assertEqual(r["budget"]["reserved"],0)
            self.assertEqual(r["budget"]["spent"],int(started))
            self.assertIsNone(k.claim_next(rid,"w"))
            self.assertFalse(k.submit(rid,lease["lease_token"],{})["accepted"])

    def test_concurrent_claim_and_replay(self):
        r=self.create(budget=25)
        with concurrent.futures.ThreadPoolExecutor(5) as pool:
            outcomes=list(pool.map(lambda i:k.advance(r["id"],2,request_id="retry"),range(12)))
        self.assertEqual({x["budget"]["spent"] for x in outcomes},{2})
        with concurrent.futures.ThreadPoolExecutor(5) as pool:
            list(pool.map(lambda i:k.advance(r["id"],1),range(16)))
        final=k.status(r["id"])
        self.assertEqual(final["budget"]["spent"],8)
        self.assertEqual(final["status"],"completed")

    def test_asof_does_not_use_later_snapshots_or_mutable_profiles(self):
        with store.db(True) as c:
            for n,moment in enumerate((PAST,FUTURE),start=1):
                protocol=dict(identificationModule={"nctId":"NCT00000001"},statusModule={"overallStatus":"ACTIVE" if n==1 else "COMPLETED"})
                body=json.dumps({"protocolSection":protocol}).encode()
                oid,_=store.snapshot(c,ASSET,"ClinicalTrials.gov","https://clinicaltrials.gov/study/NCT00000001",
                                     body,"application/json",{"locator":"NCT00000001"})
                c.execute("UPDATE observation SET captured=? WHERE id=?",(moment,oid))
        before=k.local_context(ASSET,cutoff="2024-03-01")
        self.assertIsNone(before["indication"])
        self.assertEqual([f["value"] for f in before["records"] if f["predicate"]=="study_status"],["ACTIVE"])
        self.assertEqual([f["value"] for f in k.local_context(ASSET)["records"] if f["predicate"]=="study_status"],["COMPLETED"])
        with self.assertRaises(ValueError):
            k.local_context(ASSET,cutoff="2020-03-01")
        with self.assertRaises(ValueError):
            self.create(k.local_context(ASSET),mode="AS-OF",cutoff="2025-03-01")
        late=packet(fact("rights",True,reviewed_at=FUTURE))
        with self.assertRaises(ValueError):
            self.create(late,mode="AS-OF",cutoff="2024-03-01")

    def test_benchmark_measures_replay_and_separates_synthetic_utility(self):
        r=self.done(mode="BENCHMARK",budget=32)
        self.assertEqual(r["status"],"completed")
        bench=r["result"]["finite_benchmark"]
        self.assertEqual(len(bench["rows"]),24)
        self.assertEqual(bench["kind"],"finite_synthetic")
        rows={(v["problem"],v["policy"]):v for v in bench["rows"]}
        self.assertAlmostEqual(rows["complementarity","exact"]["expected_net_utility"],6)
        self.assertEqual(rows["complementarity","myopic_net"]["first_query"],"STOP")
        self.assertTrue(r["result"]["comparison"]["matching_decisions"])

    def test_threshold_negative_margin_and_explicit_joint_set(self):
        r=threshold(dict(SCENARIO,discounted_margin_krub_per_pack=[-2,-1]))
        self.assertEqual(r["interval"],[-120,-93])
        with self.assertRaises(ValueError):
            threshold(dict(SCENARIO,joint_set="unknown"))
        with self.assertRaises(ValueError):
            threshold(dict(SCENARIO,discounted_volume_kpacks=[15,14]))

    def test_revisions_and_terminal_deadline(self):
        r=self.done(policy="L",budget=12)
        self.assertEqual(r["budget"]["spent"],8)
        new=self.done(mode="MONITOR",policy="L",parent_id=r["id"],budget=30)
        self.assertEqual(new["budget"]["cap"],4)
        self.assertEqual(new["budget"]["spent"],1)
        self.assertEqual(len(new["result"]["delta"]["reused"]),7)
        with self.assertRaises(store.Conflict):
            self.create(mode="UPDATE",parent_id=r["id"])
        r=self.create()
        with store.db(True) as c:
            c.execute("UPDATE rk_run SET deadline=? WHERE id=?",(PAST,r["id"]))
        self.assertEqual(k.advance(r["id"])["status"],"deadline")

    def test_persisted_route_attestation_scope_retraction_and_archive(self):
        import discovery_ext as routes
        with store.db(True) as c:
            oid,_=store.snapshot(c,ASSET,"expert archive","internal:agreement","fixture".encode(),
                                 "text/plain",{"locator":"p.3","access":"private"})
            shelved=c.execute("SELECT id,hash,url FROM observation WHERE id=?",(oid,)).fetchone()
        asset={"id":ASSET,"sources":[dict(shelved)]}
        e=dict(asset=ASSET,company="C",territory="RU",indication="I",route_id="license",requirement="rights",
               assessment="adverse",source_id=oid,locator="p.3",expert="reviewer",role="licensing counsel",
               effective_from="2024-01-01",expires="2099-01-01",note="The scoped fixture does not grant the right.")
        receipt=store.edit(ASSET,2,"route_evidence",routes.validate_route_evidence(asset,e),"test-old")
        cfg={"company":"C","company_version":"v1","population":"P","horizon":"2y"}
        adverse=k.local_context(ASSET,private=True,**cfg)
        old=self.done(adverse,policy="L",budget=50)
        self.assertEqual(old["result"]["disposition"],"defer_pending_expert")
        self.assertEqual(k.local_context(ASSET)["sources"],[])
        self.assertEqual(k.local_context(ASSET,private=True,company="Other")["records"],[])
        cutoff=store.now()
        e.update(assessment="supported",supersedes=receipt["id"],note="Replacement expert record.")
        store.edit(ASSET,3,"route_evidence",routes.validate_route_evidence(asset,e),"test-new")
        fixed=k.local_context(ASSET,private=True,**cfg)
        new=self.done(fixed,policy="L",mode="UPDATE",parent_id=old["id"],verify_full=True)
        self.assertEqual(new["result"]["delta"]["changed"],["rights"])
        self.assertTrue(new["result"]["comparison"]["matching_decisions"])
        self.assertEqual(new["result"]["disposition"],"request_expert")
        historical=k.local_context(ASSET,private=True,cutoff=cutoff,indication="I",**cfg)
        self.assertEqual(historical["records"][0]["value"],"adverse")

    def test_monitor_selects_previous_scope_and_shows_local_delta(self):
        initial=self.done(mode="MONITOR",policy="L",budget=20)
        self.assertTrue(initial["result"]["monitor"]["baseline"])
        successor=self.done(mode="MONITOR",policy="L",budget=20)
        self.assertEqual(successor["parent_id"],initial["id"])
        self.assertEqual(successor["result"]["monitor"]["new_snapshot_ids"],[])
        self.assertEqual(successor["result"]["monitor"]["unchanged_snapshot_ids"],["s1"])
        self.assertEqual(successor["budget"]["spent"],1)

    def test_chronological_version_reappearance(self):
        import discovery_ext as discovery
        with store.db(True) as c:
            for i,seen in enumerate((PAST,FUTURE)):
                p={"identificationModule":{"nctId":"NCT00000002"},"statusModule":{"overallStatus":str(i)}}
                oid,_=store.snapshot(c,ASSET,"ClinicalTrials.gov","https://clinicaltrials.gov/study/NCT00000002",
                                     store.dump({"protocolSection":p}).encode(),"application/json",{})
                c.execute("UPDATE observation SET captured=? WHERE id=?",(seen,oid))
                if i==0:
                    first_id=oid
            discovery.record_reobservation(c,first_id,"2025-01-01T10:00:00+00:00")
        old=k.local_context(ASSET,cutoff="2024-12-24")
        current=k.local_context(ASSET,cutoff="2025-12-24")
        self.assertIn("1",[n["value"] for n in old["records"]])
        self.assertIn("0",[n["value"] for n in current["records"]])

    def test_auto_worker_respects_manual_pause_and_resumes(self):
        manual=self.create()["id"]
        auto=self.create(auto_advance=True)["id"]
        k.work_once()
        self.assertEqual(k.status(manual)["budget"]["spent"],0)
        self.assertEqual(k.status(auto)["budget"]["spent"],1)
        k.pause(auto)
        k.work_once()
        self.assertEqual(k.status(auto)["budget"]["spent"],1)
        k.resume(auto)
        for _ in range(10):
            k.work_once()
        self.assertEqual(k.status(auto)["status"],"completed")

    def test_lineage_normalization(self):
        self.assertEqual(lineage_key({"study":"nct 00000001"},{}),"NCT00000001")
        self.assertEqual(lineage_key({},{"url":"https://pubmed.ncbi.nlm.nih.gov/887/"}),"pmid:887")
        self.assertEqual(lineage_key({"doi":"10.1000/EXAMPLE"},{}),"doi:10.1000/example")
        self.assertEqual(lineage_key({"region":"US"},{"url":"https://example.test/1"}),"unresolved_family")

    def test_challenged_authoritative_node_blocks_descendants_and_rebuilds(self):
        import evidence_chain as chain
        with store.db(True) as c:
            p={"identificationModule":{"nctId":"NCT00000002"},"statusModule":{"overallStatus":"ACTIVE_NOT_RECRUITING","lastUpdatePostDateStruct":{"date":"2024-01-02","type":"ACTUAL"}}}
            oid,_=store.snapshot(c,ASSET,"ClinicalTrials.gov","https://clinicaltrials.gov/study/NCT00000002",
                                 store.dump({"protocolSection":p}).encode(),"application/json",{"locator":"NCT00000002"})
            chain.init(c)
            chain.admit(c,ASSET)
            cid=c.execute("SELECT id FROM knowledge_node WHERE kind='ClaimVersion'").fetchone()[0]
            binding=chain.node(c,ASSET,"ParameterBinding","share","Access assumption",
                               {"target":"share","kind":"assumption","unit":"fraction","value":.4,"assessment_scope":SCOPE},
                               "conditional",[(cid,"context_for_assumption")])
            calc=chain.node(c,ASSET,"Calculation","calc","Scoped calculation",
                            {"summary":{"packs_y1":123},"assessment_scope":SCOPE,"method_version":"test/1",
                             "interpretation":"conditional_scenario"},"conditional",[(binding,"derived_from")])
            alternate=chain.node(c,ASSET,"Calculation","other","Incompatible geography",
                                 {"summary":{"packs_y1":999},"assessment_scope":dict(SCOPE,territory="US")},"conditional")
            decision_id=chain.node(c,ASSET,"Decision","dec","Conditional decision",{"route":"license_import",
                                   "territory":"RU","assessment_scope":SCOPE},"conditional",[(calc,"informs")])
        snap=k.local_context(ASSET,private=True)
        old=self.done(snap,policy="L",budget=50)
        self.assertIn(cid,old["result"]["domain_results"]["clinical"]["admitted_claim_ids"])
        econ=old["result"]["domain_results"]["economics"]
        self.assertEqual(econ["calculation_id"],calc)
        self.assertIn(alternate,econ["unbound_calculation_ids"])
        cutoff=store.now()
        chain.challenge({"request_id":"dispute1","asset_id":ASSET,"claim_id":cid,"reason":"Independent scope review required"})
        revised=k.local_context(ASSET,private=True)
        update=self.done(revised,mode="UPDATE",parent_id=old["id"],policy="L",budget=50,verify_full=True)
        self.assertTrue(update["result"]["comparison"]["matching_decisions"])
        self.assertEqual(update["result"]["delta"]["changed"],["clinical","economics"])
        clinical=update["result"]["domain_results"]["clinical"]
        self.assertIn(cid,clinical["contested_claim_ids"])
        self.assertEqual(clinical["admitted_claim_ids"],[])
        self.assertEqual(clinical["observation_ids"],[])
        self.assertNotIn("calculation",update["result"]["domain_results"]["economics"])
        states={n["id"]:n["status"] for n in revised["knowledge"]}
        self.assertEqual([states[n] for n in (cid,binding,calc,decision_id)],["contested","stale","stale","stale"])
        historical=k.local_context(ASSET,private=True,cutoff=cutoff)
        self.assertEqual(next(n["status"] for n in historical["knowledge"] if n["id"]==cid),"accepted")
        public=k.local_context(ASSET,private=False)
        self.assertFalse(any(n["kind"] in ("ParameterBinding","Calculation","Decision") for n in public["knowledge"]))
        self.assertEqual(next(n["status"] for n in public["knowledge"] if n["id"]==cid),"withheld")

    def test_private_attestations_have_no_unconditional_clearance(self):
        r=fact("rights",True,kind="attestation",scope=SCOPE,id="r-att",value="supported",
               requirement="rights",gate_state="attested",status="attributed")
        accepted=self.done(packet(r,private=True))
        self.assertEqual(accepted["result"]["domain_results"]["rights"]["state"],"unknown")
        r.update(value="adverse",gate_state="adverse")
        adverse=self.done(packet(r,private=True))
        self.assertEqual(adverse["result"]["disposition"],"defer_pending_expert")
        self.assertEqual(adverse["result"]["blockers"],[])


if __name__ == "__main__":
    unittest.main()
