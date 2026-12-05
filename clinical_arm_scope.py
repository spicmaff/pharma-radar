"""Exact protocol-to-result bindings for CT.gov aggregate outcome and AE tables."""
from collections import Counter
import re

import math

RATIO_MEASURES = {'hazard ratio','hazard ratio (hr)','hr','stratified hazard ratio',
           'cox proportional hazard','cox proportional hazards','relative risk',
           'risk ratio','risk ratio (rr)','rr','odds ratio','odds ratio (or)',
           'or','rate ratio','incidence rate ratio','irr'}


def numeric_value(x):
    s=str(x).strip().replace(',','.')
    if not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?',s):
        return None
    n=float(s)
    return n if math.isfinite(n) else None

SCHEMA = 'ctgov-arm-v1'
DESCRIPTION_LIMIT = 1200
PREFIX = re.compile(r'^(?:Drug|Biological|Device|Procedure|Radiation|Behavioral|Dietary Supplement|'
                    r'Diagnostic Test|Combination Product|Genetic|Other):\s*', re.I)
COMBINATION = re.compile(r'(?:\s\+\s|\bplus\b|\bin combination with\b)', re.I)


def description(value=None, path=None, kind=None, gid=None):
    if not isinstance(value, str) or not value.strip() or not path:
        return dict(status='unknown', text=None, source_path=None, source_kind=None,
                    source_length=None, truncated=False, group_id=gid)
    return dict(status='observed', text=value[:DESCRIPTION_LIMIT], source_path=path, source_kind=kind,
                source_length=len(value), truncated=len(value)>DESCRIPTION_LIMIT, group_id=gid)


def label(name):
    return ' '.join(name.casefold().split()) if isinstance(name, str) else ''


def _names(entry):
    names = [entry.get('name', ''), *entry.get('aliases', [])]
    # Some protocol identifiers put a short acronym after the intervention name.
    match = re.fullmatch(r'(.+?)\s+\(([A-Z][A-Z0-9-]{1,14})\)', entry.get('name', ''))
    if match:
        names.extend(match.groups())
    return {label(n) for n in names if label(n)}


def protocol(study, candidate):
    entries = study.get('interventions') or []
    matching = [i for i in entries if label(candidate) and label(candidate) in _names(i)]
    target = matching[0] if len(matching) == 1 else {}
    names = _names(target) if target else set()
    arms = []
    unlabeled = any(not i.get('arms') for i in entries)
    for arm in study.get('arms') or []:
        name = arm.get('name', '')
        assigned = [i.get('name', '') for i in entries if label(name) in {label(a) for a in i.get('arms', [])}]
        declared = [PREFIX.sub('', x) for x in arm.get('interventions') or [] if isinstance(x,str)]
        # Keep the union; an additional or unrecognized intervention prevents monotherapy attribution.
        members = {label(x) for x in declared + assigned if label(x)}
        contains = bool(names & members)
        role = arm.get('role', 'UNKNOWN')
        attribution = 'other'
        if contains:
            if role != 'EXPERIMENTAL' or target.get('role') != 'EXPERIMENTAL':
                attribution = 'control_or_shared'
            elif not declared and unlabeled:
                attribution = 'composition_unresolved'
            elif study.get('design') == 'CROSSOVER':
                attribution = 'period_unresolved'
            elif members - names or COMBINATION.search(name) or COMBINATION.search(target['name']):
                attribution = 'regimen'
            else:
                attribution = 'product'
        fragment = arm.get('description')
        arms.append(dict(name=name, role=role, members=sorted(members), attribution=attribution,
                         description=fragment if isinstance(fragment,dict) else description(),
                         result_description=description()))
    return dict(schema=SCHEMA, candidate=candidate, candidate_names=sorted(names),
                status='matched' if target and any(a['attribution'] != 'other' for a in arms) else
                       'ambiguous' if len(matching) > 1 else 'unresolved',
                arms=arms, source_url=study.get('url'), record_date=study.get('updated'), as_of=study.get('cutoff'))


_STRENGTH = r"[0-9]+(?:[.][0-9]+)?\s*(?:mg|mcg|µg|g)"
_DOSE_TITLE = re.compile(rf"(?:(?P<before>{_STRENGTH}) (?P<after_name>[a-z][a-z0-9-]*)|(?P<before_name>[a-z][a-z0-9-]*) (?P<after>{_STRENGTH}))")


