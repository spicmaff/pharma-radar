# Проверка механизмов и фармакологических классов по источнику

## Назначение и API

`semantic_source_verification.verify_source_concept(record, kind, label)` выполняет ограниченную проверку принадлежности **исходной записи** поисковому понятию. Поддержаны `mechanism` и `pharmacological_class`. Возвращаются `passed/status/proofs/source/manifest/target_resolution/diagnostics/receipt`; исходная запись не изменяется. `verification_manifest()` возвращает pinned ontology и method fingerprints. Нет запросов к моделям, GPU или сети; индекс терминов и manifest кешируются в пределах процесса.

Рекомендуемая проводка в `semantic_enforcement.record_verdict`: для каждой mechanism/class constraint вызвать verifier, использовать `passed` в check и сохранить полный результат в `check.source_verification`. `unavailable` означает отсутствие достаточного подтверждения в доступных полях/словаре. Это не доказательство отсутствия механизма у препарата. Неразрешённые исходные записи должны оставаться в журнале; их нельзя представлять как доказанно не соответствующие. Отсутствие положительного совпадения также не доказывает выполнение отрицательной constraint.

Два допустимых основания: точное явно указанное понятие в source keyword/class/mechanism/title либо точное полное source-name/MeSH-entry-term совпадение с фактическим `pharmacological_actions` ребром pinned descriptor. Названия не делятся эвристически, соли/составы не удаляются, `trastuzumab deruxtecan` не становится `trastuzumab`. Не используются embeddings, fuzzy similarity или синтетический identity catalog.

Proof сохраняет точное имя/term, field/locator, contextual source alias/arm metadata, descriptor ID/label, action edge, ontology raw/derived SHA, source URL/NCT/version, предоставленный source snapshot SHA и hash всей входной записи. Последний hash не объявляется hash исходных HTTP bytes. Source record authenticity не проверяется новым сетевым запросом.

Любой положительный результат имеет `scope=source_record_only`, `identity_decision=false`, `clinical_claim_admission=false`, `effect_transfer_allowed=false`, `experimental_product_attribution=false`. Например, протокол может содержать класс только в comparator arm. Такой протокол полезен для поиска, но механизм нельзя автоматически приписать всем его кандидатам. Построение досье сохраняет отдельные product/role/identity gates.

## Фактическое покрытие и опасность широкой онтологии

Использован поставленный snapshot `fixtures/semantic_query/mesh2026.json.gz`: NLM MeSH 2026, 31 110 descriptors. Raw SHA: `ccd4d0d33bebfd4c836a59e7dd0c635b1d4e20c4f5a6abc55e2eb0ba4c8716dd`. Это descriptor-only файл. В нём есть класс `MESH:D000067856 / Poly(ADP-ribose) Polymerase Inhibitors`, но нет olaparib, veliparib, rucaparib, niraparib, talazoparib. Код не придумывает для них PA membership. Добавление проверенных supplementary concept records/регуляторных mapping является отдельной будущей задачей с versioned provenance, а не поводом подмешать synthetic test corpus.

Механизм `PARP inhibition` имеет явную версионируемую привязку query label к **preferred** descriptor `Poly(ADP-ribose) Polymerase Inhibitors`. Это перевод понятия запроса, не список препаратов. Для каждого имени всё равно требуется фактическое PA ребро.

Другие точные механизмы пока требуют explicit source wording. Причина существенная: `MESH:D000082082 / Immune Checkpoint Inhibitors` объединяет entry terms PD-1 inhibitors, PD-L1 inhibitors и CTLA-4 inhibitors. Ребро nivolumab → Immune Checkpoint Inhibitors подтверждает широкий класс, но не может самостоятельно подтвердить любой из трёх различных механизмов. Поэтому verifier отказывается от такой узкой проекции, включая биологически правдоподобный PD-1, если нет exact source wording. Онтологический entry term не всегда означает взаимозаменяемость научных понятий.

Для pharmacological_class приоритет имеет exact preferred descriptor. Versioned query synonym вроде Statins допускается только при однозначном MeSH mapping. Не выполняется скрытая транзитивная классификация по родительским деревьям.

Проверенный public replay:

| Исходная сохранённая запись | Ограничение | Результат и основание |
|---|---|---|
| NCT01081951 | PARP inhibition | `verified`: настоящий `conditionsModule.keywords` содержит `PARP inhibitors`; принадлежность olaparib не выдумана |
| NCT01081951 | Antineoplastic Agents | `verified`: фактическое PA ребро для точного source-name в протоколе |
| NCT02032823 | PARP inhibition | `unavailable`: olaparib отсутствует в descriptor snapshot; упоминание PARP в exclusion criteria о предшествующем лечении не принимается за механизм текущего вмешательства |

