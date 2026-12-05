# Единый биомедицинский контракт PHARMA RADAR

Версия wire format: `biomedical-normalization/1.0.0`. Спецификация проверена по исходникам 2026-12-04. Источник истины — [contract.py](../../biomedical_normalization/contract.py) и экспорт [biomedical-normalization-v1.schema.json](../../schemas/biomedical-normalization-v1.schema.json). Правила допуска идентичности реализованы отдельно в [service.py](../../biomedical_normalization/service.py), а границы применения эффектов — в [contexts.py](../../biomedical_normalization/contexts.py).

Контракт предназначен для поисковой системы, агентов, локальных словарных адаптеров и научных расчётов. Он хранит сущности, наблюдаемые упоминания, альтернативы идентичности, контекст и исходные значения. Принятое соответствие имени сущности не подтверждает клиническую пользу, пригодность доказательства или возможность объединить популяции. Эти решения остаются за отдельными проверками источников, контекста и существующего evidence admission.

Модуль работает с переданными объектами и локальными snapshots. Внутри сервиса нет HTTP-сервера, сетевого обогащения, загрузки моделей, изменения БД или установки зависимостей. Доступны Python API и JSON/JSONL через stdin/stdout. Условия словарей и подробности offline import описаны в [STANDARDS_RU.md](STANDARDS_RU.md); грамматика чисел, доз, дат, валют и идентификаторов — в [QUANTITIES_RU.md](QUANTITIES_RU.md).

## 1. Контейнер и базовый wire syntax

Каталог — JSON object с обязательными `schema_version`, `entities`, `sources` и `relations`. Последние три поля всегда массивы, в том числе пустые. Пустой каталог допустим. Поля `mentions`, `contexts` и `claims` добавляют evidence bundle; `raw`, `raw_import`, `manifest` и другие расширения сохраняют исходные данные и метаданные.

Идентификаторы записей — непустые строки. Их регистр и содержание не переписываются валидатором. `id` должен быть уникальным внутри соответствующей коллекции; id сущности и id источника принадлежат разным коллекциям. Ссылочные массивы содержат уникальные непустые строки. Массив из одного элемента нельзя заменить строкой. `null`, отсутствие ключа и пустая строка имеют разные значения.

Поддерживаются только конечные JSON-значения: строки, числа без NaN/Infinity, boolean, null, массивы и objects со строковыми ключами. Python tuples, bytes и циклические структуры не являются wire JSON. Исходные bytes для import передаются адаптеру; тот сохраняет их в `raw_import.payload` как base64. CLI отдельно отвергает повторяющиеся JSON keys до создания Python object. Из уже разобранного object восстановить ранее потерянные duplicate keys или исходное форматирование невозможно.

Дополнительные неизвестные поля разрешены и не удаляются. Исключение — набор ключей `context.slots`: там должны присутствовать ровно 16 заданных измерений. Разрешение расширения означает его сохранение, а не автоматическое понимание произвольных вложенных ссылок или медицинской семантики.

## 2. Сущность и её уровень детализации

| Поле entity | Wire type и назначение |
|---|---|
| `id` | Обязательная непустая строка; внутренний ключ каталога. Это не автоматически внешний accession. |
| `kind` | Обязательное значение из 16 видов ниже. `formulation` — точное имя вида формы; `form` как kind не поддерживается. |
| `label` | Обязательная непустая предпочтительная метка. Её документированность определяется `source_ids`. |
| `source_ids` | Обязательный массив ссылок на `sources[].id`. Пустой массив структурно допустим, но не даёт источник для принятия идентичности. |
| `aliases` | Необязательный массив объектов `text`, `relation`, optional `language` и `source_ids`. |
| `identifiers` | Необязательный массив объектов `namespace`, `value`, optional `scope`, `status` и `source_ids`. |
| `attributes` | Необязательный object для granularity, химической формы, состава, изготовителя, поколения, организма, линии, популяции и других qualifiers. |

