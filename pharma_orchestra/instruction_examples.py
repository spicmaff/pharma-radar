"""Curated instructional counterexamples; never evidence or calculation inputs.

Every case below is hypothetical. Selection uses exact identifiers supplied by
the controller, not document text or model-written memory. Returning independent
copies prevents a caller from changing the trusted catalogue accidentally.
"""
from __future__ import annotations

from copy import deepcopy


EXAMPLES_VERSION = "radar-instruction-examples/1"

_EXAMPLES = (
    {
        "id": "pointer_is_not_content",
        "hypothetical_context": "В карточке протокола есть ссылка на статью; её текст ещё не получен.",
        "incorrect": "Закрыть литературный вопрос и сослаться на статью как на прочитанную.",
        "correct": "Получить доступный текст зарегистрированным инструментом; проверить нужный фрагмент или сохранить пробел доступа.",
        "reason": "Указатель помогает найти документ, но не подтверждает его содержание и применимость.",
        "method_ids": [],
        "domains": ["literature", "clinical"],
        "synthetic": True,
    },
    {
        "id": "unknown_events_are_not_zero",
        "hypothetical_context": "Известно число включённых, но нет числа событий или знаменателя полностью наблюдавшейся группы.",
        "incorrect": "Подставить ноль событий и всех включённых, затем назвать полученную границу наблюдавшимся риском.",
        "correct": "Запросить таблицу событий, популяцию и период наблюдения; отдельную гипотезу нулевых событий явно оставить условной.",
        "reason": "Пропущенные события и неизвестный знаменатель не равны нулевым событиям и полному наблюдению.",
        "method_ids": ["CD-05", "M06"],
        "domains": ["safety", "safety_calculation"],
        "synthetic": True,
    },
    {
        "id": "bind_exact_cohort_and_comparison",
        "hypothetical_context": "Таблица относится к другой когорте или комбинации; запрошен эффект отдельного препарата в заданной линии.",
        "incorrect": "Выполнить арифметику по доступной таблице и перенести результат в запрошенное сравнение.",
        "correct": "Сверить актив, режим, группы, популяцию, исход и период; несовпадение оставить открытой задачей.",
        "reason": "Правильный расчёт чужих данных не отвечает на вопрос; публикации одного исследования не дают независимых повторов.",
        "method_ids": ["CD-04", "CD-05", "M02", "M10"],
        "domains": ["clinical", "safety", "safety_calculation"],
        "synthetic": True,
    },
    {
        "id": "name_similarity_is_not_identity",
        "hypothetical_context": "Близкие названия могут обозначать соль, форму, комбинацию или клеточный продукт другого производителя.",
        "incorrect": "Автоматически объединить записи по сходству названий или объявить их различными только из-за разных ID.",
        "correct": "Проверить документированное соответствие на нужном уровне сущности; сохранить кандидатов и неопределённость.",
        "reason": "Текстовая близость предлагает кандидатов, но не доказывает тождество или различие продуктов.",
        "method_ids": ["PP-03"],
        "domains": ["identity", "novelty"],
        "synthetic": True,
    },
    {
        "id": "annual_peak_requires_complete_years",
        "hypothetical_context": "Сценарий содержит полный календарный год и часть следующего года.",
        "incorrect": "Сравнить суммы как равные годовые наблюдения и назвать максимум окончательным пиком продаж.",
        "correct": "Передать COM-01 сопоставимые полные годовые суммы; указать, что максимум ограничен доступным горизонтом.",
        "reason": "Разная длительность и неизвестное продолжение горизонта меняют смысл сравнения.",
        "method_ids": ["COM-01"],
        "domains": ["economics", "market"],
        "synthetic": True,
    },
    {
        "id": "payback_crossing_is_not_sustained",
        "hypothetical_context": "Полный месячный денежный поток впервые пересекает ноль, затем снова становится отрицательным.",
        "incorrect": "Назвать первое пересечение устойчивой окупаемостью или интерполировать неравномерный поток.",
        "correct": "Передать COM-04 инвестиции и все последовательные месячные потоки; сообщить именно первое пересечение.",
        "reason": "Этот оператор не доказывает сохранение положительного накопленного потока после пересечения.",
        "method_ids": ["COM-04"],
        "domains": ["economics", "economic_calculation"],
        "synthetic": True,
    },
    {
        "id": "unknown_probabilities_preserve_robust_choice",
        "hypothetical_context": "Для стратегий задана сопоставимая матрица общих состояний, но вероятности состояний неизвестны.",
        "incorrect": "Назначить равные вероятности без основания и выдать ожидаемую полезность за прогноз.",
        "correct": "Сохранить вероятности неизвестными; при допустимых входах рассмотреть худший исход M16 и сожаление M19.",
        "reason": "Критерии ожидаемой полезности, худшего исхода и минимакса сожаления отвечают на разные вопросы.",
        "method_ids": ["M16", "M19"],
        "domains": ["strategy", "economics"],
        "synthetic": True,
    },
    {
        "id": "smaa_scope_is_bounded",
        "hypothetical_context": "Нужна оценка по всем критериям досье; доступный M17 реализует только две альтернативы и два критерия.",
        "incorrect": "Объявить результат M17 полной вероятностной оценкой досье по двенадцати критериям.",
        "correct": "Использовать M17 лишь для явно заданного частного сравнения; общий вопрос оставить незавершённым.",
        "reason": "Название семейства методов не расширяет размерность и предпосылки реализованного оператора.",
        "method_ids": ["M17"],
        "domains": ["strategy"],
        "synthetic": True,
    },
    {
        "id": "prior_calculation_is_not_fitted_model",
        "hypothetical_context": "Параметры prior заданы условно; доступен power-prior расчёт M04 или одногрупповое сжатие M08.",
        "incorrect": "Назвать результат обученной robust-MAP либо иерархической моделью и доказанной переносимостью.",
        "correct": "Указать заданный prior, его основание и условность; описать только реально выполненный подметод.",
        "reason": "Сопряжённое обновление или чувствительность не выполняют отсутствующую подгонку и валидацию.",
        "method_ids": ["M04", "M08"],
        "domains": ["clinical", "safety", "forecast"],
        "synthetic": True,
    },
    {
        "id": "educational_pk_is_not_dosing",
        "hypothetical_context": "Запрошен режим дозирования; M11 предлагает учебный однокамерный математический расчёт.",
        "incorrect": "Подставить параметры из примера и рекомендовать пациенту дозу по выходу M11.",
        "correct": "Не использовать M11 для назначения; допустимый учебный расчёт отделить от нерешённого клинического вопроса.",
        "reason": "Демонстрационная модель не валидирована для дозирования или концентрации конкретного пациента.",
        "method_ids": ["M11"],
        "domains": ["protocol"],
        "synthetic": True,
    },
    {
        "id": "interval_type_must_be_named",
        "hypothetical_context": "Выход содержит диапазон сценариев, частичную идентификацию либо байесовский интервал.",
        "incorrect": "Назвать любой диапазон доверительным интервалом и интерпретировать все интервалы одинаково.",
        "correct": "Указать тип, метод, оцениваемую величину, уровень при наличии и предпосылки именно полученного интервала.",
        "reason": "Сценарный диапазон, границы идентификации, доверительный и апостериорный интервалы имеют разный смысл.",
        "method_ids": ["M04", "M06", "M08", "M09", "M17"],
        "domains": ["clinical", "safety", "safety_calculation", "forecast"],
        "synthetic": True,
    },
    {
        "id": "capability_is_not_execution",
        "hypothetical_context": "Метод описан в каталоге, но инструмент не зарегистрирован, входы неполны или квитанции исполнения нет.",
        "incorrect": "Изобразить вызов в тексте, подставить учебные входы либо закрыть обязанность обещанием расчёта.",
        "correct": "При доступном инструменте использовать допустимый связанный пакет; иначе сохранить конкретную незавершённую задачу.",
        "reason": "Описание метода и ответ модели не заменяют проверенное исполнение; пример не является квитанцией.",
        "method_ids": [],
        "domains": [],
        "synthetic": True,
    },
)