В последнем случае медицинская принадлежность препарата не отрицается: текущий автоматический доказательный путь недостаточен. Criteria text не включается в общий class-text matcher.

## Поля для будущего строгого population/design/age enforcement

Реальные пять CT snapshots содержат structured protocol data. Прежний `query_live._extract` сохранял conditions/interventions/phase/primary_purpose, но терял keywords, designInfo и eligibility. Для нового ordinary adapter нужны копии `source_keywords`, `source_design`, `source_eligibility` и source snapshot reference. Normalization bundle уже сохраняет полный raw event; эти поля не надо превращать в клинические observations или отправлять целиком в модель.

| Ограничение | Первичный structured locator | Что допустимо заключать |
|---|---|---|
| Interventional/observational | protocolSection.designModule.studyType | Точный тип зарегистрированного дизайна |
| Randomized | designModule.designInfo.allocation | `RANDOMIZED` подтверждает заявленную рандомизацию; missing не означает nonrandomized |
| Control/comparator | armsInterventionsModule.armGroups[].type и intervention armGroupLabels | Наличие и роль конкретного comparator; один label «randomized» не устанавливает нужную группу сравнения |
| Blinding | designInfo.maskingInfo.masking + whoMasked | Конкретные скрываемые роли; число DOUBLE/TRIPLE нельзя безусловно заменять нужными ролями |
| Age | eligibilityModule.minimumAge / maximumAge / stdAges | Eligibility interval с исходными units; actual age distribution и outcome subgroup не известны |
| Sex/healthy volunteers | eligibilityModule.sex / healthyVolunteers | Условия допуска к исследованию, не состав outcome population |
| Biomarker/stage/prior therapy | eligibilityModule.eligibilityCriteria с inclusion/exclusion, OR/AND и qualifiers | Нужен отдельный логический parser/curation contract; простой substring недостаточен |

Проверенные интервалы из сохранённых snapshots: NCT01081951 — 18–125 Years; NCT02032823 — 18–130 Years; NCT03318523 — 40–80 Years; NCT04975308 и NCT05768347 — minimum 18 Years, maximum отсутствует. Во всех пяти studyType=INTERVENTIONAL. Первые четыре allocation=RANDOMIZED; NCT05768347 allocation=NA, SINGLE_GROUP. Эти значения относятся к сохранённым версиям источника, не к обещанию актуальности CT.gov сегодня.

До исполнения age-фильтра compiler должен явно различить `eligible_overlap`, `population_contained_in_requested_interval` и `observed_outcome_subgroup`. Исследование с eligibility 18–130 лет включает возможность участия старше 65, но не доказывает, что изучена исключительно популяция старше 65. Если пользователь не уточнил смысл и контракт не зафиксировал его, результат — `requires_review`, с сохранением исходной candidate record. Отсутствующий maximumAge нельзя заменять 130 годами; единицы дней/месяцев/лет нельзя незаметно округлять.

Для biomarkers также требуется сохранение логики. В NCT02032823 inclusion содержит альтернативы triple-negative и ER/PgR-positive/HER2-negative при germline BRCA1/2 criterion. Нельзя превратить весь текст в плоский набор одновременно обязательных признаков. В NCT04975308 явное ER+/HER2- находится в inclusion, а другие drug classes перечислены в exclusion как prior therapy. Это разные predicates.

Предложенный контракт одного check: `constraint_id`, typed predicate + quantifier, source field/locator/value/hash/version, `status=verified|contradicted|unresolved`, `reason`, `interpretation_hash`. Включать в hard admission только verified; contradicted и unresolved хранить раздельно, не теряя исходные records. Этот модуль не меняет compiler/hard-filter enforcement и не объявляет эти будущие predicates реализованными.

## Проверки и воспроизводимость

`test_integration_science_source_verification.py`: 14 tests. Проверяются factual PA edges, отсутствие olaparib в pinned descriptor corpus, actual CT keyword, невозможность PD-1/PD-L1/CTLA-4 подмены, ADC substring guard, complete-name matching, negated/prior-exposure title, источник/NCT consistency, отсутствие сети/моделей, сохранность входа и stable provenance.

Команда с private RADAR_DATA/RADAR_FACTORY и RADAR_AUTO_RUN=0:

```bash
"$CYCLE/runtime/venv/bin/python" -B test_integration_science_source_verification.py \
  --receipt "$CYCLE/qa/semantic-source-verification-receipt.json"
```

