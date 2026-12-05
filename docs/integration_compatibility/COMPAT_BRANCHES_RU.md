# Карта совместимости веток PHARMA RADAR

## Вывод

В закреплённой сборке qualified `246346b720fd32199565de8a39d736642971552b` действительно отсутствовала часть уже выполненной интеграции. Это отдельная линия от общего предка `6831a152632c0cae2e7500957879e4d907a6ea50`, а не продолжение repair `8a1ef804632210f8e7186882f406cc01a79f9a2d`. Проверены Git blobs и наличие реальных файлов, поэтому вывод не основан только на ancestry.

В qualified отсутствовали `agent_capability_registry.py`, `lab_obligations.py`, `pharma_orchestra/instructions.py`, `clinical_effect_context.py`, `result_dossier_service.py`. Первые три входят в закреплённый repair; последние два являются отдельными новыми расширениями clinical и orchestra delivery. `semantic_query.py` qualified сохранял прежний вариант, тогда как repair содержал исправления операторов, отрицаний и provenance alias.

Проверка не является общей приёмкой сборки. Чужие dirty файлы, рабочие БД, службы, модели и GPU не изменялись. Разрешение конфликтов проводится только в новом worktree `pro/integration-compatibility-20261204`; публикация не выполнена.

## Метод и границы

Начальная инвентаризация охватила 45 worktrees и 21 checkpoint на момент `2026-12-04T20:06:10Z`. Состояния записаны в `qa/initial_inventory.json`; историческое покрытие — `qa/branch_map/worktree_ancestry_coverage.json`. Для шести наиболее существенных завершённых или переданных на review веток отдельно сопоставлены фактические изменения файлов, одинаковые исходники функций, `git cherry` и read-only трёхсторонний `git merge-tree BASE OURS THEIRS`. Использовался `GIT_OPTIONAL_LOCKS=0`; режима `--write-tree` не было.

Число изменённых файлов в таблице считается от соответствующего общего предка до target pin. Оно включает документацию, тесты и сохранённые результаты; это не количество новых продуктовых модулей. «Конфликты» означают текстовые конфликтные блоки; отсутствие таких блоков не подтверждает семантическую совместимость.

| Target pin | Изменённых файлов | Пересечений файлов | Конфликтных блоков | Реальный смысл |
| --- | ---: | ---: | ---: | --- |
| repair `8a1ef8046322` | 121 | 21 | 45 | Основная недостающая интеграция; требуется согласованное разрешение 11 файлов |
| clinical `cace92735dd7` | 125 | 15 | 32 | Новый clinical context плюс унаследованная repair интеграция; нельзя сливать целиком без разбора |
| orchestra `01128b634948` | 97 | 2 | 1 | Новое сохранённое dossier delivery; старый merge-base даёт большой хвост |
| orchestra compat `aec1d53b8a1a` | 167 | 19 | 40 | Полная история содержит старую repair линию; использовать её целиком не следует |
| retrieval `1b7dc3f2e95a` | 94 | 0 | 0 | Преимущественно аудит, проверки и экспериментальные материалы; предлагаемое исправление сохранено как patch, не применённый product code |
| watch `9e177ded7ec6` | 104 | 7 | 6 | Независимый аудит и узкая защита исходного native scope; не отдельная полная реализация |

Машиночитаемые результаты: `branch_delta_inventory.json`, `readonly_merge_analysis.json`, `narrow_patch_candidates.json` в `qa/branch_map/`.

## Реальные конфликты основной интеграции

Между qualified и repair конфликтуют `CONTINUE_RU.md`, `decision_hub.py`, `native_research.py`, `pharma_orchestra/backends.py`, `pharma_orchestra/engine.py`, `pharma_orchestra/local_runner.mjs`, `publication_evidence_runtime.py`, `retrieval_coverage/fda_events.py`, `static/ask.js`, `test_integration_native_research.py`, `test_integration_validation_fda.py`.

Научное и продуктовый смысл различий следующий.

