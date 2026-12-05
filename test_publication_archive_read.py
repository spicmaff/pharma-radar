import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import publication_evidence_runtime as pub
from test_publication_evidence_runtime import xml, compiled


class ArchiveReadTest(unittest.TestCase):
    def test_original_batch_cannot_contribute_unselected_documents(self):
        first, second = '900000001', '900000002'
        import xml.etree.ElementTree as ET
        tree = ET.fromstring(xml(first))
        tree.append(ET.fromstring(xml(second))[0])
        envelope = pub.snapshot(ET.tostring(tree), [first, second])
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'RADAR_PLAN': directory}):
            folder = Path(directory) / 'public-pubmed'
            folder.mkdir()
            digest = envelope['sha256']
            (folder / 'index.json').write_text(json.dumps({'pmids': {first:[digest], second:[digest]},'registrations':{'NCT12345678':[first]}}))
            (folder / (digest + '.json')).write_text(json.dumps(envelope))
            saved = pub._archived_publication([first], None, set())
            self.assertEqual(saved['read_pmids'], [first])
            parsed = pub.extract_publications([saved], compiled())
            self.assertEqual([a['pmid'] for a in parsed['accepted']], [first])
            self.assertIsNone(pub._archived_publication([], 'NCT12345678', set()))
            self.assertIsNone(pub._archived_publication([first], None, {first}))
            damaged = dict(envelope, sha256='a'*64)
            (folder / (digest + '.json')).write_text(json.dumps(damaged))
            self.assertIsNone(pub._archived_publication([first], None, set()))
            with self.assertRaises(ValueError):
                pub._load(dict(envelope, read_pmids=['999999']))
