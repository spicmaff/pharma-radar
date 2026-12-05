import unittest,sqlite3,json,hashlib
from unittest.mock import patch
import query_scan as qs

class TestScan(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.addCleanup(self.c.close)
        self.c.row_factory=sqlite3.Row
        self.c.executescript("""
        CREATE TABLE study(asset,nct,snapshot_id);
        CREATE TABLE observation(id,asset,hash,captured,source,url);
        CREATE TABLE snapshot(hash,body);
        CREATE TABLE asset(id,name);
        CREATE TABLE knowledge_source_state(observation,status,at);
        INSERT INTO asset VALUES ('a','Example');
        """)
    def add(self,loc=('Japan','China'),name='CAR-T cells',events=None,source='ClinicalTrials.gov'):
        events={'lastUpdatePostDateStruct':{'date':'2023-12-03'}} if events is None else events
        data={'protocolSection':{'identificationModule':{'nctId':'NCT00000001','briefTitle':'Study'},'statusModule':events,'contactsLocationsModule':{'locations':[{'country':n} for n in loc]},'armsInterventionsModule':{'interventions':[{'name':name,'type':'BIOLOGICAL'}]}}}
        body=json.dumps(data).encode()
        digest=hashlib.sha256(body).hexdigest()
        self.c.execute("INSERT INTO study VALUES('a','NCT00000001',1)")
        self.c.execute("INSERT INTO snapshot VALUES (?,?)",(digest,body))
        self.c.execute("INSERT INTO observation VALUES (1,'a',?,'2024-01-03',?,'https://clinicaltrials.gov/study/NCT00000001')",(digest,source))
        return digest
    def run_scan(self,**kw):
        return qs.scan(self.c,**dict(dict(start='2023-12-01',end='2023-12-03',countries=[],kinds=[]),**kw))
    def test_cell(self):
        self.add()
        d=self.run_scan()
        self.assertEqual(len(d['items']),1)
        self.assertEqual(d['items'][0]['countries'],['JP','CN'])
        self.assertEqual(d['items'][0]['kind'],'cell')
        self.assertEqual(d['items'][0]['geo_role'],'study_site')
        self.assertFalse(self.run_scan(kinds=['molecule'])['items'])
        self.assertFalse(self.run_scan(countries=['US'])['items'])
    def test_dates(self):
        self.add(name='lecanemab',events={k+'DateStruct':{'date':d} for k,d in [('studyFirstPost','2023-12-01'),('lastUpdatePost','2023-12-03'),('resultsFirstPost','2023-12-03')]})
        d=self.run_scan(text='леканемаб')
        self.assertEqual([x['event'] for x in d['items']],['trial_results','trial_update','trial_first'])
        self.assertFalse(self.run_scan(text='unrelated')['items'])
        self.assertFalse(self.run_scan(start='2024-01-03',end='2024-01-03')['items'])
    def test_unknown(self):
        self.add(name='ABC-121')
        d=self.run_scan()
        self.assertFalse(d['items'])
        self.assertEqual(len(d['unknown']),1)
    def test_no_dates(self):
        self.add(events={'lastUpdatePostDateStruct':{'date':'2023-12-01','type':'ESTIMATED'},'resultsFirstPostDateStruct':{'date':'2025-01-01'}})
        self.assertEqual(self.run_scan()['counts']['undated'],1)
    def test_no_geo(self):
        self.add(loc=())
        self.assertEqual(self.run_scan()['counts']['no_geography'],1)
    def test_bad_source(self):
        self.add(source='unverified')
        self.assertFalse(self.run_scan()['items'])
    def test_invalidated(self):
        self.add()
        self.c.execute("INSERT INTO knowledge_source_state VALUES(1,'superseded','2024-03-01')")
        self.assertEqual(self.run_scan()['counts']['excluded'],1)
        self.c.execute("DELETE FROM knowledge_source_state")
        self.c.execute("UPDATE snapshot SET body=x'01'")
        self.assertEqual(self.run_scan()['counts']['excluded'],1)
    def test_regulator(self):
        h=self.add(source='FDA')
        self.assertEqual(self.run_scan()['counts']['undated'],1)
        with patch.dict(qs.PINS,{h:('FDA','US','a','2023-12-02','https://example.org','action_date'),'x':None,'y':None},clear=True):
            self.assertEqual(self.run_scan()['counts']['excluded'],1)
            self.c.execute("UPDATE observation SET url='https://example.org'")
            row=self.run_scan()['items'][0]
            self.assertEqual((row['date'],row['countries'],row['geo_role']),('2023-12-02',['US'],'regulator'))
    def test_invalid_input(self):
        for p in (dict(start='2023-00-01'),dict(end='2022-12-02'),dict(kinds=['other']),dict(countries=['ZZ'])):
            with self.assertRaises(ValueError):self.run_scan(**p)
if __name__=='__main__':unittest.main()
