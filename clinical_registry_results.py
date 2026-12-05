"""Bounded full endpoint projection; no percent-to-count conversion or arm guessing."""
from collections import Counter
from copy import deepcopy
import re

import clinical_arm_scope as arm
from quality_check import digest

SCHEMA = 'clinical-result-tables/1'
MAX_ENDPOINTS = 256
MAX_EVENT_TERMS = 2000


def capture(results):
    endpoints = results.get('outcomeMeasuresModule', {}).get('outcomeMeasures', [])
    adverse = deepcopy(results.get('adverseEventsModule') or {})
    omitted = {}
    for key in ('seriousEvents','otherEvents'):
        rows = adverse.get(key) or []
        if len(rows) > MAX_EVENT_TERMS:
            omitted[key] = len(rows)-MAX_EVENT_TERMS
            adverse[key] = rows[:MAX_EVENT_TERMS]
    payload = dict(endpoints=deepcopy(endpoints[:MAX_ENDPOINTS]),adverse_events=adverse,
                   omitted=dict(outcomes=max(0,len(endpoints)-MAX_ENDPOINTS),**omitted))
    return dict(schema=SCHEMA,**payload,payload_sha256=digest(payload))


def _int(value):
    if type(value) is int:
        return value if value >= 0 else None
    if isinstance(value,str) and re.fullmatch(r'[0-9]+',value.strip()):
        return int(value)
    return None


def _source(study,path,normalized_sha256=None,**extra):
    return dict(url=study['url']+'?tab=results',date=study['results_date'],version=study['updated'],
                source_sha256=study.get('source_sha256'),normalized_sha256=normalized_sha256 or digest(study),
                locator=path,verification='normalized_registry_snapshot',**extra)


def _mapping(groups,scope):
    counts=Counter(g.get('id') for g in groups)
    return arm.group_arms({g['id']:g.get('title','') for g in groups
                           if g.get('id') and counts[g['id']]==1},scope,
                          {g.get('id'):g.get('description') for g in groups})


def _scope(mapped):
    a=mapped.get('attribution')
    return {'product':'candidate','regimen':'regimen','other':'comparator'}.get(a)


def _denominator(endpoint,gid,path):
    values=[]
    for i,denom in enumerate(endpoint.get('denoms') or []):
        if arm.label(denom.get('units')) not in {'participants','subjects','patients','participant','subject','patient'}:
            continue
        for j,count in enumerate(denom.get('counts') or []):
            value=_int(count.get('value'))
            if count.get('groupId')==gid and value and not denom.get('scope'):
                values.append((value,f'{path}.denoms[{i}].counts[{j}]'))
    return values[0] if len(values)==1 else (None,None)


def _positive_response_title(title):
    """Recognize only unambiguous favourable response counts; retain all other facts.

    A substring such as 'responders' in 'nonresponders' cannot establish polarity.
    Negative/ambiguous wording is not inverted into responders by subtracting counts.
    """
    text=arm.label(title)
    if re.search(r'\b(?:no|not|never|unable|without|incomplete|loss|lost|losing|lose|loses|'
                 r'lack(?:s|ed|ing)?|absence|fail(?:s|ed|ing|ures?)?|'
                 r'unresponsive|non[\W_]*(?:responses?|responders?|responding))\b',text):
        return False
    return bool(re.search(r'\b(?:(?:objective|overall|complete) responses?|'
                          r'pathologic(?:al)?(?: complete)? responses?|responders?)\b',text))


def _binary_endpoint(endpoint):
    label=arm.label(endpoint.get('title'))
    # A single explicitly reported participant count, not a percent or a sum of response classes.
    count_type=endpoint.get('paramType')=='COUNT_OF_PARTICIPANTS'
    unit=arm.label(endpoint.get('unitOfMeasure')) in {'participants','subjects','patients','participant','subject','patient'}
    endpoint_type=_positive_response_title(label)
    classes=endpoint.get('classes') or []
    one_class=len(classes)==1 and len(classes[0].get('categories') or [])==1
    if not one_class or classes[0].get('title'):
        return False
    category=arm.label(classes[0]['categories'][0].get('title'))
    positive=category in {'','response','responders','objective response','overall response',
                          'confirmed response','complete response','pathologic complete response'}
    return count_type and unit and endpoint_type and positive


