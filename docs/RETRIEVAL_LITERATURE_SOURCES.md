# Независимые адаптеры научного поиска

Проверено 4 декабря 2026 года. Финальный PubMedAdapter — v1.1. SHA-256 файла literature.py: `bc4481876f35819477419ecfeabbc31772f35074c6d77c28c4a8caff76eda84d`. Код: `retrieval_coverage/literature.py`; детерминированные проверки: `test_retrieval_literature.py`. Адаптеры не импортируют рабочие БД и не меняют существующий оркестр. Транспорт, cache, checkpoint и объединение источников находятся в самостоятельном пакете `retrieval_coverage`.

## Что было изучено и почему нужен отдельный поиск

На базе `af926cf` модуль `decision_lit_search.py` ограничивает FULL шестью запросами, 24 секундами и двумя начальными этапами по 45 записей. В незавершённом v5.6 `decision_lit_depth.py` уже реализованы страницы, продолжения и учёт остатка: это не новая работа данного направления. Однако Europe PMC там остаётся резервом PubMed, запросы принудительно содержат `SRC:MED`, а cache существует только в памяти (TTL 900 секунд, не более 96 страниц). При таком отборе препринты PPR и записи PMC без PMID не добавляют независимого охвата.

Новый пакет выполняет независимые потоки источников. Результат поиска, библиографическая связь, упоминание протокола и полученный полный текст имеют разные признаки. Ни одна из этих операций сама по себе не подтверждает клинический эффект.

## Контракт и возможности

| Адаптер | Реальная операция | Пагинация и существенное ограничение |
|---|---|---|
| `EuropePMCAdapter` / `europe_pmc` | `search` с core metadata без ограничения MED; отдельный `preprints_only`; PMID/PMCID/DOI/registry query; `references`, `citations`, OA `fulltextXML` | `cursorMark`, до 1000 записей на страницу; короткая страница не означает исчерпания, если count/cursor говорят об остатке |
| `PubMedAdapter` v1.1 / `pubmed` | Один ESearch фиксирует PMID; EFetch извлекает последовательные части этого списка; собственные article identifiers отделены от библиографических ссылок | Начальный `retmax=10000`, затем страницы только по сохранённому UID snapshot. За окном 10000 нужен разрез запроса по датам; адаптер оставляет partial/provider_window |
| `CrossrefAdapter` / `crossref` | Bibliographic query, точный DOI, references, relations между версиями/препринтом и статьёй, ссылки на тексты | `cursor`, до 1000; explicit `sort=score` / `order=desc`; cursor может истечь через пять минут |
| `OpenAlexAdapter` / `openalex` | Search, DOI/work ID lookup, abstract inverted index, references, notices и OA locations | Без ключей: basic page до 10000, supported page size 100. Продолжение deep cursor требует бесплатного ключа и не настроено |

Все запросы используют открытые GET endpoints. Ключи и платные функции не подхватываются из окружения. В частности, OpenAlex rerank/semantic endpoints и платные created/updated date filters не вызываются. Подключение пользовательского ключа не является частью текущей реализации.

`Query.text` передаётся как собственный поисковый синтаксис PubMed/Europe PMC либо bibliographic/search string Crossref/OpenAlex. Это не обещание эквивалентной Boolean-семантики разных баз. `identifiers` создаёт точный путь для поддерживаемых идентификаторов. Реальный source query сохраняется транспортом в URL receipt.

PubMed v1.1 выполняет начальный ESearch с `retmax=10000`, `retstart=0` и проверяет, что получено ровно `min(total,10000)` уникальных допустимых PMID. Курсор хранит `ids`, `total`, `offset`, `id_set_sha`, `query_sha` и provenance поискового снимка. Следующие страницы используют только EFetch по срезам этого списка: повторного ESearch с изменяющимся relevance order нет. Изменённый запрос, повреждённый cursor и неполный первоначальный список вызывают явную ошибку. Старый offset-only cursor намеренно несовместим с v1.1. Фиксируется состав найденных идентификаторов; содержание EFetch может обновляться между запросами, поэтому отдельные ответы сохраняются с собственными датами и SHA-256 и не выдаются за единый исторический снимок всех метаданных.

Фазы и страны из публикационных метаданных не трактуются как фазы и места проведения клинического исследования. Переданные `countries`/`phases` сопровождаются предупреждением, что такие структурированные фильтры здесь не применены. Ограничения языка по умолчанию отсутствуют.

## Даты, идентичность и происхождение

