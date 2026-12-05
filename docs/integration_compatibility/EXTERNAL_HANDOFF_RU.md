# Передача с учётом параллельных веток

Наш кандидат основан на зафиксированных `246346b` и `8a1ef8`. Во время нашей работы появились новые commits других владельцев. Он не объявляется последней общей сборкой или общей приёмкой. Полные pins, checkpoint hashes и интервал наблюдения находятся в qa/final_external_inventory.json.

| Ветка | Pin initial_inventory | Текущий ref |
| --- | --- | --- |
| main | 2a924104fce7 | 2a924104fce7 |
| qualified | 246346b720fd | 246346b720fd |
| repair | 8a1ef8046322 | 14526df50869 |
| clinical | cace92735dd7 | f47582a9eaa2 |
| orchestra | 01128b634948 | 7a2c630679b4 |
| orchestra compat | aec1d53b8a1a | aec1d53b8a1a |
| orchestra conflict-scan | не зафиксирован | bec4a141dae4 |
| retrieval | 1b7dc3f2e95a | 263ac67650e5 |

Main и qualified refs остались прежними, но qualified checkpoint уже сообщает r6 source-admission/profile work. H03 и H05 имеют объявленные patch hashes; H08 и общая квалификация остаются отдельной работой. Эти patches не читались и не включались в наш frozen candidate.

Clinical branch перемещена в отдельный pro-clinical-compat2-f47582a/stage; новый checkpoint сообщает read-only contract audit и source_edit_freeze=false. Старый clinical-context checkpoint всё ещё указывает cace9273 и unresolved acceptance. Orchestra root checkpoint аналогично сохраняет исторические pins `01128b634948` и `aec1d53b8a1a`, тогда как текущий root ref — `7a2c630679b4`, а отдельный conflict-scan — уже `bec4a141dae4`. Его checkpoint ещё указывает `0a78e99111fd` и pending admission/projection checks; статус новой вершины из старого checkpoint не выводится. Исторический narrow clinical patch `16361a607` и saved-dossier pin aec1d53b остаются отдельными объектами для сравнения, а не указателями на все актуальные изменения владельцев.

Retrieval успел перейти дальше прямо во время этой инвентаризации: сначала наблюдался `a99bd6080f96`, а в финальном стабильном capture — уже `263ac67650e5` и worktree `dossier-information-b94f2f8-20261204/stage`. Новый checkpoint сообщает `audit-and-isolated-implementation` на baseline `b94f2f8fa43c`, с владельцем retrieval-coverage и scope информационных проекций досье. Работа продолжается. Верхний checkpoint пока описывает предыдущую поставку `a99bd608` из compatibility-8a1ef80, runtime commit `b12412f0`, completed_for_review и отсутствие процессов именно того цикла. Это исторический отдельный результат, не состояние нового воркера и не общая приёмка. Старые worktrees сохранены. Registry patch предыдущего цикла явно предназначен для frozen `8a`; перед переносом нужен пересчёт registry под фактическую совмещённую сборку.

## Точный новый delta repair

Между нашим repair input `8a1ef8` и текущим `14526df` появился один commit `14526df508699f112e23ee7bacb76e429f7b188c` — Preserve operational task requirements in bounded native role context. Изменены шесть файлов:

| Файл | Статус | Значение для следующего интегратора |
| --- | --- | --- |
| native_research.py | M | Пересечение с одним из наших 11 разрешённых conflicts; сопоставить с уже объединёнными native contracts, не заменять целиком. |
| planning/agent_capability_registry.json | M | Пересечение с нашим производным composite registry; нужен новый refresh после любого source merge. |
| test_native_task_contract.py | A | Отдельная регрессия нового operational-task контракта, пока не запускалась в нашем кандидате. |
| docs/integration/NATIVE_TASK_CONTRACT_RU.md | A | Обоснование и handoff нового изменения. |
| validation/native-task-contract/VALIDATION.json | A | Receipt внешнего владельца; не результат нашей приёмки. |
| validation/native-task-contract/ui8a-selected-task.json | A | Сохранённый внешний вход/контекст. |