def project(study,target):
    block=study.get('scientific_results') or {}
    empty=dict(claims=[],gap_codes=[])
    if not block:
        empty['gap_codes'].append('full_endpoint_tables_unavailable')
        return empty
    payload={k:block.get(k) for k in ('endpoints','adverse_events','omitted')}
    if block.get('schema')!=SCHEMA or block.get('payload_sha256')!=digest(payload):
        return dict(claims=[],gap_codes=['full_endpoint_table_hash_mismatch'])
    scope=arm.protocol(study,target)
    if scope.get('status')!='matched':
        return dict(claims=[],gap_codes=['full_endpoint_arm_binding_unresolved'])
    claims=[]
    source_hash=digest(study)
    def add(kind,scope_name,value,path,**source_extra):
        if not scope_name:
            return
        claims.append(dict(kind=kind,scope=scope_name,study=study['nct'],
                           population=study.get('conditions') or [],value=value,
                           source=_source(study,path,source_hash,**source_extra)))
    for i,endpoint in enumerate(block['endpoints']):
        if endpoint.get('reportingStatus')!='POSTED':
            continue
        path=f'resultsSection.outcomeMeasuresModule.outcomeMeasures[{i}]'
        mapping=_mapping(endpoint.get('groups') or [],scope)
        base=dict(endpoint=endpoint.get('title'),endpoint_type=endpoint.get('type'),
                  timeframe=endpoint.get('timeFrame'),unit=endpoint.get('unitOfMeasure'),
                  analysis_set=endpoint.get('populationDescription'),
                  estimand=None,intercurrent_strategy=None,time_origin=None,
                  multiplicity_adjusted=None)
        for j,analysis in enumerate(endpoint.get('analyses') or []):
            binding=arm.binding(analysis.get('groupIds'),mapping)
            if not binding:
                continue
            value=dict(base,measure=analysis.get('paramType'),estimate=analysis.get('paramValue'),
                       ci_low=analysis.get('ciLowerLimit'),ci_high=analysis.get('ciUpperLimit'),
                       ci_pct=analysis.get('ciPctValue'),interval_valid=arm.has_interval(analysis),
                       candidate_arm=binding['candidate_arm'],other_arm=binding['other_arm'],
                       candidate_group_id=binding['candidate_group_id'],other_group_id=binding['other_group_id'],
                       group_ids_in_source_order=analysis.get('groupIds'),orientation='not_verified',
                       orientation_note='Registry group order does not identify the numerator/reference of a ratio.',
                       statistical_method=analysis.get('statisticalMethod'),
                       estimate_comment=analysis.get('estimateComment'),group_description=analysis.get('groupDescription'),
                       noninferiority_type=analysis.get('nonInferiorityType'),benefit=None)
            add('contrast','candidate' if binding['scope']=='product' else 'regimen',value,f'{path}.analyses[{j}]')
        for j,cls in enumerate(endpoint.get('classes') or []):
            for k,category in enumerate(cls.get('categories') or []):
                for m,reading in enumerate(category.get('measurements') or []):
                    gid=reading.get('groupId');mapped=mapping.get(gid)
                    if not mapped:
                        continue
                    sc=_scope(mapped)
                    value=dict(base,arm=mapped['name'],group_id=gid,statistic=endpoint.get('paramType'),
                               value=reading.get('value'),numeric_value=arm.numeric_value(reading.get('value')),
                               ci_low=reading.get('lowerLimit'),ci_high=reading.get('upperLimit'),
                               dispersion=endpoint.get('dispersionType'),spread=reading.get('spread'),
                               category=category.get('title'),stratum=cls.get('title'))
                    rp=f'{path}.classes[{j}].categories[{k}].measurements[{m}]'
                    num=_int(reading.get('value'));den,dp=_denominator(endpoint,gid,path)
                    if _binary_endpoint(endpoint) and num is not None and den is not None and num<=den:
                        value.update(events=num,total=den,unit='participants',event_type='benefit',
                                     table_path=path,denominator_locator=dp,
                                     comparison=dict(randomized=study.get('allocation')=='RANDOMIZED',
                                       independent=study.get('design')=='PARALLEL',
                                       same_endpoint=True,same_population=True,
                                       estimand_aligned=bool(endpoint.get('populationDescription')),
                                       same_timeframe=False,allow_descriptive=True,
                                       fixed_horizon=False,complete_followup=False))
                        add('endpoint_proportion',sc,value,rp,denominator_locator=dp)
                    else:
                        add('published_endpoint',sc,value,rp)
    adverse=block['adverse_events']
    mapping=_mapping(adverse.get('eventGroups') or [],scope)
    ae_path='resultsSection.adverseEventsModule'
    common=dict(timeframe=adverse.get('timeFrame'),analysis_set=adverse.get('description'),
                collection=adverse.get('eventCollectionTimeFrame'),
                frequency_threshold=adverse.get('frequencyThreshold'),event_type='harm',
                exposure_comparable=None,attribution='treatment_emergent_or_reported; causality_not_assumed')
    for i,g in enumerate(adverse.get('eventGroups') or []):
        mapped=mapping.get(g.get('id'))
        if not mapped:
            continue
        for prefix,term in [('serious','serious_adverse_event'),('deaths','death'),('other','other_adverse_event')]:
            num,den=_int(g.get(prefix+'NumAffected')),_int(g.get(prefix+'NumAtRisk'))
            if num is None or den is None or den<=0 or num>den:
                continue
            value=dict(common,endpoint=term,arm=mapped['name'],group_id=g['id'],
                       events=num,total=den,affected=num,at_risk=den,unit='participants',
                       table_path=ae_path+'.eventGroups',toxicity_grade=None)
            add('safety_counts',_scope(mapped),value,f'{ae_path}.eventGroups[{i}]',
                numerator_field=prefix+'NumAffected',denominator_field=prefix+'NumAtRisk')
    for section in ('seriousEvents','otherEvents'):
        for i,event in enumerate(adverse.get(section) or []):
            for j,stat in enumerate(event.get('stats') or []):
                mapped=mapping.get(stat.get('groupId'))
                num,den=_int(stat.get('numAffected')),_int(stat.get('numAtRisk'))
                if not mapped or num is None or den is None or den<=0 or num>den:
                    continue
                value=dict(common,endpoint=event.get('term'),organ_system=event.get('organSystem'),
                           seriousness=section,arm=mapped['name'],group_id=stat['groupId'],
                           events=num,total=den,affected=num,at_risk=den,unit='participants',
                           event_count=stat.get('numEvents'),toxicity_grade=None,
                           table_path=f'{ae_path}.{section}[{i}]')
                add('safety_counts',_scope(mapped),value,f'{ae_path}.{section}[{i}].stats[{j}]',
                    numerator_field='numAffected',denominator_field='numAtRisk')
    gaps=[]
    if any(block['omitted'].values()):gaps.append('full_endpoint_tables_truncated')
    return dict(claims=claims,gap_codes=gaps)
