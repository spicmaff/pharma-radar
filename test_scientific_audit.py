"""Synthetic static-graph regressions: no application import or network access."""
import tempfile
from pathlib import Path
import unittest
from checks.audit_clinical_modules import analyze


class ScientificAuditTests(unittest.TestCase):
    def test_nested_callbacks_and_lambda_are_reachable(self):
        with tempfile.TemporaryDirectory(prefix='radar-audit-') as name:
            root=Path(name)
            (root/'decision_hub.py').write_text(
                'import helper as h\n'
                'def make():\n'
                '    def nested():\n'
                '        return h.compute()\n'
                '    h.wrapper(nested)\n'
                '    h.wrapper(lambda: h.lambda_compute())\n'
                'def _run15():\n'
                '    return make()\n')
            (root/'helper.py').write_text(
                'def compute(): return 1\n'
                'def lambda_compute(): return 2\n'
                'def wrapper(callback): return callback()\n')
            out=analyze(root,'synthetic')
            row=next(x for x in out['module_inventory'] if x['module']=='helper')
            self.assertEqual(set(row['ordinary_reachable_functions']),
                             {'helper.compute','helper.lambda_compute','helper.wrapper'})

    def test_audit_never_executes_module_top_level(self):
        with tempfile.TemporaryDirectory(prefix='radar-audit-') as name:
            root=Path(name)
            (root/'decision_hub.py').write_text(
                'raise RuntimeError("must not execute application")\n'
                'def make(): return None\n')
            result=analyze(root,'synthetic')
            self.assertEqual(result['defined_functions'],1)
            self.assertEqual(result['actual_runtime_calls'],'not_measured_by_this_static_tool')
            self.assertFalse(any(m['present'] for m in result['scientific_modules']))


if __name__=='__main__':
    unittest.main()
