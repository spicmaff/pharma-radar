"""Reproducible scientific evidence for every ordinary candidate dossier.

Facts, local calculations, model extrapolations and hypotheses are separate.
No source retrieval, database writes, imputed event counts or utility scores.
"""
from collections import defaultdict
from copy import deepcopy
from datetime import date
import calendar
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit

import clinical_arm_scope as arm
import clinical_registry_results as registry
import clinical_statistics as stats
import research_jobs
from dossier_evidence import SCHEMA as DOSSIER_SCHEMA, build as build_dossier, dated
from quality_check import digest

SCHEMA = 'clinical-intelligence/1'
VERSION = 'clinical-intelligence/1.0'
FACT = 'published_fact'
CALCULATION = 'reproducible_calculation'
STOP = {'TERMINATED','WITHDRAWN','SUSPENDED'}
METHOD_FILES = ('clinical_intelligence.py','clinical_registry_results.py','clinical_statistics.py',
                'clinical_criterion_requirements.py')

GAP_TEXT = {
 'normalized_study_snapshot_required':'Для повторного расчёта нужен нормализованный снимок исследования той же версии.',
 'dossier_evidence_mismatch':'Часть утверждений досье не совпала с повторной проекцией источника и исключена.',
 'study_unavailable_at_cutoff':'Версия исследования или публикация результата недоступна на дату среза.',
 'candidate_scope_unresolved':'Когорта, роль или идентичность кандидата не подтверждены.',
 'stopped_protocol':'Исследование остановлено; прежние наблюдения не разрешают продолжение разработки.',
 'no_admissible_quantitative_data':'Не извлечены допустимые количественные наблюдения для этой когорты.',
 'full_endpoint_tables_unavailable':'Архив содержит только прежнюю проекцию первичных исходов; для вторичных нужен новый снимок.',
 'full_endpoint_table_hash_mismatch':'Контрольная сумма полного набора таблиц не совпала.',
 'full_endpoint_arm_binding_unresolved':'Группы дополнительных исходов не связаны с экспериментальной схемой.',
 'full_endpoint_tables_truncated':'Достигнут предел таблиц; полнота результатов не подтверждена.',
 'ipd_required':'Индивидуальные времена событий, цензурирования и причины смерти не представлены.',
 'cross_study_estimands_unverified':'Нет проверенной сопоставимости исследований и независимости выборок для объединения.',
 'causal_transport_inputs_missing':'Нет индивидуальных модификаторов эффекта, целевой популяции и проверки условий переноса.',
 'prediction_not_validated':'Вероятность успеха не оценивается без независимой временной валидации и калибровки.',
 'mechanistic_inputs_missing':'Механистическая экстраполяция требует данных экспозиции, мишени и клинической проверки.',
 'source_not_admissible':'Источник, точный фрагмент или дата опубликованного утверждения не прошли проверку.',
}


def _upper_date(value):
    if not isinstance(value,str):
        return None
    try:
        if re.fullmatch(r'\d{4}-\d{2}',value):
            y,m=map(int,value.split('-'))
            return date(y,m,calendar.monthrange(y,m)[1]).isoformat()
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _finite(value):
    if isinstance(value,float):
        return math.isfinite(value)
    if isinstance(value,dict):
        return all(_finite(v) for v in value.values())
    if isinstance(value,(list,tuple)):
        return all(_finite(v) for v in value)
    return True


def _valid_source(source,as_of):
    if not isinstance(source,dict):
        return False
    try:
        url=urlsplit(source.get('url') or '')
    except ValueError:
        return False
    day=_upper_date(source.get('date'))
    version=_upper_date(source.get('version'))
    public=_upper_date(source.get('public_by',source.get('date')))
    return bool(url.scheme=='https' and url.netloc and not url.username and not url.password
                and source.get('locator') and isinstance(source['locator'],str)
                and day and public and day<=as_of and public<=as_of
                and version and day<=version<=as_of)


def _claim(asset,row,**extra):
    row=deepcopy(row)
    row.update(status=FACT,validated=True,**extra)
    if row['kind']=='safety_counts':
        v=row['value']
        v.setdefault('endpoint','serious_adverse_event')
        v.setdefault('events',v.get('affected'))
        v.setdefault('total',v.get('at_risk'))
        v.setdefault('event_type','harm')
        v.setdefault('unit','participants')
    if row['kind']=='contrast':
        row['value'].setdefault('orientation','not_verified')
        row['value']['benefit']=None
    row.pop('id',None)
    return dict(row,id=digest([asset,row]))


def _known_comparison_leaves(value,path=()):
    """Explicit scalar paths only; no inference for missing or unaligned list entries."""
    if isinstance(value,dict):
        for key,item in value.items():
            if isinstance(key,str):
                yield from _known_comparison_leaves(item,path+(key,))
    elif isinstance(value,str):
        literal=' '.join(value.split())
        marker=literal.casefold().replace('_',' ').replace('-',' ')
        if marker and marker not in {'unknown','unspecified','not specified','not reported',
                'not available','not provided','not assessed','not verified','unverified',
                'unavailable','n/a','none','null','tbd','?'}:
            # Preserve case: scientific units can be case-sensitive.
            yield path,('text',literal)
    elif type(value) is int or (type(value) is float and math.isfinite(value)):
        yield path,('number',value)


def _declared_comparability_conflicts(inputs,fields):
    """Known disagreement blocks a comparison; agreement never establishes exchangeability."""
    observed=defaultdict(list)
    for claim in inputs:
        for field in fields:
            for path,literal in _known_comparison_leaves(claim['value'].get(field),(field,)):
                observed[path].append((claim['id'],literal))
    return [dict(input_path=['value',*path],input_claim_ids=[cid for cid,_ in rows])
            for path,rows in sorted(observed.items())
            if len({literal for _,literal in rows})>1]