Сохраняются отдельные даты публикации, индексирования и обновления, когда источник их предоставляет. Частичная дата вроде 2025-09 не превращается в выдуманный первый день месяца. `Query.date_field=published` и `updated` отображаются на собственные поля PubMed, Europe PMC и Crossref. Несовместимая дата протокола или платный фильтр OpenAlex вызывает явную ошибку вместо скрытой подмены.

`Record.identifiers` содержит идентичность документа: PMID, PMCID, DOI, OpenAlex и собственный ID Europe PMC. Номера NCT, jRCT, jRCTa, jRCTs, UMIN, ChiCTR, ISRCTN, EudraCT, EU CT выделяются в `metadata.registry_identifiers` и связи `mentions_trial`. Статьи одного протокола поэтому не сливаются в один документ.

`metadata.snapshot` хранит URL, SHA-256, HTTP status и исходный `fetched_at` из transport receipt. При offline replay `retrieved_at` остаётся временем исходного снимка. Текущая обработка cache не выдаётся за новое получение источника.

OA полный текст извлекается только через разрешённый Europe PMC endpoint для идентификаторов PMC/PPR с положительным source OA flag. Наличие publisher URL не означает, что текст получен. Абстракт сохраняется отдельно; текст тела, разделы, license text, SHA-256 и source URL находятся в metadata. Поля `extraction_scope` и `no_claim_validation` явно ограничивают смысл извлечения.

## Ограничения и честный учёт

Raw count равен числу разобранных записей плюс явно учтённые исключения. Отсутствующая EFetch запись отмечается как `missing_or_malformed_efetch_record`, а страница не считается полной. Пустая/зацикленная страница при ненулевом остатке остаётся partial. Неразрешённые библиографические ссылки сохраняются как `kind=reference`, а не как интегрированная публикация.

`total` — число совпадений, заявленное конкретным источником для конкретного запроса. Для Crossref и OpenAlex это часто широкий набор библиографических совпадений, требующий отдельного скрининга. Его нельзя называть числом релевантных исследований или denominator глобальной полноты.

PubMed >10000 требует date partitioning на уровне планировщика; адаптер не скрывает эту границу. OpenAlex без ключа сохраняет аналогичную границу basic paging. Crossref cursor после долгой паузы может потребовать перезапуска точного запроса с дедупликацией; автоматического обхода истечения нет. Публичные лимиты OpenAlex общие для IP. Europe PMC предоставляет не все publisher full texts; свободная ссылка вне PMC/PPR остаётся только location.

## Проведённые проверки

Финальные регрессионные проверки адаптеров и границ идентичности: `../results/pubmed-snapshot-green.log`, 32 теста адаптеров плюс 11 тестов идентичности, **43/43 PASS**. Синтетические unit fixtures обозначены как проверки схемы и не используются как клиническая контрольная выборка. Файлы `pubmed-reference-identity-red.log` и `pubmed-snapshot-red.log` сохраняют воспроизведения исправленных дефектов.

Ранний live smoke `../results/literature-smoke.json` подтверждает доступ к четырём источникам на открытом контроле PMID 40240591 / DOI 10.1038/s41586-025-08700-0. Europe PMC дополнительно выполнил две страницы по две записи для `"CAR T"` + `SRC:PPR` при заявленных 1812 совпадениях; Crossref выполнил две страницы по две записи для `olaparib` при заявленных 4441 bibliographic hits. Это ограниченные проверки доступности и пагинации, а не полный скрининг.

В этом smoke получен OA JATS контрольной статьи, 59688 символов тела. Извлечены упоминания jRCT2090220384 и UMIN000033564, а также NCT01898390; наличие упоминания не означает, что все номера относятся к одному исследованию. Для статьи получены первые три references из 46 и первые три citations из 184. Transport smoke зарегистрировал 13 network attempts, включая одну ошибку с успешным повтором, и 286268 полученных байт. `../results/literature-smoke-offline.json` сохраняет ранний replay девяти smoke-проверок: 12 cache hits, 0 network calls. **Этот replay выполнен до PubMed v1.1 и не является проверкой финальной PubMed-пагинации.**

При последующем benchmark обнаружены и исправлены два дефекта: DOI цитируемых публикаций ошибочно попадали в собственную идентичность PubMed-записи, а новый ESearch на каждом offset мог возвращать перекрывающиеся relevance pages. После исправления собственные IDs читаются только из прямого `PubmedData/ArticleIdList` (для книжных записей — `PubmedBookData/ArticleIdList`), а IDs из `ReferenceList` сохраняются как связи `references`. Пагинация использует неизменяемый UID snapshot. Публичный raw audit сохранён в `../results/pubmed-reference-identity-audit.json`; результаты старых прогонов с дефектным парсером не используются как итоговые показатели полноты.

