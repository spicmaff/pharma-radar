"""Event scope and dated ClinicalTrials.gov postings used by discovery and replay."""
from collections import defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path
from hashlib import sha256
import json
import re


POSTINGS = {
    'resultsFirstPostDateStruct': 'trial_results',
    'studyFirstPostDateStruct': 'trial_first',
    'lastUpdatePostDateStruct': 'trial_update',
}
REGULATORY_CLASSES = {
    'marketing_authorization': r'одобрен|разрешени\w* на продаж',
    'submission': r'подач\w* заяв|подан\w* заяв|пода[нл]\w* заяв',
    'application_acceptance': r'принят\w* заяв|приня\w* к рассмотрени',
    'new_indication': r'нов\w* показани|расшир\w* показани',
    'refusal': r'отказ',
    'withdrawal': r'отзыв|отозван',
}


def phases_in(question):
    text = question.casefold()
    token = r'(?:iii|ii|i|[123]|перв\w*|втор\w*|трет\w*)'
    separator = r'(?:\s*(?:[/,—–-]|и(?:ли)?)\s*)'
    sequence = token+'(?:'+separator+token+')*'
    matches = re.findall(r'\bфаз\w*\s+('+sequence+r')\b|\b('+sequence+r')\s+фаз\w*',text)
    phases = set()
    for before, after in matches:
        expr = before or after
        for word in re.findall(token,expr):
            if word in ('i','1') or word.startswith('перв'):
                phases.add('PHASE1')
            elif word in ('ii','2') or word.startswith('втор'):
                phases.add('PHASE2')
            else:
                phases.add('PHASE3')
        if re.search(r'(?:\bi\b|\b1\b)\s*[—–-]\s*(?:iii|3)\b',expr):
            phases.add('PHASE2')
    if re.search(r'ранн\w* фаз',text):
        phases.update(['PHASE1','PHASE2'])
    return sorted(phases)


def scope(question, phases, params, previous=None):
    text = question.casefold()
    subtypes = [k for k, pattern in REGULATORY_CLASSES.items() if re.search(pattern, text)]
    regulatory = bool(subtypes or re.search(r'\bрегистраци\w*\b(?!\s+(?:исследован|протокол|испытани))|\b(?:fda|nmpa|pmda)\b', text))
    clinical = bool(re.search(r'клиническ|исследован|испытани|протокол|результат|фаз', text))
    if re.search(r'только (?:одобрен|регистрац|fda)', text):
        classes = ['regulatory']
    elif clinical or regulatory:
        classes = (['clinical'] if clinical else []) + (['regulatory'] if regulatory else [])
    else:
        classes = (previous or {}).get('event_classes') or (['clinical'] if phases else ['clinical','regulatory'])
    requested_phases=phases_in(question) or list(phases) or (previous or {}).get('phases',[])
    return dict(params, phases=requested_phases if 'clinical' in classes else [], event_classes=classes,
                regulatory_classes=(subtypes or (None if regulatory else (previous or {}).get('regulatory_classes')) or list(REGULATORY_CLASSES))
                if 'regulatory' in classes else [])


def phase_matches(values, requested):
    if not requested:
        return True
    return bool(set(values) & set(requested) or 'PHASE1' in requested and 'EARLY_PHASE1' in values)


def posted(value):
    value = value or {}
    day = value.get('date')
    if value.get('type') not in (None, 'ACTUAL') or not isinstance(day, str) or not re.fullmatch(r'\d{4}-\d\d-\d\d', day):
        return None
    return date.fromisoformat(day).isoformat()


