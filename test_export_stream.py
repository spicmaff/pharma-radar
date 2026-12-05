import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from io import BytesIO

import store
import dossier_export as export
import evidence_chain as chain
import run_stream


class DossierPackages(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        pa=patch.object(store,'DATA',Path(tmp.name));pa.start();self.addCleanup(pa.stop)
        store.init()
        import export_rights
        export_rights.initialize()
        with store.db(True) as c:
            c.execute("INSERT INTO asset(id,name,payload) VALUES('case','case','{}')")
            chain.init(c)
            chain.node(c,'case','ExpertReview','review','=FORMULA()',
                       {'reason':'<b>operator text</b>'},'proposed')

    def test_pinned_zip_csv_html_manifest_expiry_and_repeat(self):
        req={'asset_id':'case','request_id':'create-1'}
        out=export.create(req);self.assertEqual(out,export.create(req))
        z,mime=export.read(out['id'],'zip')
        self.assertEqual(mime,'application/zip')
        self.assertEqual(store.sha(z),out['sha256'])
        with ZipFile(BytesIO(z)) as archive:
            for name,attrs in out['manifest']['members'].items():self.assertEqual(store.sha(archive.read(name)),attrs['sha256'])
            self.assertIn(b"'=FORMULA()",archive.read('knowledge.csv'))
            self.assertIn(b'&lt;b&gt;operator text&lt;/b&gt;',archive.read('dossier.html'))
            self.assertNotIn(b'<b>operator text</b>',archive.read('dossier.html'))
        with store.db(True) as c:
            chain.node(c,'case','ExpertReview','review','later',{},'proposed')
        self.assertEqual(export.read(out['id'],'zip')[0],z)
        dated=export.create({'asset_id':'case','as_of':out['as_of'],'request_id':'historical'})
        self.assertEqual(out['sha256'],dated['sha256'])
        with self.assertRaises(store.Conflict):export.create(dict(req,as_of=out['as_of']))
        with store.db(True) as c:c.execute("UPDATE dossier_export SET expires_at='2000' WHERE id=?",(out['id'],))
        with self.assertRaises(TimeoutError):export.read(out['id'],'html')

    def test_cursor_is_scoped_replays_once_and_does_not_spend(self):
        with store.db(True) as c:
            c.execute('CREATE TABLE rk_run(id TEXT PRIMARY KEY,status TEXT,version INTEGER)')
            c.execute('CREATE TABLE rk_event(seq INTEGER PRIMARY KEY,run_id TEXT,at TEXT,kind TEXT,detail TEXT)')
            for rid in ('a','b'):c.execute("INSERT INTO rk_run VALUES(?,'running',1)",(rid,))
            for seq,rid in enumerate(('a','b','a','a'),1):c.execute("INSERT INTO rk_event VALUES(?,?,?,'task','{}')",(seq,rid,store.now()))
        first=run_stream.page('a',0,1)
        self.assertEqual([x['seq'] for x in first['events']],[1])
        self.assertEqual([x['seq'] for x in run_stream.page('a',1)['events']],[3,4])
        self.assertTrue(run_stream.page('a',2)['reset'])
        self.assertFalse(run_stream.page('a',4)['events'])
        self.assertEqual(run_stream.page('a',1)['version'],1)
        with self.assertRaises(KeyError):run_stream.page('x',1)
        with self.assertRaises(ValueError):run_stream.page('a',-3)
