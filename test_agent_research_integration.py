"""Offline pipeline acceptance using pinned public CT.gov snapshots.

No live acquisition or language-model response is substituted. Missing industry
and literature sections are explicitly unavailable. Observer isolation and a
missing-live-study scenario are labelled engineering fault injection.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from copy import deepcopy
from html import escape
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch
import uuid

import agent_observer as observer
import agent_research
import decision_audit
import decision_clinic
import decision_context
import decision_depth
import decision_export
import decision_hub as hub
import query_engine
import science_runtime as science
import store
from pharma_orchestra.contracts import digest
from pharma_orchestra.engine import Orchestra
from pharma_orchestra.scope_contracts import capability_context
from test_agent_capabilities_real import real

AS_OF = "2026-12-04"
PINNED = {
    "olympia_registry": "c0ae356ac5eee7532524892c411e03b79ca1319e4decd750c73b5be0c81c6dae",
    "til_no_registry_results": "74b6ee584ea89e1ba3894dbca04afdc16a4e91aaf40ef9cbcd7bb5d911c522b9",
    "spark_actual_termination": "ef272f2e0072c08c9656f0a5e5a23280f9827eacccb2aed2cae80bd67229c2a8",
}


def public_inputs(case_id):
    case = next(c for c in real.load_oracles()["cases"] if c["id"] == case_id)
    raw_bytes, provenance = real.source_bytes(case)
    if hashlib.sha256(raw_bytes).hexdigest() != PINNED[case_id]:
        raise ValueError("Pinned pipeline acceptance source changed")
    raw = json.loads(raw_bytes)
    nct = raw["protocolSection"]["identificationModule"]["nctId"]
    study = decision_clinic._parse(raw, nct, AS_OF)
    study["source_sha256"] = PINNED[case_id]
    event = dict(name=case["name"], interventions=[case["name"]], kind=case["modality"],
                 nct=nct, title=raw["protocolSection"]["identificationModule"]["briefTitle"],
                 date=study["updated"], event="trial_update", source="ClinicalTrials.gov",
                 url="https://clinicaltrials.gov/study/" + nct, phase=study.get("phase"),
                 countries=[], conditions=study.get("conditions") or [],
                 source_version=study["updated"], source_snapshot_sha256=PINNED[case_id])
    groups, _, _ = hub.identify([event], as_of=AS_OF)
    if len(groups) != 1:
        raise ValueError("The named public control must have one candidate group")
    return groups[0], [event], {nct: study}, raw_bytes, provenance


def public_make(case_id):
    group, events, studies, _, _ = public_inputs(case_id)
    sections, papers = real.missing_sections(AS_OF)
    return hub.make(group, events, studies, AS_OF, batch_papers=papers,
                    adaptive=False, source_sections=sections)


def native_calls(card):
    return [c for c in card["agent_research"]["calls"]
            if c.get("origin") == "native_pipeline_observer"]


def save_artifact(name, value):
    destination = os.environ.get("AGENT_PIPELINE_RESULTS")
    if destination:
        directory = Path(destination)
        directory.mkdir(parents=True, exist_ok=True)
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
        (directory / name).write_text(text, encoding="utf-8")


class AgentPipelineAcceptance(unittest.TestCase):
    def setUp(self):
        configured = os.environ.get("RADAR_DATA")
        if not configured or Path(configured).resolve() == (Path(__file__).parent / "var").resolve():
            raise RuntimeError("An explicit isolated RADAR_DATA is mandatory")
        parent = Path(configured)
        parent.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="agent-pipeline-", dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(store, "DATA", self.directory))
        self.stack.enter_context(patch.object(hub, "ROOT", self.directory / "decisions-v5"))
        self.attempted_external = []

        def forbidden(*args, **kwargs):
            self.attempted_external.append("forbidden network or model call")
            raise RuntimeError("Pipeline acceptance is offline; no source/model substitutes")

        for target in ("socket.socket.connect", "socket.create_connection", "ask_runtime.infer",
                       "pharma_orchestra.backends.NodeLlamaBackend.generate",
                       "pharma_orchestra.backends.OllamaBackend.generate"):
            self.stack.enter_context(patch(target, side_effect=forbidden))
        self.addCleanup(lambda: self.assertEqual(self.attempted_external, []))
        science.clear_cache()

    def assert_open(self, card):
        ledger = card["agent_research"]
        self.assertFalse(ledger["completion"]["scientifically_complete"])
        self.assertGreater(ledger["completion"]["open_required"], 0)
        self.assertFalse(card["policy"]["implementation"]["allowed"])
        self.assertFalse(card["unified_decision"]["implementation_allowed"])
        self.assertTrue(all(s["model_calls"] == 0 and s["external_requests"] == 0 for s in ledger["sessions"]))

    def archive(self, card):
        run_id = uuid.uuid4().hex
        query = dict(id=run_id, question="Offline public-source pipeline acceptance: " + card["name"],
                     params=dict(start="2000-01-01", end=AS_OF, countries=[], kinds=[card["kind"]]),
                     items=[], notes=[], state="done", speed="full")
        query_engine.save(query)
        folder = hub.ledger(run_id)
        hub.save(folder / (card["key"] + ".json"), card)
        hub.save(folder / "status.json", dict(id=run_id, state="done", done=1, total=1,
                  updated=AS_OF, version=hub.VERSION, rows=[hub.brief(card)], failures=[], excluded=[]))
        files = [query_engine.path(run_id), folder / "status.json", folder / (card["key"] + ".json")]
        return run_id, files, {str(p): p.read_bytes() for p in files}

    def test_actual_make_records_native_boundaries_and_transfers_public_numbers(self):
        inputs = public_inputs("olympia_registry")
        group, events, studies = inputs[:3]
        source_before = deepcopy((group, events, studies))
        sections, papers = real.missing_sections(AS_OF)
        card = hub.make(group, events, studies, AS_OF, batch_papers=papers,
                        adaptive=False, source_sections=sections)
        self.assertEqual((group, events, studies), source_before)
        calls = native_calls(card)
        functions = {c["callable"] for c in calls}
        self.assertIn("decision_clinic.summarize", functions)
        self.assertIn("clinical_intelligence.attach", functions)
        self.assertNotIn("decision_papers.analyze", functions)
        self.assertNotIn("decision_industry.analyze", functions)
        self.assertNotIn("decision_econ.analyze", functions)
        self.assertTrue(all(c["invoked"] and c["outcome"] == "returned" for c in calls))
        self.assertTrue(all(c["binding"] == science.request_binding(card) for c in calls))
        self.assertTrue(all(len(c["input_sha256"]) == len(c["result_sha256"]) == 64 for c in calls))
        self.assertEqual(observer.current_events(), [])
        counts = {(c["value"]["affected"], c["value"]["at_risk"])
                  for c in card["evidence"]["claims"] if c["kind"] == "safety_counts"}
        self.assertEqual(counts, {(79, 911), (79, 904)})
        self.assertTrue(card["unified_decision"]["clinical"]["contract_valid"])
        self.assertGreater(card["unified_decision"]["clinical"]["calculated"], 0)
        influence = next(r for r in card["agent_research"]["influence"]
                         if r["decision_path"] == "unified_decision.clinical")
        self.assertTrue(influence["result_refs"])
        self.assert_open(card)
        save_artifact("olympia_make_dossier.json", card)

    def test_public_absent_results_and_actual_termination_do_not_become_success(self):
        absent = public_make("til_no_registry_results")
        self.assertEqual(absent["clinical_intelligence"]["claims"], [])
        self.assertEqual(absent["unified_decision"]["clinical"]["calculated"], 0)
        self.assert_open(absent)
        stopped = public_make("spark_actual_termination")
        self.assertEqual(stopped["triage"]["bucket"], "hold")
        self.assertTrue(stopped["context"]["stopped"])
        self.assertTrue(stopped["clinical"][0]["why_stopped"])
        self.assert_open(stopped)

    def test_parallel_actual_dossiers_do_not_share_native_events(self):
        barrier = Barrier(2)

        def run(case):
            barrier.wait(timeout=5)
            card = public_make(case)
            return card, observer.current_events()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run, case) for case in ("olympia_registry", "spark_actual_termination")]
            pairs = [f.result(timeout=30) for f in futures]
        left, right = [pair[0] for pair in pairs]
        self.assertNotEqual(left["key"], right["key"])
        first = {c["observer_event_id"] for c in native_calls(left)}
        second = {c["observer_event_id"] for c in native_calls(right)}
        self.assertTrue(first and second)
        self.assertTrue(first.isdisjoint(second))
        for card, remaining in pairs:
            self.assertEqual(remaining, [])
            self.assertTrue(all(c["binding"]["asset"] == card["key"] for c in native_calls(card)))
            self.assert_open(card)

    def test_nested_scope_fault_injection_isolates_events_and_parent_ids(self):
        # These marker functions are actual calls, not biomedical tool outputs.
        @observer.observed_tool("clinical", "fault.outer.marker")
        def marker():
            return "actual outer marker execution"

        @observer.observed_tool("literature", "fault.inner.marker")
        def inner_marker():
            return "actual inner marker execution"

        @observer.dossier_scope
        def inner():
            inner_marker()
            return observer.current_events()

        @observer.observed_tool("clinical", "fault.outer.wrapper")
        def nested_call():
            return inner()

        @observer.dossier_scope
        def outer():
            marker()
            nested = nested_call()
            return nested, observer.current_events()

        inside, outside = outer()
        self.assertEqual([r["callable"] for r in inside], ["fault.inner.marker"])
        self.assertIsNone(inside[0]["parent_event_id"])
        self.assertEqual({r["callable"] for r in outside}, {"fault.outer.marker", "fault.outer.wrapper"})
        self.assertEqual(observer.current_events(), [])

    def test_nested_scope_exception_restores_outer_observer(self):
        @observer.observed_tool("clinical", "fault.error.marker")
        def fail():
            raise ValueError("Deliberate engineering failure")

        @observer.dossier_scope
        def inner():
            fail()

        @observer.observed_tool("clinical", "fault.survivor.marker")
        def survive():
            return "actual survivor call"

        @observer.dossier_scope
        def outer():
            try:
                inner()
            except ValueError:
                pass
            survive()
            return observer.current_events()

        events = outer()
        self.assertEqual([r["callable"] for r in events], ["fault.survivor.marker"])
        self.assertIsNone(events[0]["parent_event_id"])
        self.assertEqual(observer.current_events(), [])

    def test_archived_dossier_report_and_html_keep_ledger_without_rewriting(self):
        card = public_make("olympia_registry")
        run_id, files, before = self.archive(card)
        loaded = hub.dispatch("card", dict(id=run_id, key=card["key"]))
        report = hub.dispatch("report", dict(id=run_id))
        exported = hub.dispatch("export", dict(id=run_id))
        html = exported["html"]
        self.assertEqual(loaded["agent_research"], card["agent_research"])
        self.assertEqual(report["cards"][0]["agent_research"], card["agent_research"])
        self.assertTrue("agent-capability-ledger" in html, "Agent ledger missing from actual portfolio HTML")
        for task in card["agent_research"]["tasks"]:
            if task["kind"] == "scientific_question":
                self.assertTrue(escape(task["question"]) in html,
                                "Specialist obligation absent from rendered ledger: " + task["agent_id"])
        self.assertEqual({str(p): p.read_bytes() for p in files}, before)
        self.assert_open(loaded)
        save_artifact("olympia_archived_export.html", html)

    def test_ledger_tampering_and_removal_fail_archived_trace_admission(self):
        original = public_make("olympia_registry")
        for mode in ("alter", "remove", "rehashed_ledger"):
            card = deepcopy(original)
            if mode == "remove":
                card.pop("agent_research")
            else:
                card["agent_research"]["completion"]["scientifically_complete"] = True
                if mode == "rehashed_ledger":
                    ledger = card["agent_research"]
                    ledger.pop("ledger_sha256")
                    ledger["ledger_sha256"] = science.digest(ledger)
            with self.subTest(mode=mode):
                with self.assertRaises(ValueError):
                    decision_audit.replay(card)

    def test_agent_preview_apis_are_nonpersistent_and_keep_source_unchanged(self):
        source = public_make("olympia_registry")
        run_id, files, before = self.archive(source)
        plan = hub.dispatch("agent_plan", dict(id=run_id, key=source["key"]))
        self.assertIs(plan["persisted"], False)
        self.assertFalse(plan["agent_research"]["completion"]["scientifically_complete"])
        task = next(t for t in agent_research.build_plan(source)["tasks"]
                    if t["kind"] == "scientific_question" and t["agent_id"] == "clinical")
        request = dict(schema=agent_research.REQUEST, task_id=task["id"], agent_id="clinical",
                       tool_id="dossier.clinical_audit", binding=science.request_binding(source), inputs={})
        result = hub.dispatch("agent_execute", dict(id=run_id, key=source["key"], request=request))
        self.assertIs(result["persisted"], False)
        self.assertTrue(result["receipt"]["invoked"])
        self.assertEqual({str(p): p.read_bytes() for p in files}, before)
        self.assertEqual(hub.dispatch("card", dict(id=run_id, key=source["key"]))["agent_research"], source["agent_research"])
        self.assert_open(result["card"])
        # A returned dossier preview must have coherent integrity metadata too.
        self.assertEqual(decision_audit.replay(result["card"])["agent_research"], result["card"]["agent_research"])

    def test_preview_apis_reject_corrupt_source_before_any_resealing(self):
        source = public_make("olympia_registry")
        run_id, files, _ = self.archive(source)
        corrupt = deepcopy(source)
        corrupt["agent_research"]["completion"]["scientifically_complete"] = True
        path = files[-1]
        hub.save(path, corrupt)
        before = path.read_bytes()
        for operation in ("agent_plan", "agent_execute"):
            with self.subTest(operation=operation):
                with self.assertRaises(ValueError):
                    hub.dispatch(operation, dict(id=run_id, key=source["key"], request={}))
        self.assertEqual(path.read_bytes(), before)

    def test_adaptive_archive_recovery_preserves_inner_actual_calls(self):
        # Fault injection: unavailable initial study, actual hash-checked public
        # bytes in our isolated SQLite archive. Restrict available follow-ups to
        # the offline archive adapter; every executed adapter remains real.
        group, events, studies, raw_bytes, provenance = public_inputs("olympia_registry")
        nct = next(iter(studies))
        with closing(sqlite3.connect(self.directory / "radar.sqlite3")) as connection:
            connection.execute("CREATE TABLE snapshot(hash TEXT PRIMARY KEY, body BLOB)")
            connection.execute("CREATE TABLE observation(id TEXT, hash TEXT, captured TEXT, url TEXT, source TEXT)")
            connection.execute("INSERT INTO snapshot VALUES (?,?)", (provenance["sha256"], raw_bytes))
            connection.execute("INSERT INTO observation VALUES (?,?,?,?,?)",
                               ("offline-public-source-control", provenance["sha256"], AS_OF,
                                "https://clinicaltrials.gov/study/" + nct, "ClinicalTrials.gov"))
            connection.commit()
        missing = {nct: dict(nct=nct, error="Deliberate offline transport fault")}
        query = decision_context.query(dict(question="Offline source recovery control", speed="full",
                   params=dict(start="2000-01-01", end=AS_OF, countries=[], kinds=[group["kind"]])), AS_OF)
        scope = decision_context.project(query, group, events, missing)
        sections, papers = real.missing_sections(AS_OF)
        original_options, original_make = decision_depth.options, hub.make

        def offline_options(card):
            return [row for row in original_options(card) if row[0] == "registry_archive"]

        def make_with_explicit_unavailable_sections(*args, **kwargs):
            # A changed registry normally invalidates cached external sections.
            # This harness explicitly supplies their unavailable frozen-control
            # state again, without inventing acquisition or a successful result.
            kwargs["source_sections"] = deepcopy(sections)
            return original_make(*args, **kwargs)

        with patch.object(decision_depth, "options", side_effect=offline_options), \
             patch.object(hub, "make", side_effect=make_with_explicit_unavailable_sections):
            card = hub.make(group, events, missing, AS_OF, batch_papers=papers,
                            adaptive=True, scope=scope, source_sections=sections)
        restored = [r for r in card["research_plan"]["steps"] if r["tool"] == "registry_archive"]
        self.assertEqual(len(restored), 1)
        self.assertEqual(restored[0]["status"], "found")
        self.assertEqual(restored[0]["result"]["sha256"], provenance["sha256"])
        calls = native_calls(card)
        self.assertEqual(sum(c["callable"] == "clinical_intelligence.attach" for c in calls), 2)
        self.assertEqual(len({c["observer_event_id"] for c in calls}), len(calls))
        self.assertTrue(card["unified_decision"]["clinical"]["contract_valid"])
        self.assertGreater(card["unified_decision"]["clinical"]["calculated"], 0)
        self.assert_open(card)
        save_artifact("olympia_adaptive_archive_dossier.json", card)

    def test_fast_actual_audit_has_action_receipt_and_no_model_call(self):
        engine = Orchestra(self.directory / "orchestra")
        request = dict(question="Offline FAST boundary acceptance", candidate={"name": "Olaparib"},
                       scope={"as_of": AS_OF, "nct_ids": ["NCT02032823"],
                              "agent_capability_registry": capability_context()},
                       mode="FAST", classification="public", required_domains=["clinical"])
        run = engine.create(request)
        result = engine.advance(run["run_id"])
        self.assertEqual(result["usage"]["tool_calls"], 1)
        self.assertEqual(result["usage"]["model_calls"], 0)
        self.assertEqual(len(result["actions"]), 1)
        action = result["actions"][0]
        self.assertEqual(action["tool"], "evidence.audit")
        self.assertEqual(action["specialist"], "evidence_integrity")
        self.assertEqual(action["execution_type"], "deterministic_contract_audit")
        self.assertIs(action["model_call"], False)
        self.assertIs(action["invoked"], True)
        self.assertIn("evidence.audit", action["available_tool_ids"])
        self.assertEqual(action["available_tools_sha256"], digest(action["available_tool_ids"]))
        self.assertTrue(engine.store.read_artifact(action["result_hash"]))
        self.assertEqual(action["authorization"]["authorization"], "registry_authorized")
        self.assertNotEqual(result["status"], "completed")

    def test_fast_stale_registry_blocks_before_any_audit_invocation(self):
        engine = Orchestra(self.directory / "stale-orchestra")
        request = dict(question="Offline stale authorization fault injection", candidate={"name": "Olaparib"},
                       scope={"as_of": AS_OF, "agent_capability_registry": {
                           "enforcement": "required", "registry_sha256": "0" * 64}},
                       mode="FAST", classification="public", required_domains=["clinical"])
        run = engine.create(request)
        result = engine.advance(run["run_id"])
        self.assertEqual(result["usage"]["tool_calls"], 0)
        self.assertEqual(result["actions"], [])
        self.assertEqual(result["stop_reason"], "tool_authorization_denied")


if __name__ == "__main__":
    unittest.main()
