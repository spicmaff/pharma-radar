"""Finite, auditable operators for the Phase 0 registry. No external dependencies.

Each operator takes its own fully specified aggregate inputs. Unsupported inference
and absent prerequisites yield explicit abstention. No operator produces a universal
asset score. Catalogue metadata joins back to the source records by their original IDs.
"""
from copy import deepcopy
from fractions import Fraction
from datetime import date
from itertools import product
from math import exp, fsum, isfinite, log


class Abstain(ValueError):
    """The requested estimand is not identified from these inputs."""


METHODS = {}


def method(key, formula, sample, outputs, scope, kind="bounded_calculation"):
    def register(func):
        METHODS[key] = dict(formula=formula, example=sample, output_fields=outputs, scope=scope,
                            status=kind, fn=func)
        return func
    return register


def require(condition, reason):
    if not condition:
        raise Abstain(reason)


def number(x):
    require(type(x) in (float, int) and -1e15 <= x <= 1e15 and isfinite(x), "Требуется конечное число в допустимом диапазоне ±10¹⁵.")
    return x


def nonneg(x):
    require(number(x) >= 0, "Ожидается неотрицательное значение.")
    return x


def positive(x):
    require(number(x) > 0, "Требуется положительный знаменатель или параметр.")
    return x


def prob(x):
    require(0 <= number(x) <= 1, "Вероятность или доля вне [0,1].")
    return x


def count(x):
    require(type(x) is int and 0 <= x <= 10**12, "Требуется целое неотрицательное число наблюдений.")
    return x


def boolean(x):
    require(type(x) is bool, "Требуется явно подтверждённое логическое условие.")
    return x


def rate(s,n):
    count(s); count(n)
    require(0 < n and s <= n, "Нужен положительный знаменатель, включающий числитель.")
    return s/n


def vec(x, check=number):
    require(isinstance(x,list) and 0 < len(x) <= 128, "Требуется список из 1–128 элементов.")
    return [check(v) for v in x]


def ids(x):
    require(isinstance(x,str) and 0 < len(x.strip()) <= 160, "Требуется короткий непустой идентификатор.")
    return x.strip()


def aligned(*arrays):
    require(len({len(x) for x in arrays}) == 1, "Размерности или число страт не совпадают.")


def weights(x):
    w = vec(x, prob)
    require(abs(fsum(w)-1) <= 1e-10,"Веса вероятностей должны суммироваться в 1.")
    return w


def dot(a,b):
    aligned(a,b)
    return fsum(x*y for x,y in zip(a,b))


def interval(x):
    v=vec(x)
    require(len(v)==2 and v[0]<=v[1],"Требуется упорядоченная пара границ.")
    return v


def states(u):
    require(isinstance(u,dict) and 1 <= len(u) <= 48, "Нужна конечная таблица действий и общих состояний.")
    v={ids(k):vec(r) for k,r in u.items()}
    aligned(*v.values())
    return v


def winner(scores):
    best=max(scores.values())
    return [k for k,v in scores.items() if v==best]


def _q(value):
    """Compare submitted decimal values exactly, converting only public outputs to float."""
    return Fraction(str(value))


def _mass(values):
    # Recheck prior tolerance as usual, then remove accepted summation drift.
    # Keep the size of rational denominators bounded for conditional signal arrays.
    v=[_q(x) for x in weights(values)]
    total=sum(v)
    require(total==1 or total.denominator<=10**24,
            "Уточните нормировку вероятностей до суммарной массы 1.")
    return [x/total for x in v]


def _finite_table(raw):
    u=states(raw)
    require(len(u)==len(raw), "Повторяющиеся идентификаторы после удаления пробелов.")
    return {a:list(map(_q,row)) for a,row in u.items()}


def _weighted(v,p):
    aligned(v,p)
    return sum((a*b for a,b in zip(v,p)),Fraction(0))


def _as_numbers(scores):
    return {k:float(v) for k,v in scores.items()}



def known_gate(value):
    require(value in ("verified", "unknown", "disputed"), "Статус должен быть verified, unknown или disputed.")
    return value


@method(
    'CD-01',
    'P(path)=∏ sᵢ/nᵢ',
    dict(successes=[8, 4], mature_totals=[10, 8], complete=True),
    {'path_rate': 'доля'},
    'Описательная частота одного последовательного пути в полностью наблюдаемой исторической когорте.',
)
def transitions(successes, mature_totals, complete):
    require(boolean(complete), 'Есть цензурированные или незрелые переходы.')
    s, n = (vec(successes, count), vec(mature_totals, count))
    aligned(s, n)
    require(s[:-1] == n[1:], 'По этапам не прослеживается одна и та же когорта.')
    r = 1
    for a, b in zip(s, n):
        r *= rate(a, b)
    return dict(path_rate=r)


@method(
    'CD-02',
    'R=C_free/target; статусы оцениваются раздельно',
    dict(free_value=2, target=1, matched_units=True, pillars=['verified', 'verified', 'unknown']),
    {'ratio': 'отношение', 'pillars': 'статусы'},
    'Только согласованные единицы и три независимо переданных свидетельства. Эффективность из отношения не идентифицирована.',
)
def pillars(free_value, target, matched_units, pillars):
    require(boolean(matched_units), 'Несовместимые единицы.')
    p = vec(pillars, known_gate)
    require(len(p) == 3, 'Нужны три столпа.')
    return dict(ratio=nonneg(free_value) / positive(target), pillars=p)


@method(
    'CD-03',
    'RR=(s₁/n₁)/(s₀/n₀)',
    dict(s1=12, n1=60, s0=10, n0=100, matched=True),
    {'historical_rr': 'отношение рисков'},
    'Сопоставимые исторические группы. Индивидуальная вероятность успеха из отношения не выводится.',
)
def historical_rr(s1, n1, s0, n0, matched):
    require(boolean(matched), 'Классы не сопоставимы.')
    return dict(historical_rr=rate(s1, n1) / positive(rate(s0, n0)))


@method(
    'CD-04',
    'Δmedian=m₁−m₀; ORR=s/n',
    dict(median1=7, median0=3, responses=6, evaluable=20, matched_estimand=True),
    {'median_difference': 'мес.', 'response_rate': 'доля', 'hazard_ratio': 'не определено'},
    'Описательные медианы одного estimand/популяции и наблюдаемая частота ответа. HR требует данных времени до события.',
)
def endpoints(median1, median0, responses, evaluable, matched_estimand):
    require(boolean(matched_estimand), 'Различающиеся estimand.')
    return dict(median_difference=nonneg(median1) - nonneg(median0), response_rate=rate(responses, evaluable), hazard_ratio=None)


