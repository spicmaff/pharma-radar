from copy import deepcopy
import unittest

from result_dossier_service import _reading_view, _task_status
from science_runtime import digest


class LargeDossierDisplay(unittest.TestCase):
    def test_display_window_retains_context_and_leaves_full_archive_input_intact(self):
        rows = [{"id": str(i), "kind": "observed", "value": None,
                 "eligibility": {"status": "context_only"}, "provenance": [{"source_id": "s"}]}
                for i in range(2001)]
        source = {"id": "s", "input_paths": [str(i) for i in range(100)]}
        full = {"results": rows, "sections": {"results": [r["id"] for r in rows[:2000]],
                "models": [], "economy": [rows[-1]["id"]]}, "source_inventory": [source]}
        out = _reading_view(full)
        self.assertEqual(out["display_window"]["total"], 2001)
        self.assertEqual(out["display_window"]["shown"], 49)
        self.assertEqual(out["section_summary"]["economy"]["result_count"], 1)
        self.assertEqual(out["source_inventory"][0]["input_path_count"], 100)
        self.assertEqual(len(out["source_inventory"][0]["input_paths"]), 24)
        self.assertEqual(len(full["results"]), 2001)
        self.assertEqual(len(full["source_inventory"][0]["input_paths"]), 100)
        self.assertNotIn("display_window", full)

    def test_only_the_saved_publication_raw_body_gets_its_native_source_bound(self):
        import result_dossier_contract as contract
        from publication_evidence_runtime import MAX_BYTES, SNAPSHOT
        body = "Q" * (contract.MAX_STRING + 1)
        card = {"publication_evidence": {"snapshots": [{"schema": SNAPSHOT, "raw_base64": body}]}}
        self.assertEqual(contract._json_copy(card), card)
        for invalid in ({"note": body}, {"unrelated": {"schema": SNAPSHOT, "raw_base64": body}},
                        {"publication_evidence": {"snapshots": [{"schema":"unknown", "raw_base64":body}]}},
                        {"publication_evidence": {"snapshots": [{"schema":SNAPSHOT, "title":body}]}},
                        {"publication_evidence": {"snapshots": [{"schema":SNAPSHOT, "raw_base64":"Q"*(4*((MAX_BYTES+2)//3)+1)}]}}):
            with self.assertRaises(contract.ResultDossierValidationError):
                contract._json_copy(invalid)

    def test_saved_physical_course_keeps_its_request_source_and_conditional_status(self):
        from result_dossier_contract import _Builder, _saved_courses
        from science_runtime import SCHEMA, dispatch_request, request_binding
        from test_commercial_evidence import course
        card={"key":"example","name":"Example","evidence":{"as_of":"2026-12-01"}}
        spec=course(price_rub_per_pack=None,price_basis=None)
        request={"schema":SCHEMA,"tool":"commercial.course_consumption","binding":request_binding(card),
                 "inputs":{"spec":spec},"basis":{"status":"assumption","owner":"engineering","reason":"Exercise the saved course."}}
        response=dispatch_request(card,request)
        self.assertTrue(response["ok"])
        card.update(science_requests=[request],scientific_tool_results=[response])
        builder=_Builder(card,"run","candidate"); _saved_courses(builder)
        rows={r["metric"]:r for r in builder.view["results"]}
        self.assertEqual(rows["course_packs"]["value"],2)
        self.assertEqual(rows["course_physical_units"]["value"],112)
        self.assertIsNone(rows["course_cost_rub"]["value"])
        self.assertEqual(rows["course_packs"]["kind"],"scenario")
        self.assertFalse(rows["course_packs"]["eligibility"]["decision_eligible"])
        for altered in ("scope","result","basis"):
            c=deepcopy(card)
            if altered=="scope": c["key"]="another"
            elif altered=="result": c["scientific_tool_results"][0]["result"]["packs"]="50"
            else: c["scientific_tool_results"][0]["input_basis"]["owner"]="different"
            b=_Builder(c,"run","candidate"); _saved_courses(b)
            self.assertEqual(b.view["results"],[])
            self.assertEqual(len(b.view["missing"]),1)

    def test_task_status_keeps_unfinished_question_before_result_counts(self):
        from dossier_information_render import render_information
        binding = {"asset": "a", "as_of": "2026-12-05", "scope_sha256": "f"*64}
        completion = {"scientifically_complete": False, "required_count": 64, "open_required": 62}
        ledger = {"schema": "agent-research-ledger/1", "binding": binding, "completion": completion}
        ledger["ledger_sha256"] = digest(ledger)
        card = {"agent_research": ledger, "unified_decision": {"agent_research_sha256": ledger["ledger_sha256"],
                "agent_completion": deepcopy(completion)}}
        saved = {"raw_card": card, "question": {"question": "NCT03574597"}}
        evidence = _task_status(saved, binding)
        self.assertEqual((evidence["scientifically_complete"], evidence["required"], evidence["open"]),
                         (False, 64, 62))
        html = render_information({"schema": "radar.dossier-information/1", "research_task": evidence})
        self.assertLess(html.index("Исследование не завершено"), html.index("Сообщённые данные"))
        self.assertIn("62 из 64", html)
        self.assertEqual(_task_status(saved, {**binding, "asset": "another"})["status"], "unavailable")
        card["unified_decision"]["agent_completion"]["scientifically_complete"] = True
        self.assertEqual(_task_status(saved, binding)["status"], "unavailable")