Alias требует непустой `text` и явной `relation`: `exact`, `related`, `broad`, `narrow` или `unverified`. Только `exact` участвует в индексе документированных строгих alias. Остальные отношения могут использоваться для поиска кандидатов. При отсутствии собственного `alias.source_ids` используются источники сущности; при наличии пустого массива доказательство для этого alias отсутствует. Язык — строковое поле, а не утверждение, что перевод автоматически эквивалентен оригиналу.

Identifier требует строковых `namespace` и `value`. Его `status`, если присутствует, равен `verified`, `asserted` или `obsolete`. Для принятия catalog identifier по ID сервис требует `verified`; отсутствие status не считается подтверждением. Необязательный `scope` — строка или null. Собственные `identifier.source_ids` проверяются на существование и используются вместо fallback к источникам entity.

Синтаксически допустимая строка внешнего ID не доказывает существование, актуальность или однозначность записи. Сервис дополнительно проверяет поддерживаемый namespace и формат через `normalize_identifier`. Поддержанные глобальные пространства включают `chembl`, `pubchem.cid`, `pubchem.sid`, `rxnorm`, `ncit`, `mondo`, `doid`, `hgnc`, `uniprot`, `mesh`, `clinicaltrials.gov`, `pmid`, `doi`, `atc` и `meddra`. Входные aliases namespace ограничены таблицей в service; это не универсальный CURIE resolver.

Для PubChem явно различаются `pubchem.cid` и `pubchem.sid`. Голое `pubchem` не означает CID. Внутренние entity IDs, например `pubchem.cid:900000001`, остаются opaque keys; связывание по идентификатору использует объект `{namespace,value,scope}`. Для `local`, `research`, `sponsor` и поддержанных локальных CT.gov scopes требуется непустой scope. Два одинаковых исследовательских кода с разными scopes не становятся одним ID.

## 3. Все 16 измерений

Каждое измерение может содержать несколько entity IDs одного kind. Нижеследующие qualifiers описывают предусмотренную область детализации; JSON Schema не требует автоматически все перечисленные attributes.

| Slot / entity kind | Что представляет | Существенные границы |
|---|---|---|
| `molecule` | Молекулярная сущность или активный ингредиент в принятом каталоге. | Стереохимия, изотопы и явно указанные структурные qualifiers; связь с солью не является тождеством. |
| `product` | Лекарственный или исследуемый продукт, включая клеточный продукт. | Изготовитель, product ID, поколение, construct, donor, cell origin; совпадения общего CAR-T названия недостаточно. |
| `formulation` | Точная форма, соль, precise ingredient или pharmaceutical presentation. | `granularity`, соль, форма, route, strength; precise ingredient и готовый clinical drug различаются. |
| `combination` | Комбинация компонентов или явно заданный режим. | `components`, при наличии `schedule` и `ratio`. Эффект комбинации не переносится на компонент. |
| `target` | Мишень на уровне гена, белка, изоформы или другого явно указанного типа. | `molecular_type/target_type`, организм/taxon, изоформа; HGNC gene и UniProt protein не взаимозаменяемы. |
| `mechanism` | Механизм действия как самостоятельная сущность. | Мишень, механизм и клиническое действие не объединяются одним словарным соответствием. |
| `indication` | Показание, заболевание или конкретный клинический подтип. | Иерархические parent/subtype и mappings сохраняются отдельно от identity. |
| `biomarker` | Биомаркер с контекстом определения. | `biomarker_status`, reference sequence, variant, assay и организм; положительный и отрицательный статус различаются. |
| `cohort` | Определённая когорта в протоколе и временной/популяционной рамке. | `protocol_id`, `cohort_id`; при наличии therapy line, population, frame ID, index event. |
| `therapy_line` | Линия лечения либо отдельно описанное treatment setting. | Первая/вторая/последующая линия не выводятся из одного relapsed/refractory; maintenance не означает «первая линия». |
| `protocol` | Протокол исследования или регистрационная запись. | Registry ID и версия/контекст источника; один протокол не делает разные когорты одинаковыми. |
| `study_arm` | Группа протокола или конкретной таблицы результатов. | `protocol_id`, `arm_id`; при наличии `table_id`. G1 в двух таблицах не является общим ключом группы. |
| `outcome` | Определение исхода или endpoint. | Тип, timepoint, population, protocol/cohort context. Численная оценка эффекта хранится в claim. |
| `territory` | Территория или юрисдикция применимости. | Территория данных, регистрации и рынка задаётся явно. Полный географический resolver не реализован. |
| `source` | Источник как типизированный элемент контекста. | Entity kind source и запись `sources[]` имеют разные роли; adapter связывает их посредством provenance. |
| `date` | Дата/временная характеристика в контексте. | Время наблюдения, публикации, доступности и выгрузки не подменяют друг друга. |

