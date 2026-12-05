# Независимый инструментарий интеграционной приёмки

Этот документ описывает новые проверки объединённого PHARMA RADAR. Он не заменяет квитанцию итогового чистого SHA и не объявляет медицинскую или коммерческую эффективность системы. Замороженные scorer, protocol, development/reference и закрытый контроль Pro7 не изменялись. Закрытый gold не открывался. Сравнение с новым обычным ChatGPT не выполнялось и остаётся not_run.

## Корпус интерпретации

checks/integration_validation/query_cases.jsonl содержит 577 различных вопросов в 27 категориях и 277 семантических/template families. Все ожидания записаны до чтения реализации Compiler, по естественному тексту запроса и публичной схеме semantic-query/1. Начальная SHA-256 корпуса: 4b6a538063dcf7422dba31cca4b06737feb2fccdefaff2b8899851f34848fedb. Генератор и manifest сохранены рядом.

Это целевой синтетический регрессионный аудит. Одни шаблоны используются с разными заболеваниями, препаратами и ограничениями; число вариантов не является числом независимых клинических наблюдений. После передачи ошибок разработчикам корпус считается известным development regression set. Его нельзя называть blind validation.

Включены 150 вопросов о заболеваниях (русский, английский, дата), 75 о механизмах, 40 о фармакологических классах, 60 о препаратах, 80 пересечений модальности с географией/фазой/периодом, 24 вопроса о месте исследования и рынке, 40 специальных временных случаев, 12 фазовых запросов, 20 синонимов, 20 исключений, 20 неоднозначностей, 20 дополнительных жёстких ограничений, восемь exact NCT и восемь совместных product/indication запросов.

Runner различает формальную корректность схемы, семантическую правильность и отсутствие молчаливой потери ограничений. Корректное воздержание от неподдерживаемого поиска учитывается отдельно. Обычный поддерживаемый запрос должен быть допущен; явно заданное ожидание must_enforce_or_block разрешает объяснённую блокировку. Удовлетворение такого ожидания отдельно отмечается blocked_as_permitted и не означает, что фильтр реально выполнен. Слово пользователя сохраняется в исходном question; существенные термы дополнительно должны иметь точные source spans. Операторы исключения проверяются через polarity/exclusions, а диапазон дат может быть представлен двумя независимыми spans.

Канонические названия сравниваются только по заранее перечисленным эквивалентам и орфографической нормализации регистра/пунктуации. При несовпадении допустимого термина онтологии результат не исправляется автоматически; необходима отдельная adjudication. Нельзя ради зелёного отчёта заменить первоначальные expected или считать semantic model similarity доказательством тождества.

## Первый диагностический запуск

В ../qa/query-audit-r1/ сохранены 1154 raw outputs: 577 вопросов, каждый дважды, use_model=False. Получены 1154/1154 структурно корректных результатов, 472/1154 semantic passes, 1082/1154 первоначальных safety passes, ноль exceptions. Все 577 interpretation hashes совпали между повторами. Суммарное измеренное время compiler calls — 11.286746 с. Это диагностический запуск dirty integration worktree, не финальная квалификация.

Основные классы ошибок: обычные вводные слова помечались неизвестными; неполный словарь продуктов/классов; одобрение связывалось с last_update; early phase не сохранялась; противоречивые include/exclude и неограниченный запрос допускались; встречалось добавление клеточной модальности из слова cell внутри названия заболевания. Отдельно выявлены расхождения canonical labels и ошибки первоначальной процедуры оценки.

Первоначальный corpus case SQ0526 требует блокировки аббревиатуры РПЖ. В исследуемом медицинском контексте это слишком строгое/ошибочное ожидание: корректное распознавание рака предстательной железы нельзя объявлять дефектом продукта только ради теста. Начальные байты и показатели сохранены; исправление эталона должно оформляться отдельной версией с повтором всех сравниваемых запусков.

Runner integration-query-audit/1.1 исправляет собственный подсчёт сохранения раздельных spans (даты и term+acronym), учитывает отрицание через фактическую polarity и дополнительно отвергает непрошенное сужение по product/mechanism/modality в вопросах только о заболевании. Первые raw outputs и metrics не переписаны. Показатели разных версий scorer не следует смешивать без явного повторного оценивания одинаковых raw outputs. Изменения expected корпуса при этом не делались.

