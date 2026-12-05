"""Finite conditional portfolio comparisons of immutable evidence-chain calculations."""
from decimal import Decimal, InvalidOperation, localcontext
from itertools import combinations
import json
import re

import evidence_chain as chain
from store import Conflict, db, dump, now, sha, uid


METHOD = 'linked-conditional-npv/2'
MAX_OPTIONS = 10
MAX_RESOURCES = 16
ACTIVE = {'accepted', 'conditional'}
HASH = re.compile(r'[0-9a-f]{64}')
UNKNOWN = {'', 'unknown', 'unspecified', 'missing', 'none', 'null', 'n/a', 'not specified',
           'not provided', 'unconfirmed', 'неизвестно', 'не указано', 'не задано', 'не выбрано',
           'не определено', 'нет данных', 'не установлено', 'не подтверждено', '—', '-'}
SCOPE_BASIS = ('company', 'company_version', 'territory', 'horizon')
REQUIRED_SCOPE = SCOPE_BASIS + ('indication', 'population', 'route')
VALUE_BASIS = ('currency', 'start_year', 'horizon_months', 'annual_discount', 'discount_clock',
               'finance_basis', 'valuation_scope', 'order_basis', 'ledger_input_basis')
DDL = """CREATE TABLE IF NOT EXISTS linked_portfolio_version(
    id TEXT PRIMARY KEY, created TEXT NOT NULL, request_id TEXT NOT NULL UNIQUE,
    request_hash TEXT NOT NULL, inputs TEXT NOT NULL, result TEXT NOT NULL)"""


def init(c):
    chain.init(c)
    c.execute(DDL)


def has_table(c, name):
    return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone() is not None


def decimal_value(value):
    """Bound precision and magnitude so all additions and comparisons below are exact."""
    if type(value) not in (str, int, float) or len(str(value)) > 140:
        raise ValueError('Требуется конечное десятичное число')
    try:
        n = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError('Неверное десятичное число') from exc
    if not n.is_finite() or len(n.as_tuple().digits) > 60 or abs(n.as_tuple().exponent) > 60:
        raise ValueError('Число выходит за поддерживаемую точность')
    return n


def amount(n):
    if n == 0:
        return '0'
    return format(n.normalize(), 'f')


def known(text):
    return isinstance(text, str) and text.strip().casefold() not in UNKNOWN


def field(text):
    if not known(text) or len(text.strip()) > 240:
        raise ValueError('Нужен непустой идентификатор или единица измерения')
    return text.strip()


def hash_value(obj):
    return sha(dump(obj).encode())


def valid_hash(value):
    return isinstance(value, str) and HASH.fullmatch(value) is not None