* Native v1 qualified использовал model planner, `allowed_actions` и композицию `source.review`; repair v2 использует явно детерминированный controller plan, `ready_actions`, полный scope/task contract, compact final-role wire, verified execution history и scientific holds. Эти схемы нельзя смешивать выбором строк ours/theirs.
* Qualified добавил замораживание всех source/tool inputs, durable atomic receipts и точный запас токенов по сериализованному framed запросу. Они нужны и в canonical repair v2. Простое сохранение repair потеряло бы эти гарантии.
* В failure accounting найден не только текстовый конфликт: две одноимённые `measured_failure_usage` имели разные типы результата — tuple и dict. Python позволил бы второй функции затенить первую, после чего positional consumers считали бы неверно. Согласован один validated dict; неизвестный расход остаётся неизвестным.
* `source.review` был зарегистрирован в ScopedTools, но отсутствовал в capability registry repair. Его сохранение без отдельного scoped descriptor дало бы невозможный вызов. Согласован отдельный composite contract с authority intersection acquire/inspect и строгими subject/NCT gates; обычное меню v2 этот инструмент не предлагает.
* Publication/FDA должны объединять доказательные ограничения обоих родителей. FDA product-page подтверждение даты, исходное review binding и source-role/polarity правила не сводятся к выбору более новой строки.
* UI и semantic changes затрагивают жизненный цикл намерения, явные ограничения и сохранение binding. Текстовая сходимость не означает, что их можно принять без targeted integration tests.

В `unified_decision.finalize_card` и частях `science_runtime.py` изменение могло пройти текстовый merge без конфликтов, хотя функция либо её вызывающий контракт различались. Поэтому проверка ограничивалась не конфликтными маркерами.

## Что уже совпадает и не должно дублироваться

Для qualified/repair найдены идентичные изменённые реализации `science_runtime.commercial_receipt_fields`, `science_runtime.dispatch_request`, `regulatory_admission.admit_regulatory_events`, FDA `held_document_record`, `search_initial_approvals`, `source_properties`, а также соответствующие части commercial accounting и rollback tests. Участки вокруг них могут различаться, поэтому это доказательство равенства конкретных функций, не всего файла.

Идентичны также отдельные интеграционные проверки UI acceptance и rollback inventory. Наличие тех же изменений в другой истории Git само по себе не означает недостающую функциональность; повторная реализация этих частей не нужна.

Дополнительный просмотр восьми feature tips записан в `qa/branch_map/remaining_feature_tip_inventory.json`. Biomedical normalization `d666a1fa...`, commercial intelligence `efd3f545...` и independent validation `e303c31c...` уже входят в обе закреплённые линии. У semantic-query-compiler `ef1fd8bb...` новый хвост в основном состоит из корпуса и материалов; изменённый `entity_workbench.py` побайтно совпадает с обеими сборками. Его `decision_hub.py` отличается и требует сопоставления конкретных hooks, а не переноса целой ветки.

Для agent instructions/lab capabilities/observability Git ancestry недостаточен: их изменения переносились другой историей. В repair побайтно совпадают `lab_capabilities.py`, `lab_method_guides.py`, `lab_obligations.py`, `pharma_orchestra/instruction_examples.py`, `pharma_orchestra/method_receipts.py`, `commercial_bridge.py`; для observability дополнительно совпадают `execution_availability.py`, `prism.py`, `science_api.py`, `server.py`. В qualified ряд этих новых модулей отсутствовал. `execution_summary.py`, instruction/engine/adapters и export hooks имеют последующие различия, поэтому одинаковая функциональная тема не считается доказательством полного равенства.

## Новые части, оставленные на отдельный review

**Saved dossier delivery.** Узкая проверка только коммита `aec1d53b8a1a5493f1fde185ca4e276c7398564f` относительно его родителя `c5e6fd84...` с target repair `8a1ef8...` даёт 0 текстовых конфликтов. Он меняет 53 файла; основной runtime — `result_dossier_contract.py`, `result_dossier_render.py`, `result_dossier_service.py`, небольшие hooks в `science_api.py` и `static/decisions.js`. Это наиболее подходящий кандидат на отдельный перенос после текущей интеграции и scoped renderer/API проверки. Вся compat ветка целиком не нужна: её старый repair хвост конфликтует с новой сборкой.

**Clinical effect context.** Узкий кодовый коммит `16361a6` меняет 17 файлов, добавляет `clinical_effect_context.py` и связывает effect/context/export. Даже этот узкий перенос в repair даёт два конфликта: `clinical_intelligence.py` и `decision_hub.py`. Checkpoint `cace9273...` явно сообщает `review_completed_with_unresolved_acceptance_gate`; готовность к публикации из него не следует. Перед переносом нужно согласовать source scope binding, estimand gaps, export quarantine и владельца unresolved native gate.