Receipt содержит public source replay, полный proof bundle, SHA методов/тестов, результаты suite и фактический Python observer вокруг replay. Его применение в ordinary пользовательском pipeline отдельно подтверждает независимый Pro7 observer после проводки parent hook.

## Отдельная проверка каждого кандидата

`semantic_candidate_scope.scope_groups(groups, items, compiled)` применяется после biomedical normalization, до загрузки протоколов для досье. Возвращает `groups`, `excluded`, `receipt`; каждый admitted group получает `semantic_candidate_scope`. Исходные events, comparator arms и normalization bundle не изменяются. В excluded хранится полная группа и все checks, включая причины unresolved/contradicted.

Уровень протокола и уровень кандидата различаются. Trial keyword «PARP inhibitors» допускает протокол к source screening, но не делает carboplatin PARP inhibitor. Аналогично упоминание ADC в заголовке не делает olaparib ADC. Candidate gate строит представление только из точного исходного имени конкретного вмешательства, его source otherNames и связанного intervention.description. Trial title, generic keywords и имена соседних вмешательств не передаются в это представление.

Product matching требует полного source name/явного source alias; naked trastuzumab не совпадает с trastuzumab deruxtecan. Модальности используют полное qualified INN и явные формулировки в связанном metadata; nomenclature proof фиксируется отдельно и не объявляется identity resolution. Для классов/механизмов нужны candidate-specific PA edges либо exact concept в связанном описании. Если описание упоминает другое вмешательство, оно консервативно не применяется без отдельного разбора subject attribution. Отсутствие PA edge не доказывает отрицательное свойство, поэтому неподтверждённое исключение удерживает группу в unresolved.

Если одна legacy-группа с несколькими исходными occurrences не подтверждает ограничение для всех своих linked views, группа не проходит автоматический отбор. Исходные occurrences остаются доступными для source/identity review. Gate не выполняет численные расчёты и не разрешает перенос результатов между протоколами.

Parent hook должен отфильтровать также `links` по admitted group keys до формирования `revisions` и `getstudy`. Полный normalization bundle сохраняется без изменения; candidate-scope результат сохраняется отдельно, его метод/receipt включается в run/cache fingerprint, а group proof — в запечатанный card. Иначе исключённые кандидаты всё ещё вызовут ненужную загрузку и не будет видимой связи между ограничением и досье.

## Независимая проверка проводки

`test_integration_semantic_pipeline.py` использует настоящий compiler, registry adapter, retrieval engine, source admission, candidate gate, normalizer и query_engine.research. Подменены только HTTP boundaries и в одном тесте входная сохранённая карточка как явно помеченный synthetic archived-data fixture. Сокеты блокируются; локальные вызовы mock HTTP не выдаются за live network evidence. Реальные CT snapshots не изменяются.

Проверяются exact NCT native request и отбрасывание чужого NCT при fault response, сохранение NCT в follow-up маршрутизации, отсутствие disease-only lookup для такого запроса, повторное использование retrieval cache, перенос source metadata из direct registry, cutoff/estimated-versus-ACTUAL date discipline, сохранение period/country/event-class/result-availability constraints, PA exclusions, блокировка неподдерживаемых age/design/subgroup predicates и отсутствие вывода старого профиля как ответа на новое несовместимое показание.

Отдельные probes проверяют смешанные ADC/обычная молекула и antibody/ADC, trial keyword против candidate membership, genuine pinned PA class edge и linked intervention description. Synthetic probes содержат только явно тестовые source labels/метаданные, без клинических эффектов. Последний semantic review также выявил ошибку области отрицания: «без статинов в США» превращалось в исключение США и default JP/CN. Регрессия требует корректного US scope или явного clarification, никогда автоматической подмены географии.

Квитанция `qa/semantic-pipeline-independent-receipt.json` сохраняет результат suite, method/test SHA и sys/thread profiler calls. Наличие файла модуля не считается исполнением. Итоговый прогон проводится после согласованных parent/orchestra исправлений shared implementation; предыдущие failure logs сохранены отдельно.

Итог независимой проверки после согласованных исправлений: **20 tests PASS**, 14,606 с, exit code 0. Квитанция обновлена; лог `qa/semantic-pipeline-independent-final20.log`. Profiler наблюдал реальный exact-ID enrichment, source admission, candidate gate после normalizer, follow-up через query_engine и архивный профиль как контекст. Сетевые границы оставались явно подменёнными, реальные внешние запросы и model calls — 0. Этот результат проверяет проводку и ограничения; он не заменяет живую приёмку FAST/FULL/DEEP, scientific ground truth или сравнение с ChatGPT.
