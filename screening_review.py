"""Credential-scoped blind screening on an immutable sampled audit. No external messages."""
import hashlib
import json

import expert_desk as desk
import screening_audit as audit

ROLES = {"screen": "screen_assignee", "adjudication": "adjudicator"}
PROVENANCE = "separate_request_scoped_reviewer_credentials; identities_pinned_by_local_administrator"
LIMIT = "Подтверждена отправка по разным назначенным локальным ключам. Личности держателей и отсутствие сговора устанавливаются вне приложения."


def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS screening_assignment(
        audit_id TEXT NOT NULL REFERENCES screening_audit(id), role TEXT NOT NULL,
        request_id TEXT NOT NULL UNIQUE REFERENCES expert_request(id), assignee TEXT NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY(audit_id,role), UNIQUE(audit_id,assignee))""")
    c.execute("""CREATE TABLE IF NOT EXISTS screening_verified(
        audit_id TEXT NOT NULL, role TEXT NOT NULL, record_id TEXT NOT NULL,
        credential_id TEXT NOT NULL REFERENCES expert_credential(id), submitted TEXT NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY(audit_id,role,record_id), FOREIGN KEY(audit_id,role) REFERENCES screening_assignment(audit_id,role))""")
    for table in ("screening_assignment", "screening_verified"):
        for action in ("UPDATE", "DELETE"):
            c.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_block_{action} BEFORE {action} ON {table}
                          BEGIN SELECT RAISE(ABORT,'immutable screening review'); END""")


def _audit(c, aid):
    aid=desk.identifier(aid)
    row=c.execute("SELECT payload FROM screening_audit WHERE id=?",(aid,)).fetchone()
    if row is None:desk.fail(404,"Аудит не найден.")
    a=json.loads(row[0])
    if a["id"]!=aid or audit.digest([a["frame"],a["context"]])!=a["frame_sha256"]:
        desk.fail(409,"Нарушена целостность основы аудита.")
    return a


def _assignments(c, aid):
    return [dict(row) for row in c.execute("""SELECT s.role,s.request_id,s.assignee,r.status,r.rev AS request_revision
        FROM screening_assignment s JOIN expert_request r ON r.id=s.request_id
        WHERE s.audit_id=? ORDER BY CASE s.role WHEN 'screen' THEN 0 ELSE 1 END""",(aid,))]


def _halted(assignments):
    return any(s["status"] in ("returned","withdrawn") for s in assignments)


def _all_notes(c, aid):
    return [json.loads(row[0]) for row in c.execute("SELECT payload FROM screening_verified WHERE audit_id=? ORDER BY record_id,role",(aid,))]


def _status(c, a):
    jobs=_assignments(c,a['id'])
    notes=_all_notes(c,a['id'])
    halted=_halted(jobs)
    eligible={} if halted else {n['record_id']:n['decision'] for n in notes if n['role']=='adjudication'}
    legacy=c.execute("SELECT count(*) FROM screening_judgment WHERE audit_id=?",(a['id'],)).fetchone()[0]
    return dict(id=a['id'],frame_sha256=a['frame_sha256'],provenance=PROVENANCE,attestation_limit=LIMIT,
                status='closed_after_return_or_withdrawal' if halted else 'assigned' if jobs else 'unassigned',
                assignments=[dict(j,credential_role='clinical') for j in jobs],judgments=notes,legacy_attributed_count=legacy,
                progress=dict(sampled=len(a['sample']),screened=sum(n['role']=='screen' for n in notes),
                              adjudicated=sum(n['role']=='adjudication' for n in notes),unresolved=sum(d=='unresolved' for d in eligible.values())),
                estimates=audit.estimates(a['frame'],a['design']['strata'],a['sample'],eligible))