@method(
    'CD-05',
    'r=stops/N; margin=exposure_ref/exposure_observed',
    dict(stops=5, n=50, reference=40, observed=10, complete=True, matched_exposure=True),
    {'stop_rate': 'доля', 'exposure_margin': 'отношение'},
    'Простая полная когорта без конкурирующих исходов и сравнимые свободные AUC.',
)
def safety(stops, n, reference, observed, complete, matched_exposure):
    require(boolean(complete) and boolean(matched_exposure), 'Неполное наблюдение или несовместимые экспозиции.')
    return dict(stop_rate=rate(stops, n), exposure_margin=nonneg(reference) / positive(observed))


@method(
    'CD-06',
    'f_tested=positive/tested; cohort∈[positive,positive+N−tested]',
    dict(population=100, tested=60, positive=15),
    {'tested_positive_rate': 'доля', 'known_positive': 'люди', 'cohort_bounds': 'люди'},
    'Описательная доля среди обследованных. Интервал для популяции предполагает идеальный тест.',
)
def marker(population, tested, positive):
    n, t, s = (count(population), count(tested), count(positive))
    require(s <= t <= n, 'Требуется positive ≤ tested ≤ population.')
    return dict(tested_positive_rate=s / t if t else None, known_positive=s, cohort_bounds=[s, s + n - t])


@method(
    'UMN-01',
    'inflow=N·∏ pᵢ|history; DALY=YLL+YLD',
    dict(annual_incident=1000, probabilities=[0.4, 0.25], nested=True, yll=10, yld=3),
    {'eligible_inflow': 'люди/год', 'daly': 'годы'},
    'Входы — вложенные условные доли одной популяции. DALY отдельно на сопоставимом горизонте.',
)
def burden(annual_incident, probabilities, nested, yll, yld):
    require(boolean(nested), 'Маргинальные доли не образуют вложенную воронку.')
    n = nonneg(annual_incident)
    for p in vec(probabilities, prob):
        n *= p
    return dict(eligible_inflow=n, daly=nonneg(yll) + nonneg(yld))


@method(
    'UMN-02',
    'Сверка наличия формы и компаратора',
    dict(comparator_documented=False, validated_form=False),
    {'eligible_for_review': 'логический', 'grade': 'внешняя экспертиза'},
    'Документальный шлюз. Полная шкала ESMO-MCBS и клинически значимое индивидуальное изменение не реализованы.',
    'documentary_gate',
)
def clinical_grade(comparator_documented, validated_form):
    return dict(eligible_for_review=boolean(comparator_documented) and boolean(validated_form), grade=None)


@method(
    'UMN-03',
    'Отдельные состояния регистрации и подтверждённой поставки',
    dict(approved_count=2, supply='unknown'),
    {'approved_count': 'препараты', 'supply_status': 'статус'},
    'Наличие зарегистрированного стандарта и доступность исследуются раздельно.',
    'documentary_gate',
)
def unmet(approved_count, supply):
    return dict(approved_count=count(approved_count), supply_status=known_gate(supply))


@method(
    'UMN-04',
    'QALY=Σyearsᵢ·utilityᵢ',
    dict(years=[0.5], utilities=[0.8], matched_tariff=True),
    {'qaly': 'QALY'},
    'Интеграл при заданной кусочно-постоянной полезности на одном тарифе, включая отрицательные значения.',
)
def qaly(years, utilities, matched_tariff):
    require(boolean(matched_tariff), 'Нужен согласованный тариф.')
    u = vec(utilities)
    require(all((v <= 1 for v in u)), 'Значение тарифа выше полного здоровья.')
    return dict(qaly=dot(vec(years, nonneg), u))


@method(
    'UMN-05',
    'T=Σvisitsᵢ·hoursᵢ',
    dict(visits=[4], hours=[2]),
    {'hours_total': 'часы'},
    'Описательная временная нагрузка. Предпочтения пациента не выводятся.',
)
def service_time(visits, hours):
    return dict(hours_total=dot(vec(visits, count), vec(hours, nonneg)))


@method(
    'PP-01',
    'Вектор статусов пяти требований 5R',
    dict(evidence=['verified', 'verified', 'verified', 'verified', 'unknown']),
    {'evidence': 'статусы', 'unresolved': 'число', 'go': 'решение эксперта'},
    'Документальный шлюз. Подтверждение всех критериев не уполномочивает автоматически одобрять проект.',
    'documentary_gate',
)
def five(evidence):
    v = vec(evidence, known_gate)
    require(len(v) == 5, 'Нужен вектор 5R.')
    return dict(evidence=v, unresolved=sum((x != 'verified' for x in v)), go=None)


@method(
    'PP-02',
    '[l,u] против включённой границы ≥m',
    dict(bounds=[3, 7], minimum=5),
    {'classification': 'категория'},
    'Одна измеримая характеристика TPP и согласованное направление предпочтения.',
)
def target(bounds, minimum):
    a, b = interval(bounds)
    m = number(minimum)
    return dict(classification='pass' if a >= m else 'fail' if b < m else 'uncertain')


@method(
    'PP-03',
    'QED=exp(Σw·ln d/Σw); MPO=Σcomponent',
    dict(desirability=[0.5, 0.5], weights=[1, 1], components=[1, 1, 1, 1, 1, 1]),
    {'qed': '[0,1]', 'mpo': '[0,6]'},
    'Агрегация уже вычисленных валидированных функций желательности. Дескрипторы из структуры не прогнозируются.',
)
def desirability(desirability, weights, components):
    d, w, c = (vec(desirability, prob), vec(weights, positive), vec(components, prob))
    aligned(d, w)
    require(len(c) == 6, 'Для CNS MPO нужно шесть компонентов.')
    return dict(qed=exp(dot(w, [log(i) for i in d]) / fsum(w)) if all(d) else 0, mpo=fsum(c))


@method(
    'PP-04',
    'rNPV=ΣCFᵢ·P(reachᵢ)/(1+r)^tᵢ',
    dict(cashflows=[-10, 24], years=[0, 1], reach_probabilities=[1, 0.5], discount=0.2, accounting_verified=True),
    {'conditional_rnpv': 'денежная единица входа'},
    'Только заданные вероятности достижения однократно учтённых денежных потоков. Источник вероятностей не оценивается.',
)
def rnpv(cashflows, years, reach_probabilities, discount, accounting_verified):
    require(boolean(accounting_verified), 'Не подтверждён однократный учёт риска.')
    c, t, p = (vec(cashflows), vec(years, nonneg), vec(reach_probabilities, prob))
    aligned(c, t, p)
    r = nonneg(discount)
    return dict(conditional_rnpv=fsum((a * b / (1 + r) ** k for a, b, k in zip(c, p, t))))


