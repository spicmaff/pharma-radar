"""Versioned evidence and local expert work. Event time and local admission time are separate."""
from datetime import date, datetime, timezone
from collections import deque
from contextlib import nullcontext
from functools import lru_cache
import json
import math
import re
from store import Conflict, db, dump, now, sha, uid

SCOPE={"study":"NCT04305496","population":"PIK3CA/AKT1/PTEN-altered, HR+/HER2- advanced breast cancer",
       "intervention":"capivasertib + fulvestrant","comparator":"placebo + fulvestrant",
       "outcome":"investigator-assessed PFS","analysis":"CAPItello-291; FDA label 2023; Table 7"}
CAP_HASH="87072e909d4e8d7052032f3e27a01d0a7b248f4a0e6c8d12fc5a4b2947afd202"
LOC="FDA 2023 §14 Table 7, PDF page 16"
PARAM_UNITS={'eligible':'persons/year','access':'fraction','share':'fraction','duration':'months','packs':'packs/person-month','price':'RUB/pack','launch':'calendar_month'}
SEMANTIC_STATES=['missing','source_unavailable','unknown','zero','false','not_applicable','conflict','conditional','accepted','stale','withdrawn']
DDL=(
 "CREATE TABLE IF NOT EXISTS knowledge_node(id TEXT PRIMARY KEY,asset TEXT NOT NULL REFERENCES asset,kind TEXT NOT NULL,logical_key TEXT NOT NULL,version INTEGER NOT NULL,recorded TEXT NOT NULL,label TEXT NOT NULL,body TEXT NOT NULL,UNIQUE(asset,kind,logical_key,version))",
 "CREATE TABLE IF NOT EXISTS knowledge_edge(parent TEXT NOT NULL,child TEXT NOT NULL REFERENCES knowledge_node,relation TEXT NOT NULL,created TEXT NOT NULL,PRIMARY KEY(parent,child,relation))",
 "CREATE TABLE IF NOT EXISTS knowledge_state(node TEXT NOT NULL REFERENCES knowledge_node,at TEXT NOT NULL,status TEXT NOT NULL,reason TEXT NOT NULL,PRIMARY KEY(node,at))",
 "CREATE TABLE IF NOT EXISTS knowledge_source_state(observation TEXT NOT NULL REFERENCES observation(id),at TEXT NOT NULL,status TEXT NOT NULL,reason TEXT NOT NULL,PRIMARY KEY(observation,at))",
 "CREATE INDEX IF NOT EXISTS knowledge_edge_child ON knowledge_edge(child)",
 "CREATE INDEX IF NOT EXISTS knowledge_node_asset ON knowledge_node(asset,recorded)",
 "CREATE TABLE IF NOT EXISTS science_receipt(key TEXT PRIMARY KEY,request_hash TEXT NOT NULL,response TEXT NOT NULL)",
)
def init(c):
    for statement in DDL:c.execute(statement)

def iso(value):
    if not isinstance(value,str):raise ValueError("Ожидается дата ISO с часовым поясом")
    if len(value)==10:value+="T23:59:59.999999+00:00"
    date=datetime.fromisoformat(value.replace('Z','+00:00'))
    if date.tzinfo is None:raise ValueError("Укажите часовой пояс")
    return date.astimezone(timezone.utc).isoformat(timespec='microseconds')

def canonical_fact(metric,value,unit,scope):
    return {'metric':metric,'value':value,'unit':unit,'scope':scope}

