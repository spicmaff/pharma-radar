import json
import unittest
from copy import deepcopy
from clinical_review12 import assess

N='NCT04700124'
def sample(**changes):
    analysis=dict(groupIds=['g1','g2'],paramType='Cox Proportional Hazard',paramValue='0.53',ciPctValue='95',
                  ciLowerLimit='0.41',ciUpperLimit='0.70',ciNumSides='TWO_SIDED',pValue='<0.0001',p_sides='one')
    analysis.update(changes)
    return dict(clinical=[dict(nct=N,role='EXPERIMENTAL',metrics={'randomized':True},conditions=['example'],
        primary=[dict(title='EFS',reporting='POSTED',groups={'g1':'A + B','g2':'C'},analyses=[analysis])],
        safety=dict(groups=[dict(title='A + B',seriousNumAffected=0,seriousNumAtRisk=9),
                            dict(title='C',seriousNumAffected=4,seriousNumAtRisk=3)]))])


class Checks(unittest.TestCase):
    def test_scope(self):
        a=sample()
        original=deepcopy(a)
        b=assess(a)
        self.assertEqual(a,original)
        self.assertFalse(b['product_inference'])
        self.assertEqual(b['descriptive_count'],1)
        self.assertEqual(b['contrasts'][0]['ci']['low'],.41)
        self.assertEqual(b['contrasts'][0]['p'],'<0.0001')
        self.assertIn('комбинированная',' '.join(b['issues']))
        self.assertIn('одностороннее',' '.join(b['issues']))
        self.assertEqual(len(b['safety']),1)
        self.assertEqual(b['safety'][0]['affected'],0)
        json.dumps(b,allow_nan=False)
    def test_reject(self):
        for d in ({'ciLowerLimit':'0'}, {'ciPctValue':None},{'ciNumSides':'ONE_SIDED'},
                  {'ciUpperLimit':'0.1'},{'paramValue':'NaN'},{'ciUpperLimit':'Inf'}):
            self.assertEqual(assess(sample(**d))['descriptive_count'],0)
        for g in [['g1'],['g1','g1'],['g1','x'],['g1','g2','g3']]:
            self.assertFalse(assess(sample(groupIds=g))['contrasts'])
    def test_missing(self):
        self.assertFalse(assess({})['contrasts'])
        a=sample()
        a['clinical'][0]['primary'][0]['reporting']='NOT_POSTED'
        self.assertFalse(assess(a)['contrasts'])
    def test_roles_and_duplicates(self):
        a=sample(pValue='0.91')
        a['clinical'][0]['role']='ACTIVE_COMPARATOR'
        a['clinical']*=2
        b=assess(a)
        self.assertEqual(len(b['contrasts']),1)
        self.assertIn('контролю',' '.join(b['issues']))
        self.assertIn('Равенство',' '.join(b['issues']))
    def test_separation(self):
        a=sample(pValue='0')
        a['clinical'][0]['primary'].append(dict(a['clinical'][0]['primary'][0],title='OS'))
        b=assess(a)
        self.assertEqual([r['outcome'] for r in b['contrasts']],['EFS','OS'])
        self.assertIsNone(b['contrasts'][0]['p'])
        self.assertIn('множественность',' '.join(b['issues']))

if __name__=='__main__':
    unittest.main()