@method(
    'PP-05',
    'max ΣxᵢVᵢ при ΣxᵢCᵢ≤B',
    dict(capital=[6, 5, 5], values=[12, 9, 9], budget=10),
    {'value': 'денежная единица входа', 'selected_indices': 'индексы с нуля'},
    'Точный перебор до 12 независимых неделимых пакетов; отказ включён.',
)
def investment(capital, values, budget):
    c, v = (vec(capital, nonneg), vec(values))
    aligned(c, v)
    b = nonneg(budget)
    require(len(c) <= 12, 'Лимит полного перебора 12.')
    best = (0, 0, ())
    for i in product((False, True), repeat=len(c)):
        cost = dot(i, c)
        value = dot(i, v)
        if cost <= b and (value, -cost) > best[:2]:
            best = (value, -cost, tuple((j for j, k in enumerate(i) if k)))
    return dict(value=best[0], selected_indices=list(best[2]))


@method(
    'FC-01',
    'd=date₂−date₁',
    dict(first='2025-02-01', second='2025-03-01', same_event_basis=True),
    {'lag_days': 'дни'},
    'Календарная разность только на общей территории, при одинаковом определении события.',
)
def lag(first, second, same_event_basis):
    require(boolean(same_event_basis), 'Временные точки несопоставимы.')
    return dict(lag_days=(date.fromisoformat(ids(second)) - date.fromisoformat(ids(first))).days)


@method(
    'FC-02',
    'HHI=Σsᵢ²; distinct=count(unique canonical IDs)',
    dict(shares=[0.6, 0.4], canonical_trials=['N1', 'N1']),
    {'hhi': '[0,1]', 'unique_trials': 'исследования'},
    'Доли должны покрывать одну категорию. Для двойников нужны внешне разрешённые устойчивые ключи.',
)
def crowd(shares, canonical_trials):
    s = weights(shares)
    return dict(hhi=dot(s, s), unique_trials=len(set(vec(canonical_trials, ids))))


@method(
    'FC-03',
    'max(документированные ограничения)',
    dict(bound_years=[2028, 2030], local_scope=True),
    {'last_documented_restriction_year': 'год', 'clearance': 'не определено'},
    'Только сведения из заранее проверенных ограничений в заданной юрисдикции. Система не устанавливает правовую чистоту.',
    'documentary_gate',
)
def rights(bound_years, local_scope):
    require(boolean(local_scope), 'Не подтверждена применимость к территории.')
    return dict(last_documented_restriction_year=max(vec(bound_years, count)), clearance=None)


@method(
    'FC-04',
    'reference=latest comparator with effective_year≤launch',
    dict(launch=2030, years=[2025, 2029], comparators=['X', 'Y']),
    {'comparator': 'идентификатор'},
    'Условная траектория стандартов терапии. Сравнительный клинический эффект не вычисляется.',
)
def comparator(launch, years, comparators):
    y, c = (vec(years, count), vec(comparators, ids))
    aligned(y, c)
    require(len(set(y)) == len(y), 'Два противоречивых состояния в одном году.')
    t = count(launch)
    available = [(a, b) for a, b in zip(y, c) if a <= t]
    require(available, 'Нет стандарта на дату.')
    return dict(comparator=max(available)[1])


@method(
    'FC-05',
    'f≤min(1, capacity/(eligible·units))',
    dict(capacity=20, eligible=100, units_per_patient=1),
    {'displacement_upper': 'доля'},
    'Ресурсная верхняя граница, не вероятность вытеснения.',
)
def capacity(capacity, eligible, units_per_patient):
    return dict(displacement_upper=min(1, nonneg(capacity) / (positive(eligible) * positive(units_per_patient))))


@method(
    'CMC-01',
    'D₀=dose/(volume·solubility)',
    dict(dose_mg=100, volume_ml=250, solubility_mg_ml=1),
    {'dose_number': 'отношение', 'bcs_class': 'не определено'},
    'Описательное отношение из согласованных единиц. Не устанавливает класс проницаемости или производственный процесс.',
)
def dose_number(dose_mg, volume_ml, solubility_mg_ml):
    return dict(dose_number=nonneg(dose_mg) / (positive(volume_ml) * positive(solubility_mg_ml)), bcs_class=None)


@method(
    'CMC-02',
    'LLS=max(parallel_lengths)+common; total=Σparallel+common',
    dict(parallel_lengths=[2, 3], common=1),
    {'lls': 'число этапов', 'total': 'число этапов'},
    'Абстрактный граф из уже известных чисел стадий: непересекающиеся параллельные участки и общий суффикс. Технологические данные отсутствуют.',
)
def stages(parallel_lengths, common):
    p = vec(parallel_lengths, count)
    c = count(common)
    return dict(lls=max(p) + c, total=sum(p) + c)


@method(
    'CMC-03',
    'PMI=input/output; COGS fraction=COGS/net',
    dict(input_mass=50, output_mass=2, cogs=12, net=30, matched_units=True),
    {'pmi': 'кг/кг', 'cogs_fraction': 'доля'},
    'Две учётные величины при совпадающем материальном и денежном периметре.',
)
def material(input_mass, output_mass, cogs, net, matched_units):
    require(boolean(matched_units), 'Несогласованные единицы и границы учёта.')
    return dict(pmi=nonneg(input_mass) / positive(output_mass), cogs_fraction=nonneg(cogs) / positive(net))


@method(
    'CMC-04',
    'µg/m³=1 000·mg/m³',
    dict(mg_m3=0.001),
    {'microgram_m3': 'мкг/м³'},
    'Только пересчёт единиц концентрации. Допустимая суточная экспозиция и категория защиты не выводятся.',
)
def convert(mg_m3):
    return dict(microgram_m3=1000 * nonneg(mg_m3))