**Retrieval EPMC.** Коммит `1b7dc3f...` содержит audit/materials и семистрочное исправление как файл `docs/retrieval-coverage/current-build-audit/integration-date-capabilities-fb4d864.patch`. Git merge самой ветки не применяет это исправление к `integration_research.py`. Два чужих dirty `integration_research.py` в delivery-patched-source и patched-source считаются занятыми; их не читали как канонический переносимый результат и не меняли. Patch требуется пересмотреть против окончательного собственного stage с учётом date capabilities, затем отдельная scoped проверка EPMC.

**Watch scope preservation.** Узкий коммит `6836abbe86bc68a058a0c4f41be22342174f357e` сохраняет исходные specialist/method authority. Repair уже копирует полный scope, но затем перезаписывает `agent_capability_registry` текущим `capability_context()`. Это не эквивалентно сохранению pinned original authority. В собственном resolved native перенесена строгая проверка и сохранение исходного pin; чужой watch worktree не менялся.

## Координация с продолжающимися работами

На момент снимка qualified владелец ведёт H03 regimen, H05 alias contract и H08 continuous evidence, а repair владелец — native review/budget/output и окончательную acceptance. Эти незавершённые работы не объединяются автоматически и не воспроизводятся параллельно в чужих worktrees. Наша сборка закрепляет оба опубликованных локально commit pin, разрешает их доказанные несовместимости и сохраняет места последующей интеграции.

Файлы с source hashes и generated registry manifest должны обновляться один раз после согласования исходников; иначе смешанный code snapshot создаёт ложные registry-stale ошибки. Результаты прежних тестов принадлежат прежним commits и не являются подтверждением нового merged snapshot.

## Native решения и проверка

Подробная migration table и причины сохранены в `qa/branch_map/NATIVE_MIGRATION_RU.md`. Оригиналы parent tests сохранены до редактирования. Canonical v2 не заявляет вызванный model planner, сохраняет все исходные obligations, использует отдельный immutable full contract, source-bound IDs и verified receipts. Существующий лимит qualified 240 s сохранён при потолке вызова 45 s и margin 5 s; лимит токенов 16000, инструментов 3 и модельных попыток 9 не увеличен. Compact output 512 — существующий repair предел.

Подготовлен offline harness `qa/branch_map/run_native_tests.py` на шесть native test modules (80 явно определённых тестов). Он до product imports блокирует сеть, subprocess и загрузку модельных библиотек; данные, временные файлы и cache направляет в собственный каталог. На момент записи этого отчёта выполнена только AST проверка четырёх изменённых native файлов: синтаксис корректен, duplicate definitions и conflict markers отсутствуют. Runtime tests запускаются централизованно после registry refresh; их отдельные JSON receipts определяют фактический результат, не этот предварительный отчёт.

Выводы по совместимости относятся к закреплённым исходникам и ограниченному набору проверок. Качество Qwen, скорость реального inference, полнота медицинского поиска, истинность новых научных выводов и готовность к рабочей публикации здесь не измерялись.

## Результаты последовательных native проверок

Первый offline прогон `native-tests-20261204T203310Z.json`: 80 tests, 355.076 s. Четыре subtest failures одного frozen-input теста были несовпадением текстов исключения двух родителей. Четырнадцать setup errors вызваны только guard harness: безопасный source store вызывает mkdir уже существующих родительских каталогов, ожидая EEXIST. Guard исправлен без разрешения внешних записей: no-op завершается FileExistsError до syscall; fd-based open сохраняется с точным thread-local path/dir_fd и O_NOFOLLOW. Исходный ошибочный результат сохранён полностью.

V2 preflight проверил шесть блокирующих sentinels, собственные fd-relative writes и nested cleanup. Повтор ровно14 ранее заблокированных тестов `native-tests-20261204T204015Z.json`: 11 PASS, 3 FAIL, 0 ERROR, 142.387 s, 0 unexpected guard attempts, source hashes не изменились. Все численные thread pools ограничены одним потоком. Процесс завершился и освободил ресурсы.

Эти три failures разделены по причине. Для composite source.review обнаружен настоящий adapter mismatch: production request передаёт candidate.id, а guard принимал только legacy candidate.key. В согласованной правке проверяются все переданные id/key, включая противоречия и неправильные типы, до любых source operations. У положительного phase fixture population-first меню не находило допустимой literal quotation в тонком исходном population разделе; scripted verifier ошибочно предполагал непустой quote_options. В primary bytes положительной synthetic fixture добавлен явный eligibility span. Production quoting не ослаблялся, добавлен отдельный отрицательный thin-source case: пустой quote menu, insufficient, открытый gap, ни одной admitted quotation.