def _arm_title_matches(title, arm, fragment):
    native = label(arm.get("name"))
    members = set(arm.get("members") or [])
    if arm.get("role") == "PLACEBO_COMPARATOR" and title == "placebo":
        return members == {native} and bool(re.fullmatch(r"placebo \([^()]+\)", native))
    if arm.get("attribution") != "product" or members != {native}:
        return False
    match = _DOSE_TITLE.fullmatch(title)
    if not match:
        return False
    token = match["after_name"] or match["before_name"]
    # A shortened result title alone is insufficient. Require the full
    # assigned drug and matching strength in a single-product source description.
    if token != native and (len(token) < 4 or not native.startswith(token)):
        return False
    if isinstance(fragment, dict):
        if fragment.get("status") != "observed" or fragment.get("truncated"):
            return False
        fragment = fragment.get("text")
    strength = match["before"] or match["after"]
    source = label(fragment)
    for expanded, short in (("milligram (mg)", "mg"), ("microgram (mcg)", "mcg"), ("gram (g)", "g")):
        source = source.replace(expanded, short)
    if token == native and re.fullmatch(r"(?:film-coated )?(?:tablet|capsule) of " + re.escape(strength) +
                                        " " + re.escape(native) + r" was administered orally (?:once|twice) daily[.]?", source):
        return True
    return bool(re.fullmatch(re.escape(native) + r"\s+" + re.escape(strength) +
                             r"\s+(?:tablets?|capsules?) administered orally (?:once|twice) daily[.]?",
                             source))


def group_arms(groups, scope, descriptions=None):
    """A unique within-table binding; duplicate aliases for one arm remain ambiguous."""
    if scope.get('schema') != SCHEMA or scope.get('status') != 'matched':
        return {}
    titles = Counter(label(value) for value in groups.values())
    mapping = {}
    member_counts = Counter(name for a in scope['arms'] for name in set(a.get('members') or []))
    placebo_count = sum(a.get('role') == 'PLACEBO_COMPARATOR' for a in scope['arms'])
    for gid, raw in groups.items():
        title = label(raw)
        if not isinstance(gid, str) or not gid or not title or titles[title] != 1:
            continue
        found = [a for a in scope['arms'] if label(a.get('name')) == title or
                 (_arm_title_matches(title, a, (descriptions or {}).get(gid))
                  and all(member_counts[m] == 1 for m in a.get('members', []))
                  and (a.get('role') != 'PLACEBO_COMPARATOR' or placebo_count == 1))]
        if len(found) == 1:
            mapping[gid] = found[0]
    used = Counter(label(a["name"]) for a in mapping.values())
    return {gid: a for gid, a in mapping.items() if used[label(a["name"])] == 1}


def _attach_group_descriptions(mapping, descriptions):
    # Retain the original result-table quotation alongside its resolved arm.
    for gid, arm in mapping.items():
        item = descriptions.get(gid)
        if isinstance(item,dict) and item.get('status')=='observed' and arm['result_description']['status']=='unknown':
            arm['result_description'] = item


def binding(ids, mapping):
    if not isinstance(ids, list) or len(ids) != 2 or not all(isinstance(k,str) and k in mapping for k in ids):
        return None
    own = [g for g in ids if mapping[g]['attribution'] in ('product', 'regimen')]
    if len(own) != 1:
        return None
    gid = own[0]
    other = ids[1] if ids[0] == gid else ids[0]
    arm, ref = mapping[gid], mapping[other]
    if ref['attribution'] != 'other' or ref['role'] not in {
        'EXPERIMENTAL', 'ACTIVE_COMPARATOR', 'PLACEBO_COMPARATOR', 'SHAM_COMPARATOR', 'NO_INTERVENTION'
    } or not ref.get('members') and ref['role'] != 'NO_INTERVENTION':
        return None
    return dict(scope=arm['attribution'], candidate_group_id=gid, other_group_id=other,
                candidate_arm=arm['name'], other_arm=ref['name'])


def has_interval(a):
    est, lo, hi, pct = (numeric_value(a.get(k)) for k in ('paramValue','ciLowerLimit','ciUpperLimit','ciPctValue'))
    measure = label(a.get('paramType'))
    return (measure not in ('','other','unknown','n/a','not applicable') and None not in (est,lo,hi,pct) and lo < hi and lo <= est <= hi and
            0 < pct < 100 and a.get('ciNumSides') == 'TWO_SIDED' and (measure not in RATIO_MEASURES or lo > 0))