@method(
    'CMC-05',
    'mass/day=mass_per_gram·grams_per_day; <LOQ подтверждает ≤limit лишь при LOQ≤limit',
    dict(ng_per_g=2, g_per_day=3, loq_ng_day=10, limit_ng_day=5),
    {'measured_ng_day': 'нг/сут', 'below_loq_proves_limit': 'логический'},
    'Два раздельных учебных наблюдения: пересчёт измеренной величины и интерпретация цензурированного результата. Лимиты передаёт эксперт.',
)
def quality(ng_per_g, g_per_day, loq_ng_day, limit_ng_day):
    return dict(measured_ng_day=nonneg(ng_per_g) * nonneg(g_per_day), below_loq_proves_limit=nonneg(loq_ng_day) <= nonneg(limit_ng_day))


@method(
    'CMC-06',
    'observed coverage=(same packaging) and observed≥required',
    dict(observed_months=6, required_months=24, matched_pack=True, passing_batches=3, total_batches=3),
    {'coverage': 'логический', 'tested_batches': 'серии', 'passing_batches': 'серии'},
    'Документальный охват срока и упаковки. Экстраполяция стабильности отсутствует.',
    'documentary_gate',
)
def stability(observed_months, required_months, matched_pack, passing_batches, total_batches):
    rate(passing_batches, total_batches)
    return dict(coverage=nonneg(observed_months) >= nonneg(required_months) and boolean(matched_pack), tested_batches=total_batches, passing_batches=passing_batches)


@method(
    'REG-01',
    'Статус granted требует явного решения',
    dict(documented='submitted', matching_scope=True),
    {'grant_status': 'статус'},
    'Событие, юрисдикция и программа задаются подтверждённым источником. Расчёт не присваивает регуляторный статус.',
    'documentary_gate',
)
def grant(documented, matching_scope):
    require(documented in ('submitted', 'granted', 'denied', 'unknown'), 'Неизвестный тип события.')
    return dict(grant_status=documented if boolean(matching_scope) and documented in ('granted', 'denied') else 'unknown')


@method(
    'REG-02',
    'Сверка endpoint, механизма, показания и юрисдикции',
    dict(matches=[True, False, True, True]),
    {'comparable_precedent': 'логический', 'surrogate_validity': 'не определено'},
    'Область документального прецедента. Совпадение всех полей само по себе не валидирует суррогатную точку.',
    'documentary_gate',
)
def precedent(matches):
    m = vec(matches, boolean)
    require(len(m) == 4, 'Нужно четыре признака сопоставимости.')
    return dict(comparable_precedent=all(m), surrogate_validity=None)


@method(
    'REG-03',
    'p₁=first/n; p_any=(first+later)/n',
    dict(first=6, later=2, mature=10, complete=True),
    {'first_cycle_rate': 'доля', 'eventual_rate': 'доля'},
    'Исторические полностью наблюдаемые заявки, взаимоисключающие исходы. Перенос на конкретную новую заявку не выполняется.',
)
def approval(first, later, mature, complete):
    require(boolean(complete), 'Незрелое наблюдение не является отказом.')
    a, b = (count(first), count(later))
    return dict(first_cycle_rate=rate(a, mature), eventual_rate=rate(a + b, mature))


@method(
    'REG-04',
    'Регистрация и включение в перечень проверяются раздельно',
    dict(registered='verified', listed='unknown'),
    {'registered': 'статус', 'listed': 'статус'},
    'Два документальных признака для совпавших продукта, территории и даты.',
    'documentary_gate',
)
def listings(registered, listed):
    return dict(registered=known_gate(registered), listed=known_gate(listed))


@method(
    'COM-01',
    'peak=max(sales_t); first=min{t:sales_t=peak}',
    dict(sales=[10, 20, 20]),
    {'peak': 'денежная единица/год', 'first_year': 'номер года', 'boundary_peak': 'логический'},
    'Наблюдаемый пик в конечном горизонте. Значение за его пределами неизвестно.',
)
def peak(sales):
    s = vec(sales, nonneg)
    v = max(s)
    return dict(peak=v, first_year=1 + s.index(v), boundary_peak=s[-1] == v)


@method(
    'COM-02',
    'ICER=ΔC/ΔQ; INMB=λΔQ−ΔC',
    dict(delta_cost=100, delta_qaly=0.5, willingness=300),
    {'icer': 'денежная единица/QALY', 'inmb': 'денежная единица', 'quadrant': 'категория'},
    'Условная оценка для общей перспективы, горизонта и заданного λ. Знак ICER сам по себе не определяет предпочтение.',
)
def value(delta_cost, delta_qaly, willingness):
    c, q, l = (number(delta_cost), number(delta_qaly), nonneg(willingness))
    quadrant = 'dominant' if q >= 0 and c <= 0 and (q > 0 or c < 0) else 'dominated' if q <= 0 and c >= 0 and (q < 0 or c > 0) else 'tradeoff' if q or c else 'equivalent'
    return dict(icer=c / q if q else None, inmb=l * q - c, quadrant=quadrant)


@method(
    'COM-03',
    'Δbudget=switches·(new−old); erosion=1−net/gross',
    dict(population=100, switches=20, old=10, new=15, gross=100, net=80),
    {'budget_delta': 'денежная единица/период', 'erosion': 'доля'},
    'Денежный эффект переключения и отношение двух сопоставимых цен. Объём относится к одной непересекающейся группе.',
)
def budget(population, switches, old, new, gross, net):
    n, s = (count(population), count(switches))
    require(s <= n, 'Число переключений превышает когорту.')
    return dict(budget_delta=s * (nonneg(new) - nonneg(old)), erosion=1 - nonneg(net) / positive(gross))


@method(
    'COM-04',
    't*=min{t:ΣCF≥0}; интерполяция только при равномерных потоках',
    dict(flows=[-100, 40, 70], uniform=True),
    {'payback_period': 'периоды', 'interpolated': 'периоды'},
    'Накопленный недисконтированный денежный поток. Стартовый платёж учитывается в t=0.',
)
def payback(flows, uniform):
    f = vec(flows)
    flag = boolean(uniform)
    total = 0
    for t, x in enumerate(f):
        prior = total
        total += x
        if total >= 0:
            return dict(payback_period=t, interpolated=(0 if t == 0 else t - 1 - prior / x) if flag else None)
    return dict(payback_period=None, interpolated=None)


@method(
    'M01',
    'R²=Dab²/(Daa·Dbb)',
    dict(daa=4, dbb=9, dab=3),
    {'r2': '[0,1]'},
    'Компонент trial-level R² при заданной положительно-полуопределённой ковариации. Подгонка метаанализа и STE отсутствуют.',
)
def r2(daa, dbb, dab):
    a, b, c = (positive(daa), positive(dbb), number(dab))
    require(c * c <= a * b, 'Матрица ковариации недопустима.')
    return dict(r2=c * c / (a * b))


