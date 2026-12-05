# Совместимость графа и безопасный повторный расчёт

Проверка защищает контракт квалифицированного full-depth/877ea72: свежее ядро trace вычисляется тем же алгоритмом, что в базовом af926cf92077387dbca8ecbe4cc669ad58de73e5. Новые научные поля входят в отдельный research_trace, связанный через evidence.research_trace_binding и policy.evidence_hash. Это совпадение алгоритма для одной новой карточки, а не обещание неизменности старых хешей при новых evidence.

Тест извлекает реальную функцию trace из указанных Git commits как AST. Он не импортирует старое приложение и не пишет в его данные. Исторический inline алгоритм берётся из 0a04a3091dffc16a706f3eb12ac65faa33cf5552. Исторические форматные fixtures строятся из replay публичного CT.gov NCT02032823 и честно удаляют более поздние integration fields. Они служат проверкой формата и не выдаются за подлинные результаты старого клинического запуска.

## Что исправлено

decision_audit.replay сначала проверяет архивное ядро, research binding и все хеши. Затем вычисляет новую копию MCDA policy и повторно применяет сохранённые коммерческие и unified ограничения. Для unified используется только проверенный snapshot; научные расчёты и первичные источники не пересобираются. Новая policy и triage копируются отдельно, поэтому исходный архив и объект из policy cache не изменяются.

Исторический inline архив дополнительно проверяется на наличие хешируемого узла для каждого присутствующего research поля. Это закрывает возможность добавить новый unbound unified/science объект к старому графу, чей исторический алгоритм игнорировал неизвестный ключ. Повреждённые или незакреплённые поля отклоняются до вызова seal_research_trace. Существующий policy_view также не пропускает проверку целостности.

Старые тесты больше не считают карточку с сохранёнными новыми расширениями старым архивом после удаления лишь двух полей. Проверка commercial больше не требует нового ребра в baseline core: она подтверждает полный actual baseline graph и bound commercial узел дополнения. Для намеренно изменённого валидного сценарного fixture создаётся полный binding; отдельно доказано, что непересозданный fixture отклоняется.

## Доказательства и границы

В ../qa/trace-integration-r1.log 14/14 targeted tests завершились за 22.139 с. Проверены исходные negative controls numeric/plan/core/extension/binding, downgrade и stripping, все первоначальные 11 согласованных extension fields по replace/remove, добавление новых unbound полей к frozen inline, поддельный policy_view и попытка восстановить supplement без evidence binding. Дополнительный контроль принудительно возвращает оптимистичный MCDA с разрешённым запуском: stored unified запрещает все исключённые маршруты, снимает robust/ready_for_review и возвращает implementation.allowed=false. Исходные байты карточки и policy cache остаются неизменными.

    RADAR_AUTO_RUN=0 RADAR_DATA=/ABSOLUTE/PRIVATE_DATA \
      /ABSOLUTE/OWN_VENV/bin/python -B -m unittest -v \
      test_release_trace_v56 test_commercial_hub test_integration_validation_trace

Эта запись относится к диагностическому integration worktree, не к финальному неизменному commit. При добавлении нового extension field независимый явный перечень ALL_RESEARCH_KEYS необходимо пересмотреть вместе с mutation controls. Полный final gate должен повторить тесты после freeze. Никакие старые архивы или чужие ветки не переписывались; live/model calls для этих тестов не выполнялись.

После этого диагностического запуска интеграционный контракт дополнен 12-м полем integration_research, содержащим model_review/trace/frozen context. Оно включено в независимый явный перечень и те же mutation controls; результат повторного запуска сохраняется отдельно. Исходный r1 log не переписывается.

Повторная проверка расширенного контракта и runtime configuration: ../qa/validation-runtime-trace-r3.log, 47/47 tests, 21.766 с. Предыдущий r2 диагностически выявил отсутствие explicit market в старом commercial workflow fixture. Fixture теперь формирует реальным compile_query запрос с явно заданным рынком России; production market gate не ослаблялся. Все 12 extension fields покрыты controls.

Контракт дополнен 13-м полем semantic_candidate_scope: привязка групп условий запроса к доказательствам конкретного кандидата предотвращает перенос свойств всего исследования на каждый компонент комбинации. Независимый явный перечень расширен; replace/remove, stripping, unbound legacy injection и actual baseline core сравнения распространяются на это поле. Последний результат 47/47 выше относится к предыдущим 12 полям; новая проверка сохраняется отдельно.

Повторный targeted run полного 13-полевого контракта: ../qa/trace-thirteen-fields-r5.log, 14/14 tests, 23.071 с. Предыдущий r4 был остановлен до классов trace проверок ошибкой отсутствующего импорта Path в новом durable ModelBudget; исходный диагностический лог сохранён. После исправления production импорта все compatibility/mutation/replay/commercial проверки прошли. Дополнительный independent candidate-scope artifact audit: ../qa/validation-candidate-scope-tests.log, 35/35 tests, 0.034 с.
