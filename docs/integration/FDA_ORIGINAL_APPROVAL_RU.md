# Первоначальные одобрения FDA в обычном запросе

Модуль retrieval_coverage/fda_events.py дополняет существующий FDACBERAdapter проверкой первоначальных регуляторных событий. Текущий каталог FDA OTP и полный раздел CSV Purple Book помогают найти кандидатов. Дата события, BLA, продукт и первоначальное показание устанавливаются по оригинальному письму об одобрении. Текст текущей страницы продукта не используется как историческое показание.

Адаптер включается только при явном retrieval.regulatory_action=initial_approval и ограниченном интервале approved/decision. Без этих условий сохраняется прежний путь каталога. Фильтры мест проведения исследований и фазы к регуляторному событию не применяются; integration_research.RegulatoryContextAdapter отдельно сохраняет смысл юрисдикции FDA.

## Источники и проверка

Исходный каталог: https://www.fda.gov/vaccines-blood-biologics/cellular-gene-therapy-products/approved-cellular-and-gene-therapy-products. Индекс CSV: https://purplebooksearch.fda.gov/downloads. Путь CSV извлекается из этого официального индекса, а продуктовые страницы и документы — из официальных ссылок; названия продуктов и ответы Pro7 в коде не зафиксированы.

CSV содержит раздел месячных изменений и полный набор. Парсер требует оба заголовка и читает только полный набор. Exact trade/proper-name join с BLA Original/0 задаёт порядок обработки. Он не исключает строки по дате индекса: при исследовании источников обнаружилось расхождение между Purple Book и двумя оригинальными документами FDA для ABECMA. В сохранённом CSV указано 3 марта 2021 года, а original letter и SBRA содержат 26 марта 2021 года. Эти разные значения сохранены в index_date_conflict; для такого расхождения требуется оригинальный SBRA с совпадающими BLA /0 и датой письма.

Страница продукта должна согласовать trade name, proper name и BLA. Для письма нужны оригинальный BLA /0, заголовок BLA APPROVAL или BLA ACCELERATED APPROVAL, дата, совпадающая с подписью ссылки, точное имя продукта и первоначальное показание. Supplement/другая BLA/несогласованная дата/неподтверждённое показание не допускаются. Дополнительный оригинальный SBRA может уточнить свойства продукта. Из него берутся собственные определения продукта, отделённые от показания, предшествующего лечения, компараторов и последующих предложений о других продуктах.

Все raw HTTP bytes сохранены по SHA256. Proof содержит цепочку catalogue→download index→CSV→product detail→original letter→при необходимости original SBRA, HTTP metadata и буквальные PDF spans. verify_saved_proof заново читает bytes, проверяет hashes/URLs/ссылки/identity и повторяет парсинг. Пересохранение JSON с новым digest не позволяет заменить дату, продукт или мишень первичного документа.

## Обычный конвейер

query_engine.research вызывает regulatory_admission.admit_regulatory_events после admit_retrieval_protocols и до enforce_items. API возвращает копию query record, сохраняя исходные кандидаты. Доказательство первоисточника реконструируется до semantic_enforcement.record_verdict и _queue_rows. Повторный вызов не дублирует event_id.

Созданное событие имеет event=regulatory, geo_role=regulator, source_regulatory_action=initial_approval и дату оригинального письма. source_intervention_records содержит собственное описание одного продукта с точными INN/брендом и source spans. Ссылки NCT из отдельного абзаца «review of this product was associated» сохраняются в source_associated_ncts. Они не становятся отдельными результатами клинического исследования и не переносят эффект. Поля clinical_claims_admitted и effect_transfer_allowed остаются false. После обычной нормализации кандидат дополнительно проходит semantic_candidate_scope.

Область применения initial-action, modality, target, origin и исключений проверяется общим семантическим слоем. Неподтверждённое свойство ведёт к удержанию кандидата с причиной и полным proof. Факт американского одобрения не устанавливает коммерческие права, применимость в РФ, производственную переносимость или глобальную идентичность клеточного продукта.

## Бюджет, продолжение и ограничения

На странице обрабатывается не более 25 продуктов; общий HTTP/request/time budget задаёт существующий transport и профиль FAST/FULL/DEEP. Курсор связан с хешами каталога, CSV, запроса и версией парсера. При неизвестном документе, ошибке источника или исчерпании бюджета текущий кандидат остаётся в pending cursor. Неуспех доступа не переименовывается в отрицательное совпадение. Строки, явные исключения и следующие страницы учитываются однократно.

Полнота ограничена текущим каталогом FDA OTP и доступными оригинальными документами. Отсутствующие или отозванные исторические продукты могут не попасть в этот каталог. Успешная обработка всех его строк не доказывает мировую полноту. Историческая дата документа не означает воспроизведение сайта таким, каким он был в день среза: текущие индексы здесь используются ретроспективно для поиска датированных оригиналов.

Для извлечения PDF требуется pypdf==7.2.0 из requirements-regulatory.txt. Проверяется лимит 5 MiB исходного PDF, не более 200 страниц документа, извлекаются первые 12 страниц с отдельным признаком truncated. Скан без проверяемого текстового слоя не превращается в утверждение; OCR не подразумевается. Отсутствующий parser даёт явный pdf_parser_unavailable. Зависимость устанавливается только в отдельное runtime окружение.

## Проверки и сохранённые результаты

test_integration_validation_fda.py содержит 27 инженерных проверки с явно синтетическими именами/документами: CSV schema, original-vs-supplement, BLA/date, точные собственные определения, chronology, hash/raw tampering, partial cursor/resume, cancellation, ordinary event admission, idempotency, клиническая неатрибуция, actual normalization и candidate gate. Эти тесты не являются клиническим reference corpus или независимой слепой оценкой.

Отдельно сохранены реальные HTTP snapshots: qa/fda-source-feasibility-891d68e-r1/final-source-receipt.json (каталог, два первых продукта каталога, их original letters/SBRA; семь запросов) и qa/fda-purplebook-feasibility-891d68e-r1/receipt.json (индекс и CSV; два запроса). Выбор не зависел от ожидаемых ответов Pro7.

qa/fda-adapter-offline-r4 воспроизводит original-source proof ABECMA без сети и моделей. qa/fda-ordinary-offline-r1/r2 сохраняют диагностический component pipeline, который честно удержал запись из-за отсутствовавших в общем matcher синонимов CAR-positive/chimeric antigen receptor; valid=false не переписан. Последующая проверка общего matcher и нового кандидата должна быть отдельным результатом. Обычный live запуск, UI и Pro7 diagnostic attempts следует повторять только на согласованном финальном SHA.

project_regulatory_events(events, coverage=...) формирует card-regulatory-evidence/1 для карточки без повторного IO. Он сохраняет FDA proper name, бренд, BLA, original date/indication, буквальные spans, raw hashes, связанные NCT как ссылки и конфликт дат индекса. Это не отдельное подтверждение WHO INN и не клинический эффект. Изменённые или не допущенные события удерживаются.

После исправления общих source synonyms и product-specific target/modality gates qa/fda-ordinary-offline-r4/receipt.json подтверждает 1 сохранённый реальный FDA candidate → 1 regulatory event → 1 normalization group → 1 verified candidate group; HTTP/model calls=0. Retrieval остаётся partial, поскольку offline cache содержит ограниченную выборку каталога. Это component pipeline replay датированных первоисточников, а не live мировая полнота. qa/fda-source-tests-r7.log: 27/27 PASS, включая prior-antibody exclusion и проекцию карточки.