TRANSPORT_GATES = ('consistency', 'source_treatment_exchangeability', 'source_treatment_positivity', 'pretreatment_covariates', 'compatible_estimand', 'target_exchangeability', 'selection_positivity', 'target_distribution')


@method(
    'M02',
    'standardized RD=Σtarget_weight_g·(s₁g/n₁g−s₀g/n₀g)',
    dict(treated_events=[2, 5], treated_totals=[10, 10], control_events=[1, 1], control_totals=[10, 10], target_weights=[0.75, 0.25], gates=dict.fromkeys(TRANSPORT_GATES, True)),
    {'standardized_rd': 'разность рисков', 'stratum_rd': 'разности рисков'},
    'Условная стандартизация из исходных числителей и знаменателей по двум группам в предлечебных стратах. Требуются отдельные утверждения о причинной идентификации в источнике, согласованности estimand и переносе. Ни одно утверждение о ненаблюдаемом смешении не доказывается программой.',
)
def standardize(treated_events, treated_totals, control_events, control_totals, target_weights, gates):
    require(isinstance(gates, dict) and set(gates) == set(TRANSPORT_GATES), 'Не заданы раздельные условия идентификации эффекта и переноса.')
    for key in TRANSPORT_GATES:
        require(boolean(gates[key]), 'Отсутствует условие идентификации: ' + key)
    t1, n1, t0, n0 = [vec(v, count) for v in (treated_events, treated_totals, control_events, control_totals)]
    w = weights(target_weights)
    aligned(t1, n1, t0, n0, w)
    rds = []
    for a, b, c, d, p in zip(t1, n1, t0, n0, w):
        require(a <= b and c <= d, 'Число исходов превышает число наблюдавшихся в исходной группе.')
        require(p == 0 or (b > 0 and d > 0), 'В страте положительного целевого веса нет обеих исходных групп лечения.')
        rds.append(a / b - c / d if b and d else None)
    return dict(standardized_rd=fsum((v * p for v, p in zip(rds, w) if v is not None)), stratum_rd=rds)


@method(
    'M03',
    'Σ=ΛΛᵀ·Var(z)+diag(ψε)',
    dict(loadings=[1, 2], factor_variance=1, residual_variances=[1, 1]),
    {'covariance': 'матрица попарных ковариаций'},
    'Форвард-расчёт одного фактора с независимыми ошибками; знак/параметры латентной модели из наблюдений не оцениваются.',
)
def latent(loadings, factor_variance, residual_variances):
    l, r = (vec(loadings), vec(residual_variances, nonneg))
    aligned(l, r)
    f = nonneg(factor_variance)
    return dict(covariance=[[x * y * f + (r[i] if i == j else 0) for j, y in enumerate(l)] for i, x in enumerate(l)])


@method(
    'M04',
    'α′=α+a·s_h+s; β′=β+a·f_h+f',
    dict(alpha=1, beta=1, hist_success=8, hist_failure=2, power=0.5, new_success=2, new_failure=1, compatible=True),
    {'alpha': 'псевдосчёт', 'beta': 'псевдосчёт', 'mean': 'доля'},
    'Фиксированная степенная априорная модель Beta–Binomial при переносимых наблюдениях. Иерархический robust-MAP не подгоняется.',
)
def power_prior(alpha, beta, hist_success, hist_failure, power, new_success, new_failure, compatible):
    a = prob(power)
    require(boolean(compatible) or a == 0, 'Заимствование из несопоставимой истории.')
    u = positive(alpha) + a * count(hist_success) + count(new_success)
    v = positive(beta) + a * count(hist_failure) + count(new_failure)
    return dict(alpha=u, beta=v, mean=u / (u + v))


@method(
    'M05',
    'mean=m_obs+f_missing·δ',
    dict(missing=0.25, observed_mean=4, delta=-2),
    {'scenario_mean': 'единицы исхода'},
    'Одна заданная pattern-mixture чувствительность. Закон пропусков и δ не идентифицированы наблюдениями.',
)
def missing(missing, observed_mean, delta):
    return dict(scenario_mean=number(observed_mean) + prob(missing) * number(delta))


@method(
    'M06',
    'risk∈[events/N,(events+N−observed)/N]',
    dict(population=100, observed=60, events=30),
    {'risk_bounds': 'доля, sharp bounds'},
    'Точный непараметрический интервал для бинарного исхода, наблюдаемые исходы без ошибок. Частота в отсутствующих не подставляется.',
)
def manski(population, observed, events):
    v = marker(population, observed, events)['cohort_bounds']
    return dict(risk_bounds=[x / positive(population) for x in v])


@method(
    'M07',
    'P(B)=p·q+(1−p)r; P(A|B)=pq/P(B)',
    dict(prior=0.25, likelihood=0.8, other_likelihood=0.4),
    {'evidence_probability': 'доля', 'posterior': 'условная доля'},
    'Два бинарных узла с заданными вероятностями, без обучения структуры и причинной интерпретации.',
)
def bayes(prior, likelihood, other_likelihood):
    p, q, r = (prob(prior), prob(likelihood), prob(other_likelihood))
    b = p * q + (1 - p) * r
    return dict(evidence_probability=b, posterior=p * q / b if b else None)


@method(
    'M08',
    'v′=1/(1/v₀+1/v_y); μ′=v′(μ₀/v₀+y/v_y)',
    dict(prior_mean=0, prior_variance=1, observation=2, observation_variance=1),
    {'mean': 'единицы наблюдения', 'variance': 'единицы²'},
    'Одна нормальная сопряжённая группа с известными дисперсиями. Иерархические гиперпараметры не оцениваются.',
)
def shrink(prior_mean, prior_variance, observation, observation_variance):
    p, y = (positive(prior_variance), positive(observation_variance))
    post = 1 / (1 / p + 1 / y)
    return dict(mean=post * (number(prior_mean) / p + number(observation) / y), variance=post)


@method(
    'M09',
    'extrema_{p∈[l,u]} p·q+(1−p)r',
    dict(prior_bounds=[0.2, 0.4], likelihood=0.8, other_likelihood=0.1),
    {'marginal_bounds': 'доля'},
    'Точный интервал для двух узлов при единственном интервальном prior. Полная кредальная сеть не оценивается.',
)
def credal(prior_bounds, likelihood, other_likelihood):
    l, u = interval(prior_bounds)
    q, r = (prob(likelihood), prob(other_likelihood))
    return dict(marginal_bounds=sorted([p * q + (1 - p) * r for p in (prob(l), prob(u))]))