def trusted_facts(o):
    """Only allowlisted deterministic registry fields and hash-pinned human transcriptions."""
    if o['source']=='PubMed':
        from clinical_papers import trusted_facts as published_facts
        return published_facts(o)
    if o['hash']==CAP_HASH and o['asset']=='capivasertib':
        return [dict(fact=canonical_fact(metric,value,unit,SCOPE),text=text,quote=quote,locator=LOC)
           for metric,value,unit,text,quote in (
             ('pfs_hr',.50,'ratio','CAPItello-291 · отношение рисков ВБП 0,50 (95% ДИ 0,38–0,65).','0.50 (0.38, 0.65)'),
             ('pfs_median_active',7.3,'months','CAPItello-291 · медиана ВБП в группе капивасертиба 7,3 месяца.','7.3 (5.5, 9.0)'),
             ('pfs_median_control',3.1,'months','CAPItello-291 · медиана ВБП в контрольной группе 3,1 месяца.','3.1 (2.0, 3.7)'))]
    if o['hash'] in ('d1908d5e122ba1289c70e2fbf9f4185b32d6a6447c92672101a59b4fd8f1e53b','54cd9855816af3052ed621d37ed476ce69474d3e811fc21a0202b9c2c1cb7fa2'):
        lec=o['asset']=='lecanemab'
        if lec!=(o['hash'].startswith('d1908')):return []
        scope={'study':'NCT03887455' if lec else 'NCT04437511','population':'Clarity AD early confirmed AD' if lec else 'TRAILBLAZER-ALZ 2 combined tau populations','estimand':'adjusted mean change difference vs placebo','time':'18 months' if lec else '76 weeks','outcome':'CDR-SB'}
        value=-.45 if lec else -.70
        return [dict(fact=canonical_fact('cdr_sb_difference',value,'CDR-SB points',scope),text=f"CDR-SB · разница изменения против плацебо {value:g} балла",quote='-0.45' if lec else '-0.70',locator='FDA §14, Study 2 Table 8' if lec else 'FDA §14 Study 1 Table 8')]
    if o['source']=='ClinicalTrials.gov':
        try:
            if sha(o['body'])!=o['hash']:return []
            p=json.loads(o['body'])['protocolSection']
            nct=p['identificationModule']['nctId']
            if not isinstance(nct,str) or not re.fullmatch(r'NCT[0-9]{8}',nct) or o['url']!='https://clinicaltrials.gov/study/'+nct:return []
            status=p['statusModule'];val=status['overallStatus']
            if 'lastUpdatePostDateStruct' not in status:return []
            if val not in {'NOT_YET_RECRUITING','RECRUITING','ENROLLING_BY_INVITATION','ACTIVE_NOT_RECRUITING','SUSPENDED','TERMINATED','COMPLETED','WITHDRAWN','AVAILABLE','NO_LONGER_AVAILABLE','TEMPORARILY_NOT_AVAILABLE','APPROVED_FOR_MARKETING','WITHHELD','UNKNOWN'}:return []
            observed=datetime.fromisoformat(iso(o['captured'])).date()
            for field in ('studyFirstPostDateStruct','lastUpdatePostDateStruct','resultsFirstPostDateStruct'):
                if field in status:
                    posted=status[field]
                    if posted.get('type') not in (None,'ACTUAL') or date.fromisoformat(posted['date'])>observed:return []
        except (ValueError,TypeError,KeyError,AttributeError):return []
        sc={'study':nct,'population':'registered study','as_reported':p.get('statusModule',{}).get('lastUpdatePostDateStruct',{}).get('date')}
        return [dict(fact=canonical_fact('recruitment_status',val,'category',sc),text=f'{nct} · статус реестра {val}',quote=val,locator='protocolSection.statusModule.overallStatus')]
    return []

def validate_claim(payload,source_index,prior_intervals=()):
    """Validate semantics against independently assembled atoms, never against applicant supplied facts."""
    status=payload.get('status','proposed')
    if status not in ('accepted','conditional','proposed','withdrawn','conflict'):raise ValueError("Неизвестный статус утверждения")
    if not isinstance(payload.get('text'),str) or not payload['text'].strip():raise ValueError("Укажите проверяемое утверждение")
    fact=payload.get('fact')
    links=payload.get('links',[])
    if not isinstance(links,list) or len(links)>50:raise ValueError('Некорректный набор оснований')
    start=iso(payload.get('valid_from') or now());end=iso(payload['valid_to']) if payload.get('valid_to') else None
    if end and end<=start:raise ValueError('Некорректный полуоткрытый интервал')
    if status in ('accepted','conditional'):
        for item in prior_intervals:
            old_from=iso(item['valid_from']);old_to=iso(item['valid_to']) if item.get('valid_to') else None
            if (not old_to or start<old_to) and (not end or old_from<end):
                return dict(status='conflict',reasons=['overlapping_versions'],structure_valid=True)
    support=False;refute=False
    for link in links:
        if not isinstance(link,dict) or link.get('relation') not in ('support','refute','derived_from'):raise ValueError('Некорректная связь доказательства')
        src=source_index.get(link.get('observation_id'))
        if not src:continue
        for atom in src.get('facts',[]):
            if atom.get('quote')!=link.get('quote') or atom.get('locator')!=link.get('locator'):continue
            f=atom['fact']
            if not isinstance(fact,dict) or payload.get('scope')!=f.get('scope') or fact.get('scope')!=f.get('scope') or f.get('metric')!=fact.get('metric') or f.get('unit')!=fact.get('unit'):continue
            if dump(f.get('value'))==dump(fact.get('value')) and link['relation']=='support' and payload['text']==atom.get('text'):support=True
            if link['relation']=='refute':refute=True
    if status not in ('accepted','conditional'):return dict(status=status,reasons=[],structure_valid=True)
    if refute:return dict(status='conflict',reasons=['refuting_evidence'],structure_valid=True)
    if not support:return dict(status='insufficient',reasons=['no_entailed_scoped_support'],structure_valid=True)
    return dict(status=status,reasons=[],structure_valid=True)

def node(c,asset,kind,key,label,data,status,parents=(),timestamp=None):
    if not c.execute("SELECT 1 FROM asset WHERE id=?",(asset,)).fetchone():raise KeyError('Досье не найдено')
    version=c.execute("SELECT COALESCE(MAX(version),0)+1 FROM knowledge_node WHERE asset=? AND kind=? AND logical_key=?",(asset,kind,key)).fetchone()[0]
    at=timestamp or now(); nid=uid()
    parents=tuple(parents)
    if kind in ('Calculation','Decision'):
        declared=[{'id':pid,'relation':rel} for pid,rel in sorted(parents)]
        data=dict(data,dependency_manifest={'version':1,'parents':declared,'input_basis':'operator_and_declared_parents'})
    c.execute("INSERT INTO knowledge_node VALUES(?,?,?,?,?,?,?,?)",(nid,asset,kind,key,version,at,label,dump(data)))
    c.execute("INSERT INTO knowledge_state VALUES(?,?,?,?)",(nid,at,status,'initial'))
    for pid,rel in parents:c.execute("INSERT INTO knowledge_edge VALUES(?,?,?,?)",(pid,nid,rel,at))
    return nid

