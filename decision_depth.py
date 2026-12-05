"""Candidate-scoped iterative follow-up. Every recorded action calls an actual reader or calculation."""
from pathlib import Path
from collections import Counter
import hashlib
import json
from contextlib import closing
import sqlite3
import threading
import time

import ask_runtime
import decision_clinic
import decision_lit_search
import query_engine
import query_indications
import store

SCHEMA='candidate-research/1'
MAX_ACTIONS=4
MAX_LITERATURE=2
MAX_MODEL_PER_RUN=2
GOALS={
    'registry_snapshot':'Восстановить датированную запись недоступного протокола.',
    'protocol_verification':'Найти независимый отчёт о фактическом проведении исследования.',
    'cohort_scope':'Найти первичный источник для запрошенной когорты.',
    'primary_publication':'Найти первичный отчёт по выбранному протоколу и кандидату.',
    'incomplete_search':'Продолжить библиографическую выдачу после ограничения или неполного ответа.',
    'safety_evidence':'Найти публикацию о безопасности для нужного кандидата и протокола.',
    'eu_indication':'Сверить точное название и датированные записи о препарате в реестре EMA.',
    'regulatory_scope':'Сверить утверждённые в США показание и схему с досье.',
}


class ModelBudget:
    def __init__(self, maximum=MAX_MODEL_PER_RUN, directory=None):
        self.remaining=maximum
        self.maximum=maximum
        self.lock=threading.Lock()
        self.path=Path(directory)/'adaptive-model-budget.json' if directory else None
        if self.path:self.path.parent.mkdir(parents=True,exist_ok=True)

    def take(self):
        with self.lock:
            if self.path:
                import fcntl,uuid,os
                with self.path.with_suffix('.lock').open('a') as lease:
                    fcntl.flock(lease,fcntl.LOCK_EX)
                    state=json.loads(self.path.read_text()) if self.path.exists() else dict(maximum=self.maximum,reserved_calls=0)
                    if state['maximum']!=self.maximum:raise ValueError('Saved adaptive budget cannot be reset')
                    if state['reserved_calls']>=self.maximum:return False
                    state['reserved_calls']+=1
                    tmp=self.path.with_name('.'+self.path.name+uuid.uuid4().hex)
                    tmp.write_text(json.dumps(state));os.replace(tmp,self.path)
                    self.remaining=self.maximum-state['reserved_calls']
                    return True
            if not self.remaining:return False
            self.remaining-=1
            return True


def now_ms(start):
    return round((time.monotonic()-start)*1000)


def archive(nct,end):
    """Only exact, dated and hash-checked public CT.gov snapshots, opened read-only."""
    path=store.DATA/'radar.sqlite3'
    if not path.is_file():return None
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        state=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='knowledge_source_state'").fetchone()
        url='https://clinicaltrials.gov/study/'+nct
        rows=db.execute("""SELECT o.id,o.hash,o.captured,s.body FROM observation o JOIN snapshot s ON s.hash=o.hash
                           WHERE o.url=? AND o.source='ClinicalTrials.gov' AND substr(o.captured,1,10)<=?
                           ORDER BY o.captured DESC LIMIT 8""",(url,end))
        for oid,sha,captured,body in rows:
            if not isinstance(body,bytes) or len(body)>decision_clinic.LIMIT or hashlib.sha256(body).hexdigest()!=sha:continue
            if state:
                flag=db.execute("SELECT status FROM knowledge_source_state WHERE observation=? AND substr(at,1,10)<=? ORDER BY at DESC LIMIT 1",(oid,end)).fetchone()
                if flag and flag[0]!='archived':continue
            try:
                study=decision_clinic._parse(json.loads(body),nct,end)
            except (TypeError,KeyError,ValueError):continue
            if not study.get('error'):
                return dict(study,source_sha256=sha,archive_captured=captured)
    return None


def label_scope(card):
    from decision_industry import documented_actions
    scope=card['research_scope'];q=scope['query'];candidate=scope['candidate']
    names=list(dict.fromkeys([candidate['name'],*candidate['aliases']]))
    actions={}
    for name in names:
        for record in documented_actions(name,q['end']):
            source=record.get('source') or {}
            key=record.get('application'),record.get('date'),source.get('url')
            if not source.get('url') or key in actions:continue
            population=record.get('population') or ''
            actions[key]=dict(date=record.get('date'),jurisdiction=record.get('jurisdiction'),regimen=record.get('regimen') or [],
                              population=population,source_url=source['url'],application=record.get('application'),
                              indication_match=bool(q['indication'] and query_indications.indication_basis(q['indication'],[population])),
                              candidate_effect_verified=False)
    return dict(records=list(actions.values()),matches=sum(v['indication_match'] for v in actions.values()),
                note='Решение FDA касается указанной схемы в США. Совпадение показания требует сверки линии и состава.')