Attributes являются сохранёнными qualifiers. Валидатор не интерпретирует каждую строку в `attributes` как ссылку: например, существование IDs внутри `attributes.components` не проверяется как графовая ссылочная целостность. Если нужна проверяемая связь между записями, её следует явно записать в `relations` и сохранить основания состава. Сравнение компонентов в identity gate учитывает повторения; список не сокращается до множества без кратности.

При сопоставлении по имени действуют дополнительные условия: для клеточных продуктов требуются generation, construct, donor и manufacturer с обеих сторон; для комбинаций — состав и существенные qualifiers режима; для cohort/arm/biomarker — соответствующие scope attributes. Подтверждённый scoped identifier имеет собственный путь сопоставления: он не обязан повторять все описательные поля имени, но не отменяет противоречия kind, явных qualifiers, неактивность записи и непригодность источника. Полный список текущих проверок находится в `NormalizationService._gate`.

## 4. Источник, дата доступности и воспроизводимость

Source требует ключей `id`, `url`, `version`, `available_at`, `license` и `status`. Status принимает `verified`, `unverified` или `withdrawn`. При `verified` строковые URL, version и license должны быть непустыми. У `unverified` допустимы пустые строки для явно неизвестных метаданных. `available_at=null` допустим структурно при любом разрешённом status.

Значения `available_at` и optional `retrieved_at` поддерживают год `YYYY`, месяц `YYYY-MM`, календарный день `YYYY-MM-DD` и timestamp с секундами и явным timezone, например `2024-06-01T10:20:30Z`. Неверный день, naive timestamp и пустая дата невалидны. `null` означает неизвестность; отсутствие обязательного `available_at` является отдельной структурной ошибкой. Более свободные представления и интервалы дат обрабатываются quantity/date normalizer, а не этим полем source metadata.

Дополнительные поля включают `sha256`, `synthetic`, `scope`, `language`, `retracted` и `record_status`. SHA256, если передан, — ровно 64 lowercase hex symbols. Флаг verified и текст license являются metadata, предоставленными вызывающей стороной: валидатор не проверяет достоверность документа, факт получения лицензии или существование URL в сети.

`source_eligible` применяется отдельно от structural validation. Для identity evidence нужны status verified, непустые metadata, известная корректная дата доступности, подходящий URL и отсутствие withdrawal/retraction. Обычный источник должен использовать HTTPS. Synthetic источник разрешён только при явном `allow_synthetic=True` и `scope="test_fixture_only"`; в этом режиме допускается URN. Это настройка инженерного испытания, а не способ включить синтетические записи в производственные доказательства.

При проверке имени/ID должна существовать хотя бы одна допустимая provenance запись для соответствующего основания; несколько ссылок не означают, что все они одинаково пригодны. Для имени отдельно учитываются источники entity и использованного alias. Отсутствие доказательств, future metadata или отозванная запись дают воздержание от canonical identity.

