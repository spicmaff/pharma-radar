"""Strict projection of two explicitly scoped, accepted opinions into a private research run.

No network, writes, credentials or historical backfill. Distinct named assignments do
not certify reviewer qualifications or legal/commercial clearance.
"""
import datetime as dt
import hashlib
import json
import re
from collections import defaultdict

VERSION = "PRG1"
FIELDS = {"asset_id":128, "territory":100, "route":100, "company":180,
          "company_version":100, "site":180, "horizon":120, "population":400, "indication":400}
ROUTES = ("license_import","contract_manufacture","license_local_manufacture","own_development")
ROLE = {"clinical":"clinical","regulatory":"regulatory","rights":"legal","cmc":"cmc",
        "market":"market","competition":"clinical"}
QUESTION = {
    "clinical":"Подтверждена ли клиническая применимость к указанной популяции?",
    "regulatory":"Подтверждён ли регуляторный путь для этого показания и территории?",
    "rights":"Подтверждена ли доступность прав на заданном горизонте?",
    "cmc":"Подтверждены ли пригодность площадки и наличие мощности?",
    "market":"Подтверждены ли размер популяции и условия рыночного доступа?",
    "competition":"Подтверждена ли сопоставимость альтернатив по популяции и горизонту?"}
PREFIX={"support":"ПОДТВЕРЖДАЮ: ","challenge":"ОТРИЦАЮ: "}
UTC=dt.timezone.utc

def _json(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"))

def _digest(obj):
    return hashlib.sha256(_json(obj).encode()).hexdigest()

def _date(s):
    d=dt.date.fromisoformat(s)
    if d.isoformat()!=s:raise ValueError("Дата нужна в формате ГГГГ-ММ-ДД.")
    return d

def _clock(s):
    t=dt.datetime.fromisoformat(s.replace('Z','+00:00'))
    if t.utcoffset() is None:raise ValueError("Нет часового пояса.")
    return t.astimezone(UTC)

def _check(ok):
    if not ok:raise ValueError("Не совпадают параметры заключения, срез или источник.")

def _scope(scope):
    _check(isinstance(scope,dict) and set(scope)==set(FIELDS))
    for k,n in FIELDS.items():
        v=scope[k]
        if not isinstance(v,str) or not 1<=len(v.strip())<=n or v.strip().casefold() in ("unspecified","unknown","n/a","не указано","—","-") or not v.isprintable():
            raise ValueError("Уточните поле области решения — "+k)
    _check(scope["route"] in ROUTES)
    return {k:v.strip() for k,v in scope.items()}

def template(scope,domain,revision,source,locator,as_of,revisit_on):
    """Fields for a new expert/create request, excluding assignee, deadline and idempotency key."""
    s=_scope(scope)
    _check(domain in ROLE and type(revision) is int and revision>0)
    _check(_date(as_of)<_date(revisit_on))
    _check(isinstance(locator,str) and locator.isprintable() and 1<=len(locator.strip())<=230)
    _check(re.fullmatch(r'[A-Za-z0-9._:-]{1,150}',source['id']) and re.fullmatch(r'[0-9a-f]{64}',source['hash']))
    source_ref=f"{VERSION}|{source['id']}|{source['hash']}|{locator.strip()}"
    spec=dict(scope=s,domain=domain,dossier_revision=revision,source_ref=source_ref,as_of=as_of,revisit_on=revisit_on)
    description=("Маршрут {route}. Компания {company}, версия {company_version}. "
                 "Площадка {site}. Горизонт {horizon}. Популяция {population}.").format(**s)
    return dict(asset_id=s['asset_id'],territory=s['territory'],indication=s['indication'],
                dossier_revision=revision,role=ROLE[domain],as_of=as_of,revisit_on=revisit_on,
                source_ref=source_ref,decision_ref=f"{VERSION}:{domain}:"+_digest(spec),
                decision=description,question=QUESTION[domain],
                missing_evidence="Проверьте исходный документ и применимость к указанной области. В основания вставьте единственной строкой поле «Источник» целиком.",
                challenge="При доказанном «да» выберите поддержку и начните ответ с «ПОДТВЕРЖДАЮ: ». При доказанном «нет» выберите возражение и начните ответ с «ОТРИЦАЮ: ». Допишите обоснование. При неопределённости выберите недостаток данных или запрос изменений. Только для исследовательского отбора.")

def _table(c,t):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(t,)).fetchone())

def _source(c,aid,oid,at):
    row=c.execute("""SELECT o.hash,o.captured,b.body FROM observation o JOIN snapshot b ON b.hash=o.hash
                   WHERE o.id=? AND o.asset=?""",(oid,aid)).fetchone()
    _check(row and row[2] and hashlib.sha256(row[2]).hexdigest()==row[0] and _clock(row[1])<=at)
    if _table(c,'knowledge_source_state'):
        state=c.execute("""SELECT status FROM knowledge_source_state WHERE observation=?
                         ORDER BY at DESC LIMIT 1""",(oid,)).fetchone()
        _check(not state or state[0]=='archived')
    return dict(id=oid,hash=row[0],captured_at=row[1])

def prepare(c,body):
    """Build a draft only. The expert desk retains all assignment and approval operations."""
    _check(isinstance(body,dict) and set(body)=={'scope','domain','source_id','locator','as_of','revisit_on'})
    s=_scope(body['scope'])
    _check(all(isinstance(body[k],str) for k in body if k!='scope'))
    at=dt.datetime.now(UTC)
    rev=c.execute("SELECT revision FROM asset WHERE id=?",(s['asset_id'],)).fetchone()
    _check(rev and _date(body['as_of'])<=at.date()<_date(body['revisit_on']))
    src=_source(c,s['asset_id'],body['source_id'],at)
    _check(_clock(src['captured_at']).date()<=_date(body['as_of']))
    return template(s,body['domain'],rev[0],src,body['locator'],body['as_of'],body['revisit_on'])

