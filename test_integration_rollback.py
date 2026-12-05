"""Rollback harness rehearsals on empty and frozen public-source fixtures."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).parent
spec=importlib.util.spec_from_file_location("integration_rollback_gate",ROOT/"checks/qualify_integration_rollback.py")
gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate)


class RollbackHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base=ROOT.parent/"runtime"/"rollback";base.mkdir(parents=True,exist_ok=True)
        cls.folder=tempfile.TemporaryDirectory(prefix="fixture-",dir=base)
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root=Path(cls.folder.name);(cls.root/"tmp").mkdir()
        cls.baseline=cls.root/"baseline"
        gate.extract_revision(gate.git("rev-parse","2a92410^{commit}"),cls.baseline)

    def test_extension_contract_matches_current_source_evidence_binding(self):
        import ast
        tree=ast.parse((ROOT/"decision_hub.py").read_text())
        declared=next(ast.literal_eval(node.value) for node in tree.body
            if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="RESEARCH_TRACE_FIELDS" for t in node.targets))
        self.assertEqual(gate.EXTENSIONS,tuple(declared))
        self.assertIn("publication_evidence",gate.EXTENSIONS)
        self.assertIn("regulatory_evidence",gate.EXTENSIONS)
        self.assertEqual(gate.EXTENSIONS[-3:],("publication_reading_context","decision_forecast","decision_forecast_inputs"))

    def test_baseline_ast_is_the_actual_core_and_empty_data_do_not_qualify(self):
        result=gate.ast_compatibility(self.baseline,ROOT)
        self.assertTrue(result["baseline_core_prefix_preserved"])
        empty=self.root/"empty";empty.mkdir()
        with self.assertRaises(RuntimeError):gate.completed_inventory(empty)
        inventory=self.root/"empty-inventory.json"
        gate.save(inventory,gate.completed_inventory(empty,require_cards=False))
        before=gate.run_phase(self.baseline,empty,inventory,self.root,"empty-baseline",False)
        candidate=gate.run_phase(ROOT,empty,inventory,self.root,"empty-candidate",True)
        after=gate.run_phase(self.baseline,empty,inventory,self.root,"empty-restored",False)
        for receipt in (before,candidate,after):
            self.assertTrue(receipt["valid"])
            self.assertEqual(receipt["reads"],[])
            self.assertEqual(receipt["startup"]["entrypoint"],"server.setup")
        with self.assertRaises(RuntimeError):gate.completed_inventory(empty)

    def test_actual_frozen_source_dossier_reads_across_three_code_phases(self):
        import test_release_quantitative_v56 as replay_support
        import store
        # The existing replay uses committed public registry snapshots and labels
        # its query envelope as an offline fixture. No live result is claimed.
        harness=replay_support.ReleaseQuantitativeReplay()
        harness.setUp()
        try:
            ident,_,_=harness.replay("NCT02032823","Olaparib")
            data=self.root/"source-fixture"
            gate.snapshot_data(harness.data,data)
        finally:harness.doCleanups()
        inventory=gate.completed_inventory(data,gate.version(ROOT))
        self.assertEqual(len(inventory["cards"]),1)
        path=self.root/"source-inventory.json";gate.save(path,inventory)
        immutable=gate.archive_manifest(data)
        originals=self.root/"sqlite-original";originals.mkdir()
        for rel,source in gate.databases(data).items():gate.db_backup(source,originals/rel)
        before=gate.run_phase(self.baseline,data,path,self.root,"source-baseline",False)
        candidate=gate.run_phase(ROOT,data,path,self.root,"source-candidate",True)
        after=gate.run_phase(self.baseline,data,path,self.root,"source-restored",False)
        self.assertEqual(before["reads"],after["reads"])
        self.assertEqual(gate.archive_manifest(data),immutable)
        self.assertTrue(gate.sqlite_history(originals,data)["preserved"])
        self.assertTrue(candidate["reads"][0]["tamper_rejected"])
        self.assertEqual(candidate["reads"][0]["extensions"],candidate["reads"][0]["tamper_rejected"])
        self.assertEqual(candidate["network_attempts"],0)

    def test_paths_reject_production_existing_output_and_symlinks(self):
        private=self.root/"path-input";private.mkdir()
        with self.assertRaises(RuntimeError):gate.checked_paths(ROOT,self.root/"out")
        with self.assertRaises(RuntimeError):gate.checked_paths(private,self.root)
        (private/"link").symlink_to(ROOT/"store.py")
        with self.assertRaises(RuntimeError):gate.checked_paths(private,self.root/"unused-output")


if __name__=="__main__":unittest.main()