def _paper_gap(card):
    scope=card['research_scope'];papers=card['papers'];statuses=scope['cohort_status']
    if scope.get('protocol_checks'):
        return 'protocol_verification',next(iter(scope['protocol_checks']))
    mixed=next((n for n,s in statuses.items() if s in ('mixed_indications','cohort_unverified')),None)
    focus=card['triage'].get('study')
    if mixed and not focus:return 'cohort_scope',mixed
    primary={n for p in papers.get('papers',[]) if p.get('relationship')=='primary_candidate' and p.get('population_scope')=='matched'
             for n in p.get('matched_ncts',[])}
    if focus and focus not in primary:return 'primary_publication',focus
    numeric=set((card.get('quantitative_analysis') or {}).get('gap_codes') or [])
    if focus in primary and numeric.intersection(('candidate_safety_missing','safety_comparison_unavailable')):
        return 'safety_evidence',focus
    search=papers.get('search') or {}
    if search.get('complete') is False or search.get('truncated') or papers.get('status') in ('unavailable','partial','bounded_empty'):
        return 'incomplete_search',focus or next(iter(scope['ncts']),None)
    if mixed and mixed not in primary:return 'cohort_scope',mixed
    return None


def options(card):
    scope=card['research_scope'];q=scope['query'];out=[]
    for n,status in scope['cohort_status'].items():
        if status=='registry_unavailable':out.append(('registry_archive','registry_snapshot',n))
    gap=_paper_gap(card)
    # Legacy snapshots and externally supplied benchmark adapters have no live search cursor or acquisition receipt.
    if gap and ((card['papers'].get('search') or {}).get('stages') or card['papers'].get('status')=='unavailable'):
        out.append(('focused_literature',*gap))
    reg=card['industry'].get('regulatory') or {}
    if q['indication'] and (not q['countries'] or 'US' in q['countries']) and (
            reg.get('documented_actions') or (reg.get('metrics') or {}).get('fda_matches')):
        out.append(('regulatory_label','regulatory_scope',None))
    if scope['candidate'].get('identity_class')=='product' and scope['candidate'].get('kind')!='unknown':
        out.append(('eu_registry','eu_indication',None))
    return out


def _model(plan,choices,budget,card):
    if not budget or plan['model']['state']!='not_needed':return choices[0]
    eligible=[o for o in choices if o[0]!='eu_registry']
    if {o[0] for o in eligible}!={'focused_literature','regulatory_label'}:return choices[0]
    if choices[0][1] in ('protocol_verification','cohort_scope'):return choices[0]
    directory=query_engine.RUNTIME
    if not (directory/'model.gguf').is_file() or not (directory/'node_modules/node-llama-cpp/dist/index.js').is_file():
        plan['model']['state']='unavailable';return choices[0]
    if not budget.take():
        plan['model']['state']='run_budget';return choices[0]
    scope=card['research_scope']
    facts=dict(indication=scope['query']['indication'],countries=scope['query']['countries'],phase=card['context'].get('phase'),
               portfolio_action=card['triage']['bucket'],bibliography_status=card['papers'].get('status'),
               trial_count=len(scope['ncts']),quantitative_gaps=card['quantitative_analysis'].get('gap_codes',[]),
               fda_applications=(card['industry']['regulatory'].get('metrics') or {}).get('fda_matches'),
               choices=[{'tool':tool,'gap':code} for tool,code,_ in eligible])
    @ask_runtime.tracked
    def choose(receipt):
        return query_engine.model('Choose one permitted follow-up for a portfolio evidence review. Output exactly one tool key. '
                                  'Do not interpret clinical benefit.',json.dumps(facts,ensure_ascii=False),
                                  16,stage='candidate_next_tool')
    receipt={};started=time.monotonic()
    value=choose(receipt).strip()
    model=receipt['runtime']['model']
    plan['model'].update(name=model.get('loaded_model') or model['label'],state=model['state'],calls=model['calls'])
    chosen=next((o for o in eligible if o[0]==value),None)
    plan['steps'].append(dict(tool='local_planner',kind='local_model',goal='Выбрать порядок двух допустимых проверок.',
                              gap='tool_priority',nct=None,status='selected' if chosen else 'fallback',
                              result=dict(choice=chosen[0] if chosen else None,allowed=[o[0] for o in eligible]),elapsed_ms=now_ms(started)))
    return chosen or choices[0]


