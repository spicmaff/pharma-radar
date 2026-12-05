"""The actual E5 worker must import trusted local code under clean safe-path isolation.

This startup-only regression loads no weights and performs no embedding inference.
"""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent
WORKER_SOURCE=None
BOOTSTRAP="# Explicit trusted code root also works when PYTHONSAFEPATH omits script paths.\nsys.path.insert(0,str(Path(__file__).resolve().parent))\n"

class E5SafeStartupTests(unittest.TestCase):
    def run_startup(self,remove_bootstrap=False):
        source=Path(WORKER_SOURCE) if WORKER_SOURCE else ROOT/"semantic_embedding_worker.py"
        with tempfile.TemporaryDirectory() as dirname:
            base=Path(dirname);trusted=base/"trusted-code";trusted.mkdir()
            outside=base/"outside";outside.mkdir()
            content=source.read_text()
            if remove_bootstrap:
                self.assertEqual(content.count(BOOTSTRAP),1)
                content=content.replace(BOOTSTRAP,"")
            worker=trusted/"semantic_embedding_worker.py";worker.write_text(content)
            for name in ("biomedical_normalization","semantic_lexicon.py","query_indications.py"):
                (trusted/name).symlink_to(ROOT/name,target_is_directory=(ROOT/name).is_dir())
            env={"PATH":os.defpath,"LANG":"C.UTF-8","LC_ALL":"C.UTF-8",
                 "PYTHONUTF8":"1","PYTHONNOUSERSITE":"1","PYTHONSAFEPATH":"1",
                 "PYTHONDONTWRITEBYTECODE":"1","HF_HUB_OFFLINE":"1",
                 "TRANSFORMERS_OFFLINE":"1","RADAR_AUTO_RUN":"0",
                 "RADAR_E5_MODEL":"/__startup_probe_must_not_load_weights__"}
            probe=("import json,os,runpy,sys; "
                   "scope=runpy.run_path(sys.argv[1],run_name='_e5_startup_probe'); "
                   "print(json.dumps({'safe_path':sys.flags.safe_path,"
                   "'pythonpath_present':'PYTHONPATH' in os.environ,"
                   "'trusted_root_first':sys.path[0]==sys.argv[2],"
                   "'worker_callable':callable(scope['main']),"
                   "'embedding_class_module':scope['LocalEmbeddingIndex'].__module__,"
                   "'models_imported':any(x in sys.modules for x in ('torch','transformers'))}))")
            return subprocess.run([sys.executable,"-B","-c",probe,str(worker),str(trusted)],
                cwd=outside,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=20)

    def test_worker_imports_real_local_dependencies_with_safe_path_enabled(self):
        result=self.run_startup()
        self.assertEqual(result.returncode,0,result.stderr)
        receipt=json.loads(result.stdout)
        self.assertTrue(receipt["safe_path"])
        self.assertFalse(receipt["pythonpath_present"])
        self.assertTrue(receipt["trusted_root_first"])
        self.assertTrue(receipt["worker_callable"])
        self.assertEqual(receipt["embedding_class_module"],"biomedical_normalization.retrieval")
        self.assertFalse(receipt["models_imported"])

    def test_removing_bootstrap_reproduces_missing_dependency_failure(self):
        result=self.run_startup(remove_bootstrap=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("ModuleNotFoundError: No module named 'biomedical_normalization'",result.stderr)
        self.assertEqual(result.stdout,"")

if __name__=="__main__":unittest.main()
