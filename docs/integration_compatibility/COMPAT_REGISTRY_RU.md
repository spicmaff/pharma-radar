# Совместимость capability registry, инструкций и исполнения

Дата: 4 декабря 2026 года. Проверка и исправления выполнены только в собственном worktree `pro/integration-compatibility-20261204`, каталог `Pharma_Radar_Cycles/pro-integration-compatibility-20261204/stage`. Основа — `246346b720fd32199565de8a39d736642971552b`; второй родитель объединения — `8a1ef804632210f8e7186882f406cc01a79f9a2d`. Рабочий сайт, чужие worktrees, службы и базы данных не изменялись.

## Установленная причина несовместимости

Две линии разработки содержали разные необходимые части системы. Qualified-линия 246346b сохранила измерение неуспешной локальной генерации, бюджетирование, метрики исполнения и scoped native операции. Repair-линия 8a1 содержала versioned capability registry, инструкции специалистов, обязательства, подтверждения выполненных методов и их подключение к dossier workflow. Qualified-линия не являлась продолжением полного repair-контракта.

Проверка точного repair snapshot показала: все 216 отобранных source entries совпадают с его файлами. Тот же manifest относительно qualified 246346b давал 184 совпадения, 23 отличающихся файла и 9 отсутствующих. Поэтому нельзя было устранить проблему простым обновлением SHA256: понадобилось объединить реализацию и её потребителей. Подробный исходный снимок сохранён в `qa/registry/registry_snapshot.json`.

`lab_runtime` — поле карточки, которое заполняет `lab_capabilities.attach`. Отсутствие файла `lab_runtime.py` не является дефектом: отдельного модуля с таким именем нет и в repair snapshot.

## Минимальный связанный слой

| Участок | Фактическая зависимость | Значение для интеграции |
| --- | --- | --- |
| `agent_capability_registry.py` | `planning/agent_capability_registry.json` внутри дерева исходников | Authority и наличие bound executable contract проверяются отдельно от количества каталожных записей. `RADAR_PLAN` этот путь не меняет. |
| `pharma_orchestra/adapters.py` | capability context, agent planning context, lab requirements и hashes пакетов | Исходная карточка передаёт полномочия и обязательства в запрос; отдельный JSON без адаптера недостаточен. |
| `pharma_orchestra/instructions.py` | instructions, examples, lab_method_guides, decision_lab, registry code и JSON | Процедурные инструкции и обязательные методы входят в knowledge manifest. |
| `pharma_orchestra/engine.py` | instructions, scope_contracts, method_receipts | Инструкции не теряются при вызове модели; инструмент получает отдельную проверку authority; обязательство закрывается по подтверждённому исполнению. |
| `integration_research.py` | компактные инструкции и required methods | Слой повседневного dossier использует тот же контракт, а не только отдельный тестовый orchestration endpoint. |
| `commercial_bridge.py` | `lab_capabilities.attach` | Добавляет поле `lab_runtime` с честным статусом исполнения. |
| `unified_decision.py` | agent ledger finalization | Итоговая карточка сохраняет исследования, незакрытые задачи и реальные результаты. |
| `science_runtime.py` | method manifest для scientific cache/receipts | Изменение кода должно менять идентичность вычисления и не превращать старое подтверждение в новое. |

Отдельный `RADAR_PLAN/method_registry.json` используется `science_api` и не заменяет in-tree capability registry. Изолированное окружение root хранится в `qa/environment.json`; туда скопированы только разрешённые planning manifests с записанными hashes.

## Исправление скрытого конфликта учёта генерации

Автоматическое слияние оставляло две функции `measured_failure_usage` с одним именем. Repair-реализация возвращала tuple `(input_tokens, output_tokens)`, qualified-реализация ниже в файле возвращала dict и затеняла первую. Такой код мог компилироваться и всё равно ломать вызывающую сторону или терять подтверждённый расход.