def study_version(protocol, day):
    """Fingerprint the public projection shared by archive, early and full CT.gov searches."""
    status = protocol['statusModule']
    ident = protocol['identificationModule']
    interventions = protocol.get('armsInterventionsModule',{}).get('interventions',[])
    countries = {v['country'] for v in protocol.get('contactsLocationsModule',{}).get('locations',[]) if v.get('country')}
    projection = [
        ident['nctId'], ident.get('briefTitle'), status.get('overallStatus'),
        [(key,status.get(key)) for key in POSTINGS], sorted(countries),
        sorted(protocol.get('conditionsModule',{}).get('conditions',[])),
        sorted(protocol.get('designModule',{}).get('phases',[])),
        sorted((v.get('type',''),v.get('name','')) for v in interventions),
    ]
    signature = sha256(json.dumps(projection,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return day+'#'+signature


def posting_events(status, start, end):
    """The three public posting fields describe distinct events, even on the same day."""
    events = []
    for field, event in POSTINGS.items():
        day = posted(status.get(field))
        if day and start <= day <= end:
            events.append(dict(date=day, event=event, date_basis=field, effective_date=None))
    return events


def describe_posting(event, phases, status):
    if status in ('TERMINATED','WITHDRAWN','SUSPENDED'):
        return 3, 'Проверить причину остановки исследования.'
    if event == 'trial_results':
        return (1 if 'PHASE3' in phases else 2), 'Впервые опубликованы результаты. Требуется оценка эффекта и безопасности.'
    if event == 'trial_first':
        return 3, 'Первая публикация карточки исследования.'
    return 3, 'Обновление карточки может быть административным.'


def source_coverage(spec, ct, fda, feeds, local):
    rows = [dict(country=c['country'],source='ClinicalTrials.gov',channel='clinical',
                 status=c['status'],loaded=c.get('loaded') if c['status']!='unavailable' else None,
                 version_excluded=c.get('version_excluded'),scope='study_site') for c in ct]
    if fda:
        available = fda.get('available')
        stamp = fda.get('last_modified')
        state = 'ok' if available and stamp and stamp>=spec['end'] else 'partial' if available else 'unavailable'
        rows.append(dict(country='US',source='Drugs@FDA',channel='regulatory',status=state,
                         scope=fda.get('scope','initial_NDA_BLA_approval'),loaded=fda.get('total') if available else None,
                         snapshot_date=stamp,source_version=fda.get('archive_sha256')))
    for feed in feeds:
        state = feed.get('status','unavailable')
        clinical = feed['country']=='JP'
        rows.append(dict(country=feed['country'],source=feed.get('source'),channel='clinical' if clinical else 'regulatory',
                         status=state,scope='registry_disclosure' if clinical else 'marketing_authorization_notice',
                         loaded=len(feed['records']) if state!='unavailable' else None,
                         queue_counts=feed.get('queue_counts',{}),total_in_source=None))
    for cc, source, channel in [('JP','jRCT','clinical'),('CN','CDE/CTR','clinical'),
                                ('JP','PMDA/MHLW','regulatory'),('RU','ГРЛС','regulatory'),('EU','EMA','regulatory')]:
        if cc in spec['countries'] and channel in spec['event_classes']:
            rows.append(dict(country=cc,source=source,channel=channel,status='no_live_adapter',scope='live_search',loaded=None))
    other=[c for c in spec['regulatory_classes'] if c!='marketing_authorization']
    if other:
        rows.append(dict(countries=spec['countries'],channel='regulatory',status='no_live_adapter',source=None,
                         event_classes=other,loaded=None))
    if local.get('coverage'):
        rows.append(dict(countries=[c['country'] for c in local['coverage']],source='local_snapshots',
                         channel='archive',status='partial',scope='dated_local_observations',
                         loaded=len(local.get('items',[])),version_excluded=local.get('counts',{}).get('version_excluded',0)))
    return rows


@lru_cache(maxsize=1)
def _reviewed_notice_pairs():
    path=Path(__file__).parent/'fixtures'/'regulatory_notice_mirrors.json'
    return json.loads(path.read_text(encoding='utf-8'))


def _matches_review(row, review, document):
    expected = dict(review['scope'], **document['expected'])
    if any(row.get(field)!=value for field,value in expected.items()):
        return False
    if row.get('source_snapshot_sha256') not in (None,document['primary_sha256']):
        return False
    if row.get('form') not in (None,'',review['product']['form']) or row.get('country') not in (None,*review['scope']['countries']):
        return False
    # New structured evidence or application scope requires its own document review.
    metadata={'url','source_snapshot_sha256','form','country','observation_id','kinds','kind_basis','product_count',
              'related_assets','priority','reason','route','event_id'}
    return not any(row.get(key) for key in set(row)-set(expected)-metadata)


def _notice_citation(row, document):
    keys=('source','url','source_record_id','observation_id','source_version','source_snapshot_sha256',
          'date','date_basis','effective_date','title')
    return dict({k:row.get(k) for k in keys},document_id=document['document_id'],
                primary_sha256=document['primary_sha256'],version_basis=document['version_basis'],
                raw_name=row['name'],raw_product_names=list(row['product_names']))


def merge_reviewed_notices(records):
    """Match immutable source versions and exact scope. This is not a general drug alias."""
    result=list(records)
    by_url=defaultdict(list)
    for i,row in enumerate(result):
        if row.get('event')=='regulatory':
            by_url[row.get('url')].append(i)
    if not by_url:
        return result
    for review in _reviewed_notice_pairs():
        documents=review['documents']
        locations=[by_url.get(doc['url'],[]) for doc in documents]
        if any(len(indices)!=1 for indices in locations):
            continue
        first,second=(indices[0] for indices in locations)
        sources=[result[first],result[second]]
        if any(row is None for row in sources) or not all(_matches_review(row,review,doc) for row,doc in zip(sources,documents)):
            continue
        product=dict(review['product'])
        citations=[_notice_citation(row,doc) for row,doc in zip(sources,documents)]
        verdict={k:review[k] for k in ('id','reviewed_on','matching_content_sha256')}
        result[first]=dict(sources[0],name=product['label'],product_names=[product['label']],title=review['title'],
                           status='REPORTED_APPROVAL',product_identity=product,mirror_sources=citations,mirror_review=verdict)
        result[second]=None
    return [row for row in result if row is not None]