def _dispatch(operation,inputs,parameters):
    # Each calculation/replay is atomic; observe control before the next one.
    # The completed predecessor stays intact, and control exceptions propagate.
    research_jobs.checkpoint()
    allowed={
      'binary_single':{'endpoint_proportion','safety_counts'},
      'binary_comparison':{'endpoint_proportion','safety_counts'},
      'published_ratio':{'contrast'},'landmark_comparison':{'published_endpoint'},
      'survival':{'individual_time_to_event'},'competing_risks':{'individual_competing_risks'},
      'meta_analysis':{'study_effect_estimate'},'bayesian_meta_analysis':{'study_effect_estimate'},
      'network_meta_analysis':{'network_contrast'},
    }
    def reject(reason):
        return dict(schema='clinical-statistics/1',status='abstained',method_id=operation,
                    estimates={},reason_codes=[reason],limitations=['Input evidence is not admissible for this estimand.'])
    if not inputs or operation not in allowed or any(c.get('kind') not in allowed[operation] for c in inputs):
        return reject('input_claim_kind_incompatible')
    if len({c.get('id') for c in inputs})!=len(inputs):
        return reject('duplicate_input_claim')
    expected={'binary_single':1,'binary_comparison':2,'published_ratio':1,'landmark_comparison':2,
              'survival':1,'competing_risks':1}.get(operation)
    if expected and len(inputs)!=expected:return reject('input_count_incompatible')
    values=[c['value'] for c in inputs]
    if operation in {'meta_analysis','bayesian_meta_analysis','network_meta_analysis'}:
        if (len({c['study'] for c in inputs})!=len(inputs) or
                any(v.get('study_id')!=c['study'] for c,v in zip(inputs,values))):
            return reject('independent_study_identity_not_verified')
    if operation in {'binary_single','binary_comparison'} and any(
            c['kind']=='safety_counts' and v.get('event_type')!='harm' for c,v in zip(inputs,values)):
        return reject('safety_event_type_mismatch')
    if operation=='binary_comparison':
        if (values[0].get('arm') is None or values[0].get('arm')==values[1].get('arm') or
                inputs[0]['scope'] not in {'candidate','regimen'} or inputs[1]['scope']!='comparator'):
            return reject('distinct_oriented_arms_required')
        if any(v.get('event_type')!=parameters.get('event_type') for v in values):
            return reject('event_direction_mismatch')
    if operation in {'binary_single','binary_comparison'} and any(
            v.get('censoring_accounted') is False or v.get('censored') is True or
            str(v.get('endpoint','')).upper() in {'OS','PFS','DOR','EFS','RFS','DFS','MSS'} for v in values):
        return reject('censored_time_to_event_is_not_binomial')
    if operation in {'binary_comparison','landmark_comparison'}:
        first,second=inputs
        if (first['study']!=second['study'] or first['population']!=second['population'] or
                any(first['source'].get(k)!=second['source'].get(k)
                    for k in ('url','date','version','source_sha256','normalized_sha256')) or
                values[0].get('analysis_set')!=values[1].get('analysis_set') or
                values[0].get('endpoint')!=values[1].get('endpoint') or
                values[0].get('timeframe')!=values[1].get('timeframe') or
                parameters.get('comparison')!=values[0].get('comparison') or
                values[0].get('comparison')!=values[1].get('comparison')):
            return reject('comparison_evidence_not_aligned')
    comparable_fields=()
    if operation in {'binary_comparison','landmark_comparison'}:
        comparable_fields=('estimand','time_origin','intercurrent_strategy','unit')
    elif operation in {'meta_analysis','bayesian_meta_analysis','network_meta_analysis'}:
        comparable_fields=('endpoint','estimand','time_origin','intercurrent_strategy','timeframe','unit')
    if comparable_fields:
        conflicts=_declared_comparability_conflicts(inputs,comparable_fields)
        if conflicts:
            result=reject('source_comparability_conflict')
            result['conflicting_input_fields']=conflicts
            return result
    if operation=='landmark_comparison' and any(v.get('metric')!='survival_probability' for v in values):
        return reject('landmark_requires_survival_probability')
    if operation=='landmark_comparison' and (values[0].get('timepoint_months')!=values[1].get('timepoint_months') or
            parameters.get('time_horizon')!=str(values[0].get('timepoint_months'))+' months'):
        return reject('landmark_horizon_mismatch')
    if operation=='published_ratio' and (_metric(values[0].get('measure'))!=parameters.get('metric') or
                                         values[0].get('interval_valid') is not True):
        return reject('reported_ratio_type_mismatch')
    if operation=='published_ratio':
        # Fixed published bounds retain their source confidence level. Request
        # parameters cannot relabel them or establish an unknown CI method.
        source_pct=arm.numeric_value(values[0].get('ci_pct'))
        if source_pct is None or not 0<source_pct<100:
            return reject('reported_ci_level_missing_or_invalid')
        source_level=source_pct/100
        requested_level=parameters.get('ci_level',source_level)
        if (type(requested_level) not in (int,float) or not math.isfinite(requested_level) or
                not math.isclose(requested_level,source_level,rel_tol=0,abs_tol=1e-12)):
            return reject('reported_ci_level_mismatch')
        if (parameters.get('ci_method','reported')=='log_wald' and
                values[0].get('ci_method')!='log_wald'):
            return reject('reported_ci_method_not_source_verified')
        parameters=dict(parameters,ci_level=source_level)
    if operation=='binary_single':
        return stats.binary_single(values[0]['events'],values[0]['total'],**parameters)
    if operation=='binary_comparison':
        return stats.binary_comparison(values[0]['events'],values[0]['total'],
                                       values[1]['events'],values[1]['total'],**parameters)
    if operation=='published_ratio':
        v=values[0]
        return stats.published_ratio(*(arm.numeric_value(v[k]) for k in ('estimate','ci_low','ci_high')),**parameters)
    if operation=='landmark_comparison':
        return stats.landmark_comparison(values[0]['value'],values[1]['value'],**parameters)
    if operation=='survival':
        v=values[0]
        return stats.survival(v['times'],v['events'],**parameters)
    if operation=='competing_risks':
        v=values[0]
        return stats.competing_risks(v['times'],v['event_codes'],**parameters)
    if operation in ('meta_analysis','bayesian_meta_analysis','network_meta_analysis'):
        # The values themselves carry study/estimand/covariance identities.
        return getattr(stats,operation)(values,**parameters)
    return dict(schema='clinical-statistics/1',status='abstained',method_id='unsupported',
                estimates={},reason_codes=['unsupported_operation'],limitations=[])