Оставлен один контракт: `None` для неизвестного расхода либо словарь `local-model-failed-usage/1` с `code=incomplete_generation`, `stop_reason`, `input_tokens`, `output_tokens`. Оба измерения должны быть целыми неотрицательными числами; неполные либо некорректные данные не превращаются в нулевой расход.

`ModelError.diagnostics` сохранён с прежней безопасной очисткой полей. Строгий stdout frame `ORCHESTRA_FAILED_USAGE:` и ограниченный legacy stderr frame `ORCHESTRA_FAILURE:` приводятся к единому dict. Если оба полных измерителя присутствуют и противоречат друг другу, backend возвращает `invalid_json`, а не выбирает произвольный показатель. Повреждённый строгий frame не разрешает восстановление через менее строгий fallback. Timeout не становится измеренным завершением только из-за частичного вывода процесса.

В `local_runner.mjs` сохранены timing metrics qualified-линии и численные diagnostics repair-линии. Частичный текст модели не становится ответом. В engine ответ и ошибочный вызов сохраняют одновременно runtime metrics, hashes инструкций и честный признак того, была ли inference выполнена. Для известного отказа до запуска допустим нулевой расход; для неизвестного timeout используется reservation и признак неполного учёта.

Миграция tuple → dict согласована в обеих вызывающих сторонах: `pharma_orchestra.engine.Orchestra._model` и native metered backend / exception replay. Native-часть изменял отдельный назначенный агент. Он сохранил расход в provider failure artifact, чтобы строгий stdout meter не исчезал при пустых diagnostics. Численные ожидания исходного backend-теста остались 701 input tokens и 512 output tokens, то есть 1213 суммарно.

Точное qualified-бюджетирование находится в override `NativeOrchestra._token_reserve`: `_prepare`, UTF-8 bytes полного framing, output budget и 128. Override сохранён его владельцем, context содержит role. Базовый engine использует подготовленный instruction pack; полиморфный вызов не подменяет native-правило.

## Исправление authority для source.review

В qualified-коде существовал scoped composite helper `source.review`, но repair registry не содержал такого tool ID. Новый `authorize_call` блокировал его ещё до запуска, несмотря на наличие callable. Это конкретная несовместимость контракта, а не только отличие metadata.

Согласован канонический handler `native_research.ScopedTools.review_source`. В `SCOPED_NATIVE_CALLABLES` добавлен точный путь, а pure helper `build_scoped_source_review` строит явный descriptor только из двух известных совместимых component contracts: `source.acquire` и `source.inspect`.

Helper проверяет backend, kind, canonical handler, модуль, формы входа и выхода, наличие допустимого owner, существующие компоненты и aliases. Permissions и domains получаются пересечением, не объединением. Вход требует все три поля `source_id`, `section`, `offset`; произвольные subject/url/path и неизвестные поля запрещены. Неизвестная или изменённая форма компонента приводит к отказу. Иной существующий descriptor требует отдельного review, а не молчаливой перезаписи.

Registry не добавляет инструмент в модельное меню. В canonical v2 обычное ready action остаётся `source.acquire(section, offset)`; composite сохраняется как отдельно ограниченный helper. При первом native прогоне найден дополнительный реальный конфликт: canonical adapter выдаёт candidate.id, а helper ожидал только candidate.key. Владелец native исправил это строго: допускаются id и/или key, но каждое явно переданное значение должно совпасть с card.key; конфликт двух полей запрещён. Native runtime также проверяет членство source NCT в исходном scope до acquire. Эти проверки и отказ при пустой цитате принадлежат native test file; их результаты не подменяются registry unit tests.

Старый pinned registry SHA в исходном task scope не заменяется автоматически на свежий capability context. После смены authority нужен заново сформированный план. Отрицательные тесты проверяют wrong specialist, wrong domain, устаревший SHA, слишком широкую schema и alias misuse. Наличие descriptor означает доступность реализации в заданном executor, но не прохождение научной или модельной квалификации.

## Независимый review восстановления native tool operation