def quantitative(card,studies,plan):
    import decision_quantitative
    start=time.monotonic()
    status='completed'
    try:
        result=decision_quantitative.analyze(card,studies)
    except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
        status='unavailable'
        result=dict(status=status,gap_codes=['quantitative_unavailable'],gaps=['Для численного разбора не хватило проверяемых данных.'],
                    error=type(exc).__name__,affects_strategy_scores=False)
    card['quantitative_analysis']=result
    plan['steps'].append(dict(tool='quantitative_analysis',kind='calculation',goal='Проверить численные эффекты, безопасность, рыночные входы и срок пересмотра.',
                              gap='quantitative_coverage',nct=card['triage'].get('study') or None,status=status,
                              result=dict(gap_codes=result.get('gap_codes') or []),elapsed_ms=now_ms(start)))


def execute(card,studies,rebuild,model_budget=None):
    """Reassess actual gaps after each follow-up and rebuild clinical decisions from changed inputs."""
    scope=card['research_scope'];mode=scope['query']['mode']
    plan=dict(schema=SCHEMA,mode=mode,steps=[],remaining=[],limits=dict(max_actions=MAX_ACTIONS,max_focused_searches=MAX_LITERATURE,max_model_per_run=MAX_MODEL_PER_RUN),
              model=dict(name='Qwen3-4B',state='not_needed',calls=[]))
    if mode not in ('full','deep'):
        plan.update(status='skipped',stop=dict(code='fast_mode',text='FAST завершил первичный скрининг. Дополнительные проверки относятся к FULL.'))
        card['research_plan']=plan
        return card
    quantitative(card,studies,plan)
    attempted=set();outcomes={};eu=None
    for ix in range(MAX_ACTIONS):
        import research_jobs
        research_jobs.checkpoint()
        literature_count=sum(o[0]=='focused_literature' for o in attempted)
        available=[o for o in options(card) if o not in attempted and
                   (o[0]!='focused_literature' or literature_count<MAX_LITERATURE)]
        if not available:break
        ema=next((o for o in available if o[0]=='eu_registry'),None)
        chosen=ema if ix==MAX_ACTIONS-1 and ema else _model(plan,available,model_budget,card)
        tool,code,nct=chosen
        attempted.add(chosen);start=time.monotonic();result={};status='unavailable';next_card=None;recalculate=False;performed=True
        try:
            if tool=='registry_archive':
                result=dict(transport='local_snapshot',requests=0)
                restored=archive(nct,scope['query']['end'])
                status='found' if restored else 'not_found'
                if restored:
                    result.update(source_url=restored['url'],source_version=restored['updated'],sha256=restored['source_sha256'])
                    recovered=dict(studies,**{nct:restored})
                    next_card=rebuild(recovered,card['papers'],True)
                    studies=recovered;recalculate=True
            elif tool=='regulatory_label':
                result=label_scope(card);result.update(transport='dated_label_catalogue',requests=0)
                status='found' if result['records'] else 'not_found'
            elif tool=='eu_registry':
                import decision_eu_registry
                eu=decision_eu_registry.assess(scope['candidate']['name'],scope['query']['end'])
                status=eu.get('status') or 'unavailable'
                metrics=eu.get('metrics') or {}
                result=dict(matches=metrics.get('matches'),scanned=metrics.get('scanned'),snapshot=metrics.get('snapshot'),
                            jurisdiction='EU',summary=eu.get('text'),sources=eu.get('sources',[])[:3],transport='shared_public_index')
            else:
                extra=decision_lit_search.deepen(card['papers'],card['research_scope'],card['clinical'],gap=dict(code=code,nct=nct))
                receipt=extra.get('deepening') or {}
                status=receipt.get('status') or 'unavailable'
                result={k:receipt[k] for k in ('reason','new_refs','requests','elapsed_ms','remaining','cache_hits','provider','source_urls','source_ids') if k in receipt}
                performed=bool(receipt.get('requests') or receipt.get('cache_hits') or receipt.get('new_refs'))
                if receipt and any(extra.get(k)!=card['papers'].get(k) for k in ('papers','protocol_papers','sources','metrics','status')):
                    next_card=rebuild(studies,extra,False)
                elif receipt:
                    card['papers']=extra
            if next_card is not None:
                before=card['quantitative_analysis']
                recalculate=recalculate or next_card['evidence']!=card['evidence'] or next_card['triage'].get('change_if')!=card['triage'].get('change_if')
                card=next_card;scope=card['research_scope']
                if not recalculate:card['quantitative_analysis']=before
        except (research_jobs.Cancelled,research_jobs.Paused):raise
        except Exception as exc:
            status='unavailable';result=dict(error=type(exc).__name__)
        if tool=='eu_registry' and eu is None:
            eu=dict(status='unavailable',text='Не получен ответ реестра EMA.',review='Охват неизвестен.',records=[],sources=[],metrics=dict(matches=None,scope='EU_centralised'))
        outcomes[chosen]=status
        plan['steps'].append(dict(tool=tool,kind='source',goal=GOALS[code],gap=code,nct=nct,status=status,result=result,executed=performed,elapsed_ms=now_ms(start)))
        if recalculate:quantitative(card,studies,plan)
    if eu is not None:card['industry']['eu_regulatory']=eu
    open_gaps=[]
    paper_gap=_paper_gap(card)
    if paper_gap and not any(o[0]=='focused_literature' for o in options(card)):
        code,nct=paper_gap
        open_gaps.append(dict(code=code,nct=nct,text=GOALS[code]))
    for tool,code,nct in options(card):
        state=outcomes.get((tool,code,nct))
        if tool=='regulatory_label' and state=='found':continue
        if tool=='eu_registry' and state in ('matched','no_exact_match'):continue
        open_gaps.append(dict(code=code,nct=nct,text=GOALS[code]))
    quantitative_result=card['quantitative_analysis']
    for ix,code in enumerate(quantitative_result.get('gap_codes') or []):
        gaps=quantitative_result.get('gaps') or []
        text=gaps[ix] if ix<len(gaps) and isinstance(gaps[ix],str) else code
        open_gaps.append(dict(code=code,nct=card['triage'].get('study') or None,text=text))
    plan['remaining']=open_gaps
    if not open_gaps:
        stop=('covered','Доступные источники ответили на выбранные вопросы.')
    elif len(attempted)>=MAX_ACTIONS and any(o not in attempted for o in options(card)):
        stop=('action_limit','Достигнут лимит дополнительных действий на кандидата. Сохранены открытые вопросы.')
    elif any(s in ('unavailable','unavailable_as_of','partial','budget','error','timeout') for s in outcomes.values()):
        stop=('source_limit','Источник или лимит поиска оставил вопросы открытыми.')
    else:
        stop=('evidence_gap','Проверены доступные пути. Для оставшихся вопросов нужны новые данные или экспертная сверка.')
    plan['status']='limited' if open_gaps else 'completed'
    plan['stop']=dict(code=stop[0],text=stop[1])
    card['research_plan']=plan
    return card