## Исправления scorer и отдельное предметное рассмотрение

Scorer 1.2 исправляет противоречие версии 1.1: для 20 случаев с явно заданным must_enforce_or_block общий критерий требовал admission даже при объяснённой блокировке. Expected и байты корпуса остались прежними. R2 повторно оценён без повторного вызова продукта: semantic_pass изменился с 760 до 800 из 1154, safety остался 1122. Ровно 40 изменений — 20 разрешённых блокировок × 2 повтора. Отдельно указаны 722 admitted_expectation_pass и 40 blocked_as_permitted. Требуемые фразы и missing_texts сохранены; блокировка не объявляется полным машинным пониманием каждого оператора.

Файл query_adjudications.json задаёт открытый post-hoc review. Он не меняет strict scorer и применяется только с совпадающими ontology IDs, исходным SHA корпуса и pinned MeSH snapshot. Для Migraine, COPD и Sickle Cell Disease используются официальные aliases тех же дескрипторов. Для явно названных биспецифических антител точный subtype bispecific_antibody признаётся корректнее слишком широкого первоначального expected antibody. В продукт не добавляется широкий OR-фильтр antibody. Ошибочное ожидание SQ0526 рассматривается отдельно с точным case ID и question; исходное expected blocked остаётся видимым.

Проверенные первичные источники: [MeSH D008881](https://meshb.nlm.nih.gov/record/ui?ui=D008881), [D029424](https://meshb.nlm.nih.gov/record/ui?ui=D029424), [D000755](https://meshb.nlm.nih.gov/record/ui?ui=D000755), [D018033](https://meshb.nlm.nih.gov/record/ui?ui=D018033), а также [RUSSCO 2025, рак предстательной железы, легенда рис. 1, стр. 28](https://rosoncoweb.ru/standarts/RUSSCO/2025/2025-1-2-10.pdf). MeSH-derived SHA: 7a455b79b8bf99079008195c08e3f9a91744b5cd5525d05ebc62d2bcac81b31e.

| Диагностика, 577 × 2 | Исходный опубликованный semantic / safety | Единый strict scorer 1.2 | Отдельный post-hoc review |
| --- | --- | --- | --- |
| R1 | 472 / 1082 | 504 / 1104 | 520 / 1120 |
| R2 | 760 / 1122 | 800 / 1122 | 830 / 1152 |
| R3 | 1078 / 1110 | 1078 / 1110 | 1114 / 1146 |
| R4 | 1120 / 1102 | 1120 / 1102 | 1154 / 1136 |

Знаменатель в каждой колонке — 1154 попытки; это 577 вопросов, а не 1154 независимые медицинские задачи. В R3 schema прошли все 1154, exceptions — 0, hash stability — 577/577, sources_unchanged=true. Из 1078 strict expectation passes 1002 — admitted, 38 — explicitly permitted blocked, ещё 38 — ожидаемая блокировка ambiguity guards. Компилятор вызывался без модели; суммарное время 13.610953 с. Все эти запуски выполнены на dirty диагностическом коде.

R3 review исправляет 36 попыток по открытым правилам, а остальные ошибки сохраняет. Особенно существенны пропущенное требование опубликованных результатов в SQ0558 и отсутствие source-span ledger для result_posted в SQ0458–SQ0460. Улучшение lexical review не маскирует такие дефекты. Полные per-case записи, исходный score, применённое правило и новый score находятся в ../qa/query-audit-rN-adjudication-v1/. R1/R2 raw outputs и первоначальные metrics не переписаны.

В R4 после тех же пяти правил review все объявленные semantic expectations удовлетворены, однако 9 вопросов о датах всё ещё не прошли строгий span-retention: «протоколы впервые зарегистрированы», «записи обновлены», «препараты одобрены регулятором» — по три периода. Их фильтры в retrieval корректны, но соответствующие исходные фразы отсутствуют или неполны в ledger. Это остаётся открытой диагностической ошибкой, поэтому строка 1154 semantic не является общей приёмкой. Raw и remaining-reviewed-failures.json сохранены. R4: 0 exceptions, 577/577 повторных хешей, sources_unchanged=true, 15.450753 с.

    python -B checks/integration_validation/rescore_saved.py \
      --source /ABSOLUTE/CYCLE/qa/query-audit-r2 --out /ABSOLUTE/CYCLE/qa/new-rescore
    python -B checks/integration_validation/adjudicate_saved.py \
      --source /ABSOLUTE/CYCLE/qa/query-audit-r3 --out /ABSOLUTE/CYCLE/qa/new-review

## Воспроизведение semantic audit

Из корня интеграционного worktree, с отдельным RADAR_DATA и новым каталогом output:

    RADAR_AUTO_RUN=0 RADAR_DATA=/ABSOLUTE/PRIVATE_DATA \
      /ABSOLUTE/OWN_VENV/bin/python -B checks/integration_validation/query_audit.py \
      --out /ABSOLUTE/CYCLE/qa/query-audit-new --repeat 2

--use-model включает объявленный модельный путь; по умолчанию он отключён. Поэтому обычный regression audit сам по себе не доказывает применение Qwen/E5. --case-id SQ0001 и --limit предназначены только для диагностики и не заменяют полный набор. Runner пишет raw JSON для каждого случая/повтора, failures, metrics, receipt, снимок собственного scorer и source hashes до/после запуска. Изменение кода во время проверки делает квитанцию непригодной для финальной квалификации.

## Фактическое применение инструментов

runtime_audit.ExecutionObserver запускается внутри отдельного настоящего product process. Он наблюдает Python function entry/return, фиксирует module/function, SHA исходника, returned schema/status и хеш структуры результата. Регистрация модуля, его import и наличие поля JSON не считаются исполнением. Семейства: compiler, retrieval, normalization, clinical, commercial, orchestra, decision.

Observer не приравнивает возврат unavailable или cache hit к новому сетевому обращению. Inclusive function durations перекрываются и не складываются в CPU/GPU время. Число model tokens берётся только из реально сохранённых измерений; отсутствие измерения остаётся null. Качественная клиническая оценка не выводится из Python call counts.

audit_artifacts отдельно проверяет связи query/report, уникальность карточек, числители/знаменатели, наличие bound research_trace, источник, locator, версию, persisted model calls и declared tool steps. Основную криптографическую проверку research/core trace всё равно выполняют production decision_audit.replay и его mutation tests.

## Обычный pipeline и Pro7 adapter

product_runner.py выполняет обычный query_engine.dispatch('submit', ...) в новом subprocess с собственными data/factory/tmp и RADAR_AUTO_RUN=0. После завершения читает настоящий decision_hub.dispatch('report', ...), сохраняет query/report/usage/audit, ресурсы, ошибки и происхождение ответа. Ввод — один task-only participant packet; evaluator index и gold не читаются. Новый каталог обязателен.

    /ABSOLUTE/OWN_VENV/bin/python -B checks/integration_validation/product_runner.py \
      --task /ABSOLUTE/PUBLIC_TASK_ONLY.json \
      --out /ABSOLUTE/CYCLE/qa/actual-full-new \
      --python /ABSOLUTE/OWN_VENV/bin/python \
      --speed full --timeout 600 \
      --plan-dir /ABSOLUTE/PUBLIC_PLANNING \
      --model-dir /ABSOLUTE/LOCAL_MODEL \
      --model-lock /ABSOLUTE/CYCLE/runtime/shared-model.lock \
      --e5-model /ABSOLUTE/READ_ONLY_E5_MODEL \
      --e5-python /ABSOLUTE/CYCLE/runtime/ml-venv/bin/python

Один --model-dir явно передаётся дочернему процессу как RADAR_LOCAL_DIR и RADAR_LOCAL_RUNTIME, поэтому semantic Qwen и bounded orchestra critic видят одинаковые локальные веса. --model-lock задаёт общий lease для одновременно использующих модель процессов. Без него lock приватен отдельному capture и не координирует другие captures. --e5-model/--e5-python задаются вместе; Python venv symlink не разрешается перед запуском, иначе теряются pyvenv.cfg и изолированные зависимости. E5 работает с HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE, собственным cache. Очистка окружения сохраняется: учётные данные, proxy и PYTHONPATH не наследуются.

runtime-config.json и его SHA присутствуют в receipt/usage/launch. Там указаны только разрешённые параметры и metadata локальных assets. Для больших весов file stat не выдается за SHA; actual model manifests сохраняются самим вызовом. Конфигурация не считается исполнением. Token audit включает semantic model usage и сохраняет исторические токены кеша отдельно, начисляя ноль новых токенов при disk_cache/cached delivery.

Для FULL/DEEP по умолчанию требуется наблюдение восьми семейств: compiler, semantic_scope, retrieval, normalization, clinical, commercial, orchestra, decision; для FAST — compiler, semantic_scope, retrieval, normalization, decision. --require-family позволяет объявить другой проверяемый профиль, который будет отражён в квитанции. Это не способ назвать неполный профиль полным. Пустая выдача не квалифицирует научный pipeline. Отмена по timeout запрашивается через обычный cancel; родительский launcher ограничивает срок жизни принадлежащей ему process group.

Режим --stdin совместим с Pro7 execute.run_adapter: получает один JSON из stdin, сохраняет capture в task working directory, возвращает один JSON answer в stdout. Логи продукта идут в stderr. Базовый launcher Pro7 не наследует API keys, proxy settings и PYTHONPATH. Python guardrails не заменяют OS sandbox и не доказывают недоступность файлов другого процесса того же пользователя.

artifact_adapter.py допускает отдельное преобразование уже сохранённых реальных артефактов. Он сохраняет NCT IDs, подлинные canonical IDs/INN при их наличии, а непроверенные названия маркирует provisional. URL и JSON locator не превращаются в выдуманный passage первоисточника. Полные discovered_sources принимаются только если они уже присутствуют в ответе продукта и соответствуют исходному контракту Pro7.

Числовые/fact поля без явной связи с публичным answer-field ID остаются неотвеченными. Опциональный bindings JSON задаёт только указатели на реальные value/unit/context/citations в raw artifact; literal answers и IDs, отсутствующие в публичной задаче, запрещены. Это не универсальный автоматический клинический оценщик. Отсутствие такой нормализации не скрывается выдуманным score.

    /ABSOLUTE/OWN_VENV/bin/python -B checks/integration_validation/artifact_adapter.py \
      --task /ABSOLUTE/PUBLIC_TASK_ONLY.json \
      --query /ABSOLUTE/query.json --report /ABSOLUTE/report.json \
      --usage /ABSOLUTE/usage.json --out /ABSOLUTE/NEW_answer.json

## Браузерная приёмка

ui_acceptance.py принимает только изолированный loopback preview с deploy_authorized=false, private data внутри текущего integration cycle и новым output под cycle/qa. Он не подключается к рабочему порту. Секрет operator.token используется только для авторизации и не печатается.

Сначала через обычную форму запускается отдельный ограниченный exact-NCT FULL запрос для реальных pause → resume → cancel. Успех требует активного задания перед паузой, подтверждённого paused, нового queued/running после resume и cancelled после отмены. Если запрос завершился до нажатия, это inconclusive_or_failed, а не PASS. При сбое cleanup отменяет только собственный control request, сохраняя исходный вопрос и прогресс; другие задания не затрагиваются.

Затем через реальные controls он отправляет ordinary FAST/FULL/DEEP, ожидает точные id, открывает конкретную карточку, проверяет 1440/390/320 px, выполняет сценарный пересчёт, сверяет неизменность сохранённого досье, скачивает HTML, проверяет browser history → exact saved dossier и повтор FAST через обычную форму. Отсутствующий DEEP control является провалом, а не заменяется скрытым API-вызовом.

    /ABSOLUTE/OWN_VENV/bin/python -B checks/integration_validation/ui_acceptance.py \
      --server-info /ABSOLUTE/PRIVATE_PREVIEW/server.json \
      --out /ABSOLUTE/CYCLE/qa/integration-browser-new \
      --require-sealed --deadline 900

Браузер и interpreter с Playwright должны реально существовать; по необходимости задаётся --chromium. Старые v5.6 browser/rollback scripts остаются дополнительной проверкой старых архивов и обратной совместимости. Их старые receipts не квалифицируют новый SHA.

## Автоматические проверки самого инструментария

Первоначальный запуск замороженного Pro7 на объединённой ветке: 123/123 tests, 4.400 с, лог ../qa/pro7-tests.log. Первоначальный новый mutation/contract suite: 22/22, затем добавлены проверки union spans, отрицания и непрошенной cell modality. Актуальное число берётся из нового лога, а не из этой исторической строки.

    python -B -m unittest -v test_integration_validation
    python -B -m unittest discover -s independent_validation -t . -p 'test_*.py' -v
    python -B -m independent_validation verify independent_validation/data/frozen-sourcecard-development
    python -B -m independent_validation verify independent_validation/data/frozen-openweb-development

Тесты специально проверяют ложное доказательство исполнения через import, выдуманное тождество INN, подмену исходного вопроса, literal numeric answers, потерю ограничений и source span mismatch. Наличие этих tests не означает, что весь продукт уже прошёл приёмку.

## Условия квалифицированного выпуска

Нужны чистый итоговый commit, неизменные source hashes в течение проверки, полный semantic regression report с объяснением каждого остаточного расхождения, actual ordinary pipeline runs с execution evidence, model/cache measurements, browser cases, архивная совместимость и настоящий baseline→candidate→baseline rollback на private copies. Любые unresolved clinical/commercial/rights/CMC inputs сохраняются как ограничения; они не становятся нулями или разрешением реализации.

Внешняя оценка научного качества, закрытый holdout, реальные ordinary ChatGPT sessions, common-source-pool adjudication и двойная предметная экспертиза остаются отдельными этапами. Пока их нет, соответствующие состояния — not_run/pending. Публикация рабочего сайта этим документом и этими инструментами не выполняется и не разрешается.

Дополнение candidate scope: actual artifact audit требует semantic-candidate-scope/1, exact interpretation_hash, status=verified и passed=true каждого условия для каждого source view. Для products/mechanisms/classes/modalities и соответствующих exclusions сверяется полный набор условий; пустая проверка при заданном ADC/препарате не проходит. Disease-only/NCT-only допускает checks=[]/source_views=0. Флаги переноса темы всего исследования на компонент, canonical identity, clinical claim admission и effect transfer должны оставаться false. Это проверка полноты и честности сохранённых доказательств, не повторная предметная экспертиза первоисточника.

Исторические публичные Pro7 задачи передают task.as_of отдельным параметром обычного submit. Оригинальный question не переписывается. Artifact audit требует точного совпадения task.as_of с сохранённым query.as_of и semantic_query.as_of; использование сегодняшнего среза для исторической задачи не проходит. Это проверка предъявленного входа задачи, без доступа к gold или контрольным ответам.

Во время actual runs d3706b1 обнаружена высокая стоимость самого Python observer. Кеш module→family (в том числе nonmatches) и code object→проверенный path устраняет повторный scan/Path.resolve на каждом frame, не сокращая sampling. Outside-stage equivalence: qa/profiler-equivalence-d3706b1/receipt.json (5 actual compiler calls, counts/returns/source SHA/status/schema/output hashes полностью совпадают; 36.42–36.90 с → 4.685–4.701 с) и qa/profiler-clinical-equivalence-d3706b1/receipt.json (8 actual binary_single calls, также точное совпадение всех научных результатов; 1.366–1.377 с → 0.133–0.134 с). Это измерение instrumentation overhead в данной среде, не benchmark скорости PHARMA RADAR. Файл smoke model check использует реальное family имя model_bridge.

Artifact adapter отдельно маркирует незавершённые/отменённые/failed/blocked операции как abstained=true, даже если успел появиться NCT. Реальные обнаруженные IDs сохраняются как partial evidence, с operational reason; числовые/fact поля не дописываются. Это предотвращает ложное completed-answer coverage в frozen Pro7 evaluator. Успешный retrieval-only ответ остаётся явным partial answer без выдуманного досье. Изменения касаются адаптера, frozen scorer/protocol/gold неизменны; historical r1 outputs не переписываются.

Public Pro7 budget имеет max_tool_calls=40 и wall_seconds=900, но frozen protocol не определяет, чему равен tool call внутри многослойного Python pipeline. Frozen execute.py прямо сохраняет tool_call_budget_enforced=false; max_network_calls старого diagnostic guard — другая единица и профиль. Поэтому новые Pro7 attempts явно имеют protocol_budget_status=budget_unverified, tool_calls=null, qualified=false, scored=false, protocol_conformant=false. Соблюдение фактического 600-секундного дополнительного wall budget не выдаётся за соблюдение всех resource limits. Stage launcher разделяет engineering_qualified и protocol qualification; наличие объявленного tool-call budget запрещает общий qualified=true. Начальные H04/FDA2017 остаются unscored diagnostic attempts; full public suite не называется matched-resource comparison или blind quality validation.