def _opinion(c,row,scope,revision,srcs,at):
    rid,rev,assigned,role,body=row
    r=json.loads(body)
    sc=r['scope']
    # Only original, non-revised assignments. No recycled, returned or blind reviews.
    _check(rev==3 and r['revision']==3 and r['id']==rid and r['status']=='accepted')
    _check(r['assignee']==assigned and r['role']==role and assigned.casefold() not in ('admin','operator','system','anonymous','reviewer'))
    ver,domain,token=sc['decision_ref'].split(':')
    tag,oid,sha,loc=sc['source_ref'].split('|',3)
    _check(ver==tag==VERSION and oid in srcs and sha==srcs[oid]['hash'])
    source=_source(c,scope['asset_id'],oid,at)
    _check(source['hash']==sha and _clock(source['captured_at']).date()<=_date(sc['as_of']))
    expected=template(scope,domain,revision,source,loc,sc['as_of'],r['revisit_on'])
    _check(all((sc if k in ('asset_id','territory','indication','dossier_revision','as_of','source_ref','decision_ref') else r)[k]==v for k,v in expected.items()))
    if _table(c,"screening_assignment"):
        _check(not c.execute("SELECT 1 FROM screening_assignment WHERE request_id=?",(rid,)).fetchone())
    hist=c.execute("""SELECT rev,at,actor_type,actor_id,action,data FROM expert_event
                    WHERE request_id=? ORDER BY rev""",(rid,)).fetchall()
    _check(len(hist)==3 and [(h[0],h[2],h[3],h[4]) for h in hist]==
           [(1,'operator','operator','create'),(2,'reviewer',assigned,'respond'),(3,'operator','operator','accept')])
    original=json.loads(hist[0][5])['snapshot']
    response=json.loads(hist[1][5])
    approval=json.loads(hist[2][5])
    _check(original['revision']==1 and original['status']=='open' and original['latest_response'] is None)
    _check(dict(original,revision=3,status='accepted',latest_response=response,updated_at=hist[2][1])==r)
    _check(approval['preceding_status']=='responded' and approval['reason'].strip())
    _check(response['reviewer']==assigned and response['role']==role and response['reviewed_dossier_revision']==revision)
    _check(response['reviewed_request_revision']==1 and response['evidence_refs']==[sc['source_ref']])
    t0,t1,t2=(_clock(h[1]) for h in hist)
    _check(r['created_at']==hist[0][1] and response['at']==hist[1][1])
    _check(_clock(source['captured_at'])<=t0<=t1<=t2<=at and _date(sc['as_of'])<=t0.date() and at.date()<_date(r['revisit_on']))
    _check(t1<=_clock(r['due_at']))
    pos=response['position']
    value=None
    if pos in PREFIX and response['statement'].startswith(PREFIX[pos]) and response['statement'][len(PREFIX[pos]):].strip():
        value=pos=='support'
    return dict(domain=domain,ref=sc['decision_ref'],source_id=oid,locator=loc,lineage=sha,
                reviewer=assigned,at=hist[2][1],id=rid,value=value,expires=r['revisit_on'])

def project(c,sources,scope):
    """Caller must restrict to non-historical private data in the same SQLite transaction."""
    try:s=_scope(scope)
    except (ValueError,TypeError):return []
    if not (_table(c,"expert_request") and _table(c,"expert_event")):return []
    rev=c.execute('SELECT revision FROM asset WHERE id=?',(s['asset_id'],)).fetchone()
    if not rev:return []
    srcs={x['id']:x for x in sources if x.get('integrity')=='verified'}
    at=dt.datetime.now(UTC)
    groups=defaultdict(list)
    rows=c.execute("""SELECT id,rev,assignee,role,data FROM expert_request
                    WHERE status='accepted' AND asset_id=? AND rev=3 ORDER BY id""",(s['asset_id'],))
    for row in rows:
        try:
            v=_opinion(c,row,s,rev[0],srcs,at)
        except (KeyError,TypeError,ValueError,AttributeError,IndexError,OverflowError):
            continue
        groups[v['domain']].append(v)
    out=[]
    for domain,votes in sorted(groups.items()):
        # Any disagreeing or inconclusive accepted opinion prevents automatic promotion.
        disagreement=len({v['value'] for v in votes})>1
        bundles=defaultdict(list)
        for v in votes:bundles[v['ref']].append(v)
        for ref,group in sorted(bundles.items()):
            people={v['reviewer'].casefold() for v in group}
            if not disagreement and (len(people)<2 or group[0]['value'] is None):continue
            x=group[0]
            y=next((v for v in group if v['reviewer'].casefold()!=x['reviewer'].casefold()),None)
            refs=sorted(v['id'] for v in group)
            out.append(dict(id='review-pair:'+_digest([ref,refs]),kind='gate_review',predicate='route_gate',
                domain=domain,scope=s,source_id=x['source_id'],lineage=x['lineage'],locator=x['locator'],
                reviewed_at=max(group,key=lambda v:_clock(v['at']))['at'], reviewer=x['reviewer'],
                verifier=y['reviewer'] if y else None, reviewer_role=ROLE[domain]+'_reviewer',
                status='disputed' if disagreement else 'accepted',entailment='disputed' if disagreement else 'verified',
                polarity='supports',value=None if disagreement else x['value'],request_ids=refs,
                valid_to=x['expires'],basis='paired_explicit_review_only',dossier_revision=rev[0]))
    return out