def outcome(row, scope, index):
    groups = row.get('groups') or {}
    descriptions = row.get('group_descriptions') or {}
    mapping = group_arms(groups, scope, descriptions)
    if row.get('reporting') == 'POSTED':
        _attach_group_descriptions(mapping, descriptions)
    own = {g for g,a in mapping.items() if a['attribution'] == 'product'}
    analyses, regimens = [], []
    path = row.get('source_path') or f'resultsSection.outcomeMeasuresModule.outcomeMeasures[type=PRIMARY][{index}]'
    excluded = 0
    for j, a in enumerate(row.get('analyses') or []):
        link = binding(a.get('groupIds'), mapping)
        if not link or not row.get('title'):
            excluded += 1
            continue
        link.update(source_path=f'{path}.analyses[{j}]', interval_valid=has_interval(a))
        target = analyses if link['scope'] == 'product' else regimens
        target.append(dict(a, binding=link))
    values = [v for v in row.get('values') or [] if v.get('groupId') in own]
    # Older cached rows carried a study-level numeric flag only. Check the preserved readings instead.
    numeric = bool(set(row.get('numeric_group_ids') or []) & own) or any(
        number(v.get('value')) for v in values)
    denoms = [dict(d, counts=counts) for d in row.get('denoms') or []
              if (counts := [v for v in d.get('counts', []) if v.get('groupId') in own])]
    return dict(row, analyses=analyses, regimen_analyses=regimens, excluded_analyses=excluded,
                group_descriptions={g:descriptions.get(g) or description(gid=g) for g in groups},
                values=values, denoms=denoms, numeric_group_ids=sorted(set(row.get('numeric_group_ids') or []) & own),
                numeric=numeric, source_path=path)


def number(value):
    return bool(re.fullmatch(r'[<>~= ]*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?', str(value).strip()))


def safety(row, scope, reference_arms):
    data = row.get('groups') or []
    counts = Counter(g.get('id') for g in data)
    mapping = group_arms({g['id']:g.get('title','') for g in data if g.get('id') and counts[g['id']] == 1}, scope,
                         {g.get('id'):g.get('description') for g in data})
    _attach_group_descriptions(mapping, {g['id']:g.get('description') for g in data if g.get('id')})
    buckets = {'product':[], 'regimen':[], 'reference':[]}
    for i, g in enumerate(data):
        arm = mapping.get(g.get('id'))
        if not arm:
            continue
        attribution = arm['attribution']
        if attribution == 'other' and arm['name'] in reference_arms:
            attribution = 'reference'
        if attribution in buckets:
            buckets[attribution].append(dict(g, protocol_arm=arm['name'], scope=attribution,
                                      source_path=f'resultsSection.adverseEventsModule.eventGroups[{i}]'))
    return dict(timeframe=row.get('timeframe',''), groups=buckets['product'], regimen_groups=buckets['regimen'],
                reference_groups=buckets['reference'], excluded_groups=len(data)-sum(map(len,buckets.values())))


def project(study, candidate):
    """Build the same checked arm, outcome and AE projection for display and admission."""
    scope = protocol(study, candidate)
    primary = [outcome(o, scope, i) for i,o in enumerate(study['primary'])]
    references = {a['binding']['other_arm'] for o in primary if o['reporting']=='POSTED'
                  for k in ('analyses','regimen_analyses') for a in o[k]}
    adverse = safety(study['safety'], scope, references)
    return scope, primary, adverse


def dossier_scope(dossier, clinical):
    """Legacy dossiers have no checkable arm bindings; rebuild from the study before interpreting."""
    scope = clinical.get('arm_scope')
    if not isinstance(scope, dict) or scope.get('schema') != SCHEMA or scope.get('status') != 'matched':
        return {}
    candidate = dossier.get('name') or scope.get('candidate')
    names = set(scope.get('candidate_names') or [])
    identity = dossier.get('identity_evidence') or {}
    if (identity.get('scope')=='active_moiety' and label(candidate)==label(identity.get('name')) and
            identity.get('available_by') and identity['available_by']<=(scope.get('as_of') or '') and
            label(scope.get('candidate')) in {label(n) for n in identity.get('aliases',[])}):
        names.add(label(candidate))
    if label(candidate) not in names:
        return {}
    arms = scope.get('arms')
    if not isinstance(arms, list) or not all(isinstance(a, dict) and
            {'name','role','members','attribution'} <= a.keys() for a in arms):
        return {}
    recorded = [clinical.get('role'), (clinical.get('metrics') or {}).get('role'),
                (dossier.get('roles') or {}).get(clinical.get('nct')), *(clinical.get('roles') or [])]
    roles = {r.strip().upper() for item in recorded for r in str(item or '').split('/')} - {'','UNKNOWN'}
    return scope if roles == {'EXPERIMENTAL'} else {}