@method(
    'M10',
    'm(A)∝Σ_{B∩C=A}m₁(B)m₂(C); denom=1−K',
    dict(mass1=[1, 0, 0], mass2=[0, 1, 0], cluster1='A', cluster2='B', independent=True),
    {'conflict': 'доля', 'mass': '[за,против,вся рамка] или null'},
    'Две массы на бинарной рамке. Общий источник или неподтверждённая независимость блокирует комбинацию; при полном конфликте правило не определено.',
)
def evidence_mass(mass1, mass2, cluster1, cluster2, independent):
    a, b = (weights(mass1), weights(mass2))
    require(len(a) == len(b) == 3, 'Нужна бинарная рамка.')
    require(ids(cluster1) != ids(cluster2) and boolean(independent), 'Зависимые источники нельзя объединить этим правилом.')
    k = a[0] * b[1] + a[1] * b[0]
    nums = [a[0] * b[0] + a[0] * b[2] + a[2] * b[0], a[1] * b[1] + a[1] * b[2] + a[2] * b[1], a[2] * b[2]]
    denom = fsum(nums)
    return dict(conflict=k, mass=[v / denom for v in nums] if denom else None)


@method(
    'M11',
    'C(t)=D/V·exp(−CL·t/V)',
    dict(amount=10, volume=2, clearance=2, time=0.6931471805599453),
    {'initial': 'условная величина/объём', 'value': 'условная величина/объём'},
    'Безразмерный математический однокамерный учебный стенд. Не используется для дозирования или клинического прогноза.',
)
def decay(amount, volume, clearance, time):
    v = positive(volume)
    c = nonneg(amount) / v
    return dict(initial=c, value=c * exp(-nonneg(clearance) * nonneg(time) / v))


@method(
    'M12',
    'assurance=Σpᵢ·powerᵢ',
    dict(prior_weights=[0.25, 0.75], conditional_power=[0.8, 0.2], prior_justified=True),
    {'assurance': 'доля'},
    'Дискретное математическое ожидание условной мощности при явно заданном prior. Дизайн исследования не валидируется.',
)
def assurance(prior_weights, conditional_power, prior_justified):
    require(boolean(prior_justified), 'Априорное распределение не обосновано.')
    return dict(assurance=dot(weights(prior_weights), vec(conditional_power, prob)))


@method(
    'M13',
    'base_rate=successes/N',
    dict(successes=12, total=40, complete=True, matched_class=True),
    {'reference_rate': 'историческая доля'},
    'Одна зрелая проверенная референсная группа. Персональный прогноз и вывод о цензурированной группе недоступны.',
)
def reference(successes, total, complete, matched_class):
    require(boolean(complete) and boolean(matched_class), 'Цензура или несопоставимый класс.')
    return dict(reference_rate=rate(successes, total))


@method(
    'M14',
    'IPW=Σ(yᵢ/πᵢ)/Σ(1/πᵢ)',
    dict(outcomes=[1, 1, 0], inclusion=[1, 1, 0.5], selection_model_verified=True),
    {'raw_rate': 'доля', 'ipw_rate': 'доля'},
    'Самонормированный IPW при заданном положительном механизме включения. Механизм публикации и скрытые исходы не оцениваются.',
)
def selection(outcomes, inclusion, selection_model_verified):
    require(boolean(selection_model_verified), 'Вероятности включения не подтверждены.')
    y, p = (vec(outcomes, count), vec(inclusion, prob))
    aligned(y, p)
    require(all((x <= 1 for x in y)), 'Нужен бинарный исход.')
    w = [1 / positive(x) for x in p]
    return dict(raw_rate=fsum(y) / len(y), ipw_rate=dot(w, y) / fsum(w))


@method(
    'M15',
    'BS=(p−y)²; log-loss=−ln p_y; IS=(u−l)+2/α·distance(y,[l,u]); CRPS_point=|x−y|',
    dict(probability=0.8, event=1, bounds=[0, 2], observation=3, alpha=0.2, point_prediction=1),
    {'brier': 'квадрат доли', 'logloss': 'наты', 'interval_score': 'единицы исхода', 'point_crps': 'единицы исхода'},
    'Одиночные правильно ориентированные потери. Калькулятор не доказывает калибровку по одному исходу; бесконечная log-loss маркируется отдельно.',
)
def scoring(probability, event, bounds, observation, alpha, point_prediction):
    p, y = (prob(probability), count(event))
    require(y in (0, 1), 'Нужен бинарный исход.')
    l, u = interval(bounds)
    o = number(observation)
    a = prob(alpha)
    require(0 < a < 1, 'Нужно 0<α<1.')
    true_p = p if y else 1 - p
    return dict(brier=(p - y) ** 2, logloss=-log(true_p) if true_p else 'unbounded', interval_score=u - l + 2 / a * max(0, l - o, o - u), point_crps=abs(number(point_prediction) - o))


@method(
    'M16',
    'EU=Σp_s u_as; maximin=max_a min_s u_as',
    dict(utilities={'A': [10, -2], 'B': [3, 3]}, probabilities=[0.5, 0.5]),
    {'expected': 'полезность', 'maximin_values': 'полезность', 'eu_actions': 'действия', 'maximin_actions': 'действия'},
    'Две явно разделённые политики на заданной таблице полезности. При probabilities=null вычисляется только maximin.',
)
def decide(utilities, probabilities):
    u = _finite_table(utilities)
    worst = {a: min(v) for a, v in u.items()}
    w = _mass(probabilities) if probabilities is not None else None
    eu = {a: _weighted(v,w) for a, v in u.items()} if w else None
    return dict(expected=_as_numbers(eu) if eu else None, eu_actions=winner(eu) if eu else [],
                maximin_values=_as_numbers(worst), maximin_actions=winner(worst))


