import json
import unittest
from bench12 import evaluate


def sample(i=1,**changes):
    r=dict(id=str(i),source='https://example.org/input/'+str(i),decision_source='https://example.org/decision/'+str(i),
           prediction_ref='archive:forecast-'+str(i),evidence_at='2020-02-01',cutoff='2020-02-02',
           predicted_at='2020-02-02',decision_at='2020-02-03',system=1,human=1)
    return {**r,**changes}


class Bench12Test(unittest.TestCase):
    def test_agreement(self):
        q=evaluate([sample(),sample(2,human=0),sample(3,system=None)])
        self.assertEqual((q['total'],q['eligible'],q['scored'],q['matched'],q['abstained']),(3,3,2,1,1))
        self.assertEqual(q['coverage'],2/3)
        self.assertEqual(q['agreement'],.5)
        self.assertEqual(q['matrix']['0']['1'],1)
        self.assertAlmostEqual(q['ci95'][0],.0945312,6)
        self.assertEqual(json.loads(json.dumps(q,allow_nan=False)),q)

    def test_no_pairs(self):
        for rows in ([],[sample(system=None)],[{'id':'documented_opinion'}]):
            q=evaluate(rows)
            self.assertIsNone(q['agreement'])
            self.assertEqual(q['ci95'],[None,None])
            self.assertIsNone(q['calibration'])
        self.assertEqual(evaluate([sample(system=None)])['coverage'],0)
        self.assertIsNone(evaluate([])['coverage'])

    def test_leakage(self):
        for problem in (dict(evidence_at='2020-02-03'),dict(predicted_at='2020-02-03'),
                        dict(cutoff='2020-02-04'),dict(predicted_at='2020-02-02T12:00:00'),
                        dict(evidence_at='bad'),dict(prediction_ref=''),dict(human=True),
                        dict(source='https://www.example.org/decision/1?foo=2#section')):
            with self.subTest(problem=problem):
                self.assertEqual(evaluate([sample(**problem)])['excluded'],1)
        q=evaluate([sample(),sample(2,source=sample()['decision_source'])])
        self.assertEqual(q['exclusions'],{'cross_row_overlap':1})

    def test_offset_ordering(self):
        r=sample(cutoff='2020-02-02T08:00:00Z',predicted_at='2020-02-02T11:01:00+03:00',decision_at='2020-02-02T08:02:00Z')
        self.assertEqual(evaluate([r])['matched'],1)
        r['decision_at']='2020-02-02T08:01:00Z'
        self.assertEqual(evaluate([r])['excluded'],1)

    def test_duplicates_missing_record(self):
        q=evaluate([sample(),sample(system=0),sample(2,system=None)])
        self.assertEqual(q['exclusions'],{'duplicate_id':2})
        r=sample();del r['system']
        self.assertEqual(evaluate([r])['excluded'],1)

    def test_probability(self):
        q=evaluate([sample(probability=.8),sample(2,human=-1,system=-1,probability=.2),sample(3,probability=80)])
        self.assertAlmostEqual(q['calibration']['brier'],.04)
        self.assertEqual(q['calibration']['invalid'],1)
        self.assertAlmostEqual(q['calibration']['ece'],.2)
        self.assertIsNone(evaluate([sample(human='hold',system='review',probability=.9)])['calibration'])
        with self.assertRaises(ValueError):evaluate([sample(human=0,system=-1)])
