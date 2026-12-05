from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import native_registry_witness as witness
from pharma_orchestra.state import StateStore
from source_snapshot_store import save_ctgov_snapshot


class NativeRegistryWitness(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path = Path(self.root.name)
        self.nct = "NCT01234567"
        self.cutoff = "2020-12-31"
        self.record = {"protocolSection": {
            "identificationModule": {"nctId": self.nct},
            "statusModule": {"resultsFirstPostDateStruct": {"type": "ACTUAL", "date": "2019-06-01"},
                             "lastUpdatePostDateStruct": {"type": "ACTUAL", "date": "2020-08-15"}},
            "outcomesModule": {"primaryOutcomes": [{"measure": "Primary outcome", "timeFrame": "12 weeks"}]}},
            "resultsSection": {"outcomeMeasuresModule": {"outcomeMeasures": [
                {"type": "PRIMARY", "reportingStatus": "POSTED", "title": "Primary outcome", "timeFrame": "12 weeks"}]}}}
        self.semantic = {"retrieval": {"identifiers": [self.nct], "end": self.cutoff}}
        self.raw = json.dumps(self.record).encode()
        ref = save_ctgov_snapshot(self.raw, nct=self.nct, registry_version="2020-08-15",
                                  as_of=self.cutoff, data_root=self.path)
        self.snapshots = {"src_frozen": {"nct": self.nct, "primary_http_bytes_verified": True, "source_reference": ref}}
        self.manifest = {"src_frozen": {"nct": self.nct, "primary_http_bytes_verified": True,
                                         "source_sha256": hashlib.sha256(self.raw).hexdigest()}}

    def test_two_fields_replay_from_original_bytes_and_reject_changed_value(self):
        p, b = witness.prepare(self.snapshots, self.semantic, ["endpoint", "timeframe", "estimand"], self.path)
        db = StateStore(self.path / "audit")
        self.assertEqual(db.artifact(b), p["artifact"])
        self.assertEqual(set(p["fields"]), {"endpoint", "timeframe"})
        witness.verify(p, self.manifest, self.semantic, db)
        p["fields"]["timeframe"]["value"] = "6 weeks"
        with self.assertRaises(ValueError):
            witness.verify(p, self.manifest, self.semantic, db)

    def test_requires_registration_raw_bytes_posting_and_single_primary(self):
        self.assertEqual(witness.prepare(self.snapshots, {"retrieval":{"identifiers":[]}}, ["endpoint"], self.path), (None,None))
        self.snapshots["src_frozen"]["primary_http_bytes_verified"] = False
        self.assertEqual(witness.prepare(self.snapshots, self.semantic, ["timeframe"], self.path), (None,None))
        self.assertEqual(witness.outcome_fields(self.record,"2018-01-01"), {})
        results = self.record["resultsSection"]["outcomeMeasuresModule"]["outcomeMeasures"]
        results[0]["timeFrame"] = "52 weeks"
        self.assertEqual(set(witness.outcome_fields(self.record,self.cutoff)), {"endpoint"})
        results.append(deepcopy(results[0]))
        self.assertEqual(witness.outcome_fields(self.record,self.cutoff), {})