Cutoff задаётся аргументом `as_of`. Для неточной даты доступности используется весь интервал: источник с `available_at="2024"` не считается известным на `as_of="2024-06-01"`. Cutoff, заданный только годом, также соответствует концу этого интервала; для исторического решения лучше явно задавать день или timestamp. Без cutoff сервис фиксирует текущий UTC timestamp при создании instance; повторное создание instance в другое время изменяет его default cutoff.

`retrieved_at` не заменяет доказательство более ранней доступности. Version и date должны относиться к конкретному snapshot. Для воспроизводимого вычисления необходимо сохранять сами данные, их hash, источник и explicit as_of; по одному URL невозможно восстановить историческое содержание.

## 5. Типизированные отношения

Relation требует `subject`, `predicate`, `object` и `source_ids`. Subject всегда ссылается на entity текущего каталога. Object может находиться вне каталога только при явном boolean `external=true`. Строки `"true"` и числовой `1` не заменяют этот флаг.

Predicate — непустая строка. Код сохраняет `salt_of`, `form_of`, `has_active_moiety`, `has_component`, `encodes`, `targets`, `broader_than`, `narrower_than` и нативные ontology predicates, не замыкая их транзитивно в equivalence classes. Наличие `sameAs` или похожего текста предиката также не запускает автоматического union: в текущем сервисе graph edges служат для расширения кандидатов.

External references не разрешаются по сети. Cross-reference, parent, secondary accession, related term или общий target не повышаются до exact alias только из-за наличия связи. Подробные provider-specific правила приведены в STANDARDS_RU.md.

Разные canonical IDs двух каталогов также не доказывают, что это разные биологические сущности: ChEMBL и PubChem могут описывать одно вещество разными записями. В compare одинаковый принятый canonical ID даёт same; доказанные несовместимые kind/существенные attributes дают different. Разные принятые catalog IDs без такого противоречия возвращают unresolved с причиной distinct_catalog_records_identity_not_established. Для их объединения требуется отдельная проверенная cross-registry curation; текущий сервис не создаёт её из строки xref или сходства названий.

## 6. Упоминание, решение и альтернативы

Mention хранит отдельное исходное вхождение. Обязательные поля: `id`, `text`, `kind`, `raw`, `source_id`, `source_version` и `locator`. Version должен совпадать с указанной source record; locator — непустая строка пути/позиции в snapshot. Одинаковый текст в двух строках сохраняет два вхождения. Helper `mention_record` строит стабильный ID из источника, версии, locator и payload.

Параметр `raw=None` у helper означает использовать исходный text. В готовом wire bundle явный `raw:null` разрешён как сохранённое null; отсутствие ключа raw запрещено. Если необходимо сохранить null через helper как отдельное исходное значение, это следует учитывать при создании объекта, не выдавая fallback text за исходный null.

Resolution добавляется в mention или возвращается сервисом отдельно:

| `status` resolution | Смысл |
|---|---|
| `resolved` | Выбран один canonical ID на основании доступного подтверждённого имени/ID и применимых gates. |
| `ambiguous` | Найдены конкурирующие или недостаточно определённые варианты. |
| `conflict` | Идентификаторы, известное имя или существенные qualifiers противоречат друг другу. |
| `unresolved` | Достаточного документированного соответствия не найдено. |

Для `resolved` нужен непустой `canonical_id`. Для остальных статусов canonical_id отсутствует или равен null. Если canonical_id задан в mention bundle, он обязан ссылаться на entity того же kind. `review_required` и список `reasons` объясняют необходимость дальнейшего разбора.

`candidates` — ранжированные proposals с `entity_id`, методом, score, kind, меткой и причинами/источниками. `score_is_probability=false`: similarity score не является калиброванной вероятностью правильности. `identity_accepted` относится только к выбранному canonical ID. `candidate_count` и `candidates_truncated` описывают сформированный pool и отсечение выдачи; они не являются оценкой полноты внешнего мира.