def _calculate(contract,operation,inputs,parameters=None):
    parameters=deepcopy(parameters or {})
    result=_dispatch(operation,inputs,parameters)
    row=dict(operation=operation,status=result['status'],input_claim_ids=[c['id'] for c in inputs],
             parameters=parameters,result=result,method=result.get('method_id'),
             method_version=getattr(stats,'VERSION','clinical-statistics/1'),
             evidence_class=CALCULATION,reproducible=True,
             interpretation='descriptive_or_method_conditional; not a strategy utility',
             benefit_established=False,number_needed_authorized=False)
    needed=(result.get('estimates') or {}).get('number_needed') or {}
    row['number_needed_authorized']=bool(needed and needed.get('status') not in ('abstained','not_estimable')
                                         and needed.get('value') is not None)
    row['id']=digest([contract['asset'],row])
    contract['calculations'].append(row)
    return row


def _metric(value):
    name=arm.label(value)
    if name in {'hazard ratio','hazard ratio (hr)','hr','stratified hazard ratio','cox proportional hazard','cox proportional hazards'}:
        return 'HR'
    if name in {'risk ratio','relative risk','rr','risk ratio (rr)'}:
        return 'RR'
    if name in {'odds ratio','or','odds ratio (or)'}:
        return 'OR'
    return None


def _compute_observations(contract):
    groups=defaultdict(list)
    for claim in contract['claims']:
        v=claim['value']
        if claim['kind'] in {'endpoint_proportion','safety_counts'}:
            if type(v.get('events')) is int and type(v.get('total')) is int and 0<=v['events']<=v['total'] and v['total']>0:
                _calculate(contract,'binary_single',[claim])
                key=(claim['study'],v.get('table_path'),v.get('endpoint'),v.get('analysis_set'),
                     v.get('timeframe'),v.get('outcome_id'))
                groups[key].append(claim)
        if claim['kind']=='contrast':
            kind=_metric(v.get('measure'))
            if kind and v.get('interval_valid') is True:
                num=[arm.numeric_value(v.get(k)) for k in ('estimate','ci_low','ci_high','ci_pct')]
                if all(n is not None for n in num):
                    # Standard error is an approximation to the reported CI's precision.
                    _calculate(contract,'published_ratio',[claim],dict(metric=kind,ci_level=num[3]/100))
    for key,rows in groups.items():
        own=[c for c in rows if c['scope'] in {'candidate','regimen'}]
        control=[c for c in rows if c['scope']=='comparator']
        if len(own)!=1 or len(control)!=1:
            continue
        a,b=own[0],control[0]
        # An explicit common table/outcome is necessary; no arbitrary cross-source pairing.
        if not (key[1] or key[-1]) or a['source']['url']!=b['source']['url']:
            continue
        if (a['population']!=b['population'] or
                any(a['source'].get(k)!=b['source'].get(k) for k in ('date','version','source_sha256','normalized_sha256')) or
                a['value'].get('comparison')!=b['value'].get('comparison')):
            _gap(contract,'cross_arm_comparability_unverified',
                 'Группы имеют разные популяции, версии источника или предпосылки сравнения.');continue
        compare=deepcopy(a['value'].get('comparison') or {})
        _calculate(contract,'binary_comparison',[a,b],
                   dict(event_type=a['value'].get('event_type','benefit'),comparison=compare,
                        allow_descriptive=compare.get('allow_descriptive') is True))


    _compute_landmarks(contract)


def _compute_landmarks(contract):
    groups=defaultdict(list)
    for claim in contract['claims']:
        v=claim['value']
        if (claim['kind']=='published_endpoint' and v.get('metric')=='survival_probability'
                and type(v.get('timepoint_months')) in (int,float) and v.get('comparison')):
            groups[(claim['study'],v.get('endpoint'),v['timepoint_months'],v.get('analysis_set'),
                    claim['source']['url'],claim['source']['version'],digest(claim['population']))].append(claim)
    for key,rows in groups.items():
        own=[c for c in rows if c['scope'] in {'candidate','regimen'}]
        control=[c for c in rows if c['scope']=='comparator']
        if len(own)!=1:
            continue
        for other in control:
            if (own[0]['value']['comparison']!=other['value']['comparison'] or
                    any(own[0]['source'].get(k)!=other['source'].get(k)
                        for k in ('date','public_by','source_sha256','normalized_sha256'))):
                _gap(contract,'cross_arm_comparability_unverified');continue
            _calculate(contract,'landmark_comparison',[own[0],other],
                       dict(time_horizon=str(key[2])+' months',comparison=own[0]['value']['comparison']))


def _base(asset,as_of,context=None):
    return dict(schema=SCHEMA,version=VERSION,asset=asset,as_of=as_of,claims=[],calculations=[],
                gap_codes=[],gaps=[],assessments=deepcopy(context or {}),
                evidence_classes=dict(published_facts='Source observations, with extraction provenance',
                    reproducible_calculations='Local arithmetic from pinned claims',
                    model_extrapolations='Only explicit assumptions; no validated prediction implied',
                    hypotheses='Research proposals; not evidence'),
                model_extrapolations=[],hypotheses=[],
                methods_manifest={f:hashlib.sha256((Path(__file__).parent/f).read_bytes()).hexdigest()
                                  for f in METHOD_FILES if (Path(__file__).parent/f).is_file()})