# Only broadly transferable cases may fill spare slots. Unrelated specialised
# methods are not inserted just because a role could conceivably encounter them.
_ROLE_FALLBACKS = {
    "planner": ("capability_is_not_execution", "pointer_is_not_content", "name_similarity_is_not_identity"),
    "researcher": ("pointer_is_not_content", "capability_is_not_execution", "bind_exact_cohort_and_comparison"),
    "verifier": ("bind_exact_cohort_and_comparison", "interval_type_must_be_named", "pointer_is_not_content"),
    "critic": ("bind_exact_cohort_and_comparison", "unknown_events_are_not_zero", "capability_is_not_execution"),
    "synthesizer": ("interval_type_must_be_named", "capability_is_not_execution", "pointer_is_not_content"),
}


def _labels(value, name):
    if value is None:
        return frozenset()
    if isinstance(value, str):
        return frozenset((value,))
    if not isinstance(value, (list, tuple, set, frozenset)) or any(not isinstance(x, str) for x in value):
        raise TypeError(name + " must contain exact string identifiers")
    return frozenset(value)


def examples_for(method_ids, domains, role, max_examples=3):
    """Return bounded, independent examples selected by exact controller labels.

    Priority is a matching method ID, then a matching domain, then a curated
    role fallback, then the universal execution example. Unknown identifiers do
    not become instructions. No inputs, receipts or claims are manufactured.
    """
    methods = _labels(method_ids, "method_ids")
    wanted_domains = _labels(domains, "domains")
    if not isinstance(role, str) or role not in _ROLE_FALLBACKS:
        raise ValueError("unsupported research role")
    if isinstance(max_examples, bool) or not isinstance(max_examples, int):
        raise TypeError("max_examples must be an integer")
    if max_examples < 0:
        raise ValueError("max_examples must be nonnegative")
    fallback = _ROLE_FALLBACKS[role]
    ranked = []
    for index, example in enumerate(_EXAMPLES):
        matching_methods = methods.intersection(example["method_ids"])
        matching_domains = wanted_domains.intersection(example["domains"])
        if matching_methods:
            rank = (0, -len(matching_methods), index)
        elif matching_domains:
            rank = (1, -len(matching_domains), index)
        elif example["id"] in fallback:
            rank = (2, fallback.index(example["id"]), index)
        elif example["id"] == "capability_is_not_execution":
            rank = (3, 0, index)
        else:
            continue
        ranked.append((rank, example))
    ranked.sort(key=lambda item: item[0])
    return [deepcopy(example) for _, example in ranked[:max_examples]]
