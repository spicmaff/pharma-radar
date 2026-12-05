# Контракт результата досье: radar.result-view/1

`result_dossier_contract.py` — самостоятельный модуль стандартной библиотеки Python. Он читает уже переданный JSON-объект карточки, создаёт представление и проверяет его контракт. Он не импортирует `decision_hub`, не обращается к файлам, рабочей БД, сети, модели или службам. Пути внутри карточки не открываются. HTML-экранирование выполняет renderer, данные здесь остаются данными.

## API и передача renderer

```python
from result_dossier_contract import build_result_dossier, validate_result_dossier

view = build_result_dossier(saved_card, run_id=saved_question_id)
assert validate_result_dossier(view) is True
```

Проверка возвращает `True` либо возбуждает `ResultDossierValidationError`, наследник `ValueError`. Поле `run_id` — переданная вызывающей стороной метка; собственный native run ID сохраняется отдельно в `execution.native.run_id`. Наличие метки не доказывает выполнение. Результат детерминирован для одинаковой карточки и метки, исходный объект не изменяется.

Основные поля верхнего уровня: `schema_version`, `view_type`, `dossier_id`, `candidate`, `scope`, `executive`, `execution`, `results`, `sections`, `section_summary`, `source_inventory`, `missing`, `limitations`, `metadata`. Внешний сервис может добавить `delivery` и `execution.saved_summary`. Для последнего следует использовать штатный read-only `execution_summary.build_execution_summary(card)`, который проверяет сохранённые квитанции. Адаптер не переосуществляет эту логику и не доверяет заранее вложенной narrative-сводке.

`sections` содержит только списки идентификаторов: `results`, `models`, `economy`. Каждый Result.id входит ровно в один список. Источники имеют отдельную коллекцию `source_inventory`. `section_summary` сообщает точное число строк, распределение по виду, число null и context_only. Это счётчики записей, а не число независимых исследований, полнота или научная оценка качества. `metadata.projection_counts` отдельно указывает число сохранённых clinical claims и calculation records.

`executive` содержит `label`, `reason`, `next`, `change_if`, `main_gap`, `origin`, `provenance`. Все утверждения сохраняются из `action_guide`/`triage`; для каждого заполненного поля есть исходный JSON-путь. Главный пробел не выбирается по порядку списка: без явно сохранённого main_gap остаётся null. Рекомендации не переоцениваются.

## Строка результата

Каждая строка имеет `id`, `kind`, `title`, `metric`, `value`, `unit`, `scope`, `provenance`, `method`, `uncertainty`, `validation`, `eligibility`, `origin`, `execution_evidence`, `missing`, `limitations`, `attributes`.

| Поле | Семантика |
|---|---|
| `kind` | `observed`, `derived`, `forecast`, `scenario`, `llm_assessment` |
| `value` | JSON scalar либо null. Нулевое число не заменяется отсутствием. Сложные структуры вынесены в attributes. |
| `scope` | population, intervention, comparator, outcome, study_ids, group_ids, territory, time, basis; неизвестные поля null. population может сохранять строку, список или исходный уточняющий объект. |
| `scope.time` | as_of, period, origin, target, horizon; источник может задавать период текстом, исторический target — годом. as_of имеет формат ISO даты. |
| `provenance` | Непустой список `{source_id, locator, input_path}`. input_path — JSON-путь в переданной карточке, а не разрешённый файловый путь. |
| `method` | name, version, parameters. Отдельно различает проекцию сохранённого значения, арифметику одной группы и сохранённый научный расчёт. |
| `uncertainty` | null либо kind/lower/upper/level/method/status. level всегда доля 0–1, например 0.995. CI, PI, credible interval и неизвестный тип не сливаются. |
| `validation` | status, metrics, protocol, limitations. `source_reported` не означает экспертную валидацию; `saved_calculation_not_replayed` — это сохранённый расчёт. |
| `eligibility` | Всегда `decision_eligible:false,status:context_only`; исходный флаг хранится в source_value. Адаптер не является механизмом допуска. |
| `attributes` | Уточняющие исходные признаки: source_flags, названия групп, числитель/знаменатель с единицами, параметры сценария, source counts, input_claim_ids и input_scopes. |

Общий размер протокола не подставляется в знаменатель группы. В safety_counts числитель affected и знаменатель at_risk имеют единицу participants. События events сохраняются отдельно и не интерпретируются как участники. Единственный выполняемый расчёт — деление корректного целого числителя на положительный целый знаменатель **той же группы**. Новые CI, разности групп, NNT, pooled-оценки или клинические выводы адаптер не вычисляет.

Для HR единица — ratio, даже если исход измерялся в месяцах или участниках. Порядок групп и разрешённые group IDs не определяют автоматически числитель/референс HR. Названия и порядок сохраняются, intervention/comparator у непроверенного контраста остаются null. Вычисленная строка привязывается только к указанным `input_claim_ids`; несколько входных scopes не объединяются в придуманную популяцию.

Плановая дата ESTIMATED показывается как наблюдение о записи спонсорского плана с явным `date_type`, а не как фактическое завершение или предсказание модели. Неизвестный прогноз имеет null и причины отсутствия; токены, статус вызова или выбранный инструмент не превращаются в текст `llm_assessment`. Такой текст появляется только при реально сохранённом model_review.content.

## Источник и архив