После первого полного registry PASS native pause/resume выявил отдельный реальный дефект: engine корректно сохранял `interrupted_operation_recovered`, но `_execution_receipts` не обрабатывал это событие и отклонял законный retry как `Overlapping native tool starts`. Внешний bridge возвращал blocked_source_binding, поэтому ожидаемое поле utility отсутствовало. Исправление сделал владелец native; оно ограничено реконструктором receipts.

Независимый read-only review выполнен для `native_research.py` SHA `cb123d1173efe87104bde3afefee03dec2d054c580e821f90885d544c1c940bd`. Recovery требует canonical controller actor/policy и полного совпадения pending с последним незавершённым start, включая старый reserve. Retry сохраняет весь набор полей и operation/authority bindings; измениться может только конечный положительный reserve не более 25 секунд. Completion связывается с actual retry/action по fingerprint, specialist, authorization purpose, arguments, domain и result hash.

Неподтверждённый overlap, повторный recovery, completion до retry и подмена bindings запрещены. Reconstructor не меняет state/usage и не создаёт synthetic completion для прерванного старта. Stop без retry сохраняет только ранее завершённые rows. Completed receipt использует seq/hash фактического завершения; partial acquire artifact отдельно не становится новой evidence.

Спорная model-recovery граница проверена по producer-коду: canonical native hard tool allowance и soft allowance равны 3, exhausted проверяется до extend. После исчерпания бюджета прекращённый retry ведёт в terminal stop, а не в новое critic/model recovery. Поэтому текущий строгий запрет перекрытия model recovery с незавершённым или ожидающим retry tool не блокирует этот canonical lifecycle. Расширенные custom budgets не квалифицируются этой проверкой.

Добавленные 13 unit traces и усиленные реальные pause assertions просмотрены статически. Это независимый code review. После него native owner отдельно выполнил recovery gate: 20 из 20 PASS, 112,839 секунды, 0 source drift и 0 неожиданных guard events; receipt — `qa/branch_map/native-tests-20261204T211905Z.json`. Он проверяет 13 unit traces и 7 затронутых native сценариев, а не повтор всего native suite. Ни model/source code, ни тесты при review этим агентом не менялись.

## Registry refresh и границы квалификации

Root после остановки правок выполнил pure composition, refresh точных source hashes и `validate_registry(check_sources=True)`, проверил idempotence и установил draft. Receipt — `qa/registry/registry-install.json`. Получен `1.2.0-integration-compatibility`: 180 tools, 216 отобранных modules. SHA JSON после установки:

`eb7a1935408349fa04f9a30f5c2f65cb0430f490e3b816a65204294599e3351c`.

Обновлены семь source pins: agent_capability_registry.py, commercial_bridge.py, decision_hub.py, native_research.py, pharma_orchestra/backends.py, pharma_orchestra/engine.py, semantic_lexicon.py. Это изменение source identity, не результат inference или acceptance test.

После строгого исправления native adapter и окончательного source freeze root выполнил второй refresh. Он изменил только native source pin; исходный install receipt сохранён. Registry SHA256 v2 для первого полного PASS из 49 тестов:

`4dc834ebd06e19f73da6b9a8f540e5e8d9d4b3e9029d7f4cd0005ffbf30c49d4`.

Второй receipt — `qa/registry/refresh-v2/registry-install.json`; `check_sources=True` и idempotence прошли. Итоговый native SHA — `5cb0b7d0fec1a4b3a07a65732e9fe108186be220af0c88870e17bb26a6b291d3`. FDA source находится вне этого registry inventory, его итоговый SHA отдельно записан в том же receipt: `695b8681b2871a761254f09e269ed7ea176b7bf19e70c6823e65c24e763d7464`. Это не переносит родительскую квалификацию на объединённый код.


После recovery fix root выполнил refresh-v3. Его receipt — `qa/registry/refresh-v3/registry-install.json`; обновился только native source pin, source validation и idempotence прошли. Текущий registry SHA256:

`a251f89d30b3586926db40ac086deef43e3eda6dae1eb328107b3fb17119d3a5`.

