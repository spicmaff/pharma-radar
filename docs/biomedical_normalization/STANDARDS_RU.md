# Стандарты и офлайн-адаптеры биомедицинской нормализации

Дата проверки первоисточников: **4 декабря 2026 года**. Версия контракта: **biomedical-normalization/1.0.0**. Версия адаптеров: **standards-adapters/1.0.0**.

## Реализованный результат

Модуль biomedical_normalization/standards.py принимает явно переданный снимок терминологии и формирует каталог общего контракта. Он не выполняет сетевые запросы, не обращается к рабочей базе и не изменяет службы. Поддержаны нативные JSON-форматы ChEMBL, PubChem, HGNC и UniProt, таблицы HGNC/UniProt TSV, RXNCONSO RRF/TSV/JSON, ответ RxNav getRxConceptProperties, OBOGraph JSON для MONDO/DOID/NCIt и типизированной иной онтологии, а также concept-aware MeSH XML.

Для ATC, MedDRA и SNOMED реализован отдельный административный шлюз: без явного разрешения на конкретный источник и версию импорт закрыт. После разрешения принимается только подготовленная локальная JSON-проекция. Это не импортёр официальных закрытых dump-форматов и не проверка действительности договора организации. В исходниках нет этих терминологий.

Результат включает entities, sources, relations, diagnostics, rejected_records и raw_import. Полный исходный payload остаётся в raw_import даже при отказе. Для строк SHA-256 рассчитывается по неизменённому UTF-8, для bytes — по исходным байтам с сохранением base64. Для Python dict/list исходное сетевое представление уже неизвестно: сохраняется JSON-содержимое, а hash_basis явно обозначает canonical_json_utf8. Нельзя называть такой хеш контрольной суммой несуществующих исходных сетевых байтов.

Адаптер не превращает сходство названий, общий иерархический класс, salt parent, xref или skos:exactMatch в автоматическое объединение. Родительские формы, компоненты, белковые изоформы и клинические продукты остаются отдельными объектами.

## Использование и условия контракта

Основная функция:

    from biomedical_normalization.standards import import_records
    from biomedical_normalization.contract import validate_catalog

    catalog = import_records(
        "hgnc",
        snapshot_bytes,
        source={
            "id": "my-hgnc-snapshot",
            "url": "https://...",
            "version": "explicit-snapshot-or-provider-release",
            "available_at": "2026-12-04",
            "license": "CC0-1.0",
            "status": "verified",
        },
    )
    verdict = validate_catalog(catalog)

Поля id, url, version, available_at, license и status обязательны. Дата доступности должна быть действительной ISO-датой либо timestamp с часовым поясом. У источника можно передать ожидаемый sha256: несовпадение закрывает импорт, при этом заявленный и рассчитанный хеши сохраняются раздельно. Переданный source не изменяется.

Значение status=verified — утверждение вызывающей стороны о проверке происхождения снимка. Сам парсер проверяет структуру и вычисляет хеш, но не подтверждает подлинность источника, существование каждого кода во внешней базе или лицензионные права. При status=unverified идентификаторы помечаются asserted. Неизвестная либо отсутствующая лицензия не заменяется общей лицензией провайдера.

Для NCIt, generic OBOGraph и MeSH нужно указать source.entity_kind либо source.kind_by_id. Например, для отобранного набора онкологических показаний:

    source["entity_kind"] = "indication"
    source["kind_by_id"] = {
        "NCIT:C...": "biomarker",
        "MESH:M...": "indication",
    }

Это не позволяет выдавать весь смешанный MeSH/NCIt dump за словарь молекул. В mixed ontology каждому неоднозначному классу требуется явная типизация. Для MONDO/DOID исходный default — indication.

Внутренние ссылки relations.subject обязательно указывают на импортированную сущность. Внешняя цель отношения помечается external=true. Если субъект не удалось импортировать, отношение попадает в rejected_records; полный исходный граф всё равно остаётся доступен. Дубликаты с одинаковым нативным ID и конфликтующей проекцией не выбираются по принципу «последняя запись победила»: обе версии выводятся из принятой проекции и сохраняются для разбора. Сравнение включает source_record_projection_sha256 исходной строки/узла: конфликт в ещё не поддержанном поле также блокирует принятие дубликатов. Одинаковые проекции удерживают все source_locators.