Source содержит `id`, `title`, `url`, `sha256`, `hash_basis`, `normalized_sha256`, `locator`, `version`, `record_id`, `capture_metadata`, `input_paths`, `archive`, `status`. ID детерминирован по идентичности источника и locator. Исходный source hash, нормализованный hash и hash JSON карточки не смешиваются. `canonical_json_utf8` явно отличается от точных исходных HTTP-байтов. Для current card, где hash_basis не сохранён, стоит `not_recorded` до проверки отдельным store.

По умолчанию archive имеет `{availability:'not_resolved',reference:null}`. URL текущей страницы источника не считается архивным снимком. Сервис после проверки содержимого, прав выдачи, NCT, версии и cutoff может присоединить `availability:'verified'`, точный `sha256`, `byte_length`, `nct`, `registry_version`, `requested_as_of`, `captured_at`, `hash_basis`, `historical_availability_established:false`. Для ZIP дополнительно допустим только `relative_url:'sources/<64hex>.json'`, совпадающий с archive.sha256. `unavailable` имеет явную причину. Непроверенные ссылки/пути из карточки не должны попадать в delivery API.

На реальном ordinary DEEP typed reference отсутствует в самой карточке и лежит в сохранённом trial cache. Адаптер ничего не дописывает к исходной карточке и не пытается его найти. Сервис связывает sidecar после read-only проверки. В manifest fixture этот случай зафиксирован; вызов `getstudy`/refetch для скачивания не нужен.

## Архивный демонстрационный срез

```python
from result_dossier_contract import build_archived_demonstration
demo = build_archived_demonstration(saved_design_data, archive_id='review-design-data-20261204')
```

Это отдельный API: `view_type='archived_demo'`, общий candidate.name/key равен null, scopes различны для curated клинического примера, исторической общей статистики C50 и учебной экономики. `build_result_dossier` не читает forecast_diagnostic или curated_clinical_claims и не переносит economics.scenarios в production результаты кандидата.

Исторический прогноз хранит origin/target, известное historical actual, метод, PI, метрики сохранённой диагностики и `diagnostic_only`. Он не называется прогнозом продаж или целевой лечебной когорты. Интервалы из свободной цитаты FDA не извлекаются: если в saved fact отсутствуют типизированные границы, uncertainty остаётся null. Учебная сумма не получает период из payback horizon; нетипизированный amount_period остаётся null с объяснением.

## Поддерживаемые записи и ограничения

Поддерживаются legacy `ctgov-published-groups/1`, `candidate-quantitative/1`, текущие `clinical-intelligence/1` / `clinical-statistics/1`, scope-bound `commercial-dossier/1`, сохранённые execution metadata. Источники и оговорки сохраняются; неизвестные типы и abstained calculations фиксируются как missing, без придуманного результата. Source snapshot availability и достоверность исходного файла проверяет внешний сервис. Заявления `validated`, `accepted`, `reproducible` остаются исходными флагами, не становятся экспертным заключением.

Полнота означает сохранение поддерживаемых типизированных результатов, а не исчерпывающий парсинг любого будущего JSON. Clinical model_extrapolations, hypotheses и произвольные новые schemas требуют отдельного адаптера. Коммерческие сценарии показываются только при совпадении схемы, candidate_id, имени и as_of. Код не трактует выбор пути коммерческой модели как разрешение на производство/внедрение.

Для защиты от случайно огромного или враждебного объекта проверяются JSON-типы, циклы, максимальная глубина, конечность чисел, размер строк, общий размер 16 MiB, 150 000 входных и 700 000 выходных структурных узлов. Повышенный предел представления нужен для реальных сотен claims/calculations. Ограничения не скрывают результаты: превышение вызывает понятную ошибку, а не обрезание. Проверяются ссылки ID, принадлежность разделам, consistency interval/eligibility, архивные пути и NCT.

## Проверка и интеграция

`python -m unittest -v test_result_dossier_contract` из этого каталога выполняет 43 теста стандартной библиотеки. Используются три реальные публичные сохранённые карточки и отдельный сохранённый demo archive. Новый inference, HTTP или доступ к production DB не нужен. Точные входы и их происхождение находятся в `fixtures/results_dossier/MANIFEST.json`; журналы исполненных тестов и hashes final-кода сохранены в приёмочном пакете.

Первый прогон выявил общий mutable attributes у двух строк одной группы при exact dedup; исправлено независимым копированием. Повторный прогон прошёл 43/43. Exact-dedup объединяет только одинаковые kind/metric/value/unit/scope/method/interval/validation/attributes/missing/eligibility/source IDs и сохраняет все provenance/input_paths/additional_origins. Разные статистики, scopes и методы остаются разными строками.

На ordinary DEEP сохранены 349 claims и 449 calculation records. Получено 1270 строк: 1263 клинических и 7 коммерческих null; 148 abstained binary comparisons не выданы за расчёт. Native completion отражено как blocked/model_error, models-раздел пуст без сохранённого текста модели. Размер pretty JSON около 5.7 MB, renderer должен группировать/сворачивать строки без их удаления. Счётчики строк не следует показывать как количество независимых исследований.

Подключение реализовано через отдельные renderer и read-only service. Архив/HTML не вызывает новый научный запуск. Воспроизведение и перенос описаны в `INTEGRATION_RU.md`; точная проверенная база, коммиты и результаты — в приёмочном пакете. Рабочий сайт и production-данные этой интеграцией не меняются.