@method(
    'M17',
    'P(rank=1)=длина{w:S_A(w)>S_B(w)}/(u−l), S=w·x₁+(1−w)x₂',
    dict(criteria={'A': [1, 0], 'B': [0, 1]}, weight_bounds=[0, 1]),
    {'rank1': 'доля', 'tie_probability': 'доля'},
    'Точный частный случай SMAA-2. Два действия, две полностью заданные сонаправленные сопоставимые шкалы, равномерный вес в интервале. При точной ничьей вес первого ранга делится поровну.',
)
def acceptability(criteria, weight_bounds):
    z = _finite_table(criteria)
    require(len(z) == 2 and len(next(iter(z.values()))) == 2, 'Требуется матрица два на два.')
    a, b = list(z)
    l, u = [_q(prob(t)) for t in interval(weight_bounds)]
    d0 = z[a][1] - z[b][1]
    slope = z[a][0] - z[b][0] - d0
    left, right = (d0 + slope * l, d0 + slope * u)
    tie = 0.0
    if left == right == 0:
        win = 0.5
        tie = 1.0
    elif min(left, right) >= 0:
        win = 1.0
    elif max(left, right) <= 0:
        win = 0.0
    else:
        crossing = -d0 / slope
        win = (u - crossing) / (u - l) if slope > 0 else (crossing - l) / (u - l)
    return dict(rank1={a:float(win), b:float(1-win)}, tie_probability=tie)


@method(
    'M18',
    'V_option=−cost+discount·Σp_s max(exercise_s,abandon_s)',
    dict(probabilities=[0.5, 0.5], exercise=[10, -6], abandon=[0, 0], option_cost=0, discount=0, years=1),
    {'flexible': 'единицы ценности', 'committed': 'единицы ценности', 'option_increment': 'единицы ценности'},
    'Двухэтапное дерево: полное раскрытие состояния до решения об исполнении. Только цена приобретения права входит в гибкий маршрут.',
)
def option(probabilities, exercise, abandon, option_cost, discount, years):
    w, e, a = (_mass(probabilities), list(map(_q,vec(exercise))), list(map(_q,vec(abandon))))
    aligned(w, e, a)
    df = _q((1 + nonneg(discount)) ** (-nonneg(years)))
    flexible = df * _weighted([max(i,j) for i,j in zip(e,a)], w) - _q(nonneg(option_cost))
    committed = df * _weighted(e,w)
    return dict(flexible=float(flexible), committed=float(committed), option_increment=float(flexible - committed))


@method(
    'M19',
    'regret_as=max_b u_bs−u_as; choose min_a max_s regret_as',
    dict(utilities={'A': [10, 0], 'B': [6, 6]}, aspiration=7),
    {'regret': 'матрица полезности', 'worst_regret': 'полезность', 'minimax_actions': 'действия', 'robust_actions': 'действия'},
    'Точный конечный набор общих сценариев; без вероятностей. Робастность относится только к перечисленным состояниям.',
)
def regret(utilities, aspiration):
    u = _finite_table(utilities)
    peaks = [max(v) for v in zip(*u.values())]
    r = {a: [b - x for b, x in zip(peaks, vals)] for a, vals in u.items()}
    worst = {a: max(v) for a, v in r.items()}
    v = _q(number(aspiration))
    return dict(regret={k:list(map(float,row)) for k,row in r.items()}, worst_regret=_as_numbers(worst), minimax_actions=winner({k: -x for k, x in worst.items()}), robust_actions=[a for a, row in u.items() if min(row) >= v])


@method(
    'M20',
    'EVPI=E[max_a u]−max_a E[u]; EVSI=Σ_y max_a Σ_s p_s P(y|s)u_as−max_a E[u]; ENBS=N·EVSI−cost',
    dict(utilities={'A': [10, -10], 'B': [0, 0]}, probabilities=[0.5, 0.5], signals_given_state=[[1, 0], [0, 1]], population=1, study_cost=6),
    {'evpi': 'полезность/решение', 'evsi': 'полезность/решение', 'enbs': 'суммарная полезность'},
    'Одношаговая точная задача для известных вероятностей исхода сигнала и неизменной полезности. Затраты выражаются в той же единице. Полный процесс многократных запросов/остановки не реализован.',
)
def information(utilities, probabilities, signals_given_state, population, study_cost):
    u = _finite_table(utilities)
    p = _mass(probabilities)
    aligned(next(iter(u.values())),p)
    require(isinstance(signals_given_state,list),"Нужна матрица сигналов.")
    aligned(signals_given_state,p)
    require(all(isinstance(row,list) for row in signals_given_state),"Нужна матрица сигналов.")
    aligned(*signals_given_state)
    require(len(u)*len(p)*len(signals_given_state[0])<=65536,
            "Более 65 536 комбинаций действий, состояний и сигналов. Уменьшите задачу.")
    q = vec(signals_given_state,_mass)
    baseline = max(_weighted(v,p) for v in u.values())
    perfect = _weighted([max(v) for v in zip(*u.values())],p)
    signal = Fraction(0)
    for likelihood in zip(*q):
        joint=[pi*li for pi,li in zip(p,likelihood)]
        signal+=max(_weighted(v,joint) for v in u.values())
    require(baseline<=signal<=perfect,"Нарушено численное условие ценности информации.")
    return dict(evpi=float(perfect-baseline),evsi=float(signal-baseline),
                enbs=float(count(population)*(signal-baseline)-_q(nonneg(study_cost))))



def _field_schema(value):
    if isinstance(value,bool):return {"type":"boolean"}
    if isinstance(value,str):return {"type":"string","maxLength":160}
    if isinstance(value,(int,float)):return {"type":"number","minimum":-1e15,"maximum":1e15}
    if isinstance(value,list):return {"type":"array","minItems":1,"maxItems":128,"items":_field_schema(value[0])}
    return {"type":"object","minProperties":1,"maxProperties":48,"additionalProperties":_field_schema(next(iter(value.values())))}


def _input_schema(key, example):
    fields={k:_field_schema(v) for k,v in example.items()}
    if key=="M02":
        fields["gates"]={"type":"object","properties":{k:{"type":"boolean"} for k in TRANSPORT_GATES},
                         "required":list(TRANSPORT_GATES),"additionalProperties":False}
    if key=="M16":
        fields["probabilities"]={"anyOf":[fields["probabilities"],{"type":"null"}]}
    if key in ("M16","M17","M19","M20"):
        mat="criteria" if key=="M17" else "utilities"
        fields[mat]["description"]="Идентификаторы действий → строки общей матрицы, состояния имеют одинаковый порядок."
    return {"type":"object","required":list(example),"properties":fields,"additionalProperties":False}


def _result_field(value):
    if value is None: return {"type":"null"}
    if isinstance(value, bool): return {"type":"boolean"}
    if isinstance(value, str): return {"type":"string"}
    if isinstance(value, list):
        # Empty lists in the canonical fixtures are sets of action identifiers.
        return {"type":"array","items":_result_field(value[0]) if value else {"type":"string"}}
    if isinstance(value, dict):
        return {"type":"object","additionalProperties":_result_field(next(iter(value.values())))}
    return {"type":"number"}