def operator_action(op,body,db_path):
    """Authenticated operator plane only. An assignment never issues a reviewer credential."""
    if op not in ('status','assign'):desk.fail(404,'Неизвестная операция аудита.')
    required=('id',) if op=='status' else ('id','asset_id','dossier_revision','due_at','revisit_on')
    desk.fields(body,required)
    with desk._transaction(db_path,op=='assign') as c:
        a=_audit(c,body['id'])
        if op=='status':return _status(c,a)
        owners=[desk.reviewer_id(a[key]) for key in ROLES.values()]
        if owners[0].casefold()==owners[1].casefold():desk.fail(400,'Требуются два различных персональных назначения.')
        if not a['sample']:desk.fail(409,'В зафиксированной выборке нет записей.')
        scope=dict(asset_id=desk.identifier(body['asset_id']),dossier_revision=desk.rev(body['dossier_revision']),
                   due_at=desk.serial(desk.clock(body['due_at'])),revisit_on=desk.day(body['revisit_on']))
        old=c.execute('SELECT payload FROM screening_assignment WHERE audit_id=?',(a['id'],)).fetchall()
        if old:
            if len(old)!=2 or any(json.loads(row[0])!=scope for row in old):desk.fail(409,'Назначение уже закреплено с другими полями.')
            return _status(c,a)
        if desk.clock(scope['due_at'])<=desk.utcnow():desk.fail(400,'Срок назначения уже прошёл.')
        for role,owner in zip(ROLES,owners):
            request=desk._create(c,dict(**scope,role='clinical',assignee=owner,territory='Реестр ClinicalTrials.gov',
                indication='Аудит архивного скрининга',as_of=a['context']['after'][:10],source_ref=a['frame_sha256'],
                decision_ref=a['id'],question=a['rubric'],missing_evidence='Самостоятельная разметка закреплённой выборки.',
                decision='Оценить релевантность каждой назначенной записи.',challenge='Неопределённость сохранить как отдельный исход.'))
            c.execute('INSERT INTO screening_assignment VALUES(?,?,?,?,?)',(a['id'],role,request['id'],owner,desk.packed(scope)))
        return _status(c,a)


def _authorized(c,ident,requested):
    if requested is not None and desk.identifier(requested)!=ident['request_id']:desk.fail(404,'Назначение недоступно.')
    job=c.execute('SELECT audit_id,role,assignee FROM screening_assignment WHERE request_id=?',(ident['request_id'],)).fetchone()
    if not job:desk.fail(404,'Назначение недоступно.')
    r=desk._get(c,ident['request_id'])
    if (r['assignee'],r['role'])!=(ident['reviewer'],'clinical') or (job['assignee'],ident['role'])!=(ident['reviewer'],'clinical'):
        desk.fail(404,'Назначение недоступно.')
    jobs=_assignments(c,job['audit_id'])
    if len(jobs)!=2 or _halted(jobs) or r['status'] not in ('open','responded'):
        desk.fail(403,'Приём по назначению закрыт.')
    desk._match_dossier(c,r)
    a=_audit(c,job['audit_id'])
    if a[ROLES[job['role']]]!=ident['reviewer']:desk.fail(403,'Роль не соответствует замороженному аудиту.')
    return ident,r,a,job['role']


def _archive_fields(c,ref):
    # Only the immutable public registry observation pinned to this sampled row is available.
    if not all(isinstance(ref.get(k),str) for k in ('observation_id','hash','url')):return None
    row=c.execute('''SELECT s.body FROM observation o JOIN snapshot s ON s.hash=o.hash
                     WHERE o.id=? AND o.hash=? AND o.url=?''',(ref['observation_id'],ref['hash'],ref['url'])).fetchone()
    if not row or hashlib.sha256(row[0]).hexdigest()!=ref['hash']:return None
    try:protocol=json.loads(row[0])['protocolSection']
    except (ValueError,TypeError,KeyError):return None
    design=protocol.get('designModule',{})
    return dict(title=protocol.get('identificationModule',{}).get('briefTitle'),conditions=protocol.get('conditionsModule',{}).get('conditions',[]),
                study_type=design.get('studyType'),phases=design.get('phases',[]),enrollment=design.get('enrollmentInfo'),
                recruitment_status=protocol.get('statusModule',{}).get('overallStatus'))


