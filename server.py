import asyncio
import datetime as dt
import hmac
import ipaddress
import json
import os
import secrets
import socket
import subprocess
import time
from contextlib import asynccontextmanager,suppress
from pathlib import Path
import uvicorn
import factory
import export_rights
import expert_desk
import science_api
import evidence_chain
import run_core
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response,JSONResponse,FileResponse
from starlette.routing import Route
from catalog import GAPS,POLICIES
from models import simulate,optimize
from research import seed,recover,runs,enqueue
from store import BASE,PLAN,DATA,db,dump,now,dossier,asset_list,edit,event,Conflict
SELF={}
PEERS={}
TOKEN=""
UI_PORT=int(os.environ.get("RADAR_PORT","8926"))
def ts(*words):
    return json.loads(subprocess.check_output(['tailscale',*words],timeout=3,stderr=subprocess.DEVNULL))
def peer_ok(ip):
    try:
        addr=ipaddress.ip_address(ip)
        if addr not in ipaddress.ip_network("100.64.0.0/10") or not SELF.get('UserID'): return False
        stored=PEERS.get(ip)
        if stored and time.monotonic()<stored[0]:return stored[1]
        answer=ts("whois","--json",ip)
        ok=str(answer.get('UserProfile',{}).get('ID'))==str(SELF['UserID']) and not answer['Node'].get('Tags')
        PEERS[ip]=(time.monotonic()+45,ok)
        return ok
    except (ValueError,OSError,KeyError,subprocess.SubprocessError):return False