В этом узком delta нет изменений FDA, publication, commercial или ask.js. Сдвиг repair произошёл после initial snapshot нашей работы. Прочитаны immutable diff native_research.py и commit message; продуктовый код не переносился. Полная runtime эквивалентность наших решений новому commit не устанавливалась. Native checkpoint сохраняет устаревший head `8a1ef8`, но candidate/ref уже `14526df`. Он отдельно сообщает реальный R3 component-completion defect и R4 pending; успешная общая научная квалификация из этого не следует.

Дальнейшему владельцу интеграции следует заново прочитать точные refs/checkpoints непосредственно перед объединением, сопоставить перечисленные native/registry файлы и принять отдельные clinical/retrieval/dossier поставки вместе с их владельцами. Области H03/H05/H08, native и retrieval остаются за этими владельцами. Наша работа не перезаписывает их commits или активные edits.

Инвентаризация выполнялась только через refs, commit metadata, worktree metadata и checkpoint JSON при GIT_OPTIONAL_LOCKS=0. Fetch, reset, status refresh, runtime imports, тесты и обращения к службам не выполнялись. Текущее dirty состояние намеренно не проверялось; заявления worktree_clean из checkpoints приведены только как слова владельцев, а не независимая проверка.

## Runtime контракт `14526df` и порядок совмещения

Commit добавляет task_projection для двух допустимых форм выбранной задачи: unified wrapper с source_task и непосредственная clinical task. В модельный вопрос передаётся реальная question/endpoint, а не технический missing_input вроде population_estimand. required_value_fields объединяются без потерь; method, cohort и accepted_claim_kinds сохраняются, несовпадающий внутренний и внешний cohort/claim-kind отклоняется. Полная selected_research_task остаётся в immutable contract, компактный role context получает research_task. Oversized projection должна завершаться существующим context hold, а не усечением ограничений.

Вторая часть касается достижимости источников: обязательные endpoint/estimand/time_origin/timeframe поднимают endpoints в очереди; acquire/inspect выбирают реально сохранённые непустые sections вместо траты ограниченного меню на пустые. Пределы источников и секций остаются. Изменение полезно для контекста и порядка чтения, но само по себе не доказывает покрытие всех обязательных компонентов. Это особенно важно в связи с зафиксированным внешним R3 premature-completion defect.

В нашем frozen native source `5cb0b7d0fec1a4b3a07a65732e9fe108186be220af0c88870e17bb26a6b291d3` task_projection ещё отсутствует; run_native всё ещё строит вопрос из missing_input, а compact context хранит research_value. При совмещении пересекаются _context, _bound_actions, _section_order и run_native. Нужно сохранить наши typed-message/schema gates, fail-closed context size, reservation/final-role/failed-call accounting и исправленную совместимость canonical candidate.id с composite scope checks. Непустая source quote не должна автоматически означать поддержку каждого required_value_field.

Порядок для следующего владельца интеграции:

1. Создать новый изолированный кандидат от нашей запечатанной сборки и сопоставить immutable `14526df`, сохранив текущие native guards. Не заменять native_research.py файлом чужой ветки целиком.
2. Добавить task_projection и сохранение selected_research_task; затем связать operational question и полный required-components payload с компактным контекстом, сохранив hash полного контракта и запрет усечения.
3. Перенести ordering/present-section изменения в уже объединённое action menu; оставить точную привязку аргументов, scope/id checks и действующие лимиты. Детерминированное покрытие всех обязательных компонентов проверить отдельно от model prose.
4. Подключить новый test_native_task_contract.py как отдельную регрессию и провести точечный совместный gate с существующими native tests, отрицательными empty-span/component cases и oversized-task rejection. Внешние validation receipts сохранять с их собственным pin.
5. Пересобрать composite registry под фактический итоговый source и создать новый freeze. Новые model/scientific qualification claims из этой интеграции или внешних старых receipts не выводить.

Этот раздел добавлен после зафиксированного capture refs; движущиеся tips больше не отслеживались.