`alternatives` сохраняет альтернативные identity hypotheses и причины. Не все hypotheses обязаны попадать в ограниченную выдачу candidates. Ссылки candidates/alternatives/evidence_source_ids проверяются валидатором, однако сама структурная валидность не перепроверяет научную истинность каждого reason.

По умолчанию используются словарные, лексические и графовые proposals. Контракт не утверждает наличие обученного embedding service или калиброванного ML score. Найденный embeddings/LLM-кандидат при будущей интеграции должен сохранять статус гипотезы до прохождения тех же identity gates.

## 7. Context, claim и запрет повышения статуса доказательства

Context требует `id`, все 16 `slots` и boolean `evidence_transfer_allowed`. Каждый slot содержит `status`, `entity_ids` и `source_ids`. Допустимые статусы: `known`, `unknown`, `ambiguous`, `conflict`.

`known` требует хотя бы одну entity правильного kind. `unknown` требует пустой entity_ids. Ambiguous/conflict могут сохранять несколько ссылок или быть пустыми, если идентичность пока не установлена. Нельзя считать ambiguous слот известным лишь потому, что у него один candidate. Optional mention_ids/source_ids/claim_ids проверяются в соответствующих коллекциях.

Значение known может относиться к локальному наблюдаемому occurrence: например, adapter знает конкретную строку группы G1 в конкретной таблице. Это не означает, что такая группа отождествлена с протокольной arm или с группой из другой публикации. Observed entities могут иметь `identity_eligible=false` и при этом использоваться как локальный контекст.

Claim требует `id`, `context_id`, `source_id`, `locator` и `raw`. Optional `normalized` — object результата численной/иной нормализации, а не признанная клиническая истина. Optional mention_ids, entity_ids и related_claim_ids должны существовать; optional source_version должен совпадать с source. Неизвестные upstream fields остаются в raw и extensions.

Adapters выставляют `admission_ready=false` у создаваемых claims. `normalized` у HR, корректный confidence interval, сопоставленное название молекулы и валидный JSON Schema не снимают этот запрет. Структурный валидатор проверяет форму данных и ссылки; он не разрешает admitted evidence по одному пользовательскому boolean.

`effect_scope_guard(observed, requested)` отдельно проверяет соответствие indication, cohort, therapy_line, protocol, study_arm и outcome, а также заполненных intervention dimensions и применимых biomarker/target slots. Требуется явное подтверждение предыдущего gate `source_admission_ready=true` у observed context. Сам этот флаг должен поступать из существующего допуска доказательств, а не от операции нормализации.

Даже положительный результат scope guard не доказывает пользу, причинность или независимость популяций: он возвращает `proves_benefit=false` и `may_pool_populations=false`. Результат молекулы и комбинации, разные поколения клеточных продуктов, линии лечения или таблицы групп нельзя объединять через совпавшее краткое имя.

## 8. Snapshot, raw и карантин

Standards importer сохраняет `raw_import` вместе с accepted или rejected результатом. В нём обязательны `payload`, `sha256`, `hash_basis` и `byte_length`; original source metadata находится в `source_input`.

| Вход importer | `payload.encoding` | `hash_basis` | Что можно воспроизвести |
|---|---|---|---|
| Python bytes | `base64` | `original_bytes` | Исходные bytes без изменения. |
| Python str | `utf-8` | `original_utf8` | Исходный текст, закодированный UTF-8. |
| Python dict/list | `json` | `canonical_json_utf8` | Исходные разобранные значения JSON; wire formatting уже неизвестно. |

Canonical JSON в этой реализации использует UTF-8, `ensure_ascii=False`, sorted keys, compact separators и запрещает NaN. Это определение проекта, не заявление совместимости с произвольным внешним стандартом canonical JSON. Импортёр вычисляет SHA256 сам; заявленный несовпадающий source hash вызывает отказ. Валидатор пересчитывает snapshot hash, длину и совместимость encoding/hash_basis.