def setup():
    global TOKEN,SELF
    seed()
    run_core.init()
    with db(True) as c:
        evidence_chain.init(c)
        evidence_chain.invalidate_changed_methods(c)
        evidence_chain.recheck_public_admissions(c)
        import linked_portfolio
        linked_portfolio.init(c)
        expert_desk.init(c)
        import screening_audit, screening_review
        screening_audit.init(c)
        screening_review.init(c)
    tokenfile=DATA/'operator.token'
    if not tokenfile.exists():
        fd=os.open(tokenfile,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f:f.write(secrets.token_urlsafe(36))
    TOKEN=tokenfile.read_text().strip()
    try: SELF=ts('status','--json')['Self']
    except (ValueError,OSError,KeyError,subprocess.SubprocessError): SELF={}
    with db(True) as c:
        c.execute("CREATE TABLE IF NOT EXISTS watch(id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER NOT NULL,config TEXT NOT NULL,last_day TEXT NOT NULL)")
        c.execute("INSERT OR IGNORE INTO watch VALUES(1,0,?,'')",(dump(dict(query='capivasertib',policy='L',mode='FAST',region='',threshold=5)),))
        c.execute("CREATE TABLE IF NOT EXISTS portfolio_version(version INTEGER PRIMARY KEY, created TEXT NOT NULL, payload TEXT NOT NULL, request_id TEXT UNIQUE NOT NULL)")
async def ticker():
    while True:
        try:
            day=dt.datetime.now(dt.timezone.utc)
            with db() as c:w=dict(c.execute("SELECT * FROM watch").fetchone())
            if w['enabled'] and w['last_day']!=day.date().isoformat() and day.hour>=1:
                enqueue(json.loads(w['config']))
                with db(True) as c:c.execute("UPDATE watch SET last_day=? WHERE id=1",(day.date().isoformat(),))
        except (ValueError,RuntimeError):pass
        await asyncio.sleep(45)
async def advance_research():
    while True:
        await asyncio.sleep(3)
        try:
            await asyncio.to_thread(run_core.work_once,8)
        except (RuntimeError,ValueError,OSError) as exc:
            import logging
            logging.getLogger('pharma_radar').warning('Kernel worker: %s',type(exc).__name__)

@asynccontextmanager
async def lifespan(app):
    setup(); recover()
    import research_jobs,query_engine,decision_hub
    research_jobs.recover({'query':query_engine.run_job,'dossiers':decision_hub.run_job})
    tasks=[asyncio.create_task(ticker())]
    if os.environ.get('RADAR_AUTO_RUN','1')=='1':tasks.append(asyncio.create_task(advance_research()))
    try:yield
    finally:
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
async def static(r):
    f='reviewer.html' if r.url.path=='/review' else r.path_params.get('filename','index.html')
    if f not in ('window1.json','window2.json','fda1.json','fda2.json','case13.zip','issue13.js','issue13.html','index.html','app.js','modules.js','style.css','science.js','science.css','reviewer.html','reviewer.js','linked_portfolio.js','claim_compare.js','acceptance_registry.js','price_bridge.js','lineage_impact.js','bounded_method.js','studio.html','studio.js','studio.css','charts.js','decision_policy.js','theme.css','atlas.css','economics.js','compare.js','history.js','cases.js','atlas.js','flow.js','flow.css','gateui.js','hindsight.js','ask.css','ask.js','quality.js','quality.css','research_tools.js','dossier_information.js','execution.js','execution.css','decisions.js','decisions.css','fast.js','fast.css','fast_timeline.js','fast_timeline.css','fast_examples.js','fast_examples.css','fast_charts.js','fast_charts.css','prism.js','prism.css','prism_card.js','prism_card.css','prism_econ.js','prism_econ.css','river.css','river.js','observatory.js','observatory.css','obs_game.js','obs_game.css','obs_forest.js','obs_forest.css'):return Response(status_code=404)
    return FileResponse(BASE/'static'/f)
def public_state():
    from catalog import CATALOG
    from curated_evidence import current_trial,projected_claims
    with db() as c:
        c.execute('BEGIN')
        assets=asset_list(c)
        at=now()
        for asset in assets:
            if asset['id'] in CATALOG:
                asset['claims'],_=projected_claims(c,asset['id'],asset.get('claims',[]),at)
        counts=dict(assets=len(assets),studies=0,sources=c.execute('SELECT count(*) FROM observation').fetchone()[0],decisions=c.execute("SELECT count(*) FROM revision WHERE kind='decision'").fetchone()[0])
        src=[dict(r) for r in c.execute("SELECT source,COUNT(*) AS n,MAX(captured) AS last FROM observation GROUP BY source ORDER BY n DESC")]
        regs={}
        for trial in c.execute("SELECT * FROM study"):
            if trial['asset'] in CATALOG:
                current=current_trial(c,trial,at)
                if not current:continue
                countries=current[0]['countries']
            else:countries=json.loads(trial['countries'])
            counts['studies']+=1
            for country in countries:regs[country]=regs.get(country,0)+1
        w=dict(c.execute("SELECT * FROM watch").fetchone()); w['config']=json.loads(w['config'])
        return dict(assets=assets,counts=counts,providers=src,countries=sorted(regs.items(),key=lambda x:(-x[1],x[0])),runs=runs(c),events=[dict(r) for r in c.execute("SELECT at,kind,detail,run_id FROM event ORDER BY seq DESC LIMIT 50")],gaps=GAPS,policies=POLICIES,watch=w)
def methods():
    path=PLAN/'method_registry.json'
    if not path.exists(): return []
    return [{k:r.get(k) for k in ('id','name','domain','units','applicability_inputs_algorithm','identifiability_limits_abstention','admission_status')} for r in json.loads(path.read_text())['records']]
async def api(r):
    path=r.path_params['path'].split('/')
    verb=r.method
    try:
        raw=bytearray()
        if verb=='POST':
            async for chunk in r.stream():
                if len(raw)+len(chunk)>60000:return JSONResponse({'error':'Слишком большой запрос'},413)
                raw.extend(chunk)
        body=json.loads(raw) if raw else {}
        if not isinstance(body,dict):raise ValueError('Ожидается объект JSON')
        if verb=='POST' and len(path)==2 and path[0]=='review':
            action=expert_desk.reviewer_action
            if path[1] in ('screen-worklist','screen-label'):
                from screening_review import reviewer_action
                action=reviewer_action
            val=await asyncio.to_thread(action,path[1],body,r.headers.get('authorization','').removeprefix('Bearer '),DATA/'radar.sqlite3')
        elif verb=='POST' and len(path)==3 and path[:2]==['science','work']:
            import work_review
            if path[2] not in ('ask','read','preview','save','pending'): raise ValueError('Неизвестное действие')
            val=await asyncio.to_thread(work_review.dispatch,path[2],body)
        elif verb=='POST' and path[0]=='science':val=await asyncio.to_thread(science_api.dispatch,'/'.join(path[1:]),body)
        elif verb == 'GET' and path == ['source-inventory']:
            from source_inventory import inventory
            val = await asyncio.to_thread(inventory, r.query_params.get('question_id'))
        elif verb == 'GET' and path == ['execution', 'availability']:
            from execution_availability import preflight
            val = await asyncio.to_thread(preflight, r.query_params.get('mode', 'FULL'))
        elif verb=='GET' and path==['atlas']:
            return FileResponse(BASE/'atlas_data.json',media_type='application/json')
        elif verb=='GET' and path==['state']:val=public_state()
        elif verb=='GET' and path==['methods']:val=methods()
        elif verb=='GET' and len(path)==3 and path[0]=='research' and path[2]=='stream':
            from starlette.responses import StreamingResponse
            import run_stream
            after=int(r.headers.get('last-event-id') or r.query_params.get('after','0'))
            first=await asyncio.to_thread(run_stream.page,path[1],after)
            return StreamingResponse(run_stream.stream(r,path[1],after,first),media_type='text/event-stream',headers={'X-Accel-Buffering':'no'})
        elif verb=='GET' and len(path)==3 and path[0]=='exports':
            import dossier_export
            try:data,mime=await asyncio.to_thread(dossier_export.read,path[1],path[2])
            except TimeoutError:return JSONResponse({'error':'Срок комплекта истёк'},410)
            return Response(data,media_type=mime,headers={'Content-Disposition':f'attachment; filename="PharmaRadar-{path[1]}.{path[2]}"'})
        elif verb=='GET' and len(path)==2 and path[0]=='release':
            names={'RELEASE_REPORT.md','VALIDATION_REPORT.md','SCIENTIFIC_AUDIT.md','ENGINEERING_AUDIT.md','BROWSER_TEST_REPORT.md','REQUIREMENTS_TRACEABILITY.md','KNOWN_LIMITATIONS.md','RESUME_STATE.md','DEPLOYMENT.md','METHOD_REGISTRY.json','SOURCE_COVERAGE.json','IMPLEMENTATION_COVERAGE.json','BENCHMARK_RESULTS.json','NEXT_TASKS.json','DYNAMIC_BACKLOG.json','EVOLVED_MISSION.md','DISCOVERED_OPPORTUNITIES.md','ARCHITECTURE_EVOLUTION.md','SCIENTIFIC_EXTENSIONS.md','DESIGN_EVOLUTION.md'}
            if path[1] not in names or not (BASE/'cycle_results'/path[1]).is_file():return Response(status_code=404)
            return FileResponse(BASE/'cycle_results'/path[1],media_type='application/json' if path[1].endswith('.json') else 'text/plain; charset=utf-8')
        elif verb=='GET' and len(path)==3 and path[:2]==['release','screens']:
            names={'production-home.png','desktop-cohort-calendar.png','desktop-portfolio-frontier.png','desktop-dark-clinical.png','desktop-source-issue.png','mobile-home.png','desktop-linked-portfolio.png','desktop-registry-arms.png','desktop-claim-comparison.png','desktop-us-patent-ledger.png','production-connect.png','desktop-price-calendar.png','mobile-price-calendar-revenue.png','desktop-bounded-two-groups.png','desktop-evidence-lineage.png','desktop-acceptance-registry.png','desktop-resume-deferred-worker.png'}
            if path[2] not in names:return Response(status_code=404)
            target=BASE/'cycle_results'/'browser'/path[2]
            if not target.is_file():return Response(status_code=404)
            return FileResponse(target,media_type='image/png')
        elif verb=='GET' and path==['guide']:return FileResponse(BASE/'OPERATIONS.md',media_type='text/markdown',filename='Pharma-Radar.md')
        elif verb=='GET' and path==['factory']:val=factory.status()
        elif verb=='POST' and path==['factory','specifications']:val={'id':factory.submit_custom(body)}
        elif verb=='POST' and path==['factory','jobs']:val={'id':factory.submit(body.get('module'))}
        elif verb=='POST' and path==['factory','calculate']:val=factory.compute(body['module'],body['values'])
        elif verb=='GET' and path==['portfolios']:
            with db() as c:
                val=[dict(version=r['version'],at=r['created'],**json.loads(r['payload'])) for r in c.execute("SELECT * FROM portfolio_version ORDER BY version DESC LIMIT 50")]
        elif verb=='POST' and path==['portfolios']:
            inputs=body['inputs']
            result=optimize(inputs)
            payload=dump(dict(inputs=inputs,result=result))
            key=body['key']
            if not isinstance(key,str) or not 1<=len(key)<=150:raise ValueError('Некорректный ключ записи')
            with db(True) as c:
                old=c.execute("SELECT version,payload FROM portfolio_version WHERE request_id=?",(key,)).fetchone()
                current=c.execute("SELECT COALESCE(MAX(version),0) FROM portfolio_version").fetchone()[0]
                if old and payload!=old['payload']:raise Conflict('Конфликт повтора портфеля')
                if not old and current!=body['version']:raise Conflict('Портфель изменился. Обновите страницу.')
                if not old:c.execute("INSERT INTO portfolio_version VALUES(?,?,?,?)",(current+1,now(),payload,key))
                val={'version':old['version'] if old else current+1}
        elif verb=='GET' and len(path)==2 and path[0]=='dossier':
            from curated_evidence import project_dossier
            with db() as c:
                c.execute('BEGIN')
                val=project_dossier(c,dossier(c,path[1]),now())
        elif verb=='GET' and len(path)==2 and path[0]=='runs':
            with db() as c:
                rr=c.execute("SELECT * FROM run WHERE id=?",(path[1],)).fetchone()
                if not rr:raise KeyError("Запуск не найден")
                val=dict(rr); val['config']=json.loads(rr['config']); val['result']=json.loads(rr['result']) if rr['result'] else None
                val['members']=[dict(x) for x in c.execute("SELECT m.nct,m.asset,m.snapshot_id,a.name FROM members m JOIN asset a ON a.id=m.asset WHERE run_id=? ORDER BY m.nct",(path[1],))]
                val['events']=[dict(x) for x in c.execute("SELECT kind,detail,at FROM event WHERE run_id=? ORDER BY seq",(path[1],))]
        elif verb=='GET' and len(path)==2 and path[0]=='snapshot':
            export_rights.check_delivery({export_rights.PRIVATE_KEY:[path[1]]})
            from regulators import raw_snapshot_restriction
            with db() as c:
                restricted=raw_snapshot_restriction(c,path[1])
                if restricted:
                    return JSONResponse({"error":"Оригинал доступен на сайте правообладателя","source_url":restricted},403)
                data=c.execute("SELECT body,mime FROM snapshot WHERE hash=?",(path[1],)).fetchone()
            if not data:raise KeyError('Снимок не найден')
            ext={'application/pdf':'pdf','text/html':'html','application/json':'json'}.get(data['mime'],'bin')
            return Response(data['body'],media_type=data['mime'],headers={'Content-Disposition':f'attachment; filename="{path[1]}.{ext}"'})
        elif verb=='POST' and path==['runs']:val={'id':enqueue(body)}
        elif verb=='POST' and len(path)==3 and path[0]=='runs' and path[2]=='cancel':
            with db(True) as c:
                updated=c.execute("UPDATE run SET cancel=1 WHERE id=? AND status IN ('queued','running')",(path[1],)).rowcount
                if updated:event(c,path[1],'cancel_requested','Остановка после текущей страницы')
            val={'accepted':bool(updated)}
        elif verb=='POST' and path==['watch']:
            with db(True) as c:
                if body.get('enabled') is True:
                    row=c.execute("SELECT config FROM run WHERE id=? AND status='complete'",(body.get('run'),)).fetchone()
                    if not row:raise ValueError('Нужен успешно завершённый прогон')
                    c.execute("UPDATE watch SET enabled=1,config=?,last_day=?",(row[0],now()[:10]))
                else:c.execute("UPDATE watch SET enabled=0")
            val={'saved':True}
        elif verb=='POST' and path==['scenario']: val=simulate(body)
        elif verb=='POST' and path==['portfolio']: val=optimize(body)
        elif verb=='POST' and len(path)==3 and path[0]=='dossier' and path[2]=='edit':
            payload=body['data'];kind=body['kind']
            if kind=='route_evidence':
                from discovery_ext import validate_route_evidence
                with db() as c:payload=validate_route_evidence(dossier(c,path[1]),payload)
            elif kind=='scenario':payload=simulate(payload)
            elif kind in ('decision','review'):
                if not isinstance(payload,dict) or not isinstance(payload.get('note'),str) or not 1<=len(payload['note'].strip())<=4000:raise ValueError('Укажите основание до 4000 символов')
                options=('Наблюдать','На экспертизу','В портфель','Отложить') if kind=='decision' else tuple(GAPS)
                if payload.get('choice') not in options:raise ValueError('Выберите допустимый статус')
                payload=dict(choice=payload['choice'],note=payload['note'].strip())
            else:raise ValueError('Неизвестный вид изменения')
            val=edit(path[1],int(body['version']),kind,payload,body['key'])
        else:return JSONResponse({'error':'Маршрут не найден'},404)
        return JSONResponse(val)
    except (TimeoutError,ConnectionError) as e:return JSONResponse({'error':'Источник временно недоступен'},503)
    except (export_rights.DeliveryWithdrawn,export_rights.PolicyUnavailable) as e:return JSONResponse({'error':str(e)},e.status)
    except expert_desk.DeskError as e:return JSONResponse({'error':str(e)},e.status)
    except Conflict as e:return JSONResponse({'error':str(e)},409)
    except KeyError as e:return JSONResponse({'error':str(e)},404)
    except (TypeError,ValueError,ValidationError) as e:return JSONResponse({'error':str(e)[:800]},400)
import portfolio_site
import universal_site
app=Starlette(routes=[Route('/universal',universal_site.page),Route('/universal/assets/{filename}',universal_site.asset),Route('/api/universal/{op}',universal_site.api,methods=['POST']),Route('/portfolio',portfolio_site.page),Route('/portfolio/assets/{filename}',portfolio_site.asset),Route('/api/portfolio/{op}',portfolio_site.api,methods=['POST']),Route('/',static),Route('/review',static),Route('/static/{filename}',static),Route('/api/{path:path}',api,methods=['GET','POST'])],lifespan=lifespan)
async def guard(r,call_next):
    host=r.headers.get('host','').lower()
    allowed={f"{h}:{UI_PORT}" for h in ('127.0.0.1','localhost',str(SELF.get('DNSName','')).rstrip('.'),*SELF.get('TailscaleIPs',[])) if h}
    if host not in allowed:return Response(status_code=403)
    if r.url.path.startswith('/api/'):
        supplied=r.headers.get('authorization','')
        reviewer_plane=r.url.path in ('/api/review/list','/api/review/get','/api/review/respond','/api/review/screen-worklist','/api/review/screen-label')
        if reviewer_plane:
            if r.method!='POST' or not supplied.startswith('Bearer prv1_'):return JSONResponse({'error':'Нужен действующий ключ назначенного эксперта.'},401)
        else:
            if supplied.startswith('Bearer prv1_'):return JSONResponse({'error':'Область доступа ограничена экспертным заданием.'},403)
            auth=TOKEN and hmac.compare_digest(supplied.encode(),('Bearer '+TOKEN).encode())
            if not auth and not await asyncio.to_thread(peer_ok,r.client.host):return JSONResponse({'error':'Нужен вход через вашу сеть Tailscale или локальный ключ оператора.'},401)
        if r.method=='POST' and (r.headers.get('x-radar-ui')!='1' or r.headers.get('content-type','').split(';')[0]!='application/json' or r.headers.get('origin') not in (None,'http://'+host,'https://'+host)):
            return Response(status_code=403)
    response=await call_next(r)
    response.headers.update({'X-Content-Type-Options':'nosniff','Cache-Control':'no-store','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    return response
app.add_middleware(BaseHTTPMiddleware,dispatch=guard)
if __name__=='__main__':
    os.umask(0o077);setup()
    ips=['127.0.0.1']+[v for v in SELF.get('TailscaleIPs',[]) if ':' not in v]
    sockets=[]
    for ip in ips:
        s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);s.bind((ip,UI_PORT));s.listen(128);sockets.append(s)
    asyncio.run(uvicorn.Server(uvicorn.Config(app,access_log=False,proxy_headers=False,log_level="warning")).serve(sockets=sockets))

