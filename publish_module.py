import argparse
import json
from pathlib import Path
from time import sleep
from urllib.request import Request,urlopen
from urllib.error import HTTPError

def run(port,token_file,spec):
    if port not in (8926,18946):raise ValueError('Expected local Pharma Radar service')
    origin=f'http://127.0.0.1:{port}';headers={'Authorization':'Bearer '+token_file.read_text().strip(),'X-Radar-UI':'1','Origin':origin,'Content-type':'application/json'}
    def post(path,body):
        req=Request(origin+'/api/'+path,data=json.dumps(body).encode(),headers=headers)
        with urlopen(req,timeout=30) as resp:return json.load(resp)
    info=post('factory/specifications',spec)
    for _ in range(45):
        rows=post('science/factory/versions',{})
        match=next((v for v in rows['versions'] if v['module']==spec['module']),None)
        if match:break
        sleep(.45)
    else:raise RuntimeError('No verified artifact')
    assert match['review']['unit_status']=='verified' and match['review']['tested']>=12
    family=spec['family'];cur=next((f['hash'] for f in rows['families'] if f['family']==family),None)
    if cur is not None and cur!=match['hash']:raise RuntimeError('Another approved selection now exists')
    if cur is None:
        post('science/factory/activate',{'family':family,'hash':match['hash'],'previous_hash':None,'reason':'Пять контрольных примеров и отдельная проверка размерностей. Расчёт оплаты одной явно указанной отгрузки.','request_id':family+'-qa-'+match['hash'][:24]})
    r=post('science/factory/calculate',{'family':family,'values':{'shipped':100,'net_price':1000,'paid_fraction':.8}})
    assert r['value']==80000 and r['unit']=='RUB' and r['hash']==match['hash']
    try:post('science/factory/calculate',{'family':family,'values':{'shipped':1,'net_price':100,'paid_fraction':1.2}})
    except HTTPError as e:assert e.code==400
    else:raise ValueError('Expected refusal outside [0,1]')
    return {'status':'pass','job':info['id'],'module':spec['module'],'family':family,'digest':match['hash'],'review':match['review'],'agreed_cases':5,'positive':r['value'],'invalid_fraction_http':400,'scope':'payment on single explicitly priced shipment, no observed corporate parameters'}
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--port',required=True,type=int);a.add_argument('--token-file',type=Path,required=True);a.add_argument('--spec',type=Path,required=True);a.add_argument('--out',type=Path,required=True)
    opt=a.parse_args();report=run(opt.port,opt.token_file,json.loads(opt.spec.read_bytes()));opt.out.write_text(json.dumps(report,indent=2));print(report['status'],report['digest'])