def _gap(contract,code,detail=None):
    if code not in contract['gap_codes']:
        contract['gap_codes'].append(code)
        contract['gaps'].append(dict(code=code,reason=detail or GAP_TEXT.get(code,code)))


def decision_projection(contract):
    valid=(contract.get('evidence_validation') or {}).get('valid') is True
    claims=contract.get('claims',[]) if valid else []
    return dict(schema='clinical-decision-evidence/1',contract_schema=SCHEMA,
                status='available_for_scientific_review' if valid and claims else 'insufficient_evidence',
                candidate_claim_ids=[c['id'] for c in claims if c.get('scope')=='candidate'],
                regimen_claim_ids=[c['id'] for c in claims if c.get('scope')=='regimen'],
                calculation_ids=[c['id'] for c in contract.get('calculations',[]) if valid and c['status']=='calculated'],
                candidate_benefit_established=False,implementation_allowed=False,changes_strategy_scores=False,
                required_review=['estimand_and_direction','risk_of_bias','clinical_relevance',
                                 'cohort_transportability','source_extraction'],
                limitations=['The numerical evidence does not itself close benefit/risk, rights, CMC or market gates.'])


def _content(contract):
    return {k:v for k,v in contract.items() if k not in {'contract_hash','evidence_validation'}}


DOSSIER_BINDING_SCHEMA = 'clinical-dossier-binding/1'


def dossier_binding(card, as_of=None):
    """Fingerprint source context only; derived policy/results never define scope."""
    if not isinstance(card,dict):
        raise ValueError('clinical_dossier_context_malformed')
    evidence=card.get('evidence') or {}
    scope=card.get('research_scope') or {}
    rows=card.get('clinical',[])
    if not isinstance(evidence,dict) or not isinstance(scope,dict) or not isinstance(rows,list):
        raise ValueError('clinical_dossier_context_malformed')
    clinical={}
    for row in rows:
        nct=row.get('nct') if isinstance(row,dict) else None
        if not isinstance(nct,str) or not nct or nct in clinical or not _finite(row):
            raise ValueError('clinical_dossier_rows_malformed')
        clinical[nct]=digest(row)
    context=dict(asset=card.get('key'),
        as_of=_upper_date(evidence.get('as_of') or (scope.get('query') or {}).get('end') or as_of),
        identity_sha256=digest({k:card.get(k) for k in
            ('name','kind','modality','identity_evidence','normalization')}),
        conditions_sha256=digest(card.get('conditions')),
        research_scope_sha256=digest(scope),
        evidence_sha256=digest({k:evidence.get(k) for k in
            ('schema','asset','as_of','focus','studies','claims')}),
        clinical=clinical)
    return dict(schema=DOSSIER_BINDING_SCHEMA,context=context,context_sha256=digest(context))


def _dossier_binding_integrity(contract):
    binding=contract.get('dossier_binding')
    if not isinstance(binding,dict) or binding.get('schema')!=DOSSIER_BINDING_SCHEMA:
        return False
    context=binding.get('context')
    return (isinstance(context,dict) and context.get('asset')==contract.get('asset')
            and context.get('as_of')==contract.get('as_of')
            and isinstance(context.get('clinical'),dict)
            and binding.get('context_sha256')==digest(context))


def validate_dossier_binding(contract, card, *, allow_append=False):
    """Historical unbound contracts need explicit reconstruction for dossier reuse.

    An explicit research packet may add new study rows only; every previous row,
    identity, source revision and query context must remain byte-equivalent.
    """
    if not isinstance(contract,dict) or not contract.get('dossier_binding'):
        return dict(valid=False,errors=['clinical_dossier_binding_missing'],requires_rebuild=True)
    if not _dossier_binding_integrity(contract):
        return dict(valid=False,errors=['clinical_dossier_binding_integrity'],requires_rebuild=True)
    try:
        current=dossier_binding(card,contract.get('as_of'))
    except (ValueError,TypeError,AttributeError):
        return dict(valid=False,errors=['clinical_dossier_context_malformed'],requires_rebuild=True)
    stored=contract['dossier_binding']
    valid=stored==current
    appended=False
    if not valid and allow_append:
        old=deepcopy(stored['context']);new=deepcopy(current['context'])
        before=old.pop('clinical');after=new.pop('clinical')
        appended=old==new and before.keys()<=after.keys() and all(after[k]==v for k,v in before.items())
        valid=appended
    return dict(valid=valid,errors=[] if valid else ['clinical_dossier_context_changed'],
                requires_rebuild=not valid,append_only_extension=appended)


