# Научные основания независимого benchmark PHARMA RADAR

Проверка публичных первоисточников: 2026-12-04. Это методологический обзор и проект протокола, а не клиническая рекомендация и не результат испытания PHARMA RADAR. Фактические утверждения ниже относятся к указанным работам; предлагаемые инженерные решения являются адаптацией к задаче фармацевтического исследования.

## Источники и применимость

**L01. Collins GS et al. TRIPOD+AI statement: updated guidance for reporting clinical prediction models that use regression or machine learning methods.** BMJ 2024;385:e078378, 16 апреля 2024. DOI: [10.1136/bmj-2023-078378](https://doi.org/10.1136/bmj-2023-078378). [Полный текст](https://www.bmj.com/content/385/bmj-2023-078378). Руководство требует прозрачного описания данных, модели, способов оценки, неопределённости и открытых материалов. Для PHARMA RADAR применимо к вероятностям успеха и модельным прогнозам. Авторы прямо ограничивают основную область негенеративными моделями; соблюдение отчётности само по себе не доказывает качество или клиническую полезность.

**L02. Moons KGM et al. PROBAST+AI: an updated quality, risk of bias, and applicability assessment tool for prediction models using regression or artificial intelligence methods.** BMJ 2025;388:e082505, 24 марта 2025. DOI: [10.1136/bmj-2024-082505](https://doi.org/10.1136/bmj-2024-082505). [Полный текст](https://www.bmj.com/content/388/bmj-2024-082505). Разделяет оценку разработки и оценку характеристик модели; четыре домена охватывают участников/источники, предикторы, исход и анализ. Применение: заранее зафиксировать cohort, момент доступности признаков, horizon и обработку незрелых исходов; отдельно оценивать переносимость в российский контекст. Не заменяет оценку качества свободного текста.

**L03. Gallifant J et al. The TRIPOD-LLM reporting guideline for studies using large language models.** Nature Medicine 31, 60–69 (2025), 8 января 2025. DOI: [10.1038/s41591-024-03425-5](https://doi.org/10.1038/s41591-024-03425-5). [Статья](https://www.nature.com/articles/s41591-024-03425-5); [PubMed](https://pubmed.ncbi.nlm.nih.gov/39779929/). Содержит 19 основных пунктов, учитывает задачи LLM, prompts, вариативность ответов и человеческий надзор. Применение: фиксировать модель/версию, режим доступа, шаблон запроса, доступные инструменты, параметры и повторения. Авторы подчёркивают, что это руководство по отчётности, а не инструмент оценки качества или предписание методики.

**L04. Vasey B et al. Reporting guideline for the early-stage clinical evaluation of decision support systems driven by artificial intelligence: DECIDE-AI.** Nature Medicine 28, 924–933 (2022), 18 мая 2022. DOI: [10.1038/s41591-022-01772-9](https://doi.org/10.1038/s41591-022-01772-9). [PubMed](https://pubmed.ncbi.nlm.nih.gov/35585198/). Охватывает раннюю клиническую оценку, реальные рабочие условия, безопасность и человеческие факторы. Применение по аналогии: журнал исправлений аналитика, различение автономного и assisted режима, описание пользователя и точек эскалации. Офлайн benchmark исследовательского инструмента не является клиническим испытанием DECIDE-AI и не доказывает пользу пациентам.

**L05. Liu X et al. Reporting guidelines for clinical trial reports for interventions involving artificial intelligence: the CONSORT-AI extension.** Nature Medicine 26, 1364–1374 (2020), 9 сентября 2020. DOI: [10.1038/s41591-020-1034-x](https://doi.org/10.1038/s41591-020-1034-x). [Статья](https://www.nature.com/articles/s41591-020-1034-x). Применим принцип полного отчёта о версии вмешательства, входных данных, человеческом взаимодействии и ошибках. Ограничение: испытание аналитических ответов не даёт права утверждать соответствие рандомизированному клиническому исследованию.

**L06. Cruz Rivera S et al. Guidelines for clinical trial protocols for interventions involving artificial intelligence: the SPIRIT-AI extension.** Nature Medicine 26, 1351–1363 (2020), 9 сентября 2020. DOI: [10.1038/s41591-020-1037-7](https://doi.org/10.1038/s41591-020-1037-7). [Статья](https://www.nature.com/articles/s41591-020-1037-7). Обосновывает предварительное описание AI-компонента и планируемого анализа. Для benchmark заимствуем фиксацию задач, исходов, правил исключения, лимитов и методов сравнения до открытия результатов. Это методологическая адаптация, а не заявка на клиническую сертификацию.

**L07. Es S, James J, Espinosa Anke L, Schockaert S. RAGAs: Automated Evaluation of Retrieval Augmented Generation.** EACL 2024 System Demonstrations, 150–158, март 2024. DOI: [10.18653/v1/2024.eacl-demo.16](https://doi.org/10.18653/v1/2024.eacl-demo.16). [Статья](https://aclanthology.org/2024.eacl-demo.16/); [открытая реализация](https://github.com/explodinggradients/ragas). Разделяет релевантность контекста, релевантность ответа и верность источнику; последняя проверяется на уровне атомарных утверждений. Применение: независимые retrieval и synthesis метрики. Ограничение: LLM-оценки являются прокси; верность предоставленному контексту не доказывает полноту поиска, истинность самого источника или клиническую корректность. Для эталона нужны проверенные источники и экспертное adjudication.

**L08. Gao T, Yen H, Yu J, Chen D. Enabling Large Language Models to Generate Text with Citations.** EMNLP 2023, 6465–6488, декабрь 2023. DOI: [10.18653/v1/2023.emnlp-main.398](https://doi.org/10.18653/v1/2023.emnlp-main.398). [Статья](https://aclanthology.org/2023.emnlp-main.398/); [ALCE code/data](https://github.com/princeton-nlp/ALCE). ALCE оценивает end-to-end поиск и генерацию ответов, включая качество цитат. Применение: отдельно считать корректность поддержки утверждения, полноту цитирования и корректность самого ответа. Наличие URL не означает, что источник подтверждает endpoint, числовое значение, population или causal claim. Метрики общего текста требуют адаптации к клиническим определениям.

**L09. Liu X et al. AgentBench: Evaluating LLMs as Agents.** ICLR 2024. [Официальная публикация](https://proceedings.iclr.cc/paper_files/paper/2024/hash/e9df36b21ff4ee211a8b71ee8b7e9f57-Abstract-Conference.html); [arXiv:2308.03688](https://arxiv.org/abs/2308.03688); [code](https://github.com/THUDM/AgentBench). Оценивает рассуждение и решения в интерактивных средах. Применение: сохранять полный execution trace, ошибки инструментов, незавершённые попытки и success under budget. Общие агентные среды не являются валидированным фармацевтическим benchmark.

**L10. Siegel ZS et al. CORE-Bench: Fostering the Credibility of Published Research Through a Computational Reproducibility Agent Benchmark.** Transactions on Machine Learning Research, январь 2025; ранний препринт 17 сентября 2024. [Рецензируемая версия](https://openreview.net/forum?id=BsMMc4MEGS); [PDF](https://openreview.net/pdf/b1a119d5a1f69cf6a092fea074df24e2c203679f.pdf); [arXiv:2409.11363](https://arxiv.org/abs/2409.11363); [проект](https://crab.cs.princeton.edu/core-website/). Требует фактически воспроизвести вычисления и ответить по полученным артефактам; поддерживает изолированные среды. Применение: пересчёт таблиц, эффектов и чувствительности как задачи с проверяемыми артефактами. Разные версии статьи/сайта содержат разные экспериментальные числа; их нельзя смешивать. Здесь числа производительности CORE не используются.

**L11. Kapoor S et al. AI Agents That Matter.** Препринт 1 июля 2024, arXiv:2407.01502; последующая публикация TMLR 2025. [Идентифицированная версия v1](https://arxiv.org/abs/2407.01502v1); DOI: [10.48550/arXiv.2407.01502](https://doi.org/10.48550/arXiv.2407.01502); [проект авторов](https://agents.cs.princeton.edu/). Разбирает недостаточный учёт стоимости, слабые holdout и невоспроизводимые сравнения агентов. Применение: совместно публиковать качество и стоимость, зафиксировать виды holdout и разделять task/domain generalization. Нельзя объяснять выигрыш архитектуры, если ей разрешены больший бюджет или иной доступ к источникам.

**L12. Zheng L et al. Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena.** NeurIPS 2023 Datasets and Benchmarks; arXiv v1 9 июня 2023, v4 24 декабря 2023. DOI: [10.48550/arXiv.2306.05685](https://doi.org/10.48550/arXiv.2306.05685). [Статья](https://arxiv.org/abs/2306.05685). Описывает position, verbosity и self-enhancement biases LLM-судей. Применение: blinded side-by-side, перестановка порядка, отдельная проверка чисел и источников; клинические/коммерческие суждения — независимые эксперты с разрешением разногласий. Согласие с общими человеческими предпочтениями не устанавливает клиническую валидность.

**L13. Vickers AJ, Elkin EB. Decision curve analysis: a novel method for evaluating prediction models.** Medical Decision Making 26(6), 565–574, ноябрь–декабрь 2006. DOI: [10.1177/0272989X06295361](https://doi.org/10.1177/0272989X06295361). [Полный текст](https://pmc.ncbi.nlm.nih.gov/articles/PMC2577036/). Сопоставляет решения с относительной ценой false positive и false negative через threshold probability. Применение: показывать полезность в диапазоне заранее заданных порогов против act-all/act-none. Для инвестирования нужны отдельно обоснованные денежные utilities, ограничения бюджета и временные горизонты; clinical net benefit не равен rNPV и не доказывает бизнес-эффект.

**L14. Van Calster B et al. Calibration: the Achilles heel of predictive analytics.** BMC Medicine 17, 230, 16 декабря 2019. DOI: [10.1186/s12916-019-1466-7](https://doi.org/10.1186/s12916-019-1466-7). [PubMed](https://pubmed.ncbi.nlm.nih.gov/31842878/); [полный текст](https://pmc.ncbi.nlm.nih.gov/articles/PMC6912996/). Обосновывает отдельную оценку calibration и предостерегает против сложных моделей при недостаточном числе наблюдений. Применение: Brier/log loss, распределение вероятностей, calibration plot при достаточном размере независимой выборки. Малый исторический набор демонстрирует метод, но не подтверждает калибровку прогнозов.

**L15. Kapoor S, Narayanan A. Leakage and the reproducibility crisis in machine-learning-based science.** Patterns 4(9), 100804, 8 сентября 2023. DOI: [10.1016/j.patter.2023.100804](https://doi.org/10.1016/j.patter.2023.100804). [Статья](https://www.sciencedirect.com/science/article/pii/S2666389923001599). Систематизирует утечки между разработкой, данными и оценкой и предлагает model info sheets. Применение: entity-group split, versioned data lineage, preprocessing только на development и отдельный закрытый score. Отсутствие future-dated документа не исключает знаний будущего в параметрах современной LLM.

**L16. Rethlefsen ML et al. PRISMA-S: an extension to the PRISMA Statement for Reporting Literature Searches in Systematic Reviews.** Systematic Reviews 10, 39, 26 января 2021. DOI: [10.1186/s13643-020-01542-z](https://doi.org/10.1186/s13643-020-01542-z). [PubMed](https://pubmed.ncbi.nlm.nih.gov/33499930/); [полный текст](https://pmc.ncbi.nlm.nih.gov/articles/PMC7839230/). Даёт 16 пунктов отчётности поисковой стратегии. Применение: базы и платформы, точные запросы, даты и лимиты, дедупликация, snowballing и число результатов на каждом шаге. Полная отчётность поиска сама по себе не доказывает, что найдены все существующие исследования.

## Предлагаемый протокол

### Единица оценки и независимость эталона

Единица — исследовательское задание с датой среза, популяцией, показанием и заранее заданным решением, а не произвольный ответ из записей. Gold хранит candidate → intervention → study → report → claim, поскольку одна молекула может иметь несколько показаний, одна программа — разные клеточные продукты, а одно испытание — несколько публикаций. Нельзя считать каждый report отдельным trial или объединять все CAR-T одного target в одну сущность.

Эталон создаётся до системных прогонов по независимому поиску. Два предметных рецензента вслепую размечают исследования, ключевые claims и ошибки; третий разрешает разногласия. Пока рецензенты не работали, статус должен быть `curated_reference_pending_independent_review`, а не `expert_validated`. Присутствие задачи и gold в разных JSON-файлах не создаёт независимости и не обеспечивает закрытость.

Development split доступен разработчикам. Holdout задаётся по molecular/program family и indication; варианты aliases и связанные исследования не распределяются случайно между частями. Gold и scoring assets не должны попадать в prompt, retrieval index, runner filesystem или доступные агенту процессы. Доступ обеспечивает независимый оператор либо отдельный account/container с фактически ограниченными mounts. SHA-256 и read-only флаг фиксируют целостность, но сами по себе не являются контролем доступа. Закрытый набор не используется для подбора критериев; после раскрытия переводится в архив, а следующая оценка получает новый закрытый набор.

### Временной срез

Для документа фиксируются `published_at`, `first_public_at`, `retrieved_at`, версия, URI и hash. Текст текущей registry entry, которую обновили после cutoff, не является историческим snapshot, даже если дата начала исследования старая. Текст post-cutoff обзора нельзя сделать историческим вырезанием дат. Запрещены post-cutoff патентные/регуляторные статусы и merged records, содержащие будущие исходы. Исход для scoring хранится отдельно от признаков.

Даже честный исторический корпус не исключает parametric hindsight: современный ChatGPT мог выучить известный успех/провал. Корректная маркировка — `retrospective_temporal_slice, parametric_leakage_not_excluded`. Названия можно заменить стабильными псевдонимами и убрать прямые маркеры, но это только sensitivity analysis: уникальные дизайны и числа могут раскрыть препарат. Полноценная проверка прогнозирования требует модели, обученной до cutoff, либо зарегистрированных prospective predictions до наступления исхода. Незрелые исходы не кодируются как провалы.

### Сопоставимость систем

Основная пара получает один task prompt, corpus snapshot, дату, одинаковое право искать внутри корпуса/в открытом web, время, максимальное число доступных источников и требования к ответу. Режимы corpus-only и open-web анализируются раздельно. Обычный ChatGPT — наблюдаемый реальный запуск с зафиксированной версией/интерфейсом и transcripts; имитация его ответа локальным правилом не является таким запуском. Если ChatGPT не запускался, строка сравнения имеет `not_run`, а не ноль качества.

Нужно разделить user-facing system comparison и controlled ablation: первый сравнивает доступные продукты при равных условиях доступа и времени, второй — одинаковую LLM с/без orchestration. Вывод об архитектуре возможен только из второго при контроле модели и ресурсов. Полезны простые baselines: точное совпадение aliases, BM25/TF-IDF retrieval, abstain/unknown, постоянная вероятность, опубликованная pre-cutoff phase/indication base rate и простая regularized logistic regression с обучением только на development. Не подбирать base rate по исходам holdout.

### Метрики

| Измерение | Основной измеритель | Защита от ложного улучшения |
|---|---|---|
| Обнаружение | Recall релевантных candidates и unique trials при заданном бюджете; precision | Gold является adjudicated reference set, а не «всем миром»; отдельно new relevant discoveries после blind adjudication |
| Сложные доказательства | Recall обязательных claims, обнаружение negative/conflicting evidence | Источник, population, comparator, endpoint, временной срез обязательны; пресс-релиз и RCT имеют разный уровень доказательности |
| Идентификация | Exact canonical ID accuracy и precision/recall entity links | Предусмотреть aliases, salts, комбинации, biosimilars, клеточный состав и разные показания |
| Числа | Unit-aware correctness с заранее заданной абсолютной/относительной погрешностью | Неверный знаменатель, endpoint, timepoint или единица — ошибка, даже при совпадении цифр; unknown не превращать в 0 |
| Клиническая корректность | Критические ошибки на задачу и blinded rubric | OS/PFS/ORR, ITT/per-protocol, noninferiority/superiority, causal/associational не взаимозаменяемы |
| Досье | Supported coverage обязательных полей | Пустая секция и неподтверждённое заполнение не дают баллов; legitimately unavailable с поисковым следом оценивается отдельно |
| Прослеживаемость | Claim-support precision и citation coverage; source lineage completeness | Валидный URL без подтверждающего passage не считается доказательством; citation date и version проверяются |
| Решение | Ex ante consistency, explicit utilities, budget feasibility, scenario regret | Реальное решение компании не нормативный gold; success approval не равен ROI; отдельный human review |
| Прогноз | Brier/log loss, coverage, probability sensitivity; calibration при достаточном N | Предзаданный endpoint и horizon, цензура, baseline; не сводить неоднородные исходы к blanket drug success |
| Устойчивость | Повторения, paraphrase/alias tests, missing-source и scenario perturbations | Стабильная ошибка не награждается; ожидаемые направления изменения задаются заранее |
| Ресурсы | Wall/CPU/GPU time, peak RSS, обращения к источникам, tokens и фактические расходы при наличии | Неизвестный token count или стоимость — null с причиной, а не 0; отдельно cold/warm cache |
| Воспроизводимость | Hashes corpus/tasks/code/env, replay success, artifacts | Совпадение scorer на fixture не доказывает воспроизводимость исследования внешнего web |

Один усреднённый балл не должен скрывать критические клинические ошибки. Практичнее профиль метрик с заранее установленным допуском и отдельной safety gate. При агрегировании публикуются task-macro и denominators; интервалы и сравнения строятся с resampling на уровне независимой program family, не отдельных claims. При малом N результат описательный; мощность и generalization не предполагаются. Все неудачные попытки и timeouts входят в denominator. Экспертные оценки отделены от детерминированных unit tests и не заменяются self-score системы.

### Экспериментальные проверки инструментария

До исследования качества систем необходимы mutation tests scorer: верный ответ, неизвестное значение, неподдержанный claim, duplicate ID, несовместимая единица, NaN/Infinity, malformed probability, future source, alias collision, wrong population, повтор документа, отсутствующий transcript и попытка доступа к gold. Они являются синтетическими проверками инструментария и не считаются результатом PHARMA RADAR. Детерминированные baselines должны воспроизводиться из manifest без сетевых обращений. Экспертные и end-to-end прогоны могут оставаться `not_run` до получения реальных артефактов.

## Web references для родительского агента

Для пользовательских web-citations родитель должен сам открыть соответствующий URL/ref перед цитированием.

| ID | Проверенный ref |
|---|---|
| L01 | turn336811780search1 |
| L02 | turn336811780search3 |
| L03 | turn610911524search0 |
| L04 | turn336811780search4 |
| L05 | turn336811780search5 |
| L06 | turn336811780search6 |
| L07 | turn357106612search0; turn504756004view3 |
| L08 | turn357106612search1 |
| L09 | turn357106612search2 |
| L10 | turn505854015search6 |
| L11 | turn505854015search0; turn505854015search1 |
| L12 | turn505854015search3 |
| L13 | turn610911524search2; turn504756004view2 |
| L14 | turn610911524search3 |
| L15 | turn610911524search4 |
| L16 | turn505854015search4 |
