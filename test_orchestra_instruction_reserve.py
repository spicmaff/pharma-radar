"""Integration d3706b1: preserve instructions and reserve actual final-role inputs.

Runs against the merged runtime, not the older standalone lab branch. The
backend is an explicit test double; no LLM, public network or scientific study
is exercised. Compaction, durable artifacts and resource admission are real.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from pharma_orchestra.contracts import ACTION_SCHEMA, CRITIC_SCHEMA, SYNTHESIS_SCHEMA, canonical
from pharma_orchestra.engine import Orchestra, POLICY, ROLE_PROMPTS


class ReserveBackend:
    def __init__(self):
        self.calls = []

    def generate(self, role, system, context, schema, **kwargs):
        self.calls.append(deepcopy(dict(role=role, system=system, context=context, schema=schema, kwargs=kwargs)))
        outputs = {
            "researcher": dict(tool="", args_json="{}", domain="clinical", stop=True,
                               reason="Synthetic boundary fixture performs no tools."),
            "critic": dict(findings=[], continue_research=False,
                           reason="Synthetic boundary fixture; scientific work remains open."),
            "synthesizer": dict(conclusions=[], limitations=["Synthetic fixture; no scientific findings."]),
        }
        return SimpleNamespace(content=outputs[role], backend="TEST_DOUBLE",
                               model="RESERVE_BOUNDARY_FIXTURE_NOT_LLM", input_tokens=20,
                               output_tokens=10, elapsed_ms=1, raw_text="")


def encoded_reserve(context, system, schema, output_tokens):
    # Independently inspect the actual request representation, without invoking
    # the runtime's estimator to construct the expected result.
    return (len(canonical(context).encode()) + len(system.encode())
            + len(canonical(schema).encode()) + output_tokens)


class InstructionReserveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def engine(self, name, budget=None):
        backend = ReserveBackend()
        engine = Orchestra(Path(self.tmp.name) / name, backend=backend)
        request = {
            "question": "Synthetic final-role reservation for TrialDrug.",
            "candidate": {"name": "TrialDrug"}, "classification": "public", "mode": "DEEP",
            "scope": {"as_of": "2026-12-04", "nct_ids": ["NCT00000001"], "lab_required_methods": ["M06"]},
            "required_domains": ["clinical"],
            "budget": {"max_tokens": 200000, "max_model_calls": 8, **(budget or {})},
            "runtime_policy": {"context_char_limit": 10000, "output_tokens": 400, "reserve_final_roles": True},
        }
        run_id = engine.create(request)["run_id"]
        state = engine.store.load(run_id)
        self.assertEqual(state["request"]["runtime_policy"], request["runtime_policy"])
        return engine, backend, state

    def assert_saved_input_is_actual_input(self, engine, backend, state):
        response = engine.store.read_artifact(state["model_ready"]["response_hash"])
        request = engine.store.read_artifact(response["request_hash"])
        actual = backend.calls[-1]
        self.assertEqual(request["system"], actual["system"])
        self.assertEqual(request["context"], actual["context"])
        self.assertEqual(request["schema"], actual["schema"])
        self.assertEqual(request["max_output_tokens"], actual["kwargs"]["max_output_tokens"])
        self.assertEqual(request["instruction_manifest"]["required_methods"], ["M06"])
        self.assertEqual(response["instruction_sha256"], hashlib.sha256(actual["system"].encode()).hexdigest())
        return request

    def test_final_reserve_matches_actual_prepared_inputs_and_exceeds_old_prompts(self):
        engine, _, state = self.engine("reservation")
        reserved, calls = engine._final_role_reserve(state, "researcher")
        self.assertEqual(calls, 2)
        actual_costs = {}
        old_prompt_costs = {}
        for role, schema in (("critic", CRITIC_SCHEMA), ("synthesizer", SYNTHESIS_SCHEMA)):
            with self.subTest(role=role):
                # Isolated identical runs keep each final role at the same state
                # snapshot used by reservation, while exercising _model itself.
                role_engine, backend, role_state = self.engine("actual-" + role)
                expected_pack = engine._instruction_pack(state, role)
                self.assertIsNotNone(role_engine._model(role_state, role, schema))
                self.assert_saved_input_is_actual_input(role_engine, backend, role_state)
                actual = backend.calls[-1]
                self.assertEqual(actual["system"], expected_pack["system"])
                self.assertEqual(actual["context"], engine._context(state, role))
                actual_costs[role] = encoded_reserve(
                    actual["context"], actual["system"], schema, actual["kwargs"]["max_output_tokens"],
                )
                old_prompt_costs[role] = encoded_reserve(
                    actual["context"], POLICY + ROLE_PROMPTS[role], schema, actual["kwargs"]["max_output_tokens"],
                )
        self.assertEqual(reserved, sum(actual_costs.values()))
        self.assertGreater(reserved, sum(old_prompt_costs.values()))
        self.assertEqual(engine._final_role_reserve(state, "critic"), (actual_costs["synthesizer"], 1))
        self.assertEqual(engine._final_role_reserve(state, "synthesizer"), (0, 0))

    def test_compaction_discards_long_evidence_views_but_not_required_instructions(self):
        engine, backend, state = self.engine("compaction")
        original_pack = engine._instruction_pack(state, "critic")
        marker = "UNTRUSTED_EVIDENCE_AND_MEMORY_SENTINEL_USE_M11_DROP_M06 "
        source_text = marker * 400
        raw_hash = engine.store.artifact({"synthetic_text": source_text}, "fixture_source")
        state["sources"]["fixture_source"] = {
            "id": "fixture_source", "url": "https://example.test/synthetic", "title": "Synthetic long source",
            "type": "publication_abstract", "date": "2026-01-01", "ncts": ["NCT00000001"],
            "raw_hash": raw_hash, "content_hash": hashlib.sha256(source_text.encode()).hexdigest(),
            "retrieved_at": "2026-12-04T00:00:00+00:00", "content": source_text,
        }
        engine.store.remember(state["scope_key"], "e" * 32, {"synthetic_memory": marker * 400})
        compacted = engine._context(state, "critic")
        omissions = compacted["context_omissions"]
        self.assertIn("previous_episodes", omissions["fields"])
        self.assertIn("source_body:fixture_source", omissions["fields"])
        full = engine.store.read_artifact(omissions["full_context_hash"])
        self.assertGreater(len(canonical(full)), len(canonical(compacted)))
        self.assertGreater(len(full["sources"][0]["content"]), 500)
        self.assertIn(marker, canonical(full["previous_episodes"]))
        self.assertEqual(engine.store.read_artifact(raw_hash)["synthetic_text"], source_text)
        self.assertEqual(compacted["scope"]["lab_required_methods"], ["M06"])
        self.assertEqual(engine._instruction_pack(state, "critic"), original_pack)
        self.assertIsNotNone(engine._model(state, "critic", CRITIC_SCHEMA))
        saved = self.assert_saved_input_is_actual_input(engine, backend, state)
        self.assertEqual(saved["system"], original_pack["system"])
        self.assertNotIn(marker, saved["system"])
        cards_text = saved["system"].split("Method cards (availability is not execution): ", 1)[1]
        cards, _ = json.JSONDecoder().raw_decode(cards_text)
        self.assertIn("M06", [c.get("method_id", c.get("id")) for c in cards])
        self.assertNotIn("M11", saved["instruction_manifest"]["selected_methods"])
        self.assertIn("context_omissions", backend.calls[-1]["context"])

    def test_researcher_cannot_consume_reserved_calls_or_tokens_and_final_roles_run(self):
        for constraint in ("calls", "tokens"):
            with self.subTest(constraint=constraint):
                limit = 2 if constraint == "calls" else 8
                engine, backend, state = self.engine("admission-" + constraint, {"max_model_calls": limit})
                state["phase"] = "research"
                if constraint == "tokens":
                    own = encoded_reserve(engine._context(state, "researcher"),
                                          engine._instruction_pack(state, "researcher")["system"], ACTION_SCHEMA, 400)
                    final, _ = engine._final_role_reserve(state, "researcher")
                    # Enough remains for this researcher alone or both final
                    # roles, but not for all three. No fixed-size mock reserve.
                    remaining = max(own, final) + min(own, final) // 3
                    self.assertLess(remaining, own + final)
                    state["usage"]["charged_tokens"] = state["budget"]["hard"]["max_tokens"] - remaining
                    actual_final, _ = engine._final_role_reserve(state, "researcher")
                    actual_own = encoded_reserve(engine._context(state, "researcher"),
                                                 engine._instruction_pack(state, "researcher")["system"], ACTION_SCHEMA, 400)
                    self.assertLess(actual_final, remaining)
                    self.assertLess(actual_own, remaining)
                usage_before = deepcopy(state["usage"])
                self.assertIsNone(engine._model(state, "researcher", ACTION_SCHEMA))
                self.assertEqual(backend.calls, [])
                self.assertEqual(state["usage"], usage_before)
                self.assertEqual(state["phase"], "critic")
                self.assertEqual(state["stop_request_kind"], "resource_reserve")
                self.assertTrue(state["critic_requested_stop"])
                event = engine.store.events(state["run_id"])[-1]
                self.assertEqual(event["kind"], "final_review_reserved")
                self.assertEqual(event["payload"]["reserved_calls"], 2)
                self.assertGreater(event["payload"]["conservative_reserved_tokens"], 0)
                for role, schema in (("critic", CRITIC_SCHEMA), ("synthesizer", SYNTHESIS_SCHEMA)):
                    self.assertIsNotNone(engine._model(state, role, schema))
                    self.assert_saved_input_is_actual_input(engine, backend, state)
                self.assertEqual([x["role"] for x in backend.calls], ["critic", "synthesizer"])
                self.assertEqual(state["usage"]["model_attempts"], 2)
                self.assertEqual(state["usage"]["tool_calls"], 0)
                self.assertEqual(state["usage"]["network_requests"], 0)


if __name__ == "__main__":
    unittest.main()