def _worklist(c,a,r,role,notes):
    drawn={item['record_id'] for item in a['sample']}
    done={(n['record_id'],n['role']) for n in notes}
    items=[]
    for row in a['frame']:
        rid=row['record_id']
        if rid not in drawn or (role=='adjudication' and (rid,'screen') not in done):continue
        ref={k:row['source_ref'][k] for k in ('source','url','hash','captured','observation_id','locator') if k in row['source_ref']}
        items.append(dict(record_id=rid,name=row['name'],url=row['url'],source_ref=ref,archived_trial=_archive_fields(c,ref),submitted=(rid,role) in done))
    return dict(id=a['id'],request_id=r['id'],role=role,frame_sha256=a['frame_sha256'],rubric=a['rubric'],status=r['status'],due_at=r['due_at'],items=items)


def reviewer_action(op,body,bearer,db_path):
    if op not in ('screen-worklist','screen-label'):desk.fail(404,'Неизвестная операция рецензента.')
    with desk._transaction(db_path,op=='screen-label') as c:
        ident=desk._identity(c,bearer)
        if op=='screen-worklist':desk.fields(body,(),('request_id',))
        else:desk.fields(body,('request_id','frame_sha256','record_id','decision','rationale','evidence_ref','evidence_note'))
        ident,r,a,role=_authorized(c,ident,body.get('request_id'))
        notes=_all_notes(c,a['id'])
        if op=='screen-worklist':return _worklist(c,a,r,role,notes)
        if body['frame_sha256']!=a['frame_sha256']:desk.fail(412,'Основа аудита изменилась.')
        rid=desk.identifier(body['record_id'])
        if rid not in {i['record_id'] for i in a['sample']}:desk.fail(404,'Запись не входит в назначенную выборку.')
        # The source locator may be shared; each person submits their own signed-in assessment.
        evidence=dict(rationale=desk.label(body['rationale'],1500),evidence_ref=desk.label(body['evidence_ref'],600),evidence_note=desk.label(body['evidence_note'],2000))
        digest=hashlib.sha256(desk.packed(evidence).encode()).hexdigest()
        decision=desk.enum(body['decision'],audit.DECISIONS)
        mine=next((n for n in notes if (n['record_id'],n['role'])==(rid,role)),None)
        if mine:
            if (mine['evidence_sha256'],mine['decision'])!=(digest,decision):desk.fail(409,'Отправленная разметка неизменяема.')
            return dict(record_id=rid,role=role,state='recorded',replayed=True)
        if r['status']!='open':desk.fail(409,'Приём по назначению закрыт.')
        if role=='adjudication':
            first=next((n for n in notes if (n['record_id'],n['role'])==(rid,'screen')),None)
            if not first:desk.fail(409,'Первичная разметка записи ещё не получена.')
            if first['evidence_sha256']==digest:desk.fail(409,'Нужно самостоятельное обоснование арбитра.')
        at=desk.serial(desk.utcnow())
        note=dict(id=a['id'],frame_sha256=a['frame_sha256'],record_id=rid,role=role,reviewer=ident['reviewer'],credential_id=ident['id'],
                  request_id=r['id'],decision=decision,**evidence,evidence_sha256=digest,submitted=at,provenance=PROVENANCE)
        c.execute('INSERT INTO screening_verified VALUES(?,?,?,?,?,?)',(a['id'],role,rid,ident['id'],at,desk.packed(note)))
        if 1+sum(n['role']==role for n in notes)==len(a['sample']):
            receipt=dict(position=None,statement='Все назначенные записи размечены.',evidence_refs=[a['id']],reviewer=ident['reviewer'],
                         role='clinical',credential_id=ident['id'],at=at,reviewed_request_revision=r['revision'],reviewed_dossier_revision=r['scope']['dossier_revision'])
            r.update(latest_response=receipt,status='responded',revision=r['revision']+1,updated_at=at)
            desk._save(c,r,'screening_complete','reviewer',ident['reviewer'],receipt)
        return dict(record_id=rid,role=role,state='recorded',replayed=False)
