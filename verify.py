"""Independent acceptance examples. Writes are confined to a temporary database."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

class PilotChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import store,factory
        cls.tmp=tempfile.TemporaryDirectory()
        cls.old_data,cls.old_factory=store.DATA,factory.ROOT
        store.DATA=Path(cls.tmp.name)/'product'
        factory.ROOT=Path(cls.tmp.name)/'factory'
        from research import seed
        seed()
        # The temporary pilot must provision its own export journal, like a new install.
        import export_rights
        export_rights.initialize(store.DATA / "export_policy.sqlite3")
    @classmethod
    def tearDownClass(cls):
        import store,factory
        store.DATA=cls.old_data;factory.ROOT=cls.old_factory;cls.tmp.cleanup()
    def test_january(self):
        from models import simulate
        r=simulate({});self.assertEqual((r['starts'],r['packs'],r['carry'],r['sales']),(120,570,150,22800000))
    def test_july(self):
        from models import simulate
        r=simulate({'launch':7});self.assertEqual((r['starts'],r['packs'],r['sales']),(60,210,8400000))
    def test_edges(self):
        from models import simulate
        self.assertEqual(simulate({'eligible':0})['sales'],0)
        self.assertEqual(simulate({'duration':1,'launch':12})['carry'],0)
        for cfg in ({'price':float('nan')},{'uptake':1.01},{'duration':0},{'price':-1},{'unit':'USD'}):
            with self.assertRaises(ValueError):simulate(cfg)
    def test_portfolio(self):
        from models import optimize
        p=[dict(name=n,value=v,resource=r) for n,v,r in [('A',110,6),('B',80,4),('C',75,4)]]
        for cap,names,value in [(8,('B','C'),155),(0,(),0),(6,('A',),110)]:
            out=optimize(dict(projects=p,capacity=cap));self.assertEqual((out['selected'],out['value']),(names,value))
    def test_private_history_and_conflict(self):
        from store import db,dossier,edit,Conflict
        from mcp_server import get_public_evidence
        aid='lecanemab'
        with db() as c:current=dossier(c,aid)['revision']
        args=(aid,current,'decision',{'note':'PRIVATE_FIXTURE_ONLY','choice':'Наблюдать'},'qa1')
        first=edit(*args);self.assertEqual(first,edit(*args))
        with self.assertRaises(Conflict):edit(aid,current,'decision',{'note':'other'},'qa2')
        with self.assertRaises(Conflict):edit(aid,current,'decision',{'note':'other'},'qa1')
        self.assertNotIn('PRIVATE_FIXTURE_ONLY',json.dumps(get_public_evidence(aid)))
        with self.assertRaises(ValueError):get_public_evidence('internal')
    def test_registry_version_policy(self):
        from unittest.mock import patch
        from store import db,uid,now,dump
        from research import execute,ingest
        row={'protocolSection':{'identificationModule':{'nctId':'NCT00000001','briefTitle':'QA'},'statusModule':{'overallStatus':'RECRUITING'}}}
        with db(True) as c:ingest(c,row)
        row['protocolSection']['statusModule']['overallStatus']='COMPLETED'
        key=uid()
        cfg=dict(query='example',mode='FAST',policy='H',region='',threshold=5)
        with db(True) as c:
            c.execute("INSERT INTO run(id,kind,status,created,config,cap) VALUES(?,?,?,?,?,?)",(key,'registry','queued',now(),dump(cfg),1))
        with patch('research.get') as getter:
            getter.return_value.json.return_value={'studies':[row]}
            execute(key)
        with db() as c:
            r=c.execute('SELECT status,result FROM run WHERE id=?',(key,)).fetchone()
        self.assertEqual(r['status'],'complete')
        result=json.loads(r['result'])
        self.assertEqual(result['review_required'],['NCT00000001'])
        self.assertEqual(result['version_changes'][0]['fields']['status'],{'before':'RECRUITING','after':'COMPLETED'})
    def test_content_address(self):
        from store import snapshot,db,sha
        with db(True) as c:
            args=('lecanemab','fixture','https://example.invalid/a',b'one','text/plain',{'locator':'1'})
            one,changed=snapshot(c,*args);two,again=snapshot(c,*args)
            self.assertTrue(changed);self.assertFalse(again);self.assertEqual(one,two)
            body=c.execute('SELECT body FROM snapshot WHERE hash=?',(sha(b'one'),)).fetchone()[0];self.assertEqual(body,b'one')
    def test_custom_factory(self):
        import factory
        spec=json.loads((Path(__file__).parent/'example_spec.json').read_text())
        factory.submit_custom(spec);self.assertTrue(factory.work())
        self.assertEqual(factory.compute(spec['module'],{'price':4,'cost':9})['value'],-5)
        spec['module']='reject_demo';spec['tests'][0]['expected']=-1
        factory.submit_custom(spec);self.assertTrue(factory.work())
        with self.assertRaises(KeyError):factory.compute(spec['module'],{'price':4,'cost':9})
    def test_factory(self):
        import factory
        for mod in factory.SPECS:
            factory.submit(mod);self.assertTrue(factory.work())
        self.assertTrue(set(factory.SPECS).issubset({r['module'] for r in factory.status()['releases']}))
        self.assertEqual(factory.compute('break_even',dict(cost=100,price=8,unit_cost=2))['value'],17)
        broken=factory.compile_module('budget_impact');broken['program']=[['load','new']]
        with self.assertRaises(ValueError):factory.evaluate('budget_impact',broken)

async def live():
    from store import DATA,sha
    url='http://127.0.0.1:8926'
    with httpx.Client(timeout=12,trust_env=False) as c:
        assert c.get(url+'/api/state').status_code==401
        bearer=(DATA/'operator.token').read_text().strip()
        headers={'Authorization':'Bearer '+bearer,'X-Radar-UI':'1'}
        s=c.get(url+'/api/state',headers=headers);s.raise_for_status()
        assert c.post(url+'/api/scenario',json={},headers={**headers,'Origin':'https://example.invalid'}).status_code==403
        assert c.post(url+'/api/scenario',json={'launch':7},headers=headers).json()['sales']==8400000
        assert c.get(url+'/api/methods',headers=headers).json()
        d=c.get(url+'/api/dossier/capivasertib',headers=headers).json()
        assert any(s['source']=='FDA' for s in d['sources']) and all(k['verified'] for k in d['evidence'])
        for s in d['sources']:
            blob=c.get(url+'/api/snapshot/'+s['hash'],headers=headers)
            assert sha(blob.content)==s['hash']
        print('HTTP private auth, origin check, model, method registry, dossier, snapshot integrity: PASS')
    async with streamable_http_client('http://127.0.0.1:8927/mcp') as (r,w,_):
        async with ClientSession(r,w) as c:
            hello=await c.initialize();tools=await c.list_tools()
            assert {t.name for t in tools.tools}=={'get_public_evidence','calculate_scenario','list_public_assets','search_public_trials','get_public_trial','calculate_portfolio'}
            assert all(t.annotations.readOnlyHint for t in tools.tools)
            a=await c.call_tool('list_public_assets',{});b=await c.call_tool('get_public_evidence',{'asset_id':'capivasertib'});v=await c.call_tool('calculate_scenario',{'assumptions':{'launch':7}})
            assert all(not x.isError for x in (a,b,v))
            assert 'NCT04305496' in str(b.content) and '8400000' in str(v.content)
            p=await c.call_tool('calculate_portfolio',{'assumptions':{'capacity':4,'projects':[{'name':'B','value':80,'resource':4}]}})
            q=await c.call_tool('search_public_trials',{'public_query':'lecanemab','region':'Japan','limit':1})
            t=await c.call_tool('get_public_trial',{'nct_id':'NCT04305496'})
            assert all(not x.isError for x in (p,q,t))
            assert 'NCT04305496' in str(t.content) and 'NCT' in str(q.content) and '80' in str(p.content)
            print('MCP initialize, tools/list, and 6 real tool calls: PASS',hello.serverInfo.name)
if __name__=='__main__':
    import sys
    if '--live' in sys.argv:asyncio.run(live())
    else:unittest.main(verbosity=2)