**Итоговый matched benchmark v1.1** находится в `../results/new-matched-pubmed-fixed/summary.json`: восемь одинаково заданных запросов, завершённые страницы каждого запланированного запроса, найдено 9 из 9 заранее объявленных контрольных публикаций. Суммарно по восьми кейсам обработано **8329 source PMID**, получено **8318 document groups** после дедупликации внутри каждого кейса. Это суммы по кейсам; возможные пересечения между запросами не позволяют называть их количеством глобально независимых исследований. Набор контрольных публикаций небольшой и выбран вручную; 9/9 измеряет только known-item recall этого набора. Общемировая полнота и precision не оценены, поскольку исчерпывающей разметки релевантности нет.

Финальный код дополнительно проверен в `../results/release-code-offline-check.json`: **8/8 кейсов** воспроизвели те же record IDs, source PMID, known-item metrics, coverage и ranking. Каждый из двух offline passes использовал 96 cache hits и 0 network calls; сетевые socket connections блокировались. Файл фиксирует совпадение пакета с замороженной финальной версией и SHA-256 `literature.py`, приведённый в начале документа. Именно этот replay, а не ранний smoke, подтверждает воспроизводимость итогового PubMed v1.1 benchmark.

## Первичные источники документации

1. NCBI, E-utilities parameters: https://www.ncbi.nlm.nih.gov/sites/books/NBK25499/ — PubMed/PMC ESearch 10000-result window и рекомендация date segmentation.
2. NCBI scripting policy: https://www.ncbi.nlm.nih.gov/home/about/policies/ — без ключа не более 3 запросов/секунду; приложение использует минимальный интервал 0.4 секунды и последовательный origin lock.
3. Europe PMC REST: https://dev.europepmc.org/RestfulWebService — search/core, ссылки, citation network и source versions. Адаптер применяет консервативный интервал 1 секунду.
4. Europe PMC OA: https://dev.europepmc.org/downloads/openaccess — OA subset и допустимые web services.
5. Europe PMC, Enabling preprint discovery, evaluation, and analysis: https://pmc.ncbi.nlm.nih.gov/articles/PMC11426508/ — PPR identifiers, latest-version indexing и связи версий.
6. Europe PMC developer response on update dates: https://groups.google.com/a/ebi.ac.uk/g/epmc-webservices/c/nNIVJqZMsdI — UPDATE_DATE учитывает изменения текста или metadata.
7. Crossref access/rate limits: https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication — public search 1 request/sec, concurrency 1; это подтверждено live headers. Интервал адаптера 1.1 секунды.
8. Crossref API: https://api.crossref.org/swagger-ui/index.html — cursor pagination, rows, expiration.
9. Crossref retrieval guidance: https://www.crossref.org/documentation/retrieve-metadata/rest-api/tips-for-using-the-crossref-rest-api/ — cache, date windows, корректное прекращение pagination.
10. OpenAlex authentication: https://help.openalex.org/api/authentication/ — актуальные keyless/free limits; старые 100 rps больше не применимы.
11. OpenAlex pagination: https://help.openalex.org/api/paging/ — supported per_page 100; basic window 10000; deep cursor после первой страницы требует free key.
12. OpenAlex filtering: https://help.openalex.org/api/filtering/ — created/updated sync filters являются платными и здесь отключены.

Документация проверена на дату работы. При изменении API требуется повторить bounded live smoke, сохранить новые receipts и обновить capabilities; mere URL присутствие в inventory не заменяет экспериментальной проверки.

## Регрессии идентичности и границы передачи доказательств

Добавлены 11 отдельных проверок в `test_retrieval_identity.py`; совместно с 32 финальными проверками адаптеров — 43 PASS (`../results/pubmed-snapshot-green.log`). Канонический retrieval_id опирается на сильный идентификатор документа, поэтому добавление Europe PMC к тому же PMID не меняет ID. identity_aliases сохраняет все нормализованные идентификаторы и source-qualified identities. При появлении нового, более сильного идентификатора канонический ID может измениться; связи продолжения должны использовать source:source_id.

Более короткий источник с отрицательным notice не скрывается длинным abstract: retracted/pulled/withdrawn/expression_of_concern объединяются только по явным признакам с сохранением исходных наблюдений. Противоречащие metadata и multiple strong IDs выводятся как conflicts, а даты сохраняются в date_observations. Bridge сохраняет источник географической роли и не переименовывает любой trial country в активную площадку. Ранжирование нормализует DOI URL/PMID prefix тем же методом, что и идентичность. Упоминание EU CT с четырьмя компонентами не превращается в EudraCT из первых трёх.