Diff правки: `qa/branch_map/native-boundary-correction.patch`; SHA до/после и классификация: `native-boundary-correction.json`. Итоговый полный scoped набор содержит81 test. Его результат должен быть записан после общего registry refresh; два сохранённых предварительных прогона сами по себе не подтверждают приёмку.

## Восстановление прерванной операции

Полный контрольный прогон81 сохранён без изменения как `native-tests-20261204T205851Z.json`: 79 PASS, 2 ERROR, 561.033 s, source hashes не изменились, unexpected guards=0. Ошибка нового thin-source теста была вызовом базового REVIEW_SCHEMA вместо реального controller step, который добавляет finding_ids. Исправлен только этот новый test method; отдельный retry1/1 PASS за3.924 s (`native-tests-20261204T210048Z.json`). Проверки insufficient/пустой quote/admitted=False/open gap/evidence=[] не ослаблялись.

Отдельный diagnostic pause retry (`native-tests-20261204T210334Z.json`) сохранил оригинальный returned receipt: `blocked_source_binding / Overlapping native tool starts`. Файл `native-pause-returned-receipts.json` содержит и исходный Paused, и неизменённый результат после resume. Это не лимит времени или токенов: обычный engine записывает `interrupted_operation_recovered` и сохраняет старую reservation, а native history verifier игнорировал этот маркер.

Согласованная узкая правка меняет только `_execution_receipts`: recovery обязан точно соответствовать единственному незавершённому start, actor/policy — canonical, retry — прежним fingerprint/tool/args/domain/specialist/evidence domain/authority и полному набору полей. Только новый walltime reserve может отличаться в пределах реального tool ceiling. Не создаётся фиктивная completion для старого start, не возмещается reservation, не расширяется обычное model menu. Дополнительно completion сохраняет specialist/fingerprint/purpose binding. 13 отдельных unit replay traces покрывают подмену, лишний start/recovery, recovery завершённой операции, completion до retry и законный budget stop без выполнения. Реальный pause test сохраняет два attempts, один action/receipt, прежнюю оплату модели и retained reserve.

Новая source SHA native: `cb123d1173efe87104bde3afefee03dec2d054c580e821f90885d544c1c940bd`. До обновления registry-v3 runtime не запускался. План точечного gate20 — `native-recovery-gate-plan.json`; первичные неуспешные результаты сохраняются как история обнаружения дефектов.

## Итог native recovery gate

После согласованного registry refresh-v3 точечный gate20 завершился PASS20/20 за112.839 s. Неожиданных попыток внешних операций нет, все записанные source hashes до/после совпали, численные библиотеки ограничены одним потоком. Receipt: `qa/branch_map/native-tests-20261204T211905Z.json`; полный лог: `native-recovery-20.log`.

Проверены13 самостоятельных replay traces и7 существующих интеграционных случаев: настоящий scheduler pause/resume, cancel между acquire/inspect, обычная source-bound scientific continuation, cache/history replay и tamper rejection. Pause/resume сохраняет прежнюю reservation, считает две попытки инструмента и только одну completed operation, не повторяет model selector и не списывает модельные токены повторно. Неподтверждённый overlap, чужой pending, смена authority/fingerprint/args, повтор recovery завершённой операции и completion без реального retry по-прежнему отвергаются.

Итоговый native source SHA: `cb123d1173efe87104bde3afefee03dec2d054c580e821f90885d544c1c940bd`. Registry SHA: `a251f89d30b3586926db40ac086deef43e3eda6dae1eb328107b3fb17119d3a5`. Процесс gate20 завершён exit0; работающие тестовые процессы этого направления не оставлены. После этого результата product/test файлы не менялись.

Полный контрольный прогон81 не переписывается как успешный: его79PASS/2ERROR сохранены. Новый отрицательный empty-quote case отдельно прошёл1/1 после исправления только test entrypoint. Затем фактический recovery defect исправлен в единственной product функции и проверен отдельным20-case gate; остальные46 native product functions побайтно/AST эквивалентны предшествующему frozen candidate. Это локальная инженерная квалификация контрактов. Live Qwen, GPU, внешние API, скорость реального inference, качество поиска и приёмка рабочей публикации не проверялись. Расширенные пользовательские tool budgets за пределами текущего canonical native режима требуют отдельной квалификации recovery-политики.