def validate_contract(contract,*,recompute=False,_building=False):
    errors=[]
    if not isinstance(contract,dict) or contract.get('schema')!=SCHEMA:
        return dict(valid=False,errors=['schema'],recomputed=False)
    cutoff=_upper_date(contract.get('as_of'))
    if not cutoff or not contract.get('asset'):
        errors.append('identity_or_cutoff')
    if not _finite(contract):
        errors.append('non_finite_number')
    if 'dossier_binding' in contract and not _dossier_binding_integrity(contract):
        errors.append('dossier_binding_integrity')
    ids={}
    for c in contract.get('claims',[]):
        cid=c.get('id')
        expected=digest([contract.get('asset'),{k:v for k,v in c.items() if k!='id'}])
        if not cid or cid in ids or cid!=expected:
            errors.append('claim_identity')
        ids[cid]=c
        if c.get('status')!=FACT or c.get('validated') is not True or not c.get('study') or not c.get('population'):
            errors.append('claim_semantics')
        if not cutoff or not _valid_source(c.get('source'),cutoff):
            errors.append('claim_source')
    seen=set()
    for c in contract.get('calculations',[]):
        cid=c.get('id')
        if not cid or cid in seen or cid!=digest([contract.get('asset'),{k:v for k,v in c.items() if k!='id'}]):
            errors.append('calculation_identity')
        seen.add(cid)
        dependencies=c.get('input_claim_ids') or []
        if not dependencies or any(i not in ids for i in dependencies):
            errors.append('dangling_calculation_input')
            continue
        if c.get('status') not in {'calculated','abstained'} or c.get('status')!=(c.get('result') or {}).get('status'):
            errors.append('calculation_status')
        if recompute:
            try:
                replay=_dispatch(c['operation'],[ids[i] for i in dependencies],c['parameters'])
                if digest(replay)!=digest(c['result']):
                    errors.append('calculation_replay_mismatch')
            except (TypeError,ValueError,KeyError,IndexError,ArithmeticError):
                errors.append('calculation_replay_failed')
    if not _building and contract.get('contract_hash')!=digest(_content(contract)):
        errors.append('contract_hash')
    return dict(valid=not errors,errors=sorted(set(errors)),recomputed=bool(recompute),
                scope='Structural integrity and deterministic source projection; not independent scientific validation.')


def _finish(contract,card=None):
    if isinstance(card,dict) and any(k in card for k in ('clinical','evidence','research_scope')):
        if contract.get('dossier_binding') and not validate_dossier_binding(contract,card)['valid']:
            raise ValueError('clinical_dossier_context_changed; explicit reconstruction required')
        contract['dossier_binding']=dossier_binding(card,contract.get('as_of'))
    # This absence flag is derived from the current admitted contract. A later
    # source attachment may add claims; do not retain the earlier empty-stage
    # summary, and never let a merely nonempty invalid claim list clear it.
    validation=validate_contract(contract,_building=True)
    if contract['claims'] and validation['valid']:
        contract['gap_codes']=[code for code in contract['gap_codes']
                               if code!='no_admissible_quantitative_data']
        contract['gaps']=[gap for gap in contract['gaps']
                          if gap.get('code')!='no_admissible_quantitative_data']
    else:
        _gap(contract,'no_admissible_quantitative_data')
    for code in ('ipd_required','cross_study_estimands_unverified','causal_transport_inputs_missing',
                 'prediction_not_validated','mechanistic_inputs_missing'):
        _gap(contract,code)
    contract['evidence_validation']=validation
    from clinical_criterion_requirements import research_plan
    contract['criterion_research']=research_plan(card or {},contract)
    contract['decision_projection']=decision_projection(contract)
    contract['contract_hash']=digest(_content(contract))
    contract['evidence_validation']=validate_contract(contract)
    return contract


_PROJECTION_METADATA = {
    'contrast': ('endpoint_type','analysis_set','statistical_method','estimate_comment',
                 'group_description','noninferiority_type','orientation_note'),
    'safety_counts': ('analysis_set','collection'),
}


def _enrich_projection_metadata(asset, original, richer):
    """Add descriptive text from the same source cell; never revise bound facts.

    Return (claim, conflicts, bound_unknowns). Conflicting source/core or known
    metadata requires holding both projections, not choosing a numeric value.
    Existing null/empty keys remain unchanged because origin replay binds them.
    """
    kind=original.get('kind')
    allowed=_PROJECTION_METADATA.get(kind)
    if not allowed or not original.get('origin_claim_id'):
        return original,[],[]
    conflicts=[]
    for key in ('study','kind','scope','population'):
        if original.get(key)!=richer.get(key):conflicts.append(key)
    left_source=original.get('source') or {};right_source=richer.get('source') or {}
    for key in ('url','date','version','source_sha256','normalized_sha256','locator'):
        if left_source.get(key)!=right_source.get(key):conflicts.append('source.'+key)
    for key in ('url','date','version','normalized_sha256','locator'):
        if not left_source.get(key):conflicts.append('source.'+key+'_missing')
    left=original['value'];right=richer['value']
    required=(('endpoint','timeframe','unit','measure','estimate','ci_low','ci_high','ci_pct',
               'interval_valid','candidate_arm','other_arm','candidate_group_id','other_group_id',
               'group_ids_in_source_order','orientation','benefit') if kind=='contrast' else
              ('endpoint','timeframe','arm','events','total','affected','at_risk','unit','event_type'))
    for key in set(required) | ((set(left)&set(right))-set(allowed)):
        # An absent source window or unit can normalize to None or ''.
        # Both remain unknown; preserve the original bound representation.
        if key in ('timeframe','unit') and left.get(key) in (None,'') and right.get(key) in (None,''):
            continue
        if key not in left or key not in right or digest(left[key])!=digest(right[key]):
            conflicts.append('value.'+key)
    if kind=='safety_counts':
        left_group=left.get('group_id',left.get('group'))
        right_group=right.get('group_id',right.get('group'))
        if not left_group or left_group!=right_group:conflicts.append('value.group_identity')
    additions={};unknowns=[]
    for key in allowed:
        value=right.get(key)
        if not isinstance(value,str) or not value.strip():continue
        if key not in left:
            additions[key]=value
        elif left[key]!=value:
            if left[key] is None or left[key]=='':unknowns.append(key)
            else:conflicts.append('value.'+key)
    if conflicts:return original,sorted(set(conflicts)),[]
    if not additions:return original,[],unknowns
    result=deepcopy(original)
    result['value'].update(additions)
    # Source, origin_claim_id, group descriptions and all previous values stay exact.
    return _claim(asset,result),[],unknowns


