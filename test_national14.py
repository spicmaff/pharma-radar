import unittest
from unittest.mock import patch
from io import BytesIO
import national14 as n

HEADER = 'Date of disclosure of the study information'
ROW = """<tr bgcolor="#FFFFFF"><td><img /></td><td>UMIN000063859<hr />2026/12/04</td>
<td>Physicians&#39; Perceptions &amp; Practices</td><td>Schizophrenia</td>
<td><hr />Preinitiation</td>
<td><span><a href="./ctr_view.cgi?recptno=R000073086">Detail</a></span><hr />
<a href="./ctr_his_list.cgi?recptno=R000073086">History</a></td></tr>"""


class Registry(unittest.TestCase):
    def setUp(self):
        n._latest.cache_clear()
        self.addCleanup(n._latest.cache_clear)

    def test_live_shape(self):
        earlier = ROW.replace('63859', '63858').replace('/04', '/03')
        with patch.object(n, 'urlopen', return_value=BytesIO((HEADER + ROW*2 + earlier).encode())) as get:
            result = n.fetch('2026-12-04', '2026-12-04')
            self.assertEqual(result['status'], 'partial')
            self.assertEqual(len(result['records']), 1)
            row = result['records'][0]
            self.assertEqual(row['title'], "Physicians' Perceptions & Practices")
            self.assertTrue(row['url'].endswith('/ctr_view.cgi?recptno=R000073086'))
            self.assertEqual(row['recruitment_status'], 'Preinitiation')
            self.assertIsNone(row['intervention_type'])
            self.assertEqual(n.fetch('2025-01-01', '2025-02-01')['status'], 'unavailable')
            self.assertEqual(get.call_count, 1)

    def test_invalid(self):
        for bad in [ROW, HEADER + ROW.replace('/04','/33'), HEADER + ROW.replace('./ctr_view', 'https://example.org/ctr_view')]:
            with self.assertRaises(ValueError):
                n._parse(bad)
        with self.assertRaises(ValueError):
            n.fetch('2026-12-04', '2026-11-01')

    def test_timeout(self):
        with patch.object(n, 'urlopen', side_effect=TimeoutError):
            out = n.fetch('2026-12-04','2026-12-04')
            self.assertEqual((out['status'], out['records']), ('unavailable', []))
