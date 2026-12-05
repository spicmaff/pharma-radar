import unittest
from unittest.mock import patch

import cn14


def item(title, day='2026-11-01', href='2026-11/01/c_123.htm'):
    return f'<h3 class="list-tit"><a href="{href}">{title}</a></h3><p class="list-date">{day}</p>'


class NMPA(unittest.TestCase):
    @patch('cn14._read', side_effect=OSError)
    def test_archive(self, read):
        result = cn14.fetch('2024-01-09', '2024-01-09')
        self.assertEqual(result['status'], 'partial')
        self.assertTrue(any('Дата публикации' in n for n in result['notes']))
        row = next(r for r in result['records'] if 'Lecanemab' in r['title'])
        self.assertEqual(row['url'], 'https://english.nmpa.gov.cn/2024-01/09/c_986552.htm')
        self.assertEqual((row['date'], row['event'], row['country']), ('2024-01-09', 'registration', 'CN'))
        self.assertEqual(cn14.fetch('2026-09-01', '2026-10-01')['status'], 'unavailable')

    @patch('cn14._read')
    def test_live(self, read):
        title = 'Foo &amp; Bar Approved with Conditions for Marketing by China NMPA'
        read.side_effect = [item(title) + item('Other Approved for Marketing', href='https://example.org/c_777.htm'),
                            item(title) + item('Policy interpretation', '2026-10-31')]
        result = cn14.fetch('2026-11-01', '2026-11-01')
        self.assertEqual(len(result['records']), 1)
        self.assertEqual(result['records'][0]['title'], 'Foo & Bar (условное одобрение)')
        self.assertEqual(read.call_count, 2)

    @patch('cn14._read', return_value='<html></html>')
    def test_no_unverified_empty_success(self, read):
        self.assertEqual(cn14.fetch('2026-01-01', '2026-12-01')['status'], 'unavailable')

    @patch('cn14._read')
    def test_dates(self, read):
        for start in ('2026-02-30', '20261202', '2026-12-02'):
            with self.assertRaises(ValueError):
                cn14.fetch(start, '2026-12-01')
        read.assert_not_called()
