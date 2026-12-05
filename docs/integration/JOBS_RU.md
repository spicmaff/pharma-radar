# Durable очереди обычного запроса

research_jobs.py сохраняет задания в отдельном RADAR_DATA/jobs.sqlite и не изменяет radar.sqlite3. Payload, его SHA, стадия, lane, попытки, ошибки, cursor/progress и журнал переживают перезапуск процесса. Внешний worker отвечает за атомарные scientific artifacts; планировщик восстанавливает сохранённый payload и не объявляет завершёнными ещё не выполненные действия.

## API и включение

submit(run_id, stage, payload, worker, lane="interactive", retry=False) возвращает Future. stage допускает query или dossiers; worker принимает один JSON payload. Одинаковая пара run/stage с тем же payload SHA и lane возвращает существующую задачу/результат. Другой payload для той же пары даёт PayloadConflict: интегратор должен замораживать исходный intent, а не переиспользовать изменённый progress-объект как новый запрос.

Для каждой комбинации lane/stage есть свой executor. Interactive имеет два worker, bulk — один; стадии query и dossiers не ждут общий пул. На lane/stage допускаются соответственно 16 и 8 незавершённых заданий; превышение сообщает QueueFull, не задерживая другую очередь. get_pool(lane=None, kind="clinical" или "io") выдаёт независимые вспомогательные пулы: interactive по четыре worker, bulk clinical один, bulk io два. Вспомогательная очередь использует ограничение pending и backpressure.

Каждая передача в executor получает новый contextvars.copy_context(). current_run_id() и current_lane() работают внутри вложенных научных задач. checkpoint(run_id=None) проверяет persistent cancellation/pause; при отсутствии текущего задания и явного id он ничего не меняет. Это позволяет вставлять checkpoint в общие функции без появления глобальной отмены. cancelled(run_id=None) возвращает только флаг отмены, а не произвольное состояние очереди.

progress(run_id, stage, **fields) записывает настоящий progress и отдельное событие. Если run_id=None, используется текущий ContextVar. stage в progress может быть предметной операцией: registry, retrieval, model или memory; запись прикрепляется к текущей основной стадии. status(run_id) возвращает общую state, per-stage jobs, события, очереди и limits. Она не исполняет задания.

## Отмена, пауза и восстановление

request_cancel(run_id) сразу сохраняет cancel_requested. Ещё не начатые Future отменяются, их durable состояние становится cancelled. Выполняющийся worker получает cancelling и завершает ближайшую атомарную операцию; checkpoint поднимает Cancelled. Глобальные процессы не останавливаются, другие run/lane продолжают работу. Уже полученные source pages и карточки остаются на диске. Новая стадия отменённого run отклоняется.

pause(run_id) работает аналогично, но сохраняет paused и payload/progress для продолжения. Выполняющийся worker сначала имеет pausing. resume(run_id, handlers=None) допустим после подтверждённого paused и возвращает словарь stage→Future. Пока атомарная операция ещё pausing, resume явно отклоняется. Отменённые и завершённые задания автоматически не возобновляются.

recover({"query": query_worker, "dossiers": dossier_worker}) следует вызывать после регистрации handlers при запуске сервера. Он восстанавливает queued и прерванные задания мёртвого процесса, а также paused с причиной restart. Пользовательская пауза сохраняется до resume. Живой owner PID и его Linux process start time не перехватываются. Межпроцессный flock не допускает одновременное исполнение одного run/stage даже при гонке двух recover. Изменённый PID после повторного использования номера не считается прежним владельцем.

Неудачи и аварийные восстановления ограничены тремя неуспешными попытками; обычная кооперативная пауза этот лимит не расходует. Failed автоматически не ставится в очередь: необходим явный submit(..., retry=True), и после достижения предела он возвращает сохранённую ошибку. Это предотвращает бесконечное повторение сломанного исследования при каждом GET.

shutdown(wait=True) сохраняет ещё не начатые задания как paused/restart и останавливает собственные executors. При wait=False выполняющиеся атомарные операции продолжают работу; это не принудительное завершение чужого процесса. Публикация результатов и production lifecycle остаются у основного сервера.

## Приёмка

test_integration_jobs проверяет 15 сценариев с настоящими потоками и временной SQLite: idempotence, payload conflict, независимость bulk/interactive и query/dossiers, отмену queued и running, передачу ContextVar во вложенные pools, pause/resume cursor, запрет восстановления terminal jobs, ограниченный retry, восстановление orphan по payload, отказ перехватывать живого owner, quota isolation, отсутствие inter-stage deadlock, snapshot контекстов, отсутствие radar.sqlite3 normal shutdown/recovery и наблюдение той же задачи вторым Scheduler без повторного исполнения.

Эти проверки не обращаются к сети и не подменяют системную проверку обычного HTTP/UI pipeline. Последняя выполняется общим validation runner с отдельными данными и наблюдением фактических вызовов.


## Кооперативное прерывание численных пакетов

После instrumented live r1 выявлена граница отмены: один пакет clinical_intelligence мог продолжать сотни binary_single после запроса отмены, пока внешний worker не доходил до следующего checkpoint. В clinical_intelligence._dispatch теперь вызывается research_jobs.checkpoint перед каждой атомарной численной операцией. Та же точка используется validate_contract(recompute=True), поэтому прерывается и длинный replay. Завершившийся предыдущий расчёт остаётся в локальном contract; незавершённая карточка не объявляется готовым или сохранённым артефактом. Formula code, параметры, округление и scientific admission не меняются.

Cancelled и Paused проходят через клинические функции без преобразования в abstained или failed. Scheduler фиксирует соответственно cancelled/paused и сохраняет ранее записанный payload/progress; пауза не увеличивает failures. После resume текущая незавершённая карточка может быть построена заново. Вне job context checkpoint ничего не создаёт и не открывает scheduler. Отдельная долгая численная операция остаётся атомарной: отмена подтверждается после её завершения, перед следующей операцией, без принудительного завершения процесса.

В test_integration_clinical_jobs пять regression tests используют настоящий Scheduler, SQLite и clinical pool с передачей ContextVar. Настоящий binary_single выполняется; тест удерживает границу первой операции, запрашивает cancel/pause и проверяет, что вторая операция не началась. Проверены primary observations и deterministic replay, identity проброшенного control exception, сохранность durable progress после повторного открытия Scheduler, запрет resume отменённого job, успешное resume паузы и неизменность результатов. До patch четыре контрольных сценария выполняли 6/6 операций вместо остановки после первой. После patch 5/5 проходят; вместе с 20 прежними clinical contract tests — 25/25 PASS, 6.852 секунды, ноль сетевых попыток. Red/green receipts и logs сохранены в runtime/clinical-cancel-checkpoint. Это синтетическая scheduler-регрессия; итоговый ordinary live run проверяется отдельно на новом SHA.
