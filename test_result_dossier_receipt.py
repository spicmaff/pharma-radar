"""Receipt identity must describe the actual tested checkout, including drift."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_result_dossier_integration import checkout_provenance, provenance_stable


class ReceiptIdentity(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="radar-receipt-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.repo = self.root / "checkout"
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / "server.py").write_text("VERSION = 1\n")
        self.git("add", "server.py")
        self.git("-c", "user.name=Receipt Test", "-c", "user.email=receipt@localhost",
                 "commit", "-qm", "Initial test source")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args],
                              env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
                              capture_output=True, text=True, check=True).stdout.strip()

    def collect(self, root=None):
        return checkout_provenance(root or self.repo, ("server.py",))

    def test_clean_checkout_records_actual_head_and_file_hash(self):
        receipt = self.collect()
        self.assertEqual(receipt["head"], self.git("rev-parse", "HEAD"))
        self.assertTrue(receipt["git_available"])
        self.assertFalse(receipt["worktree_dirty"])
        self.assertEqual(len(receipt["runtime_sha256"]["server.py"]), 64)
        self.assertTrue(provenance_stable(receipt, self.collect()))

    def test_runtime_edit_is_dirty_and_invalidates_source_identity(self):
        before = self.collect()
        (self.repo / "server.py").write_text("VERSION = 2\n")
        after = self.collect()
        self.assertEqual(before["head"], after["head"])
        self.assertTrue(after["worktree_dirty"])
        self.assertNotEqual(before["runtime_sha256"], after["runtime_sha256"])
        self.assertFalse(provenance_stable(before, after))

    def test_new_commit_is_not_reported_as_previous_known_base(self):
        before = self.collect()
        self.git("-c", "user.name=Receipt Test", "-c", "user.email=receipt@localhost",
                 "commit", "--allow-empty", "-qm", "A different tested revision")
        after = self.collect()
        self.assertNotEqual(before["head"], after["head"])
        self.assertFalse(provenance_stable(before, after))

    def test_nested_source_directory_does_not_borrow_parent_head(self):
        nested = self.repo / "extracted-source"
        nested.mkdir()
        (nested / "server.py").write_text("VERSION = 3\n")
        receipt = self.collect(nested)
        self.assertIsNone(receipt["head"])
        self.assertFalse(receipt["git_available"])
        self.assertEqual(receipt["identity_reason"], "directory_is_not_checkout_root")
        self.assertEqual(len(receipt["runtime_sha256"]["server.py"]), 64)

    def test_non_git_source_keeps_hashes_and_explicit_unknown_revision(self):
        extracted = self.root / "without-git"
        extracted.mkdir()
        (extracted / "server.py").write_text("VERSION = 4\n")
        receipt = self.collect(extracted)
        self.assertIsNone(receipt["head"])
        self.assertFalse(receipt["git_available"])
        self.assertEqual(receipt["identity_reason"], "git_identity_unavailable")
        self.assertEqual(len(receipt["runtime_sha256"]["server.py"]), 64)


if __name__ == "__main__":
    unittest.main()
