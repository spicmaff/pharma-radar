"""Dated public examples are context, never silent cohort/price defaults."""
from copy import deepcopy
from datetime import date, timedelta
from fractions import Fraction
from functools import lru_cache
import json
from pathlib import Path
import re

from commercial_evidence import course_consumption


@lru_cache(maxsize=1)
def catalog():
    return json.loads((Path(__file__).parent/'fixtures/commercial_candidate_context.json').read_text(encoding='utf-8'))


def recompute_examples(case):
    """Use the same tested dose/unit calculator, not a second hand-written formula."""
    out = []
    dose, product = case.get('dosing') or {}, case['product_identity']
    for row in case.get('physical_quantity_examples', []):
        start = date(2027, 1, 1)
        spec = {'duration_days': row['horizon_days'], 'duration_basis': 'specified_course',
                'calendar_assumption': 'fixed_days', 'start_date': start.isoformat(),
                'adherence_fraction': row.get('adherence_fraction', 1), 'units_per_pack': product['units_per_pack'],
                'strength_mg_per_unit': product['strength_mg'], 'pack_rounding': 'whole_pack_per_patient',
                'price_rub_per_pack': None, 'price_basis': None, 'source_ref': ','.join(row['source_ids'])}
        if dose.get('dose_mg_per_kg') is not None:
            spec.update(route='intravenous', product_route='intravenous', schedule='explicit_dates',
                        dose=str(dose['dose_mg_per_kg']), dose_unit='mg/kg', body_weight_kg=row['weight_kg'],
                        administration_dates=[(start+timedelta(days=n-1)).isoformat() for n in row['infusion_days']],
                        pack_unit='vial', dose_rounding='whole_unit_per_administration')
            expected = row['vials_purchased']
        elif dose.get('dose_mg') is not None and dose.get('doses_per_day') is not None:
            spec.update(route='oral', product_route='oral', schedule='daily', dose=dose['dose_mg'], dose_unit='mg',
                        administrations_per_day=dose['doses_per_day'], pack_unit='tablet', dose_rounding='fractional_unit')
            expected = row['packs_purchased']
        else:
            continue
        result = course_consumption(spec)
        if Fraction(result['packs']) != expected:
            raise ValueError('Физический пример не воспроизводится: '+row['id'])
        out.append({'id': row['id'], 'source_ids': row['source_ids'], 'scenario': deepcopy(row), 'calculation': result,
                    'agrees_with_fixture': True, 'drug_cost_rub': None, 'validated_forecast': False})
    return out


def _name(value):
    return re.sub(r'\s+', ' ', str(value or '').casefold().replace('ё', 'е')).strip()


def for_card(card, as_of):
    """Exact identity and trial matching; a product-level context is never cohort admission."""
    date.fromisoformat(as_of)
    data = catalog()
    if data['reviewed_at'] > as_of:
        return []
    names = {_name(card.get('name')), *(_name(v) for v in card.get('aliases', []))}
    trials = set(card.get('ncts') or [])
    results = []
    for case in data['cases']:
        product = case['product_identity']
        labels = {_name(product.get(k)) for k in ('inn', 'trade_name', 'intervention', 'other_name')}
        labels.discard('')
        if not names & labels or case.get('trial_id') and case['trial_id'] not in trials:
            continue
        refs = {sid for s in data['sources'] for sid in [s['id']]}
        needed = set()
        def collect(v):
            if isinstance(v, dict):
                needed.update(v.get('source_ids', []))
                for child in v.values():
                    collect(child)
            elif isinstance(v, list):
                for child in v:
                    collect(child)
        collect(case)
        if not needed <= refs:
            raise ValueError('Контекст с оборванной ссылкой на источник')
        sources = [deepcopy(s) for s in data['sources'] if s['id'] in needed]
        if any(s['retrieved_at'][:10] > as_of for s in sources):
            continue
        results.append({'case': deepcopy(case), 'sources': sources, 'physical_calculations': recompute_examples(case),
                        'matching': 'exact_product_and_trial' if case.get('trial_id') else 'exact_product_cohort_not_admitted',
                        'available_by': data['reviewed_at'], 'used_for_cashflow': False, 'used_for_legal_clearance': False,
                        'note': 'Проверены содержание документов и размерности. Вес, длительность и непрерывность — явные сценарии; действующий реестр, доступ, цена и права отдельно не подтверждены.'})
    return results