def state_of(c,nid,at=None):
    r=c.execute("SELECT status FROM knowledge_state WHERE node=? AND at<=? ORDER BY at DESC LIMIT 1",(nid,at or now())).fetchone()
    return r[0] if r else None

def source_status(c,source,at):
    r=c.execute("SELECT status FROM knowledge_source_state WHERE observation=? AND at<=? ORDER BY at DESC LIMIT 1",(source,at)).fetchone()
    return r[0] if r else 'archived'

def remaining_claim_support(c,child,removed,at):
    record=c.execute("SELECT asset,body FROM knowledge_node WHERE id=?",(child,)).fetchone()
    claim=json.loads(record['body'])
    candidates=c.execute("SELECT parent FROM knowledge_edge WHERE child=? AND parent<>? AND relation='support' AND created<=?",
                         (child,removed,at)).fetchall()
    if not candidates:return False
    sources={r['id']:r for r in current_sources(c,load_sources(c,record['asset'],at),at)}
    for (parent,) in candidates:
        if not parent.startswith('s:'):
            if state_of(c,parent,at)=='accepted':return True
            continue
        oid=parent[2:]
        if oid not in sources:continue
        if 'links' not in claim and 'source_id' not in claim:
            # Earlier records stored link admission only in the immutable typed edge.
            return True
        if claim.get('source_id')==oid and claim.get('source_hash')==sources[oid]['hash']:
            links=[dict(observation_id=oid,relation='support',quote=claim.get('quote'),locator=claim.get('locator'))]
        else:
            declared=claim.get('links')
            if not isinstance(declared,list):continue
            links=[l for l in declared if isinstance(l,dict) and l.get('observation_id')==oid and l.get('relation')=='support']
        if not links:continue
        try:
            if claim.get('valid_from') and iso(sources[oid]['captured'])>iso(claim['valid_from']):continue
            checked=validate_claim(dict(claim,status='accepted',links=links),
                                   {oid:{'facts':trusted_facts(sources[oid])}})
            if checked['status']=='accepted':return True
        except (ValueError,TypeError,KeyError,AttributeError):
            continue
    return False

def invalidate(c,nid,reason,at=None,root_state='stale'):
    at=at or now();affected=[];queue=deque([nid])
    if nid.startswith('s:'):
        if root_state=='withdrawn':
            copies=c.execute("""SELECT copy.id FROM observation src JOIN observation copy
                          ON copy.asset=src.asset AND copy.hash=src.hash WHERE src.id=? AND src.captured<=?
                          AND copy.captured<=? ORDER BY copy.id""",(nid[2:],at,at)).fetchall()
            if not copies:raise KeyError('Версия источника отсутствует')
            queue=deque('s:'+oid for (oid,) in copies)
            for source in queue:
                if source_status(c,source[2:],at)!='withdrawn':
                    c.execute("INSERT INTO knowledge_source_state VALUES(?,?,?,?)",(source[2:],at,'withdrawn',reason))
                    affected.append(source)
    else:
        current=state_of(c,nid,at)
        if current not in ('stale','withdrawn','contested','superseded'):
            c.execute("INSERT INTO knowledge_state VALUES(?,?,?,?)",(nid,at,root_state,reason))
            affected.append(nid)
    while queue:
        parent=queue.popleft()
        for row in c.execute("SELECT e.child,e.relation,n.kind FROM knowledge_edge e JOIN knowledge_node n ON n.id=e.child WHERE e.parent=? AND e.created<=?",(parent,at)).fetchall():
            child=row['child']
            if row['kind']=='ExpertReview' or state_of(c,child,at) in ('stale','withdrawn','contested','superseded'):continue
            if row['kind']=='ClaimVersion' and row['relation'] in ('cites_unverified','refute'):
                continue
            if row['kind']=='ClaimVersion' and row['relation']=='support' and remaining_claim_support(c,child,parent,at):
                continue
            c.execute("INSERT INTO knowledge_state VALUES(?,?,?,?)",(child,at,'stale',reason))
            queue.append(child);affected.append(child)
    return affected