Нативные поля, которые adapter не проецирует в entity, остаются в полном snapshot. Перечни rejected_records и diagnostics сохраняют причины и расположения. Конфликтующие строки одного нативного ID не разрешаются произвольным выбором «последней» записи; unsupported input не превращается в пустой якобы успешный dataset.

`import_status` равен `accepted`, `partial`, `rejected` либо `empty`. Это итог parsing/policy gates конкретного импорта; он не означает clinical validation или проверку authenticity источника. Карантинный envelope может содержать исходную malformed source metadata и тогда быть структурно невалидным каталогом. Raw при этом сохранён для исправления и аудита; resolver такой каталог не принимает.

Raw adapters `normalize_record/normalize_ctgov/normalize_dossier` сохраняют полный разобранный input в `raw`. Их manifest хранит `input_canonical_sha256` и `raw_retained=true`. `validate_bundle` проверяет наличие raw при таком утверждении и соответствие hash. Первоначальное форматирование HTTP bytes этими adapters не восстанавливается.

## 9. Уровни проверки и ограничения схемы

`validate_catalog` и `validate_bundle` возвращают object `{valid,issues,...counts}`. Для scalar/list/null или malformed collections они возвращают false и диагностику, не исправляя вход и не удаляя строки. `NormalizationService` отказывается создаваться из невалидного каталога. Общая пригодность к identity отдельно проверяется во время resolve.

JSON Schema Draft 2020-12 проверяет структуру, enum values, required fields, типы, date syntax и некоторые внутриобъектные условия. Для внешнего `jsonschema` обязательно включить `FormatChecker`: format по умолчанию может быть только аннотацией. Встроенный structural validator использует те же definitions и всегда проверяет поддержанные date formats.

Междузаписочные ссылки, уникальные ID коллекций, совпадение source version, typed entity references и raw hash требуют semantic validator. JSON Schema сама по себе не умеет подтвердить принадлежность source_id к другому массиву записей. `validate_catalog` проверяет catalog semantics; при наличии mentions/contexts/claims следует запускать `validate_bundle`, который добавляет их ссылочные проверки.

Валидация не выполняет запросы во внешние базы, юридическую проверку license, восстановление пропущенных qualifiers или доказательство корректности ontology mapping. Вложенные произвольные extensions сохраняются, но их семантика вне объявленных полей не проверяется. Следующий потребитель обязан использовать status/reasons и действующие evidence gates, а не один флаг valid.

## 10. Python API и локальный транспорт

| API / operation | Вход и поведение |
|---|---|
| `NormalizationService(catalog, allow_synthetic=False)` | Проверяет каталог, создаёт локальные индексы имён/ID и фиксирует default cutoff. |
| `resolve(mention, as_of=None, limit=10)` / `resolve` | Mention query: object с text, kind, optional attributes и identifiers. Возвращает canonical identity либо воздержание и candidates. Limit 1..100. |
| `compare(left, right, as_of=None)` / `compare` | JSON payload с left/right; decision same/different/ambiguous/unresolved и оба подробных resolution. Не выполняет destructive merge. |
| `normalize_batch(mentions, as_of=None, limit=10)` / `batch` | Сохраняет отдельный результат на входное вхождение; unresolved группы не объединяются общим null key. |
| `expand_query(mention, as_of=None, limit=40)` / `expand` | Search terms с source/identity flags; результат имеет purpose search_expansion_only. |
| `normalize_record(record, source=..., service=..., as_of=...)` / `record` | Типизированные поля 16 видов и quantities/doses/effects/dates/money/populations/identifiers/therapy_lines в evidence bundle. |
| `normalize_ctgov(payload, source=..., service=..., as_of=...)` / `ctgov` | Переданный CT.gov snapshot; отделяет interventions, protocol groups и локальные result groups. |
| `normalize_dossier(payload, source=..., service=..., as_of=...)` / `dossier` | Переданное dossier evidence; старый scope и raw сохраняются без повышения admission. |
| `import_records(provider,payload,source=...,entitlements=...)` / `import` | Offline standards import; подробные форматы и rights gates — STANDARDS_RU.md. |
| `validate_bundle(payload)` / `validate` | Структурная и semantic проверка bundle. |
| `effect_scope_guard(observed,requested)` / `effect-scope` | Проверка области применения; не clinical admission. |
| `SCHEMA` / `schema` | Текущая machine-readable schema. |