def _output_schema(key, m):
    sample = m["fn"](**m["example"])
    properties = {field:_result_field(value) for field,value in sample.items()}
    for field in ("tested_positive_rate","icer","payback_period","interpolated","posterior","expected"):
        if field in properties:
            properties[field]["type"] = [properties[field]["type"],"null"]
    if key=="M02":
        properties["stratum_rd"]["items"]={"type":["number","null"]}
    if key=="M10":
        properties["mass"]={"type":["array","null"],"minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1}}
    if key=="M15":
        properties["logloss"]={"anyOf":[{"type":"number"},{"const":"unbounded"}]}
    if key=="PP-05":
        properties["selected_indices"]["items"]={"type":"integer","minimum":0}
    for field, attr in properties.items():
        attr["description"]=m["output_fields"].get(field,"Вспомогательный выход")
    return {"type":"object","required":list(properties),"properties":properties,"additionalProperties":False}


def _envelope_schema(key, m, result_schema):
    common={
        "id":{"const":key}, "scope":{"type":"string"}, "formula":{"type":"string"},
        "units":{"type":"object"}, "registry_ref":{"type":"string"},
        "input_basis":{"enum":["synthetic_fixture","supplied"]}, "method_status":{"const":m["status"]},
    }
    branches=[]
    for status in ("abstained","documentary" if m["status"]=="documentary_gate" else "calculated"):
        fields=dict(common,status={"const":status},result={"type":"null"} if status=="abstained" else result_schema)
        if status=="abstained": fields["reason"]={"type":"string"}
        branches.append({"type":"object","properties":fields,"required":list(fields),"additionalProperties":False})
    return {"oneOf":branches}


def _validate_return(v):
    if isinstance(v,dict):
        for item in v.values():_validate_return(item)
    elif isinstance(v,list):
        for item in v:_validate_return(item)
    elif isinstance(v,float):
        require(isfinite(v),"Вычисление вышло за конечный диапазон чисел.")


def _check_input_shape(value, sample, method_id, path):
    if method_id=="M16" and path=="probabilities" and value is None:return
    if isinstance(sample,bool):boolean(value)
    elif isinstance(sample,str):ids(value)
    elif isinstance(sample,(int,float)):number(value)
    elif isinstance(sample,list):
        require(isinstance(value,list) and 0<len(value)<=128,"Неверная размерность списка: "+path)
        for v in value:_check_input_shape(v,sample[0],method_id,path+"[]")
    elif isinstance(sample,dict):
        require(isinstance(value,dict) and 0<len(value)<=48,"Неверная размерность объекта: "+path)
        for name,v in value.items():
            ids(name)
            _check_input_shape(v,next(iter(sample.values())),method_id,path+"{}")


def _meta(key, m):
    output_schema=_output_schema(key,m)
    meta=dict(id=key,status=m["status"],formula=m["formula"],example=deepcopy(m["example"]),
                units=deepcopy(m["output_fields"]),outputs=output_schema,
                inputs=_input_schema(key,m["example"]),scope=m["scope"],tolerance={"absolute":1e-10,"relative":1e-10},
                coverage="documentary_gate" if m["status"]=="documentary_gate" else "bounded_submodel",
                registry_ref="method_registry.json#"+key)
    if key=="M06":
        import bounded_outcomes
        contract=bounded_outcomes.contract()
        # The default example's inputs/outputs keys are also consumed as field maps by older clients.
        meta["input_schema"]={"oneOf":[meta["inputs"],contract["inputs"]]}
        output_schema={"oneOf":[meta["outputs"],contract["outputs"]]}
        meta["result_schema"]=output_schema
        meta["examples"]={"binary_risk":deepcopy(m["example"]),**contract["examples"]}
        meta["variants"]={
            "binary_risk":{"scope":m["scope"],"formula":m["formula"],"units":dict(m["output_fields"])},
            **{purpose:{"version":contract["version"],"scope":contract["scope"],"formula":contract["formula"],
                        "units":dict(contract["units"]),"references":list(contract["references"])}
               for purpose in contract["examples"]}
        }
    meta["response_schema"]=_envelope_schema(key,m,output_schema)
    return meta


def catalogue(records):
    """Join operators to provided Phase 0 rows; preserve normative applicability/source fields."""
    if isinstance(records,dict):records=records["records"]
    rows=[]
    for record in records:
        key=record["id"];m=METHODS.get(key)
        meta=_meta(key,m) if m else dict(id=key,status="not_implemented",example={},formula=None)
        meta.update(name=record.get("name",key),domain=record.get("domain"),kind=record.get("type"),
                    sources=deepcopy(record.get("sources",[])),
                    source_status=record.get("source_status"),
                    limits=record.get("identifiability_limits_abstention"),
                    verification=record.get("verification_stability_calibration"))
        if key=="M06":
            for field in ("decision_kind","admission_status","applicability_inputs_algorithm"):
                if field in record:
                    meta[field]=deepcopy(record[field])
        rows.append(meta)
    return rows


def execute(method_id, inputs=None):
    """Return abstained, calculated, or documentary; default inputs explicitly denote a synthetic test."""
    if not isinstance(method_id,str) or method_id not in METHODS:
        return dict(id=method_id if isinstance(method_id,str) else None,status="abstained",result=None,reason="Метод отсутствует в исполняемом каталоге.")
    m=METHODS[method_id]
    data=deepcopy(m["example"]) if inputs is None else inputs
    if method_id=="M06" and isinstance(data,dict) and "purpose" in data:
        import bounded_outcomes
        return bounded_outcomes.execute(data)
    out=dict(id=method_id,scope=m["scope"],formula=m["formula"],units=dict(m["output_fields"]),
             registry_ref="method_registry.json#"+method_id,input_basis="synthetic_fixture" if inputs is None else "supplied",
             method_status=m["status"],result=None)
    try:
        require(isinstance(data,dict),"Нужен объект входов.")
        require(set(data)==set(m["example"]),"Отсутствуют обязательные поля или переданы лишние. См. схему входов.")
        for field,sample in m["example"].items():
            _check_input_shape(data[field],sample,method_id,field)
        result=m["fn"](**data)
        _validate_return(result)
        out.update(status="documentary" if m["status"]=="documentary_gate" else "calculated",result=result)
    except (ValueError,TypeError,OverflowError,ZeroDivisionError) as exc:
        out.update(status="abstained",reason=str(exc))
    return out
