"""The direct commercial endpoints preserve the semantic market constraint."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import commercial_bridge as bridge
from science_runtime import market_scope

_UNSET = object()


def card(markets=_UNSET, *, top_level=False, semantic_null=False):
    value = {
        "key": "SYN:commercial-scope",
        "name": "SYN market compatibility control",
        "modality": "molecule",
        "conditions": ["SYN indication"],
        "research_scope": {"query": {
            "end": "2026-12-04",
            "indication": "SYN indication",
            "countries": ["US"],
        }},
        "evidence": {"as_of": "2026-12-04"},
    }
    if markets is not _UNSET or semantic_null:
        semantic = None if semantic_null else {"retrieval": {"market_countries": markets}}
        target = value if top_level else value["research_scope"]["query"]
        target["semantic_query"] = semantic
    return value


class CommercialSemanticScopeCompatibilityTest(unittest.TestCase):
    def assert_rejected_at_all_direct_entries(self, value):
        case = bridge.template_for_card(card(["RU"]))
        before_card, before_case = deepcopy(value), deepcopy(case)
        operations = (
            ("scope", lambda: bridge.scope_for_card(value)),
            ("template", lambda: bridge.template_for_card(value)),
            ("load_case", lambda: bridge.load_case(value, data_root=Path(__file__).parent)),
            ("attach", lambda: bridge.attach(value, case)),
            ("recalculate", lambda: bridge.recalculate(value, case, {})),
        )
        self.assertFalse(market_scope(value)["evaluation_allowed"])
        for name, operation in operations:
            with self.subTest(entry=name):
                with patch.object(bridge.ci, "evaluate_case") as evaluate:
                    with self.assertRaisesRegex(ValueError, "market_scope_not_supported"):
                        operation()
                    evaluate.assert_not_called()
        self.assertEqual(value, before_card)
        self.assertEqual(case, before_case)

    def test_explicit_foreign_markets_cannot_become_ru(self):
        for markets in (["DE"], ["US"], ["JP"], ["EU"]):
            with self.subTest(markets=markets):
                self.assert_rejected_at_all_direct_entries(card(markets))

    def test_mixed_market_request_is_not_narrowed_to_ru(self):
        self.assert_rejected_at_all_direct_entries(card(["RU", "DE"]))

    def test_empty_or_malformed_explicit_market_is_not_a_legacy_request(self):
        for markets in ([], "RU", None, [None], [1]):
            with self.subTest(markets=markets):
                self.assert_rejected_at_all_direct_entries(card(markets))

    def test_explicit_null_semantic_contract_is_blocked(self):
        self.assert_rejected_at_all_direct_entries(card(semantic_null=True))

    def test_top_level_semantic_market_uses_the_same_policy(self):
        self.assert_rejected_at_all_direct_entries(card(["US"], top_level=True))

    def test_explicit_ru_preserves_template_and_binding(self):
        value = card(["RU"])
        case = bridge.template_for_card(value)
        self.assertTrue(market_scope(value)["evaluation_allowed"])
        self.assertEqual(case["scope"]["territory"], "RU")
        self.assertEqual(case["scope"]["as_of"], "2026-12-04")
        bridge._bound(case, value)
        broken = deepcopy(case)
        broken["scope"]["candidate_id"] = "SYN:another-candidate"
        with self.assertRaisesRegex(ValueError, "другой карточке"):
            bridge._bound(broken, value)

    def test_legacy_card_without_semantic_market_stays_supported(self):
        value = card()
        case = bridge.template_for_card(value)
        self.assertTrue(market_scope(value)["evaluation_allowed"])
        self.assertEqual(case["scope"]["territory"], "RU")
        bridge._bound(case, value)

    def test_trial_country_is_not_target_market(self):
        value = card(["RU"])
        self.assertEqual(value["research_scope"]["query"]["countries"], ["US"])
        self.assertEqual(bridge.scope_for_card(value)["territory"], "RU")

    def test_date_override_cannot_override_foreign_market(self):
        with self.assertRaisesRegex(ValueError, "market_scope_not_supported"):
            bridge.template_for_card(card(["DE"]), as_of="2025-12-04")


if __name__ == "__main__":
    unittest.main()
