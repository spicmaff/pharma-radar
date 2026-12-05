from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import decision_eu_registry as eu


def medicine(id_, name, substance, *, human=True):
    return {'category': 'Human' if human else 'Veterinary', 'name_of_medicine': name, 'active_substance': substance,
            'ema_product_number': id_, 'international_non_proprietary_name_common_name': substance,
            'marketing_authorisation_date': '16/12/2014', 'medicine_status': 'Authorised',
            'therapeutic_area_mesh': 'Breast Neoplasms;Ovarian Neoplasms',
            'medicine_url': 'https://www.ema.europa.eu/en/medicines/human/EPAR/' + id_}


class EuropeanCatalogue(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        mock = patch.object(eu.store, 'DATA', self.data)
        mock.start()
        self.addCleanup(mock.stop)
        self.day = datetime.now(timezone.utc).date().isoformat()
        self.payload = {'meta': {'total_records': 3, 'timestamp': self.day + 'T06:00:00Z'},
                        'data': [medicine('one', 'Brand', 'olaparib'), medicine('two', 'Other brand', 'component A;component B'),
                                 medicine('vet', 'Brand', 'olaparib', human=False)]}

    def test_selects_exact_whole_product_and_shares_download(self):
        with patch.object(eu, '_fetch', return_value=eu._parse(self.payload)) as download:
            data = eu.assess(' OLAPARIB ', self.day)
            self.assertEqual(data['metrics']['matches'], 1)
            self.assertEqual(data['metrics']['scanned'], 2)
            self.assertEqual(data['records'][0]['authorisation_date'], '2014-12-16')
            self.assertEqual(data['records'][0]['therapeutic_areas'], ['Breast Neoplasms', 'Ovarian Neoplasms'])
            self.assertEqual(eu.assess('component A', self.day)['status'], 'no_exact_match')
            self.assertEqual(eu.assess('component B + component A', self.day)['metrics']['matches'], 1)
            self.assertEqual(eu.assess('Brand', self.day)['metrics']['matches'], 1)
            download.assert_called_once_with()

    def test_cutoff_no_lookahead_and_source_failure_unknown(self):
        with patch.object(eu, '_fetch', return_value=eu._parse(self.payload)) as download:
            eu.assess('brand', self.day)
            past = eu.assess('brand', '2000-01-01')
            self.assertEqual(past['status'], 'unavailable_as_of')
            self.assertIsNone(past['metrics']['matches'])
            self.assertEqual(download.call_count, 1)
        for file in self.data.rglob('*.gz'):
            file.unlink()
        eu._RETRY_AFTER.clear()
        with patch.object(eu, '_fetch', side_effect=OSError) as download:
            self.assertIsNone(eu.assess('brand', self.day)['metrics']['matches'])
            eu.assess('second product', self.day)
            self.assertEqual(download.call_count, 1)

    def test_historical_snapshot_and_invalid_totals(self):
        self.payload['meta']['timestamp'] = '2019-10-10T18:00:00Z'
        out = eu._parse(self.payload)
        eu._save(self.data/'source-index'/'ema-human-v1', out)
        with patch.object(eu, '_fetch', side_effect=AssertionError):
            data = eu.assess('olaparib', '2019-10-11')
            self.assertEqual(data['metrics']['snapshot'], '2019-10-10')
        self.payload['meta']['total_records'] = 1
        with self.assertRaises(ValueError):
            eu._parse(self.payload)