def analyze(card,studies=None):
    """Ordinary path: only current, scoped observations reprojected from the study snapshot."""
    studies=studies or {}
    evidence=card.get('evidence') or {}
    cutoff=evidence.get('as_of') or (card.get('research_scope') or {}).get('query',{}).get('end')
    cutoff=_upper_date(cutoff)
    contract=_base(card.get('key'),cutoff,dict(therapy_type=card.get('modality') or card.get('kind'),studies=[],maturity='not_graded'))
    if not cutoff or evidence.get('schema')!=DOSSIER_SCHEMA or evidence.get('asset')!=card.get('key'):
        _gap(contract,'source_not_admissible')
        return _finish(contract,card)
    if not studies:
        _gap(contract,'normalized_study_snapshot_required')
        return _finish(contract,card)
    statuses=(card.get('research_scope') or {}).get('cohort_status') or {}
    seen={}
    held={}
    for clinical in card.get('clinical',[]):
        nct=clinical.get('nct');study=studies.get(nct) or {}
        state=statuses.get(nct,clinical.get('cohort_status','in_scope'))
        target=clinical.get('target_name') or card.get('name')
        if (state!='in_scope' or clinical.get('role')!='EXPERIMENTAL' or
                study.get('protocol_integrity') or clinical.get('protocol_integrity') or
                study.get('nct')!=nct or study.get('error')):
            _gap(contract,'candidate_scope_unresolved')
            continue
        if not dated(study.get('updated'),cutoff) or not dated(study.get('results_date'),cutoff):
            _gap(contract,'study_unavailable_at_cutoff')
            continue
        expected=build_dossier(card,[clinical],{nct:study},card.get('economics') or {},nct,cutoff)
        expected_ids={c['id']:c for c in expected['claims']}
        actual=[c for c in evidence.get('claims',[]) if c.get('study')==nct]
        valid=[]
        for c in actual:
            if c.get('id') not in expected_ids or c!=expected_ids[c['id']]:
                _gap(contract,'dossier_evidence_mismatch')
            else:
                valid.append(_claim(card['key'],c,origin_claim_id=c['id']))
        # Complete secondary tables use the same validated identity/cohort as the primary projection.
        bound=arm.dossier_scope(card,clinical)
        identity_names={arm.label(card.get('name'))}
        identity=card.get('identity_evidence') or {}
        if dated(identity.get('available_by'),cutoff):
            identity_names.update(arm.label(v) for v in identity.get('aliases',[]))
        if (bound and arm.label(target) in identity_names
                and clinical.get('conditions',study.get('conditions'))==study.get('conditions')
                and clinical.get('cohort',study.get('cohort'))==study.get('cohort')):
            extra=registry.project(study,target)
            for code in extra['gap_codes']:_gap(contract,code)
            valid.extend(_claim(card['key'],c) for c in extra['claims'])
        else:
            _gap(contract,'candidate_scope_unresolved')
        for c in valid:
            if not _valid_source(c['source'],cutoff):
                _gap(contract,'source_not_admissible');continue
            v=c['value']
            # Scope is a fact to reconcile for duplicated origin projections,
            # not a way to admit two conflicting readings of the same source cell.
            scope_key=None if c['kind'] in _PROJECTION_METADATA else c['scope']
            key=(c['study'],c['kind'],scope_key,c['source']['locator'],
                 v.get('endpoint') if c['kind']=='safety_counts' else '')
            if key in held:
                held[key].setdefault('additional_projections',[]).append(deepcopy(c))
                continue
            if key not in seen:
                seen[key]=c
                continue
            original=seen[key]
            enriched,conflicts,unknowns=_enrich_projection_metadata(card['key'],original,c)
            if conflicts:
                record=dict(status='held_projection_conflict',conflicting_fields=conflicts,
                            original=deepcopy(original),richer=deepcopy(c),
                            admitted=False,calculations_allowed=False)
                contract.setdefault('projection_conflicts',[]).append(record)
                held[key]=record
                del seen[key]
                _gap(contract,'clinical_projection_conflict',
                     'Для одного результата источника расходятся численные данные, группы или контекст. '
                     'Наблюдение сохранено для проверки и не используется в расчётах.')
            else:
                seen[key]=enriched
                if unknowns:
                    contract.setdefault('projection_metadata_gaps',[]).append(dict(
                        claim_id=enriched['id'],fields=unknowns,source_locator=c['source']['locator'],
                        status='bound_unknown_preserved',available_metadata={k:c['value'][k] for k in unknowns},
                        requires_explicit_reconstruction=True))
                    _gap(contract,'clinical_projection_metadata_bound_unknown',
                         'В полной таблице есть дополнительное описание, но сохранённая исходная запись '
                         'содержит пустое значение. Для уточнения нужна явная пересборка досье.')
        contract['assessments']['studies'].append(dict(study=nct,phase=study.get('phase'),
            design=study.get('design'),allocation=study.get('allocation'),masking=study.get('masking'),
            status=study.get('status'),population=study.get('conditions'),enrollment=study.get('enrollment'),
            enrollment_type=study.get('enrollment_type'),enrollment_is_endpoint_denominator=False,
            posted_primary=len(study.get('primary') or []),planned_primary=len(study.get('planned_primary') or []),
            risk_of_bias='not_independently_assessed',followup_maturity='not_inferred_from_phase_or_enrollment'))
        if study.get('status') in STOP:_gap(contract,'stopped_protocol')
    contract['claims']=list(seen.values())
    _compute_observations(contract)
    return _finish(contract,card)


from agent_observer import observed_tool
@observed_tool('clinical', 'clinical_intelligence.attach')
def attach(card,studies):
    """Additive hook: leaves every previous gate/score/route intact."""
    result=analyze(card,studies)
    card['clinical_intelligence']=result
    policy=card.get('policy')
    if isinstance(policy,dict):
        policy['scientific_evidence']=dict(result['decision_projection'],contract_hash=result['contract_hash'],
                                           evidence_validation=result['evidence_validation'])
    return result