Предыдущий 49 PASS на `4dc834...` остаётся отдельным результатом. На новом `a251f89...` выполнен ровно один разрешённый повтор: **49 из 49 PASS**, 10,042 секунды, без failures/errors/skips, source drift или неожиданных guard events. Receipt — `qa/registry/offline-tests-20261204T212012Z.json`, полный лог — `qa/registry/offline-tests-registry-v3.log`. Это новый результат на новых source pins; старый receipt не переименовывался и не переносился на другой код.

Поле source_revision явно описывает объединение двух pins и содержит `merged execution unqualified`. Общие limitations и descriptor source.review также отделяют implementation availability от model/scientific/release qualification. Старые receipts сохраняют родительский source scope и не могут считаться испытанием объединённых исходников.

Для повторного контролируемого refresh, только после review кода, применяется:

```python
import agent_capability_registry as capability

draft = capability.build_scoped_source_review()
draft = capability.refresh_source_manifest(draft)
verdict = capability.validate_registry(draft, check_sources=True)
assert verdict["valid"], verdict["errors"]
assert capability.build_scoped_source_review(draft) == draft
# Version/source_revision задаёт владелец интеграции.
# Запись JSON и before/after receipt выполняются отдельно.
```

Этот helper не пишет файл, не обновляет hashes сам и не запускает методы. Final commit SHA должен храниться в внешнем release manifest, чтобы не создавать самоссылочный hash исходника.

## Что именно защищают 216 hashes

Дополнительная AST-проверка по запросу root показала, что `publication_evidence_runtime.py` и `retrieval_coverage/fda_events.py` не входят в отобранные 216 modules или прямые tool sources. В registry dependency strings они также отсутствуют: metadata собирает imports верхнего уровня, тогда как часть runtime imports локальна функциям. Автоматически расширять инвентарь до всей кодовой базы оснований нет.

| Путь | Registry pin | Другой подтверждённый guard |
| --- | --- | --- |
| `publication_evidence_runtime.py` | Отсутствует | Явно включён в `decision_hub.method_manifest` и `science_runtime.METHOD_FILES`; native наследует scientific manifest в code hash. |
| `retrieval_coverage/fda_events.py` | Отсутствует | Явно включён в `decision_hub.method_manifest`; FDA proof повторно восстанавливается из raw source bytes. |
| `retrieval_coverage.registries.FDACBERAdapter.search` | Модуль registries pinned | Запись adapter — `catalog_only`; она не выдаёт самостоятельных agent executable permissions. |

Dossier reuse сравнивает `evidence.method_hash` с текущим method manifest. Проверка сохранённого статуса помечает запись archived при несовпадении manifest. FDA proof связывает первичные байты, официальные receipts, даты, identity, восстановленные поля и parser version. Он не утверждает SHA256 Python-парсера. Manifest кэшируется в процессе, поэтому корректная смена сборки подразумевает новый процесс; горячая подмена файлов не является поддержанным процессом интеграции.

`verify_source_files` сравнивает только перечисленные module/tool source paths и не обходит транзитивный граф зависимостей. `authorize` проверяет contract/permissions; `authorize_call` при required enforcement сравнивает registry SHA исходного scope. Это разные проверки. 216 pins нельзя описывать как доказательство полной транзитивной идентичности всей системы.

Воспроизводимая проверка сохранена как `qa/registry/check_source_guard_boundaries.py`; результат — `qa/registry/source_guard_boundaries.json`. Она использует только bytes и AST, не импортирует продуктовые модули, не обращается к БД, сети или моделям:

```bash
python3 qa/registry/check_source_guard_boundaries.py stage qa/registry/source_guard_boundaries.json
```

На момент проверки hashes двух файлов: publication `9a9fb6a6a6f55ea8f02f7c734d70b385240426577003deb0880410b1bde169f5`; FDA `f0a87bb39104c8da4b7ca475adaa7f3fa5ff403cdd89a1407b38aff3663a4773`. Проверка завершилась exit 0.

## Тесты и состояние проверки

