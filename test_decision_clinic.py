import unittest
from unittest.mock import patch
import decision_clinic as dc

N='NCT04700124'
DATE='2026-12-04'


def fixture():
    return {'protocolSection':{
        'identificationModule':{'nctId':N},
        'statusModule':{'lastUpdatePostDateStruct':{'date':DATE},'resultsFirstPostDateStruct':{'date':DATE}},
        'designModule':{'designInfo':{'allocation':'RANDOMIZED','interventionModel':'PARALLEL'},'enrollmentInfo':{'count':36}},
        'armsInterventionsModule':{'armGroups':[{'label':'A','type':'EXPERIMENTAL','interventionNames':['Drug: A','Drug: B']},{'label':'B','type':'ACTIVE_COMPARATOR'}],
          'interventions':[{'name':'Agent A (AA)','armGroupLabels':['A']},{'name':'Comparator','armGroupLabels':['B']},{'name':'Support','armGroupLabels':['A','B']}]},
        'outcomesModule':{'primaryOutcomes':[{'measure':'EFS'}]}},
        'resultsSection':{
            'outcomeMeasuresModule':{'outcomeMeasures':[{'title':'EFS','type':'PRIMARY','reportingStatus':'POSTED',
            'classes':[{'categories':[{'measurements':[{'value':'NA'},{'value':'0'}]}]}],
            'analyses':[{'groupIds':['1','2'],'pValue':'<0.0001','paramValue':'0.53','ciPctValue':'95','ciLowerLimit':'0.41','ciUpperLimit':'0.70','pValueComment':'One-sided test'}]},
            {'type':'SECONDARY','reportingStatus':'POSTED'}]},
            'adverseEventsModule':{'eventGroups':[{'title':'A','seriousNumAffected':0,'seriousNumAtRisk':18},{'title':'B','seriousNumAffected':1,'seriousNumAtRisk':0}]}}}


class Tests(unittest.TestCase):
    def test_evidence(self):
        s=dc._parse(fixture(),N,DATE)
        b=dc.summarize(s,'Agent A')
        self.assertEqual(b['roles'],['EXPERIMENTAL'])
        self.assertEqual(b['comparators'],['Comparator'])
        # No outcome group IDs or AE IDs link these tables to the protocol arm.
        self.assertEqual(b['metrics']['nominal_p_lt_005'],0)
        self.assertEqual(b['metrics']['primary_numeric'],0)
        self.assertEqual(b['metrics']['primary_reported'],1)
        self.assertEqual(b['metrics']['safety_groups'],0)
        self.assertTrue(b['metrics']['randomized'])
        self.assertNotIn('0/18',b['text'])
        self.assertNotIn('0.41…0.70',b['text'])
        self.assertIn('одностороннее',dc._analysis(s['primary'][0]['analyses'][0]))
        self.assertIn('компонента',b['review'])
        self.assertEqual(dc.summarize(s,'Comparator')['metrics']['role'],'ACTIVE_COMPARATOR')
        self.assertEqual(dc.summarize(s,'Support')['metrics']['role'],'SHARED')
        self.assertEqual(dc.summarize(s,'Agent')['roles'],[])
    def test_crossover(self):
        s=dc._parse(fixture(),N,DATE)
        s['design']='CROSSOVER'
        s['primary'][0]['analyses'][0]['pValue']='0.91'
        b=dc.summarize(s,'Agent A')
        self.assertIn('Перекрёстный',b['review'])
        self.assertNotIn('компонента',b['review'])
        self.assertIn('недостаточно',b['review'])
        self.assertEqual(b['metrics']['comparative_analyses'],0)
    def test_cutoff(self):
        s=dc._parse(fixture(),N,'2026-12-03')
        self.assertTrue(s['error'])
        self.assertFalse(s['primary'] or s['arms'] or s['safety'])
        f=fixture()
        del f['protocolSection']['statusModule']['resultsFirstPostDateStruct']
        s=dc._parse(f,N,DATE)
        self.assertFalse(s['primary'] or s['safety'])
    def test_stats(self):
        for val,expected in [('0',None),('>1',None),('<0.05',True),('0.05',False),('≤0.05',None),('>0.001',None),('>0.1',False),('.02',True),('NA',None),('0.51',False)]:
            self.assertIs(dc._p(val),expected)
    def test_guard(self):
        with patch.object(dc.urllib.request,'urlopen',side_effect=TimeoutError) as m:
            self.assertTrue(dc.fetch('NCT04700124?x=1',DATE)['error'])
            m.assert_not_called()
            self.assertTrue(dc.fetch(N,DATE)['error'])
            m.assert_called_once()
    def test_missing_numbers(self):
        f=fixture()
        o=f['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][0]
        o['classes']=[]
        o['analyses'][0]['groupIds']=['1']
        b=dc.summarize(dc._parse(f,N,DATE),'Agent A')
        self.assertEqual(b['metrics']['primary_numeric'],0)
        self.assertEqual(b['metrics']['comparative_analyses'],0)
        self.assertEqual(b['metrics']['nominal_p_lt_005'],0)

if __name__=='__main__':
    unittest.main()
