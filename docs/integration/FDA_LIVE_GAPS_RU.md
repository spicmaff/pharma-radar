# Исправления реального FDA пути после кандидата 6831a15

Основание — две реальные публичные Pro 7 development attempts кандидата 6831a152632c0cae2e7500957879e4d907a6ea50, task-only без gold/control. Запрос FDA был допущен, но не дал карточек. Сохранённые первичные документы позволили воспроизвести ошибки parser/семантического словаря/continuation. Исторический sealed capture не изменён и не переименован в успешный.

## Что изменено

Парсер продуктовой FDA страницы принимает явные формы STN с числом, BL или BLA. Разные STN в одной странице вызывают hold. Это исправляет реальную структуру `STN: BL 125643`; название и номер по-прежнему проверяются через точный join каталога, Purple Book, продуктовой страницы и исходного письма BLA /0.

В управляемый словарь добавлены два буквальных описания CAR-T: `CAR-positive viable T cells` и `human autologous T cells transduced with a retroviral vector containing a chimeric antigen receptor`. Второе прямо описывает конструкцию CAR в T-клетках; принадлежность не выводится из сочетания gene и CD19. Обе фразы универсальны, не содержат названия продукта или номера заявки. Негативные проверки CAR-negative и генетически модифицированных T-клеток без явной CAR-конструкции не допускают запись.

Некоторые первоначальные SBRA содержат BLA без суффикса /0. Такой SBRA может подтверждать свойства продукта только при наличии независимо проверенного первоначального письма BLA /0, совпадении точного BLA, отдельного Proper Name и даты SBRA с датой первоначального одобрения. Header должен явно обозначать Summary Basis for Regulatory Action; supplement, ненулевая версия, будущая дата, другое название/номер и отсутствующее исходное письмо блокируются. В proof сохраняется `original_review_binding` со ссылками/буквальными диапазонами обоих документов и `approval_action_inferred_from_review=false`. `verify_saved_proof` заново восстанавливает pairing по сохранённым байтам и отклоняет подменённую метадату. Самому SBRA не приписывается отсутствующий текст /0. Старый явный /0 путь остаётся поддержанным.

При документальной ошибке FDA adapter сохраняет `regulatory_document_hold`: текущую каталожную идентичность, ошибку и индексное происхождение без даты одобрения, действия, клинических claims или факта отрицательного соответствия. Это отдельный контекстный record, который сохраняется в retrieval output; ordinary admission явно перечисляет hold и не ставит его в очередь досье. Курсор продвигается к следующему продукту. Глобальные request/time budgets не классифицируются как ошибка продукта: pending offset сохраняется, а при отсутствии прогресса ошибка передаётся наружу вместо повторяющегося пустого cursor. Отмена немедленно прерывает работу.

Число обработанных строк каталога не означает, что исходные одобрения каждой строки проверены. Схема Page продолжает точно считать records + exclusions: неизвестный документ является сохранённым контекстом, а не научным исключением. Имена, даты, показания и свойства не берутся из benchmark reference answers.

## Первичные документы и replay

KYMRIAH: исходное письмо https://www.fda.gov/media/106989/download?attachment , SHA256 `2de46941c8c074a64343e363d81e48363c518e600d69da77577d7412a07eeb7a`, собственный product passage на PDF page 1, extracted text [1614:1924]. Дополнительная сеть для этого продукта не потребовалась.

YESCARTA: из ранее сохранённой FDA страницы автоматически выбраны ссылки исходного письма и SBRA, соответствующие приоритетной дате официального индекса. Разрешены только эти ссылки, без нового общего поиска. Получены два HTTP 200: письмо https://www.fda.gov/media/108458/download?attachment (84 366 bytes; SHA256 `e836855a4b2705e1aa37722e388966f340b4ad03595b8c4c7c1505f385c27996`) и SBRA https://www.fda.gov/media/108788/download?attachment (291 746 bytes; SHA256 `0088343973dd58bbb935fa790886296078d4b18327818230635ce5c1c0e30b94`). Собственная T-cell/CAR формулировка SBRA находится на PDF page 4, extracted text [320:592]; header pairing — page 1.

