import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import dossier_export
import economics_ext
import evidence_chain as chain
import store

class MethodVersionRevisions(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        data = patch.object(store, "DATA", Path(temporary.name))
        data.start()
        self.addCleanup(data.stop)
        store.init()
        with store.db(True) as c:
            c.execute("INSERT INTO asset(id,name,payload) VALUES('sample','sample','{}')")
            chain.init(c)
        self.args = dict(asset_id="sample", request_id=store.uid(), inputs={"finance":"illustrative"})
        self.original = chain.save_calculation(self.args, economics_ext.economic_case)["id"]

    def test_hashes_and_export_manifest(self):
        pin = chain.method_pin()
        self.assertEqual(len(pin["sha256"]), 64)
        self.assertEqual(set(pin["files"]), {"economics_ext.py","economics_ledger.py"})
        graph = chain.graph("sample")
        manifest, _ = dossier_export.build_archive(graph)
        calc = next(entry for entry in manifest["calculation_versions"] if entry["id"] == self.original)
        self.assertEqual(calc["method_pin"], pin)
        self.assertEqual(calc["valuation_basis"]["horizon_months"],24)
        self.assertEqual(calc["valuation_basis"]["finance_basis"],"fictional_preset")

    def test_equal_output_new_method_changes_only_relevant_versions(self):
        with store.db(True) as c:
            review = chain.node(c,"sample","Decision","x","cond",{},"conditional",[(self.original,"derived_from")])
            unaffected = chain.node(c,"sample","ClinicalCohort","y","c",{},"conditional",[])
            old_body = c.execute("SELECT body FROM knowledge_node WHERE id=?",(self.original,)).fetchone()[0]
        body = {"asset_id":"sample","calculation_id":self.original}
        current=chain.method_pin()
        with patch.object(chain,"method_pin",return_value=dict(current,sha256="b"*64)):
            with store.db(True) as c:
                chain.invalidate_changed_methods(c)
                chain.invalidate_changed_methods(c)
                self.assertEqual(chain.state_of(c,self.original),"stale")
                self.assertEqual(chain.state_of(c,review),"stale")
                self.assertEqual(chain.state_of(c,unaffected),"conditional")
            preview=chain.recalculate(body,economics_ext.economic_case)
            self.assertEqual(preview["status"],"preview")
            self.assertEqual(preview["new_summary"],preview["old_summary"])
            self.assertEqual(preview["changed_inputs"][0]["target"],"calculation_method")
            new=chain.recalculate(dict(body,accept_changes=True,request_id=store.uid()),economics_ext.economic_case)["calculation_id"]
            self.assertNotEqual(new,self.original)
        with patch.object(chain,"method_pin",return_value=dict(current,sha256="c"*64)):
            newer=chain.recalculate(dict(body,accept_changes=True,request_id=store.uid()),economics_ext.economic_case)["calculation_id"]
            self.assertNotEqual(newer,new)
        with store.db() as c:
            self.assertEqual(c.execute("SELECT body FROM knowledge_node WHERE id=?",(self.original,)).fetchone()[0],old_body)
            self.assertEqual(json.loads(old_body)["method_pin"],current)

if __name__=="__main__":
    unittest.main()