def _publication_source(record,locator,payload):
    day=record.get('publication_date') or record.get('date')
    return dict(url=record.get('url'),date=day,public_by=record.get('public_by',_upper_date(day)),
                version=record.get('version') or day,locator=locator or record.get('locator'),
                doi=record.get('doi'),source_type=record.get('source_type'),
                source_sha256=(record.get('snapshot') or {}).get('sha256'),
                extraction_sha256=digest(payload),verification='curated_publication_extraction',
                independent_review=False,retrieved_at=record.get('retrieved_at'))


def analyze_case(case,sources,*,as_of='2026-12-04'):
    """Explicit curated-publication replay. Never an automatic candidate-name lookup."""
    cutoff=_upper_date(as_of)
    context=dict(therapy_type=case.get('therapy_type'),study=case.get('study_id'),
                 phase=case.get('phase'),design=case.get('design'),data_cutoff=case.get('data_cutoff'),
                 analysis_set=case.get('analysis_set'),population=case.get('population'),
                 indication=case.get('indication'),regimen_scope=case.get('regimen_scope'),
                 cohort=deepcopy(case.get('context') or {}),risk_of_bias='not_independently_assessed',
                 evidence_maturity='reported_followup_and_events; not a numeric quality score',
                 extraction_mode='frozen_publication_benchmark',curation_payload_sha256=digest(case))
    contract=_base(case.get('case_id'),cutoff,context)
    if not cutoff or not case.get('case_id') or not case.get('nct_id') or not case.get('population'):
        _gap(contract,'source_not_admissible');return _finish(contract)
    arm_ids=case.get('arm_ids') or []
    if not arm_ids or len(arm_ids)!=len(set(arm_ids)):
        _gap(contract,'candidate_scope_unresolved');return _finish(contract)
    own_scope=('regimen' if any(x in (case.get('regimen_scope') or '') for x in
                              ('combination','conditioning','cell_product')) else 'candidate')
    def scope_for(a):
        return own_scope if a==arm_ids[0] else 'comparator'
    def add(kind,scope,value,observation):
        record=sources.get(observation.get('source_id')) or {}
        source=_publication_source(record,observation.get('source_locator'),observation)
        if not _valid_source(source,cutoff):
            _gap(contract,'source_not_admissible')
            return None
        row=dict(kind=kind,scope=scope,study=case['nct_id'],population=case['population'],
                 value=value,source=source)
        claim=_claim(contract['asset'],row)
        contract['claims'].append(claim)
        return claim
    for outcome in case.get('binary_outcomes',[]):
        seen=set()
        for item in outcome.get('arms',[]):
            aid=item.get('arm_id')
            if aid not in arm_ids or aid in seen:
                _gap(contract,'candidate_scope_unresolved');continue
            seen.add(aid)
            num,den=item.get('events'),item.get('total')
            if type(num) is not int or type(den) is not int or not 0<=num<=den or den<=0:
                _gap(contract,'source_not_admissible');continue
            comparison=dict(outcome.get('comparability') or {})
            if (outcome.get('calculation_policy') or {}).get('allow_descriptive') is True:
                comparison['allow_descriptive']=True
            if len(outcome.get('arms',[]))<2:
                comparison.update(randomized=False,independent=False)
            kind='safety_counts' if outcome.get('event_type')=='harm' else 'endpoint_proportion'
            value=dict(endpoint=outcome['endpoint'],outcome_id=outcome.get('outcome_id'),
                       arm=aid,events=num,total=den,unit='participants',
                       analysis_set=outcome.get('analysis_set'),timeframe=outcome.get('assessment_window'),
                       event_type=outcome.get('event_type','benefit'),comparison=comparison,
                       estimand=outcome.get('estimand'),benefit_direction=outcome.get('benefit_direction'),
                       endpoint_role='treatment_delivery_feasibility' if outcome['endpoint']=='INFUSION_FEASIBILITY'
                                     else 'safety' if kind=='safety_counts' else 'efficacy',
                       limitations=deepcopy(outcome.get('calculation_policy') or {}))
            if kind=='safety_counts':value.update(affected=num,at_risk=den)
            add(kind,scope_for(aid),value,outcome)
    for outcome in case.get('reported_outcomes',[]):
        aid=outcome.get('arm_id')
        pair=outcome.get('comparator_arms')
        if aid is not None and aid not in arm_ids or pair and (len(pair)!=2 or any(a not in arm_ids for a in pair)):
            _gap(contract,'candidate_scope_unresolved');continue
        value=deepcopy(outcome)
        if _metric(outcome.get('metric')):
            interval=outcome.get('ci95') or [None,None]
            value.update(measure=outcome['metric'],estimate=outcome.get('value'),
                         ci_low=interval[0],ci_high=interval[1],ci_pct=100*outcome.get('ci_level',.95),
                         candidate_arm=pair[0] if pair else None,other_arm=pair[1] if pair else None,
                         interval_valid=bool(len(interval)==2 and all(type(x) in (float,int) for x in interval)
                                             and type(outcome.get('value')) in (float,int)
                                             and 0<interval[0]<=outcome['value']<=interval[1]),
                         orientation=outcome.get('orientation') or 'not_verified')
            add('contrast',scope_for(pair[0]) if pair else own_scope,value,outcome)
        else:
            value.update(arm=aid,timeframe=case.get('data_cutoff'),numeric_value=outcome.get('value'))
            if outcome.get('metric')=='survival_probability':
                value['comparison']=dict(randomized=case.get('design','').startswith('randomized'),
                    same_trial=True,independent=True,same_endpoint=True,same_population=True,
                    same_timeframe=True,estimand_aligned=bool(outcome.get('analysis_set')),
                    orientation_verified=True,censoring_assumptions='not_independently_verified')
            add('published_endpoint',scope_for(aid) if aid else own_scope,value,outcome)
    # Event totals from censored trials are descriptive facts; never converted to binomial risks.
    for outcome in case.get('survival_event_counts',[]):
        if outcome.get('arm_id') not in arm_ids:
            _gap(contract,'candidate_scope_unresolved');continue
        add('survival_event_accounting',scope_for(outcome['arm_id']),dict(outcome,censoring_accounted=False),outcome)
    for gap in case.get('data_gaps',[]):
        _gap(contract,'case_'+gap.get('method','missing'),gap.get('reason'))
    _compute_observations(contract)
    return _finish(contract,dict(name=case['study_id'],key=case['case_id'],conditions=[case['indication']]))