def missing_financial_inputs(question):
    """Record explicitly missing inputs for requested financial estimates."""
    text = str(question or "").casefold().replace("ё", "е")
    if not re.search(r"\b(?:npv|rnpv|чдд|выручк\w*)\b", text):
        return None
    inputs = {
        "net_price": (r"цен\w*", "чистая цена и канал реализации"),
        "eligible_population": (r"когорт\w*|популяци\w*", "доступная популяция по годам"),
        "penetration": (r"проникновени\w*|дол[яию]", "доля охваченных пациентов"),
        "cost_of_goods": (r"себестоимост\w*", "себестоимость"),
        "capital_expenses": (r"capex|капиталовложени\w*", "CAPEX"),
        "operating_expenses": (r"opex|операционн\w* затрат\w*", "OPEX"),
        "launch_timing": (r"срок\w* запуск\w*|дат\w* запуск\w*", "срок запуска"),
        "discount_rate": (r"ставк\w* дисконтировани\w*", "ставка дисконтирования"),
    }
    missing = {}
    for clause in re.split(r"[.!?;\n]", text):
        if not re.search(r"\b(?:не (?:задан\w*|указан\w*|предоставлен\w*)|отсутству\w*|нет данных)\b", clause):
            continue
        # A sentence may mix available and absent inputs.
        pieces = re.split(r"[,;]", clause)
        tail = []
        for piece in reversed(pieces):
            if re.search(r"(?<!не )\b(?:известн[аыо]|задан[аыо]|указан[аыо])\b|[0-9]", piece):
                break
            tail.insert(0, piece)
        scope = ", ".join(tail)
        for key, (pattern, name) in inputs.items():
            if re.search(r"\b(?:" + pattern + r")\b", scope):
                missing[key] = name
    if not missing:
        return None
    # A missing DCF input can block NPV even if revenue remains calculable.
    revenue_blocked = bool(set(missing) & {"net_price", "eligible_population", "penetration"})
    npv_requested = bool(re.search(r"\b(?:npv|rnpv|чдд)\b", text))
    revenue_requested = bool(re.search(r"\bвыручк\w*\b", text))
    metrics = {}
    if revenue_requested and revenue_blocked:
        metrics["annual_revenue"] = None
    if npv_requested:
        metrics["npv"] = None
    if not metrics:
        return None
    names = ", ".join("годовая выручка" if key == "annual_revenue" else "NPV" for key in metrics)
    requirements = {
        "net_price": "Собрать договорную цену с валютой, датой, каналом и скидками, а также расход упаковок на пациента с учётом длительности терапии.",
        "eligible_population": "Указать показание, линию лечения и долю популяции с доступом к лечению по каждому году.",
        "penetration": "Обосновать долю пациентов, начинающих лечение, по годам и сценариям.",
        "cost_of_goods": "Разнести себестоимость единицы продукции и прочие переменные затраты.",
        "capital_expenses": "Подтвердить календарь капиталовложений и затрат на подготовку площадки.",
        "operating_expenses": "Зафиксировать постоянные операционные затраты и период, к которому они относятся.",
        "launch_timing": "Задать дату запуска и горизонт годового денежного потока.",
        "discount_rate": "Обосновать ставку дисконтирования в выбранной валюте и проверить чувствительность к цене, объёму и сроку запуска.",
    }
    actions = [{"input": key, "status": "open", "request": requirements[key]} for key in missing]
    summary = f"Для расчёта ({names}) недостаточно данных. Требуются следующие действия. "
    summary += " ".join(action["request"] for action in actions)
    if re.search(r"локализац|производств", text):
        summary += (" Расход препарата в мг и упаковках можно проверить отдельно, если известны режим и длительность курса. "
                    "Для проекта локализации также нужны документы о местной регистрации, патентных правах и готовности площадки.")
    summary += " До получения подтверждённых входов инвестиционная привлекательность остаётся неопределённой."
    return {"status": "missing_explicit_inputs", "metrics": metrics, "missing": list(missing),
            "source": "original_question", "decision": "insufficient_inputs",
            "collection_tasks": actions, "summary": summary}
