"""Private Work handoff. Each note belongs to one frozen run, never to an expert vote."""
import json,re,hashlib,sys
import store,run_core
from run_evidence import DOMAINS
def ensure(c):
 c.execute("""CREATE TABLE IF NOT EXISTS radar_work_notes(run_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, requested TEXT NOT NULL, answered TEXT, note TEXT)""")
def packet(rid):
 r=run_core.status(rid);res=r['result']
 if not res or r['status']!='completed': raise ValueError('Нужен завершённый прогон.')
 a=r['state']['K']
 ids=sorted({i for i in res['domain_results'].get('identity',{}).get('trial_ids',[]) if isinstance(i,str) and re.fullmatch('NCT[0-9]{8}',i)})
 sources=[dict(id=s['id'],provider=s['provider'],hash=s['hash'],captured=s['captured_at'],url=s['url']) for s in a['sources'] if s['access']=='public' and s['integrity']=='verified' and s['url'].startswith('https://')][:25]
 items={k:dict(status=v['state'],reason=v['reason'],observations=len(v.get('observation_ids',[]))) for k,v in res['domain_results'].items() if k in DOMAINS}
 eco=res['domain_results'].get('economics',{}).get('calculation',{})
 data=dict(schema='radar-work-1',run_id=rid,asset=r['asset_id'],nct=ids,route=r['request']['scope']['route'],territory=r['request']['scope']['territory'],manifest=res['manifest'],decision_hash=res['decision_hash'],decision=res['disposition'],checks=items,sources=sources,scenario={k:eco[k] for k in ('interval','unit','threshold','status') if k in eco})
 data['fingerprint']=hashlib.sha256(store.dump(data).encode()).hexdigest()
 return data
def dispatch(action,b):
 if action=='pending':
  with store.db() as c:
   ensure(c)
   return [dict(x) for x in c.execute('SELECT run_id,requested FROM radar_work_notes WHERE answered IS NULL ORDER BY requested LIMIT 50')]
 p=packet(b['id']);f=p['fingerprint']
 if action=='preview':return p
 if action not in ('ask','read','save'):raise ValueError('Неизвестная операция')
 if action!='read' and b.get('fingerprint')!=f:raise ValueError('Проверьте версию пакета.')
 with store.db(True) as c:
  ensure(c)
  if action=='ask':
   c.execute('INSERT OR IGNORE INTO radar_work_notes(run_id,fingerprint,requested) VALUES(?,?,?)',(b['id'],f,store.now()))
  row=c.execute('SELECT * FROM radar_work_notes WHERE run_id=?',(b['id'],)).fetchone()
  if not row:
   if action=='read':return {'status':'empty'}
   raise ValueError('Задание ещё не создано.')
  if row['fingerprint']!=f:raise ValueError('Входные данные изменились. Повторите исследование.')
  if action=='save':
   n=b.get('note')
   if set(b)!={'id','fingerprint','note'} or not isinstance(n,dict) or set(n)!={'summary','questions','source_ids'}:raise ValueError('Нужна сводка, вопросы и идентификаторы источников.')
   ok=lambda t:isinstance(t,str) and 2<=len(t.strip())<=1400 and all(x.isprintable() or x=='\n' for x in t)
   if not ok(n['summary']) or not isinstance(n['questions'],list) or not 1<=len(n['questions'])<=8 or not all(map(ok,n['questions'])):raise ValueError('Проверьте текст и список вопросов.')
   ids=n['source_ids']
   if not isinstance(ids,list) or len(ids)>25 or not all(isinstance(x,str) and x in {s['id'] for s in p['sources']} for x in ids):raise ValueError('Нет такого источника в пакете.')
   if row['answered'] and row['note']!=store.dump(n):raise ValueError('Разбор уже сохранён. Для новой версии повторите прогон.')
   c.execute('UPDATE radar_work_notes SET answered=?,note=? WHERE run_id=? AND answered IS NULL',(store.now(),store.dump(n),b['id']))
   row=c.execute('SELECT * FROM radar_work_notes WHERE run_id=?',(b['id'],)).fetchone()
  return dict(status='ready' if row['answered'] else 'pending',requested=row['requested'],answered=row['answered'],note=json.loads(row['note']) if row['note'] else None,advisory_only=True)
if __name__=='__main__':
 action=sys.argv[1]
 if action not in ('pending','preview','save','read'):raise SystemExit('pending | preview ID | read ID | save < file.json')
 body=json.load(sys.stdin) if action=='save' else {'id':sys.argv[2]} if action!='pending' else {}
 print(json.dumps(dispatch(action,body),ensure_ascii=False))