def product_pair(analysis, mapping):
    link = binding(analysis.get('groupIds'), mapping)
    saved = analysis.get('binding')
    return bool(link and link['scope'] == 'product' and isinstance(saved,dict) and
                isinstance(saved.get('source_path'),str) and saved['source_path'].startswith('resultsSection.') and
                all(saved.get(k) == v for k,v in link.items()))


def product_safety(clinical, scope):
    groups = (clinical.get('safety') or {}).get('groups') or []
    counts = Counter(g.get('id') for g in groups if isinstance(g,dict))
    mapping = group_arms({g['id']:g.get('title','') for g in groups if isinstance(g,dict) and
                          g.get('id') and counts[g['id']] == 1}, scope,
                         {g.get('id'):g.get('description') for g in groups if isinstance(g,dict)})
    return [g for g in groups if isinstance(g,dict) and (a := mapping.get(g.get('id'))) and
            a['attribution'] == g.get('scope') == 'product' and a['name'] == g.get('protocol_arm') and
            isinstance(g.get('source_path'),str) and g['source_path'].startswith('resultsSection.adverseEventsModule.')]

# Publication-level observations carry only result-table scope. Candidate evidence uses project() separately.
def registry_tables(primary, adverse):
    outcome_groups, contrasts, safety_groups = [], [], []
    for index, outcome_data in primary:
        if outcome_data.get('reportingStatus') != 'POSTED':
            continue
        endpoint = outcome_data.get('title') or None
        base = f'resultsSection.outcomeMeasuresModule.outcomeMeasures[{index}]'
        by_id = {}
        for j, g in enumerate(outcome_data.get('groups') or []):
            gid = g.get('id')
            row = dict(id=gid, title=g.get('title') or None, endpoint=endpoint,
                       source_kind='primary_result_group', source_path=f'{base}.groups[{j}]')
            outcome_groups.append(row)
            if isinstance(gid,str) and gid:
                by_id.setdefault(gid,[]).append(row)
        for j, a in enumerate(outcome_data.get('analyses') or []):
            ids = a.get('groupIds') or []
            described = []
            for gid in ids:
                matches = by_id.get(gid,[]) if isinstance(gid,str) else []
                if len(matches)==1:
                    row = matches[0]
                    described.append(dict(id=gid, title=row['title'], source_path=row['source_path'],
                                          status='named' if row['title'] else 'title_missing'))
                else:
                    described.append(dict(id=gid, title=None, source_path=None,
                                          status='ambiguous' if matches else 'missing'))
            pair = (len(ids)==2 and all(g['status']=='named' for g in described) and ids[0]!=ids[1])
            contrasts.append(dict(endpoint=endpoint, timeframe=outcome_data.get('timeFrame'), unit=outcome_data.get('unitOfMeasure'),
                                  group_ids=ids, groups=described, pair_ids_resolved=pair, measure=a.get('paramType'),
                                  estimate=numeric_value(a.get('paramValue')), ci_low=numeric_value(a.get('ciLowerLimit')),
                                  ci_high=numeric_value(a.get('ciUpperLimit')), ci_pct=numeric_value(a.get('ciPctValue')),
                                  ci_sides=a.get('ciNumSides'), interval_valid=has_interval(a), p_value=a.get('pValue'),
                                  source_kind='primary_outcome_analysis', source_path=f'{base}.analyses[{j}]'))
    adverse_rows = adverse.get('eventGroups') or []
    id_counts = Counter(g.get('id') for g in adverse_rows)
    for i, g in enumerate(adverse_rows):
        affected, at_risk = g.get('seriousNumAffected'), g.get('seriousNumAtRisk')
        if affected is None or at_risk is None:
            status = 'incomplete'
        elif type(affected) is int and type(at_risk) is int and 0 <= affected <= at_risk:
            status = 'complete' if at_risk else 'zero_at_risk'
        else:
            status = 'invalid'
        id_status = 'missing' if not g.get('id') else 'unique' if id_counts[g['id']]==1 else 'duplicate'
        safety_groups.append(dict(group_id=g.get('id'), title=g.get('title') or None, affected=affected, at_risk=at_risk,
                                  id_status=id_status, status=status, timeframe=adverse.get('timeFrame'), source_kind='adverse_event_group',
                                  source_path=f'resultsSection.adverseEventsModule.eventGroups[{i}]'))
    return dict(outcome_groups=outcome_groups, contrasts=contrasts, safety_groups=safety_groups)