Устаревшие, отозванные из словаря или подавленные записи сохраняют attributes.record_status и identity_eligible=false. Эти поля использует сервис разрешения сущностей. Снятие препарата с рынка — самостоятельное событие, поэтому ChEMBL withdrawn_flag сохраняется как market_withdrawn, без удаления исторической идентичности молекулы.

Для тестовых образцов источники обязательно имеют synthetic=true и scope=test_fixture_only. Они допускаются resolver только с allow_synthetic=True. Все вымышленные названия и номера в test_biomedical_standards.py — синтетические проверки формата; они не являются данными о реальных молекулах, пациентах или эффективности терапии.

## Точная поддержка форматов

| Провайдер | Принимаемый формат | Семантика проекции |
|---|---|---|
| ChEMBL | molecule JSON, массив записей, ответ molecules | Нативный molecule_chembl_id; pref_name; structure IDs; molecule_hierarchy как form_of/has_active_moiety. Синонимы из molecule_synonyms — related-кандидаты, тип синонима сохранён. |
| PubChem | PropertyTable.Properties, InformationList.Information, PC_Compounds, явные CID/SID JSON-записи | CID и SID разделены. PubChem synonyms не автоматически exact. Систематическое IUPAC имя может быть exact для записи структуры. SID не принимается как подтверждённая идентичность структуры. |
| RxNorm | RXNCONSO.RRF, headered TSV, RXNCONSO row JSON; RxNav properties JSON | Только SAB=RXNORM и LAT=ENG. IN, PIN, MIN, SCD, SBD, BN и иные поддержанные TTY сохраняют разные kind/granularity. SUPPRESS учитывается. Компоненты MIN не извлекаются эвристическим разделением строки. |
| HGNC | complete-set TSV, response.docs JSON, массив/одна запись | HGNC ID устойчивый; approved symbol — label; official name — exact alias. Alias/previous names — related с указанием исходного поля. UniProt cross-reference преобразуется в encodes, а не идентификатор гена. |
| UniProt | entry JSON, results JSON, TSV с Entry/Protein names/Organism (ID); явный isoformAccession | Нужен taxon. Primary accession и isoform различаются. Secondary accession — отдельное отношение, поскольку после split возможно несколько целей. Gene names не становятся protein aliases. |
| MONDO/DOID/NCIt/generic ontology | OBOGraph JSON graphs/nodes/edges | Только CLASS nodes; native predicates сохраняются. hasExactSynonym допускается как exact; более широкие, узкие и related synonyms остаются related-кандидатами с native_predicate. Deprecated classes не разрешают autoaccept. |
| MeSH | DescriptorRecordSet, SupplementalRecordSet, QualifierRecordSet и отдельные записи XML | Descriptor и каждый Concept — отдельные сущности. Строгие синонимы относятся только к собственному Concept. Descriptor не identity-eligible. Сохраняются ConceptRelation и indexing_mapped_to. |
| ATC/MedDRA/SNOMED | Только явно разрешённые локальные JSON records | Никакого скачивания или включения словаря. Требуются entitlement attestation, источник, версия, type/granularity. ATC classes и верхние уровни MedDRA не identity-eligible. |

XML-парсер не загружает внешние DTD. Обычная внешняя SYSTEM-декларация MeSH снимается только в представлении для разбора и остаётся в raw_import. Внутренние DTD и ENTITY-декларации отклоняются. Неанглийские MeSH-поля требуют отдельного mesh_translation attestation, поскольку обычные условия NLM MeSH не охватывают MTMS translation files.

Для RxNav поддержан именно ответ getRxConceptProperties:

    {"properties": {
        "rxcui": "...",
        "name": "...",
        "tty": "IN",
        "language": "ENG",
        "suppress": "N",
        "synonym": ""
    }}