def compare_cohorts(first,second):
    """Report effect-modifier mismatches; identical strings do not prove exchangeability."""
    fields={
      'indication':(first.get('indication'),second.get('indication')),
      'population':(first.get('population'),second.get('population')),
      'analysis_set':(first.get('analysis_set'),second.get('analysis_set')),
      'line_of_therapy':((first.get('context') or {}).get('line_of_therapy'),(second.get('context') or {}).get('line_of_therapy')),
      'biomarker':((first.get('context') or {}).get('biomarker'),(second.get('context') or {}).get('biomarker')),
      'endpoint_assessor':((first.get('context') or {}).get('endpoint_assessor'),(second.get('context') or {}).get('endpoint_assessor')),
      'therapy_type':(first.get('therapy_type'),second.get('therapy_type')),
      'design':(first.get('design'),second.get('design')),
    }
    mismatches=[k for k,(a,b) in fields.items() if a and b and a!=b]
    unknown=[k for k,(a,b) in fields.items() if a is None or b is None]
    return dict(schema='clinical-cohort-comparison/1',case_ids=[first.get('case_id'),second.get('case_id')],
                dimensions={k:dict(first=a,second=b) for k,(a,b) in fields.items()},
                differences=mismatches,unknown=unknown,eligible_for_pooling=False,
                repeated_trial=bool(first.get('nct_id') and first.get('nct_id')==second.get('nct_id')),
                reason='Requires reviewed estimand, effect modifiers, population overlap and transitivity; field equality is insufficient.',
                effect_transferred=False)


def apply_research_packet(card,packet):
    """Local, explicit import of additional source extractions tied to this exact dossier.

    This closes data obligations only. A curator is not an independent reviewer.
    The caller stores the returned copy in its own approved workflow.
    """
    contract=deepcopy(card.get('clinical_intelligence') or {})
    if not validate_contract(contract,recompute=True)['valid']:
        raise ValueError('A valid reproducible scientific dossier is required')
    standalone=(not contract.get('dossier_binding')
        and (contract.get('assessments') or {}).get('extraction_mode')=='frozen_publication_benchmark'
        and not card.get('evidence') and not card.get('research_scope'))
    if not standalone and not validate_dossier_binding(contract,card,allow_append=True)['valid']:
        raise ValueError('Clinical dossier context changed; reconstruct it before importing research')
    binding=packet.get('binding') or {}
    scope_hash=digest(card.get('research_scope') or dict(conditions=card.get('conditions'),
                                                       clinical=[c.get('nct') for c in card.get('clinical',[])]))
    if (packet.get('schema')!='clinical-research-packet/1'
            or binding.get('asset')!=card.get('key')
            or binding.get('scope_hash')!=scope_hash
            or binding.get('as_of')!=contract['as_of']
            or not packet.get('curator') or packet.get('public_sources_only') is not True):
        raise ValueError('Research packet is not bound to this asset, cohort and cutoff')
    statuses=(card.get('research_scope') or {}).get('cohort_status') or {}
    permitted={c.get('nct'):c for c in card.get('clinical',[])
               if c.get('role')=='EXPERIMENTAL' and not c.get('protocol_integrity')
               and statuses.get(c.get('nct'),c.get('cohort_status','in_scope'))=='in_scope'}
    populations=defaultdict(set)
    for c in contract['claims']:
        if c['study'] in permitted:populations[c['study']].add(digest(c['population']))
    for nct,c in permitted.items():
        if c.get('conditions'):populations[nct].add(digest(c['conditions']))
    for row in packet.get('claims',[]):
        if row.get('study') not in permitted or not row.get('population') or digest(row['population']) not in populations[row['study']]:
            raise ValueError('Research claim belongs to another study or lacks population')
        if not _valid_source(row.get('source'),contract['as_of']):
            raise ValueError('Research claim source or publication date is inadmissible')
        if row.get('status') not in (None,FACT) or not _finite(row):
            raise ValueError('Research packet contains a non-factual or non-finite claim')
        source=dict(row['source'],verification='explicit_curated_source_import',
                    independent_review=False,curator=packet['curator'])
        observation=_claim(contract['asset'],dict(row,source=source))
        if observation['id'] not in {c['id'] for c in contract['claims']}:
            contract['claims'].append(observation)
    contract['calculations']=[]
    _compute_observations(contract)
    contract['dossier_binding']=dossier_binding(card,contract.get('as_of'))
    contract=_finish(contract,card)
    result=deepcopy(card)
    result['clinical_intelligence']=contract
    if isinstance(result.get('policy'),dict):
        result['policy']['scientific_evidence']=dict(contract['decision_projection'],contract_hash=contract['contract_hash'],
                                                   evidence_validation=contract['evidence_validation'])
    return result


def calculate_request(contract,operation,input_claim_ids,parameters):
    """Explicit analysis of admitted claims, e.g. IPD or aligned independent study estimates."""
    if not validate_contract(contract,recompute=True)['valid']:
        raise ValueError('Invalid input evidence contract')
    ids={c['id']:c for c in contract['claims']}
    if not input_claim_ids or any(i not in ids for i in input_claim_ids):
        raise ValueError('Missing source claim for calculation')
    result=deepcopy(contract)
    _calculate(result,operation,[ids[i] for i in input_claim_ids],parameters)
    return _finish(result)
