import decision_geo as dg,json,datetime,hashlib
from pathlib import Path
def collect(a,b):
 start=datetime.datetime.now(datetime.timezone.utc).isoformat()
 result=dg.combined(a,b,['US','JP','CN'],['molecule','cell'],full=True)
 data=result['items']+result['unknown']
 print(a,len(data),len(set(r['nct'] for r in data)),[(v['country'],v['updates_loaded'],v['total'],v['status']) for v in result['coverage']],flush=True)
 return dict(start=a,end=b,loaded_from=start,loaded_to=datetime.datetime.now(datetime.timezone.utc).isoformat(),source=dg.q.URL,query={c:{g:dg._params(c,g,a,b,'') for g in ('updates','results','cells')} for c in ('US','JP','CN')},coverage=result['coverage'],notes=result['notes'],rows=data,sha256=hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest())
if __name__=='__main__':
 for i,(a,b) in enumerate([('2026-11-21','2026-11-27'),('2026-11-28','2026-12-04')]):
  Path('static/window'+str(i+1)+'.json').write_text(json.dumps(collect(a,b),ensure_ascii=False,separators=(',',':')))