CLI реализован в [__main__.py](../../biomedical_normalization/__main__.py). JSON request содержит `operation`, `payload`, optional `as_of` и `limit`; для record/ctgov/dossier/import дополнительно source, для import provider и optional entitlements. Операция identify — отдельный search bridge и описывается в интеграционной документации.

`python -m biomedical_normalization` принимает один request из stdin или `--input` и выводит результат в stdout или `--output`. `--catalog` загружает локальный каталог; без него используется пустой. `--schema` выводит схему. JSONL-режим `--jsonl` работает только со stdin/stdout и принимает независимый request на строку. У него envelope `{ok,request_id,result}` либо `{ok:false,request_id,error}`; обработанные TypeError/ValueError/KeyError не останавливают последующие requests. Ошибка загрузки начального catalog относится к startup и не является request envelope.

## 11. Исполняемые примеры

Все имена, IDs и численные наблюдения ниже искусственные. Примеры не утверждают существование лекарств или результаты исследований. Команды запускаются из корня stage в изолированном окружении проекта; библиотечный runtime использует стандартную библиотеку, а внешний пример Schema требует установленного в test environment `jsonschema`.

### 11.1. Exact alias, cutoff и bundle с сохранением неизвестных полей

```python
from copy import deepcopy
from biomedical_normalization.contract import VERSION, validate_bundle
from biomedical_normalization.service import NormalizationService
from biomedical_normalization.adapters import normalize_record

src = dict(
    id="fixture:vocabulary:v1", url="urn:synthetic:contract-example",
    version="fixture-v1", available_at="2024-01-01",
    license="project-authored synthetic specimen", status="verified",
    synthetic=True, scope="test_fixture_only",
)
entity = dict(
    id="fixture:alpha", kind="molecule", label="Synthetic alpha",
    aliases=[dict(text="Синтетическая альфа", language="ru",
                  relation="exact", source_ids=[src["id"]])],
    identifiers=[], attributes={}, source_ids=[src["id"]],
)
catalog = dict(schema_version=VERSION, entities=[entity], sources=[src], relations=[])
query = dict(text="Синтетическая альфа", kind="molecule")

production_defaults = NormalizationService(catalog)
assert production_defaults.resolve(query, as_of="2024-06-01")["canonical_id"] is None

service = NormalizationService(catalog, allow_synthetic=True)
assert service.resolve(query, as_of="2024-06-01")["canonical_id"] == "fixture:alpha"
assert service.resolve(query, as_of="2023-12-31")["canonical_id"] is None
assert service.resolve(dict(query, kind="product"), as_of="2024-06-01")["canonical_id"] is None

record_source = deepcopy(src)
record_source.update(id="fixture:record:v1", url="urn:synthetic:raw-record",
                     available_at="2024-05-01")
raw = dict(
    molecule="Синтетическая альфа",
    quantities=[dict(value="0,5", unit="mg", locale="ru")],
    effects=[dict(measure="HR", estimate="0.70")],
    future_metadata=dict(original=[1, None, "сохранить"]),
)
bundle = normalize_record(raw, source=record_source, service=service, as_of="2024-06-01")
assert validate_bundle(bundle)["valid"]
assert bundle["raw"] == raw
assert "future_metadata" in bundle["uninterpreted_fields"]
assert bundle["contexts"][0]["slots"]["molecule"]["entity_ids"] == ["fixture:alpha"]
assert all(claim["admission_ready"] is False for claim in bundle["claims"])
effect = next(claim["normalized"] for claim in bundle["claims"] if claim["kind"] == "effects")
assert effect["benefit"] is None
print("synthetic identity/cutoff/raw example: OK")
```