def observation_changed(c,asset,url,observation_id):
    """Preserve another admitted support; challenge calculations with invalid required inputs."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='knowledge_source_state'").fetchone():return
    at=now()
    withdrawn_copy=c.execute("""SELECT 1 FROM observation o JOIN observation copy
             ON copy.asset=o.asset AND copy.hash=o.hash JOIN knowledge_source_state st ON st.observation=copy.id
             WHERE o.id=? AND st.status='withdrawn' AND st.at=(
                 SELECT MAX(s.at) FROM knowledge_source_state s WHERE s.observation=copy.id AND s.at<=?)
             LIMIT 1""",(observation_id,at)).fetchone()
    if withdrawn_copy:
        invalidate(c,'s:'+observation_id,'withdrawn_source_bytes',at,root_state='withdrawn')
    elif source_status(c,observation_id,at)=='superseded':
        c.execute('INSERT INTO knowledge_source_state VALUES(?,?,?,?)',(observation_id,at,'archived','bytes_reobserved'))
    old=c.execute('SELECT id FROM observation WHERE asset=? AND url=? AND id<>?',(asset,url,observation_id)).fetchall()
    for r in old:
        if source_status(c,r[0],at)!='archived':continue
        c.execute('INSERT INTO knowledge_source_state VALUES(?,?,?,?)',(r[0],at,'superseded','new_source_snapshot'))
        invalidate(c,'s:'+r[0],'new_source_snapshot',at)

def load_sources(c,asset,at):
    has_visits=c.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_visit'").fetchone()
    observed="COALESCE((SELECT MAX(v.at) FROM discovery_visit v WHERE v.observation_id=o.id AND v.at<=?),o.captured)" if has_visits else "o.captured"
    params=(at,asset,at) if has_visits else (asset,at)
    query=f"SELECT o.*,CASE WHEN s.mime='application/json' THEN s.body END AS body,s.mime,{observed} AS last_seen FROM observation o JOIN snapshot s USING(hash) WHERE o.asset=? AND o.captured<=? ORDER BY last_seen,o.id"
    return [dict(r) for r in c.execute(query,params)]

def current_sources(c,rows,at):
    latest={r['url']:r for r in rows}
    return [r for r in latest.values() if source_status(c,r['id'],at)=='archived']

def admit(c,asset):
    """Import the first-seen public source atoms; admissions are dated when checked, never backdated."""
    at=now()
    for r in current_sources(c,load_sources(c,asset,at),at):
        for atom in trusted_facts(r):
            key=r['id']+'|'+atom['fact']['metric']
            existing=c.execute("SELECT id FROM knowledge_node WHERE asset=? AND kind='ClaimVersion' AND logical_key=? ORDER BY version DESC LIMIT 1",(asset,key)).fetchone()
            if existing:
                last=c.execute("SELECT status,reason FROM knowledge_state WHERE node=? ORDER BY at DESC LIMIT 1",(existing[0],)).fetchone()
                if not last or tuple(last)!=('stale','new_source_snapshot'):continue
            data=dict(atom,scope=atom['fact']['scope'],source_hash=r['hash'],source_id=r['id'],origin={'ClinicalTrials.gov':'registry_projection','PubMed':'primary_paper_verified_projection'}.get(r['source'],'curated_benchmark'))
            node(c,asset,'ClaimVersion',key,atom['text'],data,'accepted',[('s:'+r['id'],'support')])

def recheck_public_admissions(c):
    """Quarantine historical machine-admitted assertions no longer entailed by their archived sources."""
    query="""SELECT n.id,n.body,n.asset FROM knowledge_node n
             WHERE n.kind='ClaimVersion' AND json_extract(n.body,'$.origin') IN
             ('registry_projection','primary_paper_verified_projection')"""
    sources={}
    changed=[]
    for row in c.execute(query).fetchall():
        if state_of(c,row['id'])!='accepted':continue
        claim=json.loads(row['body'])
        links=c.execute("""SELECT o.*,s.body,s.mime FROM knowledge_edge e JOIN observation o
                      ON e.parent='s:'||o.id JOIN snapshot s USING(hash)
                      WHERE e.child=? AND e.relation='support' AND o.asset=?""",(row['id'],row['asset'])).fetchall()
        supported=False
        for obs in links:
            key=obs['id']
            if source_status(c,key,now())!='archived':continue
            if key not in sources:sources[key]=trusted_facts(dict(obs))
            if any(atom.get('fact')==claim.get('fact') and atom.get('locator')==claim.get('locator')
                   and atom.get('text')==claim.get('text') for atom in sources[key]):
                supported=True
                break
        if not supported:
            changed.extend(invalidate(c,row['id'],'public_source_admission_rechecked'))
    return changed

def scoped(c,aid,nid,kinds=None):
    r=c.execute('SELECT * FROM knowledge_node WHERE id=? AND asset=?',(nid,aid)).fetchone()
    if not r or kinds and r['kind'] not in kinds:raise KeyError('Узел недоступен в этом досье')
    return dict(r)

def graph(asset,as_of=None,connection=None):
    at=iso(as_of) if as_of else None
    with (nullcontext(connection) if connection is not None else db(True)) as c:
        init(c)
        if not c.execute('SELECT 1 FROM asset WHERE id=?',(asset,)).fetchone():raise KeyError('Досье не найдено')
        if at is None:admit(c,asset)
        at=at or now()
        obs=load_sources(c,asset,at)
        nodes=[dict(id='s:'+r['id'],type='SourceSnapshot',label=r['source']+' · '+json.loads(r['summary']).get('locator',r['id']),status=source_status(c,r['id'],at),hash=r['hash'],url=r['url'],version=r['captured'],data={'observed':r['captured'],'source':r['source'],'locator':json.loads(r['summary']).get('locator')}) for r in obs]
        rows=c.execute("SELECT * FROM knowledge_node WHERE asset=? AND recorded<=? ORDER BY recorded,id",(asset,at)).fetchall()
        for r in rows:
            nodes.append(dict(id=r['id'],type=r['kind'],logical_key=r['logical_key'],label=r['label'],status=state_of(c,r['id'],at),version=r['version'],recorded=r['recorded'],data=json.loads(r['body'])))
        edges=[{'from':r[0],'to':r[1],'relation':r[2]} for r in c.execute("SELECT e.parent,e.child,e.relation FROM knowledge_edge e JOIN knowledge_node n ON n.id=e.child WHERE n.asset=? AND e.created<=?",(asset,at))]
        by_id={n['id']:n for n in nodes}
        presentation=[]
        for edge in edges:
            parent=by_id.get(edge['from'],{})
            child=by_id.get(edge['to'],{})
            if parent.get('type')=='SourceSnapshot' and child.get('type')=='ClaimVersion':
                linkid='link:'+sha(dump(edge).encode())[:24]
                info=child.get('data',{})
                locator=info.get('locator') or next((l.get('locator') for l in info.get('links',[]) if 's:'+str(l.get('observation_id'))==parent['id']),None)
                nodes.append(dict(id=linkid,type='EvidenceLink',label=edge['relation']+' · '+str(locator or 'локатор'),status=parent['status'],version=child['version'],url=parent['url'],data={'relation':edge['relation'],'locator':locator,'source_hash':parent['hash'],'source_id':parent['id'],'claim_id':child['id'],'study_family':(info.get('scope') or {}).get('study')}))
                presentation.extend([{'from':parent['id'],'to':linkid,'relation':'cited_by'},{'from':linkid,'to':child['id'],'relation':edge['relation']}])
            else:presentation.append(edge)
        edges=presentation
        return dict(asset_id=asset,as_of=at,nodes=nodes,edges=edges,revision=sha(dump([(n['id'],n['status']) for n in nodes]).encode())[:16],time_basis='local_observation_and_admission',semantic_states=SEMANTIC_STATES)

def mutate(op,body,action):
    aid=body.get('asset_id');key=body.get('request_id')
    if not isinstance(aid,str) or not isinstance(key,str) or not 1<=len(key)<=128:raise ValueError('Нужны asset_id и request_id')
    fingerprint=sha(dump([op,body]).encode())
    with db(True) as c:
        init(c)
        prev=c.execute('SELECT * FROM science_receipt WHERE key=?',(key,)).fetchone()
        if prev:
            if prev['request_hash']!=fingerprint:raise Conflict('Конфликт ключа операции')
            return json.loads(prev['response'])
        admit(c,aid)
        out=action(c,aid)
        c.execute('INSERT INTO science_receipt VALUES(?,?,?)',(key,fingerprint,dump(out)))
        return out

def text_field(body,key,limit=2500):
    v=body.get(key)
    if not isinstance(v,str) or not 1<=len(v.strip())<=limit:raise ValueError('Укажите поле '+key)
    return v.strip()

def propose_claim(asset_id,key,payload,request_id):
    body=dict(asset_id=asset_id,request_id=request_id,key=key,payload=payload)
    def write(c,aid):
        at=now()
        rows=load_sources(c,aid,at)
        known={r['id'] for r in rows}
        index={r['id']:{'facts':trusted_facts(r),'captured':r['captured']} for r in current_sources(c,rows,at)}
        prior=[]
        for r in c.execute("SELECT id,body FROM knowledge_node WHERE asset=? AND kind='ClaimVersion' AND logical_key=?",(aid,key)):
            version=json.loads(r['body'])
            if version.get('status') not in ('accepted','conditional') or not version.get('valid_from'):continue
            closed=c.execute("SELECT MIN(at) FROM knowledge_state WHERE node=? AND status IN ('stale','contested','withdrawn','superseded')",(r['id'],)).fetchone()[0]
            dates=[t for t in (closed,version.get('valid_to')) if t]
            prior.append(dict(valid_from=version['valid_from'],valid_to=min(dates) if dates else None))
        clean=dict(payload,valid_from=iso(payload.get('valid_from') or now()))
        check=validate_claim(clean,index,prior)
        if check['status'] in ('accepted','conditional') and any(
                l['relation']=='derived_from' and l.get('observation_id') not in index for l in clean.get('links',[])):
            check=dict(status='insufficient',reasons=['required_provenance_unavailable'],structure_valid=True)
        if check['status'] in ('accepted','conditional') and any(index[l['observation_id']]['captured']>clean['valid_from'] for l in clean.get('links',[]) if l.get('observation_id') in index):
            check=dict(status='insufficient',reasons=['historical_availability_unverified'],structure_valid=True)
        links=[]
        for link in clean.get('links',[]):
            if link.get('observation_id') not in known:continue
            relation=link['relation']
            if relation in ('support','refute'):
                single=validate_claim(dict(clean,status='accepted',links=[link]),index)
                expected='accepted' if relation=='support' else 'conflict'
                if single['status']!=expected:relation='cites_unverified'
            links.append(('s:'+link['observation_id'],relation))
        links=list(dict.fromkeys(links))
        clean.update(status=check['status'],reasons=check['reasons'])
        nid=node(c,aid,'ClaimVersion',key,clean['text'],clean,check['status'],links)
        return dict(id=nid,**check)
    return mutate('claim',body,write)

def challenge(body):
    def write(c,aid):
        cid=body['claim_id'];scoped(c,aid,cid,('ClaimVersion',))
        reason=text_field(body,'reason')
        affected=invalidate(c,cid,reason,root_state='contested')
        rid=node(c,aid,'ExpertReview',uid(),'Оспаривание утверждения',{'reason':reason},'recorded',[(cid,'reviews')])
        return dict(id=rid,affected=affected,status='contested')
    return mutate('challenge',body,write)

def assessment_scope(body,aid):
    scope=body.get('assessment_scope')
    if scope is None:return None
    if not isinstance(scope,dict):raise ValueError('Нужен объект области решения')
    keys={'asset_id','route','territory','indication','population','horizon','company','company_version','site'}
    if set(scope)!=keys or scope.get('asset_id')!=aid:raise ValueError('Неполная область решения или другой актив')
    return {k:text_field(scope,k,500) for k in sorted(keys)}

def scoped_key(key, scope):
    if not isinstance(key,str) or not 1<=len(key.strip())<=200:
        raise ValueError('Неверный ключ серии')
    return key + ('@'+sha(dump(scope).encode()) if scope else '')

def preceding(c,aid,kind,key,scope,provided):
    series=scoped_key(key,scope)
    rows=c.execute("SELECT id,body FROM knowledge_node WHERE asset=? AND kind=? AND logical_key IN (?,?) ORDER BY recorded DESC,id DESC",(aid,kind,key,series))
    old=next((r['id'] for r in rows if json.loads(r['body']).get('assessment_scope',json.loads(r['body']).get('scope') if kind=='ClinicalCohort' else None)==scope),None)
    if old!=provided:
        raise Conflict('Версия или область серии отличается. Обновите список.')
    return series,old

def scope_review(body):
    def write(c,aid):
        cid=body['claim_id']
        record=scoped(c,aid,cid,('ClaimVersion',))
        original=json.loads(record['body'])
        correction=body.get('corrected_scope')
        if not isinstance(correction,dict) or not 1<=len(correction)<=24 or any(not isinstance(k,str) or len(k)>80 or not isinstance(v,str) or not 1<=len(v.strip())<=600 for k,v in correction.items()):
            raise ValueError('Укажите структурированную уточнённую область')
        previous=original.get('scope') or (original.get('fact') or {}).get('scope')
        if correction==previous:raise ValueError('Область совпадает с исходной')
        reason=text_field(body,'reason')
        affected=invalidate(c,cid,'scope_review: '+reason,root_state='contested')
        rid=node(c,aid,'ExpertReview',uid(),'Уточнение клинической области',{'claim_id':cid,'previous_scope':previous,'corrected_scope':correction,'reason':reason,'admission':'requires_source_verification'},'proposed',[(cid,'reviews')])
        return {'id':rid,'status':'proposed','affected':affected,'scope':correction}
    return mutate('scope_review',body,write)

def bind(body):
    def write(c,aid):
        target=body.get('target');kind=body.get('kind');unit=body.get('unit')
        if target not in PARAM_UNITS or unit!=PARAM_UNITS[target]:raise ValueError('Несовместимые единица или параметр')
        if kind not in ('assumption','exact'):raise ValueError('Преобразование требует отдельного проверенного метода')
        cid=body.get('claim_id');parents=[];reason=text_field(body,'reason')
        if cid:
            source=scoped(c,aid,cid,('ClaimVersion',));data=json.loads(source['body']);fact=data.get('fact',{})
            if state_of(c,cid)!='accepted':raise Conflict('Основание недоступно для новой привязки')
            if target=='duration' and fact.get('metric','').startswith('pfs'):raise ValueError('PFS не идентифицирует длительность лечения')
            if kind=='exact' and (fact.get('metric')!=target or fact.get('unit')!=unit or body.get('scope')!=fact.get('scope') or fact.get('value')!=body.get('value')):raise ValueError('Не совпадают показатель, значение, единица или популяция')
            parents=[(cid,'context_for_assumption' if kind=='assumption' else 'derived_from')]
        elif kind=='exact':raise ValueError('Точная привязка требует подтверждённого источника')
        val=body.get('value')
        if type(val) not in (int,float) or not math.isfinite(val) or val<0:raise ValueError('Требуется конечное неотрицательное значение')
        if target in ('access','share') and val>1:raise ValueError('Доля от 0 до 1')
        if target in ('duration','launch') and (val!=int(val) or val<1 or (target=='launch' and val>12)):raise ValueError('Неверный месяц')
        key,old=preceding(c,aid,'ParameterBinding',body.get('key') or target,assessment_scope(body,aid),body.get('previous_id'))
        affected=invalidate(c,old,'binding_revised',root_state='superseded') if old else []
        data=dict(assessment_scope=assessment_scope(body,aid),target=target,kind=kind,unit=unit,value=val,reason=reason,scope=body.get('scope'),period=body.get('period'),uncertainty=body.get('uncertainty'),method='calendar-economics',transformation='identity',claim_version=cid)
        nid=node(c,aid,'ParameterBinding',key,f'{target} · {val:g} {unit}',data,'conditional' if kind=='assumption' else 'accepted',parents)
        return dict(id=nid,affected=affected,status='conditional' if kind=='assumption' else 'accepted')
    return mutate('bind',body,write)

def save_cohort(body):
    from clinical_space import cohort_analysis
    def write(c,aid):
        counts={k:body[k] for k in ('total','tested','positive','perfect_test')}
        if counts['perfect_test'] is not True:raise ValueError('Модель требует явного допущения об идеальном тесте')
        result=cohort_analysis(counts)
        year=body.get('year')
        if type(year) is not int or not 1900<=year<=2200:raise ValueError('Укажите год входа когорты')
        scope=assessment_scope(body,aid);reason=text_field(body,'reason');logical=body.get('key') or 'annual_cohort'
        logical,old=preceding(c,aid,'ClinicalCohort',logical,scope,body.get('previous_id'))
        affected=invalidate(c,old,'cohort_revised',root_state='superseded') if old else []
        cohort=node(c,aid,'ClinicalCohort',logical,'Годовая входная когорта',{'counts':counts,'year':year,'scope':scope,'rationale':reason,'interpretation':'operator_assumption'},'conditional')
        lo=counts['positive'];hi=lo+counts['total']-counts['tested']
        data={'target':'eligible','kind':'derived_interval','unit':'persons/year','value':[lo,hi],'counts':counts,'year':year,'assessment_scope':scope,'uncertainty':'identification_bounds','method':'M06','rationale':reason,'definition':'first eligible during the stated calendar year','transformation':'positive + [0, untested]'}
        binding=node(c,aid,'ParameterBinding',logical,'Число подходящих: [%s, %s]'%(lo,hi),data,'conditional',[(cohort,'derived_from')])
        return {'id':cohort,'binding_id':binding,'affected':affected,'bounds':[lo,hi],'analysis':result}
    return mutate('cohort_version',body,write)

@lru_cache(maxsize=1)
def method_pin():
    from pathlib import Path
    import economics_ext,economics_ledger
    modules=(Path(economics_ext.__file__),Path(economics_ledger.__file__))
    files={p.name:sha(p.read_bytes()) for p in modules}
    return {'version':'calendar-ledger/2','sha256':sha(dump(files).encode()),'files':files}

def invalidate_changed_methods(c):
    init(c)
    installed=method_pin()['sha256']
    rows=c.execute("SELECT id,body FROM knowledge_node WHERE kind='Calculation' AND json_extract(body,'$.method_pin.sha256') IS NOT NULL AND json_extract(body,'$.method_pin.sha256')<>?",(installed,)).fetchall()
    for r in rows:
        if state_of(c,r['id']) in ('accepted','conditional'):invalidate(c,r['id'],'installed_method_version_changed')

def calculation(c,aid,body,evaluate,persist=True,prior=None):
    inputs=dict(body.get('inputs',{}));parents=[];targets=set();scope=assessment_scope(body,aid)
    for nid in body.get('binding_ids',[]):
        row=scoped(c,aid,nid,('ParameterBinding',))
        if state_of(c,nid) not in ('accepted','conditional'):raise Conflict('Привязка устарела')
        b=json.loads(row['body']);k=b['target']
        if b.get('assessment_scope') and b['assessment_scope']!=scope:raise ValueError('Привязка относится к другой области решения')
        if k in targets:raise ValueError('Две привязки одного параметра')
        if b['kind']=='derived_interval':
            counts=b['counts'];params={'case_id':'C','population':counts['total'],'tested':counts['tested'],'positive':counts['positive'],'start_year':b['year']}
            if 'eligible' in inputs or any(x in inputs and inputs[x]!=v for x,v in params.items()):raise ValueError('Когорта не совпадает с периодом или исходными данными')
            inputs.update(params)
        else:
            if k in inputs and inputs[k]!=b['value']:raise ValueError('Входные значения противоречат привязке')
            inputs[k]=b['value']
        targets.add(k);parents.append((nid,'derived_from'))
    for cid in body.get('claim_ids',[]):
        scoped(c,aid,cid,('ClaimVersion',))
        if state_of(c,cid)!='accepted':raise Conflict('Клинический контекст требует пересмотра')
        parents.append((cid,'context_only'))
    result=evaluate(inputs)
    data={'assessment_scope':scope,'inputs':inputs,'summary':result['summary'],'identification_bounds':(result.get('identification') or {}).get('bounds'),'method_version':result.get('version','calendar-v2'),'input_hash':sha(dump(inputs).encode()),'result_hash':sha(dump(result).encode()),'interpretation':'conditional_scenario'}
    ident=result.get('identification') or {}
    data['method_pin']=method_pin()
    data['valuation_basis']={'currency':'RUB','start_year':result['inputs']['start_year'],'horizon_months':result['inputs']['horizon_months'],'annual_discount':result['finance'].get('annual_discount'),'finance_basis':result.get('finance_basis'),'discount_clock':'month_end; upfront at time zero'}
    data['ledger_summary']=(result.get('ledger') or {}).get('summary')
    data['endpoint_ledgers']=[{'eligible':e['eligible'],'summary':e['ledger']['summary']} for e in ident.get('endpoints',[]) if e.get('ledger')]
    data['replaces']=prior
    if not persist:return data
    nid=node(c,aid,'Calculation',uid(),'Календарный сценарий',data,'conditional',parents)
    return dict(id=nid,summary=data['summary'],status='conditional')

def save_calculation(body,evaluate):
    return mutate('calculation',body,lambda c,aid:calculation(c,aid,body,evaluate))

def recalculate(body,evaluate):
    accept=body.get('accept_changes',False)
    if type(accept) is not bool:raise ValueError('Неверное подтверждение версии')
    def calculate(c,aid):
        old_id=body['calculation_id']
        old=json.loads(scoped(c,aid,old_id,('Calculation',))['body'])
        inputs=dict(old['inputs']);ids=[];claims=[];changes=[];blockers=[]
        for edge in c.execute("SELECT n.* FROM knowledge_edge e JOIN knowledge_node n ON n.id=e.parent WHERE e.child=? ORDER BY n.recorded",(old_id,)):
            pid=edge['id'];kind=edge['kind'];state=state_of(c,pid)
            if kind=='ClaimVersion':
                if state!='accepted':blockers.append({'id':pid,'reason':'claim_requires_verification','status':state})
                else:claims.append(pid)
                continue
            if kind!='ParameterBinding':continue
            base=json.loads(edge['body']);newid=pid
            if state not in ('accepted','conditional'):
                logical=edge['logical_key']
                suffix='@'+sha(dump(base['assessment_scope']).encode()) if base.get('assessment_scope') else ''
                bare=logical.removesuffix(suffix) if suffix else logical
                current_key=bare+suffix
                rows=c.execute("SELECT id,body FROM knowledge_node WHERE asset=? AND kind='ParameterBinding' AND logical_key IN (?,?) AND recorded>=? ORDER BY recorded DESC,id DESC",(aid,bare,current_key,edge['recorded']))
                row=next((r for r in rows if json.loads(r['body']).get('assessment_scope')==base.get('assessment_scope') and json.loads(r['body']).get('target')==base['target']),None)
                if not row or state_of(c,row['id']) not in ('accepted','conditional'):
                    blockers.append({'id':pid,'reason':'no_current_admissible_binding','status':state})
                    continue
                newid=row['id'];replacement=json.loads(row['body'])
                changes.append({'target':base['target'],'old_id':pid,'new_id':newid,'before':base.get('value'),'after':replacement.get('value'),'unit':base['unit']})
            keys=('case_id','population','tested','positive','start_year') if base['kind']=='derived_interval' else (base['target'],)
            for key in keys:inputs.pop(key,None)
            ids.append(newid)
        outcome={'previous_id':old_id,'changed_inputs':changes,'old_summary':old['summary'],'old_bounds':old.get('identification_bounds'),'blockers':blockers}
        if blockers:return dict(outcome,status='blocked',calculation_id=None,new_summary=None)
        request={'inputs':inputs,'binding_ids':ids,'claim_ids':claims,'assessment_scope':old.get('assessment_scope')}
        updated=calculation(c,aid,request,evaluate,persist=False)
        outcome.update(new_summary=updated['summary'],new_bounds=updated.get('identification_bounds'),old_ledger=old.get('ledger_summary'),new_ledger=updated.get('ledger_summary'),calculation_id=None)
        installed=updated['method_pin']
        if old.get('method_pin')!=installed:
            changes.append({'target':'calculation_method','old_id':old_id,'new_id':installed['sha256'],'before':(old.get('method_pin') or {}).get('sha256'),'after':installed['sha256'],'unit':'source SHA-256'})
        if not changes:return dict(outcome,status='unchanged',calculation_id=old_id)
        if accept:
            current=c.execute("SELECT id FROM knowledge_node WHERE asset=? AND kind='Calculation' AND json_extract(body,'$.replaces')=? AND json_extract(body,'$.result_hash')=? AND json_extract(body,'$.method_pin.sha256')=? ORDER BY recorded DESC",(aid,old_id,updated['result_hash'],installed['sha256'])).fetchone()
            fresh=current[0] if current and state_of(c,current[0]) in ('accepted','conditional') else calculation(c,aid,request,evaluate,prior=old_id)['id']
            return dict(outcome,status='conditional',calculation_id=fresh)
        return dict(outcome,status='preview')
    if accept:return mutate('recalculate',body,calculate)
    with db(True) as c:
        init(c)
        return calculate(c,body['asset_id'])

def save_decision(body):
    def write(c,aid):
        data={k:text_field(body,k) for k in ('route','reason','risk','missing','next_step','revisit')}
        calc=body['calculation_id'];calc_info=json.loads(scoped(c,aid,calc,('Calculation',))['body']);scope=assessment_scope(body,aid) or calc_info.get('assessment_scope')
        if calc_info.get('assessment_scope') and scope!=calc_info['assessment_scope']:raise ValueError('Область решения отличается от расчёта')
        if scope and scope['route']!=data['route']:raise ValueError('Маршрут решения отличается от области расчёта')
        data['assessment_scope']=scope
        if state_of(c,calc) not in ('conditional','accepted'):raise Conflict('Пересчитайте устаревший сценарий')
        if scope and body.get('territory') and scope['territory']!=body['territory']:raise ValueError('Территория не совпадает с областью решения')
        data.update(territory=(scope or {}).get('territory') or body.get('territory') or 'RU',scope=text_field(body,'scope') if body.get('scope') else 'Досье '+aid,expert_status='operator_review_recorded')
        nid=node(c,aid,'Decision',uid(),data['route'],data,'conditional',[(calc,'informs')])
        return dict(id=nid,status='conditional',expert_status=data['expert_status'])
    return mutate('decision',body,write)

