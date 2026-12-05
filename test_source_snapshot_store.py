"""Offline source-byte tests use supplied public CT.gov snapshot bytes.

HTTP transport is explicitly mocked; clinical content is not invented.
Path/tamper cases are engineering attacks against temporary owned files.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
import gzip
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import decision_clinic as clinic
import source_snapshot_store as snapshots
import store

SOURCE = Path(__file__).parent / "fixtures/release_quantitative_v56/NCT02032823.json.gz"
BODY = gzip.decompress(SOURCE.read_bytes())
RECORD = json.loads(BODY)
NCT = RECORD["protocolSection"]["identificationModule"]["nctId"]
VERSION = RECORD["protocolSection"]["statusModule"]["lastUpdatePostDateStruct"]["date"]
CUTOFF = "2026-12-04"


class SourceSnapshotStorage(unittest.TestCase):
    def setUp(self):
        clinic._read.cache_clear()
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "data"

    def tearDown(self):
        clinic._read.cache_clear()
        self.temporary.cleanup()

    def save(self, body=BODY, **kwargs):
        options = dict(nct=NCT, registry_version=VERSION, as_of=CUTOFF, data_root=self.root)
        options.update(kwargs)
        return snapshots.save_ctgov_snapshot(body, **options)

    def test_exact_public_http_bytes_roundtrip_and_existing_parse_unchanged(self):
        with patch.object(store, "DATA", self.root), patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
            with patch.object(clinic.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(BODY)) as http:
                study = clinic.fetch(NCT, CUTOFF, version_hint="public-byte-fixture")
        self.assertEqual(http.call_count, 1)
        self.assertFalse(study["error"])
        reference = study["source_snapshot"]
        loaded = snapshots.load_ctgov_snapshot(reference, expected_nct=NCT, as_of=CUTOFF, data_root=self.root)
        self.assertEqual(loaded["raw_bytes"], BODY)
        self.assertEqual(loaded["record"], RECORD)
        self.assertEqual(reference["sha256"], hashlib.sha256(BODY).hexdigest())
        self.assertEqual(study["source_sha256"], reference["sha256"])
        self.assertEqual(reference["byte_length"], len(BODY))
        self.assertEqual((self.root/reference["relative_path"]).read_bytes(), BODY)
        self.assertFalse(reference["historical_snapshot"])
        self.assertEqual(reference["capture_kind"], "current_http_response")
        self.assertIsNotNone(datetime.fromisoformat(reference["captured_at"]).tzinfo)
        self.assertEqual(reference["registry_version"], VERSION)
        self.assertEqual(reference["requested_as_of"], CUTOFF)
        self.assertFalse(loaded["verified"]["historical_availability_established"])
        self.assertEqual({k:v for k,v in study.items() if k not in {"source_sha256","source_snapshot"}},
                         clinic._parse(RECORD, NCT, CUTOFF))

    def test_atomic_same_bytes_are_immutable_under_concurrent_writers(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            references = list(executor.map(lambda _: self.save(), range(8)))
        self.assertEqual({r["sha256"] for r in references}, {hashlib.sha256(BODY).hexdigest()})
        folder=self.root/snapshots.PREFIX
        self.assertEqual([p.name for p in folder.iterdir()], [references[0]["sha256"]+".json"])
        self.assertEqual(snapshots.load_ctgov_snapshot(references[0], data_root=self.root)["raw_bytes"], BODY)

    def test_tampered_bytes_rejected_and_never_repaired_by_overwrite(self):
        reference=self.save()
        path=self.root/reference["relative_path"]
        changed=bytearray(BODY)
        changed[-1] ^= 1
        path.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            snapshots.load_ctgov_snapshot(reference, data_root=self.root)
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(path.read_bytes(), bytes(changed))

    def test_path_url_nct_hash_size_and_version_tampering_are_rejected(self):
        reference=self.save()
        cases = [
            {"relative_path":"../../outside.json"},
            {"relative_path":str(self.root/reference["relative_path"])},
            {"source_url":"https://example.invalid/?operator_secret=never"},
            {"nct":"NCT99999999","source_url":"https://clinicaltrials.gov/api/v2/studies/NCT99999999"},
            {"sha256":"0"*64},
            {"byte_length":len(BODY)+1},
            {"byte_length":True},
            {"registry_version":"1900-01-01"},
            {"historical_snapshot":True},
            {"captured_at":"2026-12-04"},
            {"unexpected_field":"not accepted"},
        ]
        for change in cases:
            with self.subTest(change=change):
                altered={**deepcopy(reference),**change}
                with self.assertRaises(ValueError):
                    snapshots.load_ctgov_snapshot(altered, data_root=self.root)
        with self.assertRaisesRegex(ValueError,"different requested NCT"):
            snapshots.load_ctgov_snapshot(reference, expected_nct="NCT99999999", data_root=self.root)
        with self.assertRaisesRegex(ValueError,"cutoff binding"):
            snapshots.load_ctgov_snapshot(reference, as_of="2026-12-03", data_root=self.root)

    def test_symlink_blob_and_directory_are_rejected(self):
        reference=self.save()
        path=self.root/reference["relative_path"]
        outside=Path(self.temporary.name)/"outside.json"
        outside.write_bytes(BODY)
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaises(ValueError):
            snapshots.load_ctgov_snapshot(reference, data_root=self.root)
        with self.assertRaises(ValueError):
            self.save()
        root2=Path(self.temporary.name)/"linked-data"
        root2.mkdir()
        (root2/"source-index").symlink_to(self.root/"source-index",target_is_directory=True)
        with self.assertRaises(ValueError):
            snapshots.load_ctgov_snapshot(reference, data_root=root2)
        with self.assertRaises(ValueError):
            self.save(data_root=root2)
        self.assertEqual(outside.read_bytes(),BODY)

    def test_invalid_or_future_source_cannot_create_a_blob(self):
        for body, options in [
            (b"{}",{}), (BODY,{"nct":"NCT99999999"}),
            (BODY,{"registry_version":"1900-01-01"}),
            (BODY,{"as_of":"1900-01-01"}),
            (b" "*(snapshots.MAX_BYTES+1),{}),
        ]:
            with self.subTest(options=options,length=len(body)):
                with self.assertRaises(ValueError):
                    self.save(body,**options)
        self.assertFalse(self.root.exists())

    def test_failed_write_leaves_no_reference_or_partial_published_blob(self):
        with patch.object(snapshots.os,"write",side_effect=OSError("simulated disk failure")):
            with self.assertRaises(ValueError):
                self.save()
        self.assertEqual(list((self.root/snapshots.PREFIX).iterdir()),[])

    def test_missing_blob_does_not_trigger_network_or_reconstruction(self):
        reference=self.save()
        (self.root/reference["relative_path"]).unlink()
        with patch("socket.socket.connect",side_effect=AssertionError("network forbidden")):
            with self.assertRaisesRegex(ValueError,"absent"):
                snapshots.load_ctgov_snapshot(reference,data_root=self.root)
        self.assertFalse((self.root/reference["relative_path"]).exists())

    def test_fetch_lru_is_scoped_to_data_root(self):
        first=self.root/"first"
        second=self.root/"second"
        with patch.object(clinic.urllib.request,"urlopen",side_effect=lambda *a,**k:io.BytesIO(BODY)) as http:
            with patch.object(store,"DATA",first):
                a=clinic.fetch(NCT,CUTOFF,version_hint="same-version")
                repeated=clinic.fetch(NCT,CUTOFF,version_hint="same-version")
            with patch.object(store,"DATA",second):
                b=clinic.fetch(NCT,CUTOFF,version_hint="same-version")
        self.assertEqual(http.call_count,2)
        self.assertEqual(a,repeated)
        for root,study in [(first,a),(second,b)]:
            self.assertFalse(study["error"])
            loaded=snapshots.load_ctgov_snapshot(study["source_snapshot"],data_root=root)
            self.assertEqual(loaded["raw_bytes"],BODY)
        self.assertEqual(a["source_snapshot"]["sha256"],b["source_snapshot"]["sha256"])

    def test_current_capture_of_old_version_is_not_a_historical_snapshot(self):
        reference=self.save(as_of=VERSION)
        self.assertEqual(reference["requested_as_of"],VERSION)
        self.assertEqual(reference["registry_version"],VERSION)
        self.assertFalse(reference["historical_snapshot"])
        self.assertEqual(reference["capture_kind"],"current_http_response")
        loaded=snapshots.load_ctgov_snapshot(reference,as_of=VERSION,data_root=self.root)
        self.assertFalse(loaded["verified"]["historical_availability_established"])

    def test_future_version_fetch_remains_unavailable_and_has_no_raw_reference(self):
        with patch.object(store,"DATA",self.root):
            with patch.object(clinic.urllib.request,"urlopen",side_effect=lambda *a,**k:io.BytesIO(BODY)):
                study=clinic.fetch(NCT,"1900-01-01",version_hint="past-cutoff")
        self.assertTrue(study["error"])
        self.assertNotIn("source_snapshot",study)
        self.assertFalse(self.root.exists())


if __name__=="__main__":
    unittest.main()
