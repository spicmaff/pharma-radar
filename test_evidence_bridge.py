"""Isolated synthetic event streams only. No stored users, network or production data."""
import datetime as dt
import json
import hashlib
import sqlite3
import unittest
import evidence_bridge as b

class PairTests(unittest.TestCase):
    def setUp(self):
        c=self.c=sqlite3.connect(':memory:')
        c.row_factory=sqlite3.Row
        self.addCleanup(c.close)
        c.executescript("""
        CREATE TABLE asset(id TEXT,revision INTEGER);
        CREATE TABLE observation(id TEXT,asset TEXT,hash TEXT,captured TEXT);
        CREATE TABLE snapshot(hash TEXT,body BLOB);
        CREATE TABLE knowledge_source_state(observation TEXT,status TEXT,at TEXT);
        CREATE TABLE expert_request(id TEXT,rev INTEGER,status TEXT,asset_id TEXT,assignee TEXT,role TEXT,data TEXT);
        CREATE TABLE expert_event(request_id TEXT, rev INTEGER,at TEXT,actor_type TEXT,actor_id TEXT,action TEXT,data TEXT);
        INSERT INTO asset VALUES('mock',4);
        """)
        self.t=dt.datetime.now(dt.timezone.utc)-dt.timedelta(hours=2)
        self.today=self.t.date().isoformat()
        self.end=(self.t.date()+dt.timedelta(days=3)).isoformat()
        body=b'controlled synthetic evidence'
        self.sha=hashlib.sha256(body).hexdigest()
        c.execute("INSERT INTO snapshot VALUES(?,?)",(self.sha,body))
        self.captured=(self.t-dt.timedelta(days=1)).isoformat()
        c.execute("INSERT INTO observation VALUES('x','mock',?,?)",(self.sha,self.captured))
        self.source={'id':'x','hash':self.sha,'integrity':'verified','captured_at':self.captured,'access':'private'}
        self.s=dict(asset_id='mock',indication='i',route='license_import',territory='RU',company='example',company_version='one',site='factory',population='pop',horizon='24m')
        self.body=dict(scope=self.s,domain='rights',source_id='x',locator='section 7',as_of=self.today,revisit_on=self.end)
        self.seq=0
    def add(self,name,vote='support',*,domain='rights',wrong_ref=False,plain=False,late=False,expired=False,locator='section 7'):
        self.seq+=1
        rid=f'assignment-{self.seq}'
        fields=b.prepare(self.c,dict(self.body,domain=domain,locator=locator))
        if expired:
            fields=b.template(self.s,domain,4,self.source,locator,self.captured[:10],self.today)
        sc={k:fields.pop(k) for k in ('asset_id','indication','territory','dossier_revision','as_of','source_ref','decision_ref')}
        stamp=lambda m:(self.t+dt.timedelta(minutes=m)).isoformat()
        start=dict(fields,scope=sc,id=rid,revision=1,assignee=name,created_at=stamp(0),updated_at=stamp(0),latest_response=None,status='open',due_at=stamp(1 if late else 50))
        response=dict(reviewer=name,role=fields['role'],reviewed_request_revision=1,reviewed_dossier_revision=4,
                      statement=('' if plain else b.PREFIX.get(vote,''))+'Synthetic rationale',
                      position=vote,evidence_refs=['other' if wrong_ref else sc['source_ref']],at=stamp(10))
        record=dict(start,revision=3,latest_response=response,updated_at=stamp(20),status='accepted')
        self.c.execute('INSERT INTO expert_request VALUES(?,?,?,?,?,?,?)',(rid,3,'accepted','mock',name,fields['role'],json.dumps(record)))
        for rev,actor,who,action,data in [(1,'operator','operator','create',{'snapshot':start}),(2,'reviewer',name,'respond',response),(3,'operator','operator','accept',{'reason':'reviewed','preceding_status':'responded'})]:
            self.c.execute('INSERT INTO expert_event VALUES(?,?,?,?,?,?,?)',(rid,rev,stamp((rev-1)*10),actor,who,action,json.dumps(data)))
    def records(self,**overrides):
        return b.project(self.c,[self.source],dict(self.s,**overrides))
    def test_two_independent_explicit_accepted(self):
        self.add('first');self.assertEqual(self.records(),[])
        self.add('FIRST');self.assertEqual(self.records(),[])
        self.add('second');r,=self.records()
        self.assertTrue(r['value']);self.assertEqual(r['reviewer_role'],'legal_reviewer')
        self.assertNotEqual(r['reviewer'].casefold(),r['verifier'].casefold())
        self.assertEqual(r['status'],'accepted')
    def test_wrong_or_missing_scope(self):
        self.add('one');self.add('two')
        for k in self.s:
            self.assertEqual(self.records(**{k:'unspecified'}),[])
            self.assertEqual(self.records(**{k:'other'}),[])
        self.c.execute('UPDATE asset SET revision=5')
        self.assertEqual(self.records(),[])
    def test_different_locator(self):
        self.add('one');self.add('two',locator='section 8')
        self.assertEqual(self.records(),[])
    def test_tampered_source_and_missing_events(self):
        self.add('one');self.add('two')
        self.c.execute("UPDATE snapshot SET body=X'00'")
        self.assertEqual(self.records(),[])
        self.c.execute('UPDATE snapshot SET body=?',(b'controlled synthetic evidence',))
        self.assertTrue(self.records())
        self.c.execute("DELETE FROM expert_event WHERE rev=2")
        self.assertEqual(self.records(),[])
    def test_expired_or_late(self):
        self.add('one');self.add('two',late=True);self.add('three',expired=True)
        self.assertEqual(self.records(),[])
    def test_disputed_even_with_majority(self):
        self.add('one');self.add('two');self.add('third','challenge',locator='section 8')
        self.assertTrue(self.records())
        self.assertTrue(all(r['status']=='disputed' for r in self.records()))
    def test_two_negative(self):
        self.add('one','challenge');self.add('two','challenge')
        self.assertIs(self.records()[0]['value'],False)
    def test_no_ordinary_comments(self):
        self.add('one',plain=True);self.add('two',plain=True);self.add('three',wrong_ref=True)
        self.assertEqual(self.records(),[])
    def test_dissent_or_insufficiency_blocks_approval(self):
        self.add('one');self.add('two');self.add('third','insufficient')
        self.assertEqual(self.records()[0]['status'],'disputed')
    def test_all_six_domains(self):
        for d in b.ROLE:
            self.add('one',domain=d);self.add('two',domain=d)
        self.assertEqual({r['domain'] for r in self.records()},set(b.ROLE))
    def test_withdrawn_source_or_changed_manifest(self):
        self.add('one');self.add('two')
        self.assertEqual(b.project(self.c,[dict(self.source,integrity='unavailable')],self.s),[])
        self.c.execute("INSERT INTO knowledge_source_state VALUES('x','withdrawn','2025')")
        self.assertEqual(self.records(),[])
    def test_missing_tables(self):
        self.c.execute('DROP TABLE expert_request')
        self.assertEqual(self.records(),[])
    def test_kernel_integration_if_available(self):
        try:import run_evidence as ev
        except ModuleNotFoundError:
            self.skipTest('Requires the application kernel')
        self.add('one');self.add('two')
        packet=dict(asset_id='mock',access='private',source_mode='stored_dossier',sources=[self.source],records=self.records(),knowledge=[])
        ev.validate_packet(packet,self.s,None)
        self.assertEqual(ev.evaluate('rights',ev.domain_input('rights',self.s,packet))['state'],'supported')
        self.add('third','challenge')
        packet['records']=self.records()
        self.assertEqual(ev.evaluate('rights',ev.domain_input('rights',self.s,packet))['state'],'disputed')

if __name__=='__main__':unittest.main()
