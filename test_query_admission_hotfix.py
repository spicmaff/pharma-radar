from datetime import date
from unittest import TestCase
from unittest.mock import patch
import tempfile
from pathlib import Path
import query_engine as q
import query_indications as i

class Admission(TestCase):
    def test_cells(self):
        for text in ('Клеточные терапевтические продукты для терапии рака мочевого пузыря',
                     'Найди клеточные терапевтические препараты для лечения рака мочевого пузыря за последние 3 года'):
            self.assertEqual(q.params(text,date(2026,12,4))['kinds'],['cell'])
            self.assertEqual(i.product_scope(text),'cell')
        self.assertEqual(i.product_kinds('препараты, в том числе клеточные терапевтические продукты'),['molecule','cell'])

    def test_unsupported_class_never_scans_everything(self):
        x=dict(question='Найди данные по новым антибиотикам за последние 5 лет во всех доступных реестрах',id='a'*32)
        with patch.object(q,'model',return_value='-'), patch.object(q,'lookup') as lookup, patch.object(q,'save'), patch.object(q.R,'begin'), patch.object(q.R,'finish'), patch.object(q,'LIMIT'), patch.object(q.store,'db'), patch.object(q.store,'asset_list',return_value=[]):
            q.research(x)
        lookup.assert_not_called()
        self.assertTrue(x.get('clarify'))
        self.assertIn('антибиотик',x['summary'].lower())

    def test_bounds_and_archive(self):
        records=[{'nct':f'NCT{k:08}'} for k in range(2001)]
        self.assertIsNone(q.workload_limit(records[:2000]))
        self.assertTrue(q.workload_limit(records))
        with tempfile.TemporaryDirectory() as tmp, patch.object(q.store,'DATA',Path(tmp)):
            x=dict(id='b'*32,question='Все препараты',items=records,event_ledger=records)
            self.assertTrue(q.block_oversized(x))
            self.assertEqual(x['state'],'error')
            self.assertFalse(x['items'])
            self.assertEqual(x['blocked_scope']['ncts'],2001)
            import json
            raw=json.loads((Path(tmp)/'blocked-questions'/('b'*32+'.json')).read_text())
            self.assertEqual(raw['items'],records)

    def test_unfiltered_long_window(self):
        x=dict(question='Найди новые лекарственные препараты за последние 5 лет',id='a'*32)
        with patch.object(q,'model',return_value='-'), patch.object(q,'lookup') as lookup, patch.object(q,'save'), patch.object(q.R,'begin'), patch.object(q.R,'finish'), patch.object(q,'LIMIT'), patch.object(q.store,'db'), patch.object(q.store,'asset_list',return_value=[]):
            q.research(x)
        lookup.assert_not_called()
        self.assertTrue(x.get('clarify'))