def candidate(c, row, installed, at):
    body = json.loads(row['body'])
    scope = body.get('assessment_scope')
    basis = body.get('valuation_basis')
    state = chain.state_of(c, row['id'], at)
    reasons = []
    if state not in ACTIVE:
        reasons.append('inactive_calculation')
    try:
        if chain.assessment_scope(body, row['asset']) is None or any(not known(scope.get(k)) for k in REQUIRED_SCOPE):
            reasons.append('missing_scope')
    except (ValueError, TypeError):
        reasons.append('missing_scope')

    pin = body.get('method_pin') or {}
    if pin != installed:
        reasons.append('method_version_changed' if pin else 'missing_method_pin')
    if (not valid_hash(body.get('result_hash')) or not isinstance(body.get('inputs'), dict)
            or body.get('input_hash') != hash_value(body.get('inputs'))):
        reasons.append('missing_calculation_receipt')

    basis = dict(basis) if isinstance(basis, dict) else {}
    try:
        if (basis.get('currency') != 'RUB' or type(basis.get('start_year')) is not int
                or type(basis.get('horizon_months')) is not int or basis['horizon_months'] <= 0
                or not known(basis.get('discount_clock'))
                or basis.get('finance_basis') not in ('user_inputs', 'fictional_preset')):
            raise ValueError()
        rate = decimal_value(basis.get('annual_discount'))
        if rate < 0:
            raise ValueError()
        basis['annual_discount'] = amount(rate)
    except ValueError:
        reasons.append('missing_or_unsupported_valuation_basis')

    bounds = None
    inputs = body.get('inputs') or {}
    case = inputs.get('case_id', 'A')
    extended = (body.get('ledger_summary') is not None or bool(body.get('endpoint_ledgers'))
                or any(inputs.get(k) is not None for k in ('ledger_preset','pricing','procurement','patient_flow','risk_paths')))
    basis['valuation_scope'] = 'conditional_delivery_cashflows' if extended else 'conditional_base_calendar'
    preset = inputs.get('ledger_preset') == 'illustrative'
    order_basis = (inputs.get('procurement') or {}).get('order_basis')
    basis['order_basis'] = order_basis or ('illustrative_orders' if preset else 'demand_as_deliveries')
    basis['ledger_input_basis'] = ('illustrative_preset' if preset else 'explicit_inputs') if extended else 'base_calendar'
    source = None
    try:
        if case in ('A','B'):
            section = 'ledger_summary' if extended else 'summary'
            source = section + '.npv_rub'
            lo = hi = decimal_value((body.get(section) or {}).get('npv_rub'))
        elif case == 'C':
            if extended:
                reasons.append('extended_ledger_bounds_unidentified')
                raise ValueError()
            source = 'identification_bounds.npv_rub'
            pair = (body.get('identification_bounds') or {}).get('npv_rub')
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError()
            lo, hi = map(decimal_value, pair)
            if lo > hi:
                raise ValueError()
        else:
            raise ValueError()
        bounds = [amount(lo), amount(hi)]
    except ValueError:
        reasons.append('unknown_npv')
    return dict(id=row['id'], asset_id=row['asset'], version=row['version'], scope=scope,
                valuation_basis=basis, valuation_scope=basis['valuation_scope'], npv_bounds=bounds, npv_source=source, case_id=case,
                scenario=inputs.get('scenario','BASE'), status=state, eligible=not reasons,
                reasons=reasons, method_sha256=pin.get('sha256'), input_hash=body.get('input_hash'),
                result_hash=body.get('result_hash'), record_sha256=sha(row['body'].encode()))


def list_candidates(c, ids=None):
    if not has_table(c, 'knowledge_node'):
        return []
    query = "SELECT * FROM knowledge_node WHERE kind='Calculation'"
    params = ()
    if ids is not None:
        if not ids:
            return []
        query += ' AND id IN (' + ','.join('?' for _ in ids) + ')'
        params = tuple(ids)
    query += ' ORDER BY recorded DESC,id'
    installed, at = chain.method_pin(), now()
    return [candidate(c, row, installed, at) for row in c.execute(query, params)]


def quantity(value, unit):
    if isinstance(value, dict):
        if set(value) != {'value', 'unit'} or value.get('unit') != unit:
            raise ValueError('Единица показателя расходится с единицей ресурса')
        value = value['value']
    if value is None:
        return None
    n = decimal_value(value)
    if n < 0:
        raise ValueError('Ресурс и потребность должны быть неотрицательны')
    return n


def specification(body):
    resources, options = body.get('resources'), body.get('options')
    if not isinstance(resources, list) or not 1 <= len(resources) <= MAX_RESOURCES:
        raise ValueError(f'Требуются от 1 до {MAX_RESOURCES} измерений ресурсов')
    if not isinstance(options, list) or len(options) > MAX_OPTIONS:
        raise ValueError(f'За один проход поддерживаются от 0 до {MAX_OPTIONS} вариантов')
    limits, choices = {}, {}
    for r in resources:
        if not isinstance(r, dict):
            raise ValueError('Требуется описание ресурса')
        rid, unit = field(r.get('id')), field(r.get('unit'))
        if rid in limits:
            raise ValueError('Повторяется идентификатор ресурса')
        limits[rid] = (unit, quantity(r.get('limit'), unit))
    for o in options:
        if not isinstance(o, dict):
            raise ValueError('Требуется описание варианта')
        cid = field(o.get('calculation_id'))
        if cid in choices:
            raise ValueError('Повторяется версия расчёта')
        demand = o.get('demand', {})
        if not isinstance(demand, dict) or set(demand) - limits.keys():
            raise ValueError('Необъявленное измерение потребности')
        group = o.get('exclusion_group')
        choices[cid] = (field(group) if group is not None else None,
                        {r: quantity(demand.get(r), unit) for r, (unit, _) in limits.items()})
    return limits, choices


