"""Read/write only an isolated test database. Two ordinary expertctl identities."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import expert_desk as desk
import screening_audit as audit
import screening_review as review
import store


class BlindRoles(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.path=self.root/'radar.sqlite3'
        self.addCleanup(patch.stopall);patch.object(store,'DATA',self.root).start()
        store.init()
        self.ids=['NCT00000001','NCT00000002']
        with store.db(True) as c:
            audit.init(c);desk.init(c);review.init(c)
            c.execute("INSERT INTO asset(id,name,payload,revision) VALUES('sample','Synthetic','{}',1)")
            frame=[]
            for i,rid in enumerate(self.ids):
                url='https://clinicaltrials.gov/study/'+rid
                raw=store.dump({'protocolSection':{'identificationModule':{'briefTitle':'Archived only'},'designModule':{'phases':['PHASE2']}}}).encode()
                sha=hashlib.sha256(raw).hexdigest()
                obs,_=store.snapshot(c,'sample','ClinicalTrials.gov',url,raw,'application/json',{'locator':rid})
                frame.append({'record_id':rid,'stratum':audit.STRATA[i],'name':'Trial '+rid,'url':url,'source_ref':{'url':url,'hash':sha,'observation_id':obs,'source':'ClinicalTrials.gov'},'disposition':'secret-automatic-disposition'})
        self.frozen=(frame,dict(before='2023-01-01',after='2024-01-01'))
        self.settings=dict(before='2023-01-01',after='2024-01-01',sample_sizes={'selected':1,'rejected':1},rubric='Read archived eligibility independently.',screen_assignee='review-a',adjudicator='review-b')
        self.audit=self.create()
        self.aid=self.audit['id'];self.when=desk.serial(desk.utcnow()+timedelta(days=2))
        with store.db() as c:revision=c.execute("SELECT revision FROM asset WHERE id='sample'").fetchone()[0]
        self.body=dict(id=self.aid,asset_id='sample',dossier_revision=revision,due_at=self.when,revisit_on=self.when[:10])
        self.assignment=review.operator_action('assign',self.body,self.path)
        self.jobs,self.tokens={},{}
        for job in self.assignment['assignments']:
            role=job['role'];out=self.root/(role+'.token');self.jobs[role]=job
            run=subprocess.run([sys.executable,str(Path(desk.__file__).with_name('expertctl.py')),'--db',str(self.path),
              'issue','--reviewer',job['assignee'],'--role','clinical','--request',job['request_id'],'--expires-at',self.when,'--out',str(out)],capture_output=True,check=True,text=True)
            self.tokens[role]=out.read_text().strip()
            self.assertNotIn(self.tokens[role],run.stdout+run.stderr)
            self.assertEqual(out.stat().st_mode & 0o777,0o600)
        self.assertNotEqual(self.tokens['screen'],self.tokens['adjudication'])

    def create(self,**change):
        with patch.object(audit,'freeze_frame',return_value=self.frozen):return audit.dispatch('create',dict(self.settings,**change))

    def work(self,slot,**body):return review.reviewer_action('screen-worklist',body,self.tokens[slot],self.path)

    def record(self,role,rid,decision='relevant',**changes):
        note=dict(request_id=self.jobs[role]['request_id'],record_id=rid,frame_sha256=self.audit['frame_sha256'],decision=decision,
                  rationale='own '+role+' consideration of '+rid,evidence_ref='same public study source',evidence_note='independent observation '+role)
        return review.reviewer_action('screen-label',dict(note,**changes),self.tokens[role],self.path)

    def error(self,code,func,*args,**kw):
        with self.assertRaises(desk.DeskError) as caught:func(*args,**kw)
        self.assertEqual(caught.exception.status,code)

    def status(self):return review.operator_action('status',{'id':self.aid},self.path)

    def transition(self,op,role,rev):
        return desk.operator_action(op,dict(id=self.jobs[role]['request_id'],expected_revision=rev,idempotency_key='test-'+op+'-'+role,reason='test disposition only'),self.path)

    def test_blind_archived_worklists_distinct_holders_boundaries_and_unknowns(self):
        with store.db() as c:
            digests={s[0] for s in c.execute('SELECT digest FROM expert_credential')}
            self.assertEqual(digests,{hashlib.sha256(t.encode()).hexdigest() for t in self.tokens.values()})
        work=self.work('screen');self.assertEqual({i['record_id'] for i in work['items']},set(self.ids))
        self.assertEqual(work['items'][0]['archived_trial']['title'],'Archived only')
        self.assertEqual(self.work('adjudication')['items'],[])
        for secret in ['secret-automatic-disposition','stratum','adjudicator','review-b','weight']:
            self.assertNotIn(secret,json.dumps(work))
        rid=self.ids[0];self.record('screen',rid,decision='irrelevant')
        blind=self.work('adjudication');self.assertEqual([x['record_id'] for x in blind['items']],[rid])
        for hidden in ('irrelevant','own screen','screen_assignee','review-a','evidence_sha256','rationale'):
            self.assertNotIn(hidden,json.dumps(blind))
        self.record('adjudication',rid,decision='relevant');self.record('screen',self.ids[1]);self.record('adjudication',self.ids[1],decision='unresolved')
        result=self.status();self.assertEqual(result['progress'],dict(sampled=2,screened=2,adjudicated=2,unresolved=1))
        self.assertIsNone(result['estimates']['recall']['estimate']);self.assertEqual({j['status'] for j in result['assignments']},{'responded'})
        self.assertEqual({n['reviewer'] for n in result['judgments']},{'review-a','review-b'})
        self.assertEqual(len({n['credential_id'] for n in result['judgments']}),2)
        self.assertEqual(audit.dispatch('status',{'id':self.aid})['judgments'],[])

    def test_no_scope_injection_generic_desk_bypass_or_single_signer(self):
        self.error(404,self.work,'screen',request_id=self.jobs['adjudication']['request_id'])
        self.error(404,self.record,'screen',self.ids[0],request_id=self.jobs['adjudication']['request_id'])
        self.error(400,self.record,'screen',self.ids[0],reviewer='review-b')
        self.error(404,self.record,'screen','NCT99999999')
        self.error(400,self.work,'screen',role='adjudication')
        self.error(403,desk.reviewer_action,'get',{'id':self.jobs['screen']['request_id']},self.tokens['screen'],self.path)
        self.error(403,desk.reviewer_action,'respond',dict(id=self.jobs['screen']['request_id'],expected_revision=1,idempotency_key='x',position='support',statement='Injected',evidence_refs=[]),self.tokens['screen'],self.path)
        self.error(401,review.reviewer_action,'screen-worklist',{},'operator',self.path)
        self.error(409,self.record,'adjudication',self.ids[0])
        self.error(412,self.record,'screen',self.ids[0],frame_sha256='0'*64)
        self.record('screen',self.ids[0]);self.error(409,self.record,'adjudication',self.ids[0],rationale='own screen consideration of '+self.ids[0],evidence_note='independent observation screen')
        list_=desk.reviewer_action('list',{},self.tokens['screen'],self.path)
        self.assertEqual(list_,dict(items=[],scope='assigned_screening',screening_assigned=True))
        with self.assertRaises(ValueError):self.create(adjudicator='review-a')
        other=self.create(adjudicator='operator');self.error(400,review.operator_action,'assign',dict(self.body,id=other['id']),self.path)

    def test_expiry_revocation_return_withdrawal_and_replay(self):
        self.record('screen',self.ids[0]);self.record('screen',self.ids[1]);self.record('adjudication',self.ids[0]);self.transition('return','screen',2)
        self.error(403,self.work,'screen');self.error(403,self.work,'adjudication');self.error(403,self.record,'screen',self.ids[0])
        self.assertEqual(self.status()['status'],'closed_after_return_or_withdrawal');self.assertIsNone(self.status()['estimates']['recall']['estimate'])
        self.assertEqual(len(self.status()['judgments']),3)
        self.transition('withdraw','adjudication',1)
        with store.db() as c:cid=c.execute("SELECT id FROM expert_credential WHERE reviewer='review-a'").fetchone()[0]
        desk.revoke_credential(self.path,cid);self.error(401,self.work,'screen')
        with patch.object(desk,'utcnow',return_value=desk.clock(self.when)):self.error(401,self.work,'adjudication')

    def test_operator_transcribed_never_crosses_into_authenticated_decisions(self):
        note=dict(id=self.aid,record_id=self.ids[0],role='screen',assignee='review-a',decision='relevant',rationale='legacy',evidence_ref='written elsewhere',evidence_sha256='a'*64,frame_sha256=self.audit['frame_sha256'])
        audit.dispatch('label',note);audit.dispatch('label',dict(note,role='adjudication',assignee='review-b',evidence_sha256='b'*64))
        result=self.status();self.assertEqual(result['legacy_attributed_count'],2);self.assertEqual(result['judgments'],[]);self.assertEqual(self.work('adjudication')['items'],[])
        self.assertIsNone(result['estimates']['precision']['estimate']);self.assertIsNone(result['estimates']['recall']['estimate'])
        self.record('screen',self.ids[0]);self.record('adjudication',self.ids[0]);self.assertEqual(len(self.status()['judgments']),2)
        self.assertEqual(self.status()['legacy_attributed_count'],2)

    def test_concurrent_idempotency_and_complete_weighted_estimate(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies=list(pool.map(lambda _:self.record('screen',self.ids[0]),range(2)))
        self.assertEqual({x['replayed'] for x in replies},{False,True})
        self.error(409,self.record,'screen',self.ids[0],decision='irrelevant')
        self.record('screen',self.ids[1]);self.record('adjudication',self.ids[0]);self.record('adjudication',self.ids[1])
        result=self.status();self.assertEqual(result['estimates']['recall']['estimate'],0.5)
        self.assertEqual(len(result['judgments']),4)
        self.assertEqual(review.operator_action('assign',self.body,self.path),result)
        self.error(409,review.operator_action,'assign',dict(self.body,asset_id='other'),self.path)
        self.transition('accept','screen',2);self.error(403,self.work,'screen');self.assertEqual(self.work('adjudication')['status'],'responded')


if __name__=='__main__':unittest.main()