def metered_total(records,key):
    values=[row.get(key) for row in records]
    return sum(values) if all(type(v) is int for v in values) else None


def summary(plan):
    steps=plan['steps'];done=[s for s in steps if s.get('executed') is not False];sources=[s for s in done if s['kind']=='source']
    calls=[c for c in plan['model'].get('calls') or [] if c.get('status') in ('used','failed')]
    return dict(status=plan['status'],mode=plan['mode'],actions=len(done),attempts=len(steps),source_actions=len(sources),
                model_calls=len(calls),metered_calls=sum(all(type(c.get(k)) is int for k in ('input_tokens','output_tokens')) for c in calls),
                model_successes=sum(c.get('status')=='used' for c in calls),
                input_tokens=metered_total(calls,'input_tokens'),output_tokens=metered_total(calls,'output_tokens'),
                next=(next(iter(plan['remaining']),{}) or {}).get('text'),stop=plan['stop']['text'],remaining=len(plan['remaining']))


def aggregate(rows):
    reports=[r['research_depth'] for r in rows if r.get('research_depth')]
    counts=Counter(r['mode'] for r in reports)
    return dict(reported=len(reports),full=counts['full'],fast=counts['fast'],
                input_tokens=metered_total(reports,'input_tokens'),output_tokens=metered_total(reports,'output_tokens'),
                **{k:sum(r.get(k,0) for r in reports) for k in ('actions','source_actions','model_calls','model_successes','metered_calls')})