Пустой ответ возвращает empty с диагностикой no_active_rxnorm_concept. По документации этого endpoint его scope — активные концепты с SAB=RXNORM и SUPPRESS=N. Это утверждение не переносится на произвольные endpoints, например key-enabled approximateTerm, способные возвращать дополнительные лицензируемые источники. См. [getRxConceptProperties](https://lhncbc.nlm.nih.gov/RxNav/APIs/api-RxNorm.getRxConceptProperties.html) и [актуальный API overview](https://www.lhncbc.nlm.nih.gov/RxNav/APIs/index.html).

## Доступность и лицензирование

Машиночитаемая матрица находится в fixtures/biomedical_normalization/standards_policy.json. Приведённые ниже сведения относятся к данным и условиям источников. Лицензия клиентской библиотеки, инструмента загрузки или модели не заменяет лицензию используемого словаря.

| Стандарт | Проверенные условия доступа | Применение в системе и ограничение |
|---|---|---|
| ChEMBL | [Официальная страница](https://www.ebi.ac.uk/chembl/) указывает CC BY-SA 3.0. | Химические сущности, структуры, коды разработки, цели, механизмы. Attribution/ShareAlike необходимо учитывать при распространении производных данных. |
| PubChem | [Официальные downloads](https://pubchem.ncbi.nlm.nih.gov/docs/downloads): бесплатный доступ к большинству данных, но отдельные contributors могут иметь дополнительные ограничения. | CID/SID и аннотации получают отдельную provenance. Нельзя считать весь PubChem единым public-domain dataset. |
| RxNorm/UMLS | [NLM Terms of Service](https://www.nlm.nih.gov/research/umls/rxnorm/docs/termsofservice.html): нормализованные NLM названия/коды public domain; полный выпуск требует UMLS доступа и включает сторонние источники. | Бесплатный путь для RXNORM subset; proprietary SAB не импортируется. Содержание преимущественно ориентировано на США, что ограничивает полноту по РФ. |
| NCIt | [NCI Thesaurus Terms](https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm): CC BY 4.0. | Подробная онкология, клеточные продукты, биомаркеры и протокольные термины. Для смешанных классов требуется явный kind. |
| MeSH | [Условия NLM](https://www.nlm.nih.gov/databases/download/terms_and_conditions_mesh.html): без оплаты, с acknowledgement и указанием версии; translations отдельно. | Подходит для поиска и концептного связывания. Entry terms не всегда строгие синонимы. |
| MONDO | [Download page](https://mondo.monarchinitiative.org/pages/download/): CC BY 4.0, OWL/OBO/JSON. | Пространство заболеваний и типизированные mappings. Международные переводы имеют собственную provenance. |
| Disease Ontology | [DO resources](https://www.disease-ontology.org/resources/do-resources/): CC0 1.0. | Дополнительное пространство заболеваний, иерархий и cross-references. |
| HGNC | [HGNC license](https://hgnc.genenames.org/about/license/): CC0, attribution рекомендуется. | Гены человека, approved/alias/previous symbols, withdrawn status. Устойчивый ключ — HGNC ID. |
| UniProt | [Машиночитаемая license page](https://rest.uniprot.org/help/license): CC BY 4.0 для copyrightable частей баз; возможные иные права не снимаются. | Белки, организмы, последовательности, изоформы. Gene, protein entry и isoform не взаимозаменяемы. |
| ATC/DDD | [WHO Collaborating Centre copyright](https://atcddd.fhi.no/copyright_disclaimer/) требует ссылку и запрещает коммерческое копирование/распространение и изменение материала. | Namespace поддержан; включение словаря в коммерческий продукт по умолчанию закрыто. DDD не использовать как индивидуальную дозу. |
| MedDRA | [Subscription terms](https://www.meddra.org/node/2773) ограничивают использование организацией и запрещают third-party distribution; права прекращаются с соглашением. [Подписки](https://www.meddra.org/subscription-rates) для коммерческих организаций платные. | Никакая подписка не оформлялась. Только локальный import interface с explicit entitlement. |
| SNOMED CT | [Licensing](https://www.snomed.org/licensing): условия зависят от территории и deployment, для non-member territory требуется соответствующая лицензия. | Не входит в default free stack. Нет RF2 parser или bundled data. |
| UCUM | [License v1.1](https://ucum.org/license), июнь 2024: бесплатное commercial interoperability при соблюдении собственных условий, без модификации самого стандарта. | Ограниченный subset единиц реализуется quantities; standards.py не заявляет полный UCUM importer. |
| LOINC | [LOINC license](https://loinc.org/license): бесплатное commercial/noncommercial использование с ограничениями на изменение содержания и условиями attribution/version. | Перспективен для лабораторных наблюдений/методов; таблица LOINC не включена и import не реализован. RELMA Community Mappings отдельно ограничены. |
| ISO 4217/3166/639 | [ISO](https://www.iso.org/iso-4217-currency-codes.html) разрешает бесплатное использование кодов. [SIX](https://www.six-group.com/en/products-services/financial-information/market-reference-data/data-standards.html) предоставляет актуальные/исторические списки валют. | Код валюты, территории, языка и временная применимость разделены. Бесплатное использование кодов не означает право распространять тексты стандартов ISO. |
| CDISC Controlled Terminology | [NCI CDISC](https://www.cancer.gov/about-nci/organization/cbiit/data-standards/cdisc): Controlled Terminology доступна бесплатно через EVS и NCIt, версии датированы. | Полезна для protocol, populations и endpoints. Условия CT не распространяются автоматически на все продукты CDISC и сторонние шкалы. |

Для restricted import требуется структура вида:

    entitlements = {
        "meddra": {
            "allowed": True,
            "scope": "local_import",
            "source_id": source["id"],
            "version": source["version"],
            "evidence": "reference-to-organization-license-record",
        }
    }

Флаг verified в source, пустое подтверждение или разрешение на другую версию не обходят этот шлюз. Записанное attestation не разрешает экспорт словаря третьим лицам и не устанавливает факт существования действующей лицензии. Ответственный за реальные restricted данные должен отдельно подтвердить область использования и срок прав; автоматического обращения к поставщику или платного подключения здесь нет.

## Научно значимые различия

[Документация ChEMBL](https://chembl.gitbook.io/chembl-interface-documentation/frequently-asked-questions/drug-and-compound-questions) описывает molecule families и virtual parents. Соль, гидрат или изотопная форма могут быть связаны общим parent, у которого нет собственной записи измеренной активности. Поэтому отношения между формами пригодны для поиска и сопоставления, но не дают права автоматически переносить клинический результат на любой продукт.

[RxNorm TTY](https://www.nlm.nih.gov/research/umls/rxnorm/docs/appendix5.html) различает ingredient, precise ingredient, multiple ingredients, clinical drug, branded drug и brand family. Эта структура прямо использована в mapping kind/granularity. Состав комбинации не выводится из совпадения части строки. Строка бренда не дополняется угаданной дозировкой или формой.

[NLM Concept structure](https://www.nlm.nih.gov/mesh/concept_structure.html) и [Entry terms](https://www.nlm.nih.gov/mesh/intro_entry.html) указывают, что внутри одного Descriptor возможны разные, в том числе narrower, Concepts. Строгая синонимия действует внутри Concept. В XML RelationName относится к Concept2 относительно Concept1; для NRW реализована связь Concept2 narrower_than Concept1. Ориентация сверена с [XML Data Elements](https://www.nlm.nih.gov/mesh/xml_data_elements.html) и покрыта отдельным тестом.

[MONDO FAQ](https://mondo.monarchinitiative.org/pages/faq/) различает MONDO:equivalentTo и более слабое skos:exactMatch. Адаптер сохраняет исходные предикаты и не вычисляет транзитивное замыкание идентичности. Модель mapping provenance согласуется с подходом [SSSOM](https://mapping-commons.github.io/sssom/dev/): relation, justification, authorship, confidence и лицензия конкретного mapping set представляют разные данные.

[HGNC symbol report](https://www.genenames.org/help/symbol-report/index.html) объясняет устойчивость HGNC ID при переименованиях. [HGNC FAQ](https://hgnc.genenames.org/help/faq/) предупреждает, что aliases могут относиться к семейству генов. [UniProt accession documentation](https://www.uniprot.org/help/accession_numbers) описывает split/merge и неоднозначность вторичных accessions после разделения. [Isoform documentation](https://www.uniprot.org/help/alternative_products) требует различать индивидуальные isoform identifiers.

Для более точной нормализации вариантов перспективен [GA4GH VRS](https://vrs.ga4gh.org/en/2.0/conventions/normalization.html), но необходимы reference sequence, координаты и соответствующая версия normalization algorithm. Генерировать якобы валидный VRS computed ID из одной неполной текстовой метки этот модуль не пытается.

[UCUM](https://ucum.org/ucum) задаёт mean Julian year и mean Julian month. Это не произвольный календарный интервал. [WHO DDD](https://www.who.int/tools/atc-ddd-toolkit/about-ddd) определяет DDD как статистическую единицу и прямо отделяет её от prescribed daily dose; для многих лекарственных групп, в том числе antineoplastic agents, DDD не устанавливаются. Доза, масса активного основания/соли, число клеток, время наблюдения и цена курса требуют отдельного контекста и не восстанавливаются общим словарным соответствием.

## Проверка и воспроизведение

Тестовый модуль test_biomedical_standards.py проверяет сохранение байтов и неизвестных полей, несовпадение хешей, повторяемость, конфликтующие нативные ID, частично повреждённые записи, различие parent/salt, CID/SID, RxNorm TTY, gene/protein/isoform, scopes ontology synonyms, MeSH concept boundaries, направление NRW, entitlement gates, обработку XML без сети и недопустимые источники.

В изолированном окружении выполнено **39 тестов**, результат **OK**, наблюдавшаяся продолжительность последнего прогона **0.084 с**. Это функциональные регрессии адаптеров на синтетических образцах, а не оценка полноты внешних словарей и не независимая клиническая валидация. Количественные precision/recall сервиса entity resolution должны сообщаться отдельно на описанном корпусе.

Первый прогон выявил ошибку сериализации malformed TSV diagnostic: csv.DictReader создавал ключ None для лишних колонок. Исправление сохраняет обычные поля и extra columns под явными строковыми ключами, а полный TSV остаётся в raw_import. Тест воспроизводит эту границу.

В рабочем каталоге stage:

    ../runtime/venv/bin/python -m unittest -v test_biomedical_standards

Для общего прогона root должен сохранить stdout/stderr в собственном qa-каталоге. Сам модуль тестов не пишет рабочую БД, не выполняет HTTP-запросы и не создаёт платных подключений.

## Ограничения текущего выпуска

Протестирована поддержка описанных payload shapes. Потоковый импорт многогигабайтных полных онтологий не реализован: хранение полного raw payload требует памяти, а большие snapshots следует разбивать на воспроизводимые части с отдельными хешами. Не заявлены OWL reasoning, химическая стандартизация RDKit, обработка PubChem PC_Substances dump, RXNREL, NCI FLAT/OWL conversion, MedDRA native files, SNOMED RF2 или LOINC tables.

Полнота aliases намеренно ограничена проверяемой семантикой источника. ChEMBL/PubChem names, gene-family aliases и ontology xrefs остаются кандидатами, если их недостаточно для строгой идентичности. Это может снижать число автоматических подтверждений; исходные варианты сохранены для поиска и явного review. Source metadata и hashes обеспечивают воспроизводимость представления, но не заменяют научное доказательство соответствия или проверку достоверности внешнего источника.

Namespace validation здесь главным образом синтаксическая; актуальное существование кодов, version-aware replacements и разрешение реальных неоднозначных mappings требуют соответствующих локальных снимков и отдельного процесса проверки. Для SNP/structural variants, новых поколений CAR-T, изменённого manufacturing process и биомаркеров с assay-specific cutoff необходимы дополнительные признаки общего контракта. Одного target name либо ontology label недостаточно.

Документация и адаптеры подготовлены в изолированной ветке. Публикация на рабочем сайте и изменения production-служб не выполнялись.
