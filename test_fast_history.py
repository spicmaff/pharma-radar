"""Offline structural checks for the manually sourced HIV decision timeline."""
from collections import Counter
from datetime import date
import json
from pathlib import Path
import unittest
from urllib.parse import urlsplit


class TestPublicHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=json.loads(Path(__file__).with_name('fast_history.json').read_text(encoding='utf-8'))
        cls.events=cls.data['events']

    def test_dates_and_scope(self):
        dates=[date.fromisoformat(e['date']) for e in self.events]
        self.assertEqual(dates,sorted(dates))
        self.assertEqual([d.year for d in dates],[e['year'] for e in self.events])
        self.assertEqual((self.data['start'],self.data['end']),(1970,2026))
        self.assertLessEqual(max(dates),date.fromisoformat(self.data['as_of']))
        self.assertEqual({d.year//10 for d in dates},{198,199,200,201,202})
        self.assertEqual((dates[0],dates[-1]),(date(1987,3,19),date(2026,4,20)))
        self.assertEqual(len(self.events),len({(e['date'],e['asset'],e['region']) for e in self.events}))

    def test_preapproval_context(self):
        grouped=set()
        for r in self.data['empty_ranges']:
            self.assertTrue(r['reason'] and r['url'])
            self.assertLessEqual(r['start'],r['end'])
            grouped.update(range(r['start'],r['end']+1))
        self.assertEqual(grouped,set(range(1970,1987)))
        self.assertTrue(grouped.isdisjoint({e['year'] for e in self.events}))

    def test_public_documentation(self):
        urls={s['url'] for s in self.data['sources']}
        self.assertEqual(len(urls),len(self.data['sources']))
        self.assertGreaterEqual(sum('pubmed.ncbi.nlm.nih.gov/' in link for link in urls),3)
        for u in urls:
            parsed=urlsplit(u)
            self.assertEqual(parsed.scheme,'https')
            self.assertTrue(parsed.hostname and parsed.path and not parsed.username)
        for r in self.data['empty_ranges']:
            self.assertIn(r['url'],urls)
        for e in self.events:
            self.assertEqual(e['url'],e['refs'][0])
            self.assertTrue(set(e['refs'])<=urls)
            self.assertTrue(all(e[k] for k in ('title','asset','note','source','region')))
            self.assertIn(e['date_kind'],('decision','announcement'))
            self.assertTrue({'prediction','forecast','score','accuracy'}.isdisjoint(e))

    def test_distinguish_event_types(self):
        counts=Counter(e['type'] for e in self.events)
        self.assertEqual(counts,{'approval':12,'trial':2,'withdrawal':1,'stop':1})
        lookup={e['date']:e for e in self.events}
        self.assertEqual(lookup['2021-12-13']['date_kind'],'announcement')
        self.assertEqual(lookup['2021-12-13']['type'],'stop')
        self.assertEqual(lookup['2023-08-16']['region'],'ЕС')
        self.assertIn('коммерческ',lookup['2023-08-16']['note'])
        self.assertEqual(lookup['2024-06-20']['type'],'trial')
        self.assertEqual(lookup['1994-02-18']['type'],'trial')
        self.assertIn('Idvynso',lookup['2026-04-20']['asset'])


if __name__=='__main__':
    unittest.main()
