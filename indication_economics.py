"""Dated Russian treatment options and a conditional calendar for a precisely matched indication."""
import calendar
import json
from datetime import date
from functools import lru_cache
from math import fsum
from pathlib import Path

from economics_ext import _monthly_starts
from procurement12 import cases as procurement_cases


@lru_cache(maxsize=1)
def _catalog():
    path = Path(__file__).with_name('fixtures') / 'ru_indication_cases.json'
    return json.loads(path.read_text(encoding='utf-8'))


def unknown_forecast():
    return dict(status='unknown', ranking_eligible=False, eligible=None, packs=None, revenue_rub=None,
                funding_rub=None, net_price_rub=None, missing=[
                    'Число подходящих пациенток или пациентов в РФ для данной когорты и года',
                    'Доступ к терапии и доля назначений для этой линии',
                    'Реальная длительность лечения и объём потребления',
                    'Чистая цена за упаковку и подтверждённый канал оплаты'])


def _annual(rows, key):
    values = [row[key] for row in rows]
    return None if any(v is None for v in values) else fsum(values)


def _scenario(base, product, year):
    fields = ('eligible', 'access', 'share', 'duration', 'launch', 'price')
    inputs = {k: base[k] for k in fields}
    start_fields = ('eligible', 'access', 'share', 'launch')
    if all(inputs[k] is not None for k in start_fields):
        settings = dict(inputs, supply_ready_month=1, reimbursement_ready_month=1,
                        start_capacity_monthly=None)
        _, _, starts = _monthly_starts(settings)
    else:
        starts = [None] * 12
    duration = inputs['duration']
    rows = []
    for month, start in enumerate(starts, 1):
        days = calendar.monthrange(year, month)[1]
        active = None
        if start is not None and duration is not None:
            active = fsum(starts[max(0, month - duration):month])
        tablets = active * days * product['tablets_per_day'] if active is not None else None
        packs = tablets / product['tablets_per_pack'] if tablets is not None else None
        revenue = packs * inputs['price'] if packs is not None and inputs['price'] is not None else None
        rows.append(dict(month=month, month_end=date(year, month, days).isoformat(), days=days,
                         starts=start, continuing=active-start if active is not None else None,
                         active=active, tablets=tablets, packs=packs, revenue_rub=revenue))
    return dict(status='illustrative', year=year, inputs=inputs, monthly=rows,
                annual={k: _annual(rows, k) for k in ('starts', 'tablets', 'packs', 'revenue_rub')},
                input_basis={k: ('user_assumption' if k in base['edited'] else 'teaching_assumption') for k in fields},
                assumptions=[
                    'Годовой приток новых подходящих пациенток равномерен. К началу января переходящих курсов нет.',
                    'Месяц запуска и число полных месяцев лечения заданы пользователем или учебным сценарием. '
                    'Клиническая медиана выживаемости не используется как длительность лечения.',
                    'Начало каждого курса приходится на первое число месяца. Принимается полная доза из ОХЛП '
                    'во все календарные дни без перерывов. Объём выражен в эквивалентах упаковок без округления.',
                    'Чистая цена в рублях за упаковку, доступ и доля назначений условны. '
                    'Календарь предполагает продажу по мере потребления. Контракты, оплаты и складские остатки неизвестны.'])


def calendar_check(case):
    """Independently verify every monthly and annual cell using a closed-form cohort count."""
    from math import isclose

    def agrees(value, expected):
        if expected is None:
            return value is None
        return type(value) in (float, int) and isclose(value, expected, rel_tol=1e-10, abs_tol=1e-7)

    try:
        model, product = case['scenario'], case['product']
        inputs = model['inputs']
        rate = None
        if all(inputs[k] is not None for k in ('eligible', 'access', 'share', 'launch')):
            rate = inputs['eligible'] * inputs['access'] * inputs['share'] / 12
        if len(model['monthly']) != 12:
            return 'inconsistent'
        for t, row in enumerate(model['monthly'], 1):
            days = calendar.monthrange(model['year'], t)[1]
            if (row['month'], row['days'], row['month_end']) != (t, days, date(model['year'], t, days).isoformat()):
                return 'inconsistent'
            starts = None if rate is None else rate if t >= inputs['launch'] else 0
            active = None
            if rate is not None and inputs['duration'] is not None:
                active = rate * min(inputs['duration'], max(0, t-inputs['launch']+1))
            tablets = None if active is None else active * days * product['tablets_per_day']
            packs = None if tablets is None else tablets / product['tablets_per_pack']
            rub = None if packs is None or inputs['price'] is None else packs * inputs['price']
            expected = dict(starts=starts, active=active, continuing=active-starts if active is not None else None,
                            tablets=tablets, packs=packs, revenue_rub=rub)
            if any(not agrees(row[k], v) for k, v in expected.items()):
                return 'inconsistent'
        for key in ('starts', 'tablets', 'packs', 'revenue_rub'):
            if not agrees(model['annual'][key], _annual(model['monthly'], key)):
                return 'inconsistent'
        return 'partial' if model['annual']['revenue_rub'] is None else 'checked'
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return 'inconsistent'


def _notice(number, cutoff):
    for row in procurement_cases():
        if row['number'] == number and row['date'] <= cutoff:
            return dict(number=number, date=row['date'], region=row['region'], form=row['form'],
                        kind='auction_notice_ceiling', quantity=row['quantity'], unit='таблетка',
                        rub_per_unit=row['price'], lot_ceiling_rub=row['amount'], url=row['url'],
                        primary_url=row['eis_url'], status='secondary_transcription',
                        attribution='Показание и когорта в извещении не установлены.',
                        used_in_calculation=False)
    return None


def indication_cases(name, trial_ids, as_of, base):
    if not trial_ids or not as_of:
        return []
    if isinstance(trial_ids, str):
        trial_ids = (trial_ids,)
    cutoff = date.fromisoformat(as_of)
    catalog = _catalog()
    visible = {r['id']: r for r in catalog['sources'] if r['public_by'] <= cutoff.isoformat()}
    normalized = ' '.join(name.casefold().split())
    result = []
    for row in catalog['cases']:
        if row['trial_id'] not in trial_ids or normalized not in row['asset_names']:
            continue
        required = set(row['scope_sources'])
        if not required <= visible.keys():
            continue
        options = [dict(option, funding_status='unknown', access_status='unknown',
                        status='documented_option')
                   for option in row['ru_alternatives'] if set(option['source_ids']) <= visible.keys()]
        needed = required.union(*(o['source_ids'] for o in options))
        data = {k: row[k] for k in ('trial_id', 'jurisdiction', 'cohort', 'effect_scope', 'trial_scope',
                                    'product', 'revisit', 'evidence_type')}
        data.update(as_of=as_of, method=catalog['method'], ru_alternatives=options,
                    sources=[dict(source) for key, source in visible.items() if key in needed],
                    forecast=unknown_forecast(), scenario=_scenario(base, row['product'], cutoff.year+1),
                    price_context=_notice(row.get('procurement_notice'), cutoff.isoformat()))
        result.append(data)
    return result