def basis_signature(row):
    return tuple(row['scope'][k] for k in SCOPE_BASIS) + tuple(row['valuation_basis'][k] for k in VALUE_BASIS)


def inventory(limits, choices, candidates, additive):
    reasons = []
    if additive is not True:
        reasons.append('additivity_unconfirmed')
    if any(limit is None for _,limit in limits.values()):
        reasons.append('unknown_resource_limit')
    issues = {}
    bases = set()
    for cid, (_, demand) in choices.items():
        row = candidates.get(cid)
        issues[cid] = list(row['reasons']) if row else ['calculation_not_found']
        if row and row['eligible']:
            bases.add(basis_signature(row))
        if any(n is None for n in demand.values()):
            issues[cid].append('unknown_resource_demand')
    if len(bases) > 1:
        reasons.append('incompatible_comparison_basis')
    return reasons, issues


def combination(ids, limits, choices, candidates, issues, global_reasons):
    blockers, unknowns = [], []
    assets, groups, bases = set(), set(), set()
    lower = upper = Decimal(0)
    valued = True
    for cid in ids:
        group, _ = choices[cid]
        row = candidates.get(cid)
        unknowns.extend(issues[cid])
        if group and group in groups:
            blockers.append('exclusion_group:' + group)
        groups.add(group)
        if row:
            if row['asset_id'] in assets:
                blockers.append('same_asset:' + row['asset_id'])
            assets.add(row['asset_id'])
        if row and row['eligible']:
            bases.add(basis_signature(row))
            lo, hi = map(Decimal, row['npv_bounds'])
            lower += lo
            upper += hi
        else:
            valued = False
    if len(bases) > 1:
        unknowns.append('incompatible_comparison_basis')
        valued = False
    if len(ids) > 1 and 'additivity_unconfirmed' in global_reasons:
        unknowns.append('additivity_unconfirmed')
        valued = False
    used = {}
    for rid, (_, limit) in limits.items():
        demands = [choices[cid][1][rid] for cid in ids]
        total_known = sum((x for x in demands if x is not None), Decimal(0))
        used[rid] = None if None in demands else amount(total_known)
        if limit is not None and total_known > limit:
            blockers.append('resource_limit:' + rid)
        elif ids and limit is None:
            unknowns.append('unknown_resource_limit:' + rid)
    feasible = False if blockers else (None if unknowns else True)
    return dict(ids=list(ids), lower=amount(lower) if valued else None,
                upper=amount(upper) if valued else None, feasible=feasible,
                reasons=sorted(set(blockers + unknowns)), used=used)


def classify(rows, choices, candidates):
    """Bound each difference after cancelling overlapping assets' identical calculation IDs."""
    index = {cid:1 << i for i,cid in enumerate(choices)}
    entries = []
    for row in rows:
        if row['feasible'] is True:
            mask = sum(index[cid] for cid in row['ids'])
            entries.append((mask, Decimal(row['lower']), Decimal(row['upper']), row))
    widths = {0:Decimal(0)}
    for cid, bit in index.items():
        lo, hi = map(Decimal, candidates[cid]['npv_bounds'])
        widths.update({mask | bit: value + hi - lo for mask,value in list(widths.items())})
    best, possible = [], []
    for mask, lo, hi, row in entries:
        guaranteed = True
        for other, olo, ohi, _ in entries:
            shared = widths[mask & other]
            if hi - olo - shared < 0:
                break
            if lo - ohi + shared < 0:
                guaranteed = False
        else:
            ref = {k:row[k] for k in ('ids', 'lower', 'upper')}
            possible.append(ref)
            if guaranteed:
                best.append(ref)
    return best, possible


