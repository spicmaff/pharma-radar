"""Measure public-dossier W/O/L/D/H execution on frozen local evidence; no transfers or gold labels."""
import argparse
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen
from uuid import uuid4

def experiment(port,token,assets):
    if port not in (8926,18946):raise ValueError('Unsupported local port')
    base=f'http://127.0.0.1:{port}';headers={'Authorization':'Bearer '+token,'X-Radar-UI':'1','Content-type':'application/json','Origin':base}
    def post(op,body):
        req=Request(base+'/api/science/'+op,data=json.dumps(body).encode(),headers=headers)
        with urlopen(req,timeout=60) as r:return json.load(r)
    rows=[]
    for aid in assets:
        for cap in (25,100):
            key=uuid4().hex;start=time.perf_counter()
            cfg={'asset_id':aid,'policy':'W','policies':list('WOLDH'),'mode':'COMPARE','budget':cap,'request_id':key,'auto_advance':False}
            initial=post('run/create',cfg);rid=initial['id'];steps=0
            status=post('run/status',{'id':rid})
            while status['status'] not in ('completed','cancelled','failed','deadline','budget_exhausted'):
                post('run/advance',{'id':rid,'steps':20,'request_id':uuid4().hex});steps+=1
                status=post('run/status',{'id':rid})
                if steps>12:raise AssertionError('Run did not reach terminal state')
            spent=(time.perf_counter()-start)*1000;s=status['result'];comparison=s['comparison']
            assert s['manifest']==status['state']['K']['manifest'] and comparison['equal_branch_caps'] and comparison['same_frozen_inputs']
            groups={p:{k:v[k] for k in ('budget','disposition','executed','reused','skipped','decision_hash','stop_reason')} for p,v in comparison['branches'].items()}
            assert all(b['budget']['spent']<=b['budget']['cap'] for b in groups.values())
            rows.append({'id':rid,'asset_id':aid,'requested_budget':cap,'terminal_state':status['status'],'wall_ms':round(spent,2),'kernel_version':status['state']['P']['version'],'manifest':s['manifest'],'measured_http_requests':status['budget']['external_requests'],'matching_dispositions':comparison['matching_dispositions'],'matching_decisions':comparison['matching_decisions'],'all_domains_executed':comparison['all_domains_executed'],'branches':groups})
    return {'experiment':'matched-frozen-local-dossiers-v1','source':'real local research application; controlled archive replay','gold_labels':None,'decision_regret':None,'interpretation':'Budget units count deterministic attempts. Public study recall, clinical superiority and comparative validity of policies are not estimated. Wall time includes HTTP client round trips.','rows':rows}
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--port',type=int,required=True);a.add_argument('--token-file',type=Path,required=True);a.add_argument('--out',type=Path,required=True)
    opt=a.parse_args();res=experiment(opt.port,opt.token_file.read_text().strip(),['capivasertib','lecanemab','donanemab','nct03318523'])
    opt.out.write_text(json.dumps(res,ensure_ascii=False,indent=2));print('runs',len(res['rows']),'branches',sum(len(r['branches']) for r in res['rows']))