Итоговый набор на registry v3 `a251f89...`: **49 из 49 PASS**, 0 failures, errors и skips. Загрузка и выполнение заняли 10,042 секунды; исходники не менялись в процессе, непредвиденных событий guard нет. Это проверка offline контрактов с синтетическими fixtures; она не измеряет качество модели, клиническую достоверность или реальную скорость inference.

| Набор | Проверки | Итог |
| --- | ---: | --- |
| `test_integration_backend_compatibility.py` | 9 | PASS |
| `test_integration_scoped_review_registry.py` | 7 | PASS |
| Четыре затронутых `BackendContractTests` | 4 | PASS |
| Полный `test_agent_capability_registry.py` | 29 | PASS |

Новые backend-тесты покрывают два framing contracts, недопустимый fallback, неполное измерение, противоречивые полные meters, timeout с частичным stdout, сохранность runtime и instruction receipts, однократное списание 701+512 и различие verified nonexecution/unknown usage. Registry-тесты проверяют pure/idempotent composition, пересечение authority и backlinks, отказ неизвестным component shapes, явный review изменённого composite, wrong role/domain/stale SHA, ограниченную schema и отсутствие автоматической регистрации generic model tool.

Полный первоначальный результат сохранён отдельно: **47 PASS и 2 FAIL из 49**, без errors/skips и нарушений изоляции. Две ошибки находились в legacy snapshot expectations: exact native set не содержал нового source.review, общий размер ожидался 179. Следующее в том же методе ожидание executable=100 тоже требовало согласованной миграции.

По явному согласованию владельца интеграции изменены только три строки в двух методах `test_agent_capability_registry.py`: source.review добавлен в точное множество, total изменён на 180, executable — на 101. Значение catalog_only=71 и все отрицательные authorization/schema/menu assertions сохранены. Эти числа считают implementation descriptors, а не независимые научные методы. Production code и registry при миграции теста не менялись; повторного repin не потребовалось.

Исходный тест сохранён в `qa/registry/test_agent_capability_registry.original.py`. Точный diff — `qa/registry/registry-inventory-test-migration.patch`, первоначальное обоснование — `registry-inventory-test-migration.json`, факт применения с before/after hashes — `registry-inventory-test-migration-applied.json`. SHA теста после правки: `d522a75bfa89ee49c176018e60cbcfb71bce5caa0638000f05e26440e538aa74`.

| Результат | Полный лог | Машиночитаемый receipt |
| --- | --- | --- |
| Первоначальный: 47 PASS + 2 FAIL | `qa/registry/offline-tests-original.log` | `qa/registry/offline-tests-20261204T204636Z.json` |
| Registry v2: 49 PASS | `qa/registry/offline-tests-final.log` | `qa/registry/offline-tests-20261204T204837Z.json` |
| Registry v3: 49 PASS | `qa/registry/offline-tests-registry-v3.log` | `qa/registry/offline-tests-20261204T212012Z.json` |

Harness `qa/registry/run_offline_registry_tests.py` использует собственные data/tmp/cache/factory/local, thread limits=1 и faulthandler deadline 120 s. Сеть, реальные subprocess/model imports и запись вне собственной QA-директории запрещены. Семь отрицательных sentinels подтверждают блокировку до product imports. Relative fd writes привязываются к точному TLS path/flags context; неизвестные, закрытые и внешние дескрипторы запрещены. Существующий внешний mkdir возвращает FileExistsError до syscall. Nested tempfile cleanup и разрешённая fd-запись внутри собственного каталога проходят. Это исключает ложные отказы harness, не расширяя доступ тестов.

Во всех трёх registry-прогонах реальные модели, сеть и subprocess не запускались; только подменённый provider возвращал заранее помеченные синтетические unit ответы. Различия времени прогонов не являются performance benchmark. Full suite и loopback HTTP suite не выполнялись.

Исходники этой зоны остаются frozen; отдельные native/source/FDA результаты ведут их владельцы. Не выполнены deployment, acceptance inference, клиническая оценка, GPU-тестирование или заявка на общую приёмку. Git add/commit, итоговый patch и общий CONTINUE_RU централизует root.