def evaluate(c, body):
    limits, choices = specification(body)
    candidates = {r['id']:r for r in list_candidates(c, choices)}
    reasons, issues = inventory(limits, choices, candidates, body.get('assume_additive'))
    ids = sorted(choices)
    rows = [combination(items, limits, choices, candidates, issues, reasons)
            for size in range(len(ids) + 1) for items in combinations(ids, size)]
    best, possible = [], []
    if 'incompatible_comparison_basis' in reasons:
        status = 'incomparable'
    elif reasons or any(issues.values()):
        status = 'incomplete'
    else:
        best, possible = classify(rows, choices, candidates)
        status = 'conditional' if best else 'indeterminate'
    inputs = {k:v for k,v in body.items() if k not in ('request_id','version_receipt')}
    pins = [candidates[i] for i in ids if i in candidates]
    scopes = {p['valuation_scope'] for p in pins}
    return dict(valuation_scope=next(iter(scopes)) if len(scopes)==1 else ('mixed' if scopes else None),
                status=status, best=best, possible_best=possible, combinations=rows,
                reasons=reasons, option_reasons=issues, calculation_versions=pins,
                currency='RUB', method=METHOD,
                decision_basis='conditional_pre_tax_npv_submitted_options_only',
                version_receipt=hash_value([METHOD,inputs,pins]))


def save(c, body):
    request_id = field(body['request_id']) if 'request_id' in body else uid()
    fingerprint = hash_value(body)
    old = c.execute('SELECT * FROM linked_portfolio_version WHERE request_id=?',(request_id,)).fetchone()
    if old:
        if old['request_hash'] != fingerprint:
            raise Conflict('Ключ использован для другой версии портфеля')
        return json.loads(old['result'])
    result = evaluate(c, body)
    if 'version_receipt' in body and body['version_receipt'] != result['version_receipt']:
        raise Conflict('Предварительный расчёт изменился')
    if result['status'] in ('incomplete','incomparable'):
        raise Conflict('Сохранение требует действующих сопоставимых расчётов и полных ресурсных условий')
    result.update(id=uid(), recorded=now(), request_id=request_id)
    c.execute('INSERT INTO linked_portfolio_version VALUES(?,?,?,?,?,?)',
              (result['id'], result['recorded'], request_id, fingerprint, dump(body), dump(result)))
    return result


def history(c):
    if not has_table(c, 'linked_portfolio_version'):
        return {'portfolios':[]}
    records = c.execute('SELECT inputs,result FROM linked_portfolio_version ORDER BY created DESC,id')
    portfolios = []
    current = {}
    for record in records:
        result = json.loads(record['result'])
        pins = result['calculation_versions']
        missing = [p['id'] for p in pins if p['id'] not in current]
        current.update({p['id']:p for p in list_candidates(c, missing)})
        changed = [p['id'] for p in pins if current.get(p['id']) != p]
        portfolios.append(dict(result, inputs=json.loads(record['inputs']), saved_status=result['status'],
                               current_status='stale' if changed else 'current', changed_ids=changed))
    return {'portfolios':portfolios}


def dispatch(operation, body):
    if not isinstance(body, dict):
        raise ValueError('Требуется объект запроса')
    writing = operation == 'save'
    with db(writing) as c, localcontext() as ctx:
        # Accepted decimal coefficients have <=60 digits and exponents in [-60, 60].
        # Summing 10 options and subtracting shared bounds requires <=183 digits.
        ctx.prec = 200
        if writing:
            init(c)
        else:
            c.execute('BEGIN')
        if operation == 'candidates':
            rows = list_candidates(c)
            if body.get('asset_id'):
                rows = [r for r in rows if r['asset_id'] == body['asset_id']]
            return {'candidates':rows}
        if operation == 'evaluate':
            return evaluate(c, body)
        if operation == 'save':
            return save(c, body)
        if operation == 'history':
            return history(c)
        raise ValueError('Неизвестная операция портфеля')
