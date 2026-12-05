"""Scientific-context export and cache invalidation; synthetic engineering inputs."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import clinical_intelligence as clinical
import clinical_intelligence_report as report
from test_clinical_intelligence import prepared, N


class ClinicalContextExportTests(unittest.TestCase):
    def contract(self):
        card, study = prepared()
        return clinical.analyze(card, {N: study})

    def test_valid_export_explains_input_gaps_without_mutating_evidence(self):
        contract = self.contract()
        before = deepcopy(contract)
        html = report.render(contract)
        self.assertIn('clinical-effect-context', html)
        self.assertIn('К какому клиническому вопросу относятся результаты', html)
        self.assertIn('Начало отсчёта времени', html)
        self.assertIn('не указано в структурированном входе', html)
        self.assertIn('содержание статьи этим не оценено', html)
        self.assertIn('data-contract-hash="' + contract['contract_hash'] + '"', html)
        self.assertIn('Воспроизводимые вычисления', html)
        self.assertEqual(contract, before)

    def test_invalid_contract_cannot_expose_an_apparently_valid_context(self):
        contract = self.contract()
        contract['asset'] = 'another-candidate-after-sealing'
        html = report.render(contract)
        self.assertIn('не прошёл проверку', html)
        self.assertNotIn('clinical-effect-context', html)
        self.assertNotIn('Воспроизводимые вычисления', html)

    def test_context_labels_and_values_are_escaped(self):
        contract = self.contract()
        entry = contract['claims'][0]
        entry['value']['endpoint'] = '<script>alert("context")</script>'
        html = report._effect_context(contract)
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)

    def test_stale_card_cannot_leak_through_legacy_or_neighbor_exports(self):
        import decision_export
        import decision_quantitative
        card, study = prepared()
        clinical.attach(card, {N: study})
        card['quantitative_analysis'] = decision_quantitative.analyze(card, {N: study})
        self.assertTrue(card['quantitative_analysis']['clinical']['risks'])
        self.assertIn('Серьёзные нежелательные явления', decision_export.research_depth(card))
        card['clinical'][0]['cohort'] = {'minimumAge': '80 Years', 'sex': 'MALE'}
        legacy = decision_export.research_depth(card)
        self.assertIn('Нужна явная пересборка', legacy)
        self.assertNotIn('Серьёзные нежелательные явления', legacy)
        with patch.object(decision_export, 'scoped_evidence',
                          side_effect=AssertionError('stale neighbor section reached')):
            html = decision_export.card(card)
        self.assertIn('Досье требует пересборки', html)
        self.assertNotIn('Серьёзные нежелательные явления', html)
        self.assertNotIn('Воспроизводимые вычисления', html)


class ScientificManifestTests(unittest.TestCase):
    def test_context_and_agent_dependencies_invalidate_method_fingerprint(self):
        import decision_hub as hub
        hub.method_manifest.cache_clear()
        self.addCleanup(hub.method_manifest.cache_clear)
        base = hub.method_manifest()
        required = {
            'clinical_effect_context.py', 'agent_research.py',
            'agent_capability_registry.py', 'agent_observer.py',
            'planning/agent_capability_registry.json',
            'pharma_orchestra/instructions.py', 'pharma_orchestra/adapters.py',
            'pharma_orchestra/scope_contracts.py', 'pharma_orchestra/budget.py',
        }
        self.assertLessEqual(required, set(base['files']))
        original = Path.read_bytes
        root = Path(__file__).parent
        for relative in ('clinical_effect_context.py', 'planning/agent_capability_registry.json'):
            target = root / relative
            def changed(path):
                data = original(path)
                return data + b'\nENGINEERING_FINGERPRINT_PROBE' if path == target else data
            with self.subTest(relative=relative):
                hub.method_manifest.cache_clear()
                with patch.object(Path, 'read_bytes', changed):
                    revised = hub.method_manifest()
                self.assertNotEqual(base['hash'], revised['hash'])
                self.assertNotEqual(base['files'][relative], revised['files'][relative])
        hub.method_manifest.cache_clear()


if __name__ == '__main__':
    unittest.main()