`qa/fda-live-gap-replay-r3/receipt.json` подтверждает действительные вызовы compiler/retrieval engine/FDA adapter, реконструкции raw proof, ordinary admission и queue conversion, нормализации, candidate scope и projection. Получены 2 допущенных события, 2 группы нормализации, 2 группы после candidate gate и 2 projected records. В этом replay новых HTTP/model calls — 0; исходный пользовательский вопрос и as_of сохранены. Реальные дополнительные загрузки были только в r2: две указанные выше исходные PDF. R1 сохранился как ошибка внешнего replay helper (отсутствующий metrics до новых загрузок); r2 дал один допущенный продукт и выявил узкую проблему SBRA, r3 закрыл её без новой сети.

Наблюдаемые подтверждённые записи: tisagenlecleucel / KYMRIAH / BLA 125646 / original approval 2017-08-30 и axicabtagene ciloleucel / YESCARTA / BLA 125643 / original approval 2017-10-18. Это Proper Name FDA; независимое подтверждение WHO INN не заявлено. Первоначальные показания, даты, исходные trial links и все quote/hash/locator сохранены в admitted/projection JSON. Письмо и SBRA не превращаются в клинические эффекты.

Охват честно ограничен: текущий FDA OTP каталог содержит 55 строк; в replay обработано 50, из которых 2 первичных события допущены и 48 сохранены как document holds, 5 строк остаются за page budget. Большинство документов не загружались в этом ограниченном follow-up. Нет заявления о полном мировом recall, исторической полноте текущего каталога или полном восстановлении всех FDA событий. Withdrawn/absent historical products и source availability остаются отдельными ограничениями.

## Проверки и воспроизводимость

`qa/fda-live-fix-tests-r3.json` и log: 36/36 PASS, 0 failures/errors/skips; сеть и модели не использовались. Проверяются STN формы/конфликты, сохранение hold и продвижение через несколько страниц без повторной обработки, отдельный бюджетный stop/resume, отмена, запрет превращения hold в event, буквальная CAR-полярность, co-dated SBRA pairing и отрицательные варианты, подмена pairing после reseal, прежние raw-byte/дата/индикация/свойства/идентичность отрицательные проверки.

В r2 test run обнаружен и исправлен настоящий negative-control дефект: общий поиск имени в header мог находить правильное имя в соседнем тексте при ошибочном поле Proper Name. Теперь явное поле должно совпадать, а для co-dated pairing оно обязательно. Raw failed log оставлен.

Тесты и replay запускаются внешними `runtime/fda-live-fix-6831/run_tests.py` и `replay_public_fda.py`; исходники overlay созданы из immutable `git show 6831a15`, без symlink targets и без изменений sealed stage. Последний replay использует `--offline --cache-from <cycle>/qa/fda-live-gap-replay-r2/data/integrated-research/http-cache`; новый output обязателен. Полный patch/manifest содержит только изменённые production files, regression tests и этот документ. Никакого изменения frozen Pro 7 protocol/scorer/gold.

## Проверка различия CAR-T и CAR-NK перед freeze

Независимый review обнаружил слишком широкий upstream source_properties: общий термин chimeric antigen receptor давал verified car_t до строгого downstream gate. Версия парсера 1.2 требует буквальной связи CAR с собственными T cells; общий CAR, CAR-NK/NK, CAR-negative и отрицания не получают это свойство. Для неизвестной формы сохраняется необходимость дополнительного original review/hold. Прямые положительные формулировки двух исходных продуктов сохранены. Отрицательные тесты проверяют и свойства, и необходимость review, и отсутствие обычного допуска; прежние r3 артефакты не переписаны.

Проверка v2: qa/fda-live-fix-tests-r4.json — 37/37 PASS, network=0/model=0. Повторный replay только сохранённых оригиналов qa/fda-live-gap-replay-r4/receipt.json — 2 admitted events, 2 candidate groups, 2 projected records, 48 документальных holds и 5 pending из 55 строк каталога. Новых HTTP/model вызовов нет. Парсер1.2 меняет content proof hashes, поэтому r3 сохранён отдельно; оригинальные byte SHA неизменны. Положительные доказательства: Yescarta proof c24288570435881f894e38ffe6f8e22427220ee61f32a778594842ed4a094411; Kymriah proof f31e3936ccb56c5722a07c4f5d792c4596a46beef30eced93d5ee3702d90fafa.