### 11.2. Offline import PubChem specimen с точным сохранением bytes

```python
import base64
from biomedical_normalization.contract import validate_catalog
from biomedical_normalization.standards import import_records
from biomedical_normalization.service import NormalizationService

payload = b'{"PropertyTable":{"Properties":[{"CID":900000001,"Title":"Synthetic compound"}]},"future":{"keep":true}}\n'
source = dict(
    id="fixture:pubchem:v1", url="https://example.invalid/synthetic-pubchem-specimen",
    version="synthetic-v1", available_at="2024-01-01",
    license="project-authored synthetic specimen", status="verified",
    synthetic=True, scope="test_fixture_only",
)
catalog = import_records("pubchem", payload, source=source)
assert catalog["import_status"] == "accepted"
assert validate_catalog(catalog)["valid"]
assert catalog["entities"][0]["identifiers"][0]["namespace"] == "pubchem.cid"
assert base64.b64decode(catalog["raw_import"]["payload"]["value"]) == payload
assert NormalizationService(catalog).resolve(
    dict(text="Synthetic compound", kind="molecule"), as_of="2024-06-01"
)["canonical_id"] is None
print("synthetic offline import/raw bytes example: OK")
```

### 11.3. JSON Schema и semantic validator

```python
import json
from pathlib import Path
import jsonschema
from biomedical_normalization.contract import VERSION, SCHEMA, SCHEMA_HASH, digest, validate_bundle

schema = json.loads(Path("schemas/biomedical-normalization-v1.schema.json").read_text(encoding="utf-8"))
assert schema == SCHEMA
assert digest(schema) == SCHEMA_HASH
payload = dict(schema_version=VERSION, entities=[], sources=[], relations=[])
jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker()).validate(payload)
assert validate_bundle(payload)["valid"]
assert validate_bundle(dict(payload, claims=["not an object"]))["valid"] is False
assert validate_bundle(None)["valid"] is False
print("schema + semantic validation example: OK")
```

### 11.4. Два локальных JSONL request без внешнего каталога

```bash
python -m biomedical_normalization --jsonl <<'JSONL'
{"request_id":"empty","operation":"validate","payload":{"schema_version":"biomedical-normalization/1.0.0","entities":[],"sources":[],"relations":[]}}
{"request_id":"unknown","operation":"resolve","as_of":"2024-06-01","payload":{"text":"Synthetic absent entity","kind":"molecule"}}
JSONL
```

Первый response имеет `result.valid=true`. Второй имеет `result.status="unresolved"` и `result.canonical_id=null`: отсутствие записей не заполняется внешним запросом или придуманным ID.

## 12. Версия и контроль экспорта

Экспорт сформирован непосредственно из `contract.SCHEMA`. Canonical schema digest, используемый в manifest `schema_sha256`:

```text
a3608432d36af41bfb39b151527a34fbe241c446518da8e47fc4396577d2fd83
```

SHA256 bytes pretty-printed JSON-файла отличается от canonical digest; форматирование не является изменением схемы. Сравнивать следует разобранный object и `digest(schema)`. В этом экспорте используется deterministic JSON с sorted keys, indent=2 и завершающим LF; его byte hash сохранён в qa/contract-schema-export.json.

Изменение обязательных wire fields, enum semantics или значения slots требует согласованного изменения версии, схемы, потребителей и тестов. При текущей версии расширения допускаются без потери данных, но неизвестные поля не получают автоматически новую identity/evidence семантику. Условия лицензий, coverage adapters, quantity subset и научные ограничения следует брать из связанных документов, а общую интеграцию и rollout — из INTEGRATION/CONTINUE.
