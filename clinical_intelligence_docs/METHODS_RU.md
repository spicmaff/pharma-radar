# Клиническая статистика и научные методы PHARMA RADAR

Дата исследования источников: 4 декабря 2026 года. Реализация: clinical_statistics.py, schema clinical-statistics/1. Это вычислительное ядро с явными условиями применимости. Проверка provenance, привязки препарата к группе и передачи результата в досье выполняется отдельным контрактом clinical_intelligence. Все перечисленные ниже вычисления сохраняют исходную шкалу и направление контраста; числовых баллов для неизвестных данных нет.

## Что реально реализовано

| Задача | Публичная функция | Вычисление | Условие/ограничение |
|---|---|---|---|
| ORR, CR, частота AE в одной группе | binary_single | Доля, Wilson CI, точный Clopper–Pearson; при явном prior — beta posterior | Точные числитель и знаменатель, один определённый endpoint и analysis set; это не эффект против контроля |
| Сравнение бинарных исходов | binary_comparison | Обе доли, Newcombe–Wilson RD, RR, OR; RRR для вредного события | Независимые группы, общий endpoint, популяция и estimand; при разных окнах только явный descriptive mode |
| NNT/NNH | binary_comparison | Инверсия абсолютной пользы, корректное множество CI через бесконечность | Одно RCT, фиксированный горизонт, полный follow-up; для безопасности нужны сопоставимая экспозиция либо календарный treatment-policy estimand |
| Опубликованные HR/RR/OR | published_ratio | Сохранение числа и CI, log(effect); восстановление SE при известном log-Wald CI | SE не выводится из произвольного асимметричного интервала; HR из отношения медиан не вычисляется |
| Опубликованные KM landmarks | landmark_comparison | Разность S(t), point NNT; CI при независимых предоставленных SE | Один горизонт и один estimand; без SE нет выдуманного CI и нет преобразования S(t) в events/n |
| Pairwise synthesis | meta_analysis | Fixed inverse variance; REML, modified HKSJ, Q, I², Q-profile tau² CI, approximate PI | ≥2 независимых исследований одного estimand/направления; повторные trial IDs и общие группы запрещены |
| Bayesian hierarchy | bayesian_meta_analysis | Normal-normal hierarchical model, явные normal mu / half-normal tau priors, интеграция tau uncertainty | Не likelihood для sparse binary counts; нет generic probability of trial success |
| Время до события | survival | KM, Greenwood log-log pointwise CI, медиана, reverse KM follow-up, RMST и functional variance | Нужны индивидуальные times/events, правое независимое цензурирование, единый time zero; только наблюдаемая область |
| Competing risks | competing_risks | Aalen–Johansen CIF; опциональный seeded subject bootstrap | Все причины событий известны; competing event не становится обычным censoring |
| Network meta-analysis | network_meta_analysis | Common-effect consistency WLS, independent two-arm contrasts | Связная сеть ≥3 лечений, содержательный transitivity review; multiarm, random-effects NMA и rankings не реализованы |

Основные операции с бинарными исходами, KM/RMST и point CIF не требуют внешних Python библиотек. Для exact binomial/Bayesian inference, REML/HKSJ/Q-profile и NMA используются SciPy и NumPy. При отсутствии зависимости вычисление явно отказывается от недоступного метода; Wilson/RD/RR/OR сохраняют тот же результат. Версии для этой проверки закреплены в requirements-clinical.txt: NumPy 2.5.5, SciPy 1.18.1. Они установлены только в отдельное окружение этой ветки.

## Бинарные исходы, безопасность и абсолютная польза

Первой группе соответствует лечение, второй — контроль. RD = p_treatment − p_control; RR = p_treatment / p_control. OR сравнивает odds, поэтому не интерпретируется как RR при частых исходах. Интервал одной доли — Wilson; интервал разности — Newcombe method 10, сочетающий два независимых Wilson CI. Точный Clopper–Pearson выведен отдельно, что особенно существенно при малых n и нуле событий [M01, M02, M05, M16].

Для log-Wald CI RR и OR используются положительные ячейки таблицы 2×2. Нулевая ячейка не заменяется автоматически на 0.5. В таком случае сохраняется определённая точечная оценка, а неопределённый CI получает status estimate_only/not_estimable. Это намеренный предел нормальной аппроксимации, а не утверждение, что эффект равен нулю. Редкие события требуют exact/likelihood-based анализа и проверки соответствующего estimand.

При event_type=benefit абсолютная польза равна RD; при event_type=harm — минус RD. NNTB/NNTH вычисляются только для защищённого рандомизированного контраста. Если CI абсолютной пользы пересекает ноль, результат — две ветви: возможный вред до бесконечности и возможная польза от бесконечности. В JSON бесконечность выражена upper=null и unbounded=true, а не NaN/Infinity и не конечным вводящим в заблуждение интервалом [M03].

Текстово одинаковые AE windows ещё не гарантируют одинаковую экспозицию. Для NNH дополнительно требуется exposure_comparable=true либо safety_estimand=treatment_policy_fixed_horizon при полном календарном follow-up. Treatment-emergent AE за разную длительность лечения — описательная частота наблюдавшихся событий; её нельзя автоматически считать стандартизованным риском за один срок. Toxicity grade, causality attribution, serious versus severe, analysis population и denominator должны сохраняться в evidence contract. CRS, ICANS, treatment-related mortality и производственный отсев клеточной терапии не являются взаимозаменяемыми исходами.

Однораменный beta posterior задаётся только через явно переданные alpha/beta. Это posterior вероятности конкретного бинарного исхода в заданной модели, а не вероятность регистрации или клинического превосходства. Prior и credible interval отделены от frequentist confidence interval. Ранние ORR и safety signals не превращаются в доказанный OS benefit.

## HR, PFS, OS и DOR

Опубликованные HR, медианы PFS/OS/DOR и S(t) сохраняются как разные виды результата. Медиана не является средним; отношение медиан не равно HR. Число событий при правом цензурировании не задаёт конечный риск в фиксированный срок. DOR обычно определяется среди ответивших, поэтому её denominator и time zero отличаются от ITT PFS/OS; сравнение DOR responders между группами не сохраняет автоматически рандомизацию [M05, M17, M18].

Функция published_ratio по умолчанию не восстанавливает SE: построение опубликованного CI неизвестно. Вариант ci_method=log_wald разрешает SE = (log U − log L)/(2z) с проверкой логарифмической симметрии и допуском на округление. При явной асимметрии число и CI сохраняются, SE остаётся null. Для метаанализа предпочтительны опубликованная SE, точное описание метода CI либо валидированные log-rank summary statistics.

Для опубликованного KM S(t) функция landmark_comparison отдельно рассчитывает разность выживаемости в одном сроке. Без Greenwood SE или совместной ковариации можно показать только point difference/NNT с неизвестным CI. Предоставленные независимые SE позволяют propagated normal CI разности; они не угадываются по размерам рандомизированных групп [M04]. Это также не разрешает перенос landmark между различными population/cutoff/estimand.

## Evidence synthesis, гетерогенность и Bayesian hierarchy

В meta_analysis входным эффектом служит logHR, logRR, logOR, MD или RD, а не смешение разных мер. Требуются явные подтверждения независимости исследований, сопоставимости endpoint, population, estimand, comparison, timeframe и ориентации. Повторные публикации одного trial ID, multiarm контрасты и shared controls отклоняются. Это защита от очевидной псевдорепликации; она не заменяет systematic review, risk-of-bias assessment и поиск неопубликованных результатов [M05, M06].

REML минимизирует restricted negative log likelihood нормальной модели y_i ~ N(mu, s_i² + tau²). При k>2 и tau²>0 основной CI использует modified HKSJ: residual scale не может быть меньше 1. Это явно обозначенный консервативный вариант, описанный в документации metafor; необрезанный HKSJ приведён как diagnostic sensitivity. При двух исследованиях или tau²=0 выведен обычный normal inverse-variance CI с ограничениями. Малое k не позволяет уверенно заключить об отсутствии гетерогенности [M06, M07].

Отдельно сообщаются Q, I² по Q, I² по tau² и типичной within-study variance, Q-profile CI для tau². Prediction interval — приближение с t(k−1) и дисперсией tau² + SE(mu)²; при k<3 он не выдаётся. PI относится к истинному эффекту нового обменного исследования на той же шкале. Ни Q p-value, ни I², ни PI не доказывают переносимость в российскую популяцию и не являются вероятностью успеха препарата. Текущий Cochrane Chapter 10 датирован ноябрём 2026 года; старое правило t(k−2) не зашито в реализацию [M06].

Bayesian NNHM использует явный normal prior для mu и half-normal prior для tau. Условное распределение mu при tau интегрируется аналитически; posterior tau и marginal/predictive intervals получаются адаптивной квадратурой SciPy. Нормирующий интеграл, ошибка квадратуры и остаточный хвост контролируются; при недостаточной точности метод отказывается выдавать результат. Probability(mu<0) описывает заданную ориентацию эффекта, а не успех разработки. В ratio summary exp(E[mu|data]) явно назван exp_posterior_mean_log_effect: это не E[exp(mu)|data] и не автоматически posterior median [M08, M09].

В experiment runner выполнена sensitivity к scale tau prior 0.25/0.5/1.0 на искусственных входах. Это показывает зависимость вывода от предпосылок. Для конкретного препарата prior должен иметь независимое научное основание; generic prior не превращается в клинические данные. NNHM не подменяет binomial likelihood при нулевых/редких исходах и не моделирует publication bias.

## Network meta-analysis: фактический объём и запреты

Реализовано взвешенное решение y = Xd + error с нормальными независимыми двухраменными контрастами, известными SE и common-effect consistency assumption. Graph connectivity и ранг information matrix проверяются вычислительно. Доступны эффекты против reference, все парные контрасты, их covariance и остаточный Q [M10, M11].

Transitivity требует сопоставимости модификаторов эффекта: стадии, линии терапии, biomarker, предшествующего лечения, eligibility, календарного периода и estimand. Один общий препарат контроля не обеспечивает эти условия. В дереве без цикла direct/indirect inconsistency не проверяется; даже в сети с циклом текущий residual Q не является полноценным node-splitting тестом. Boolean metadata — декларации, не доказательства экспертизы [M10].

Multiarm covariance, correlated contrasts, random-effects NMA, design-by-treatment interaction, network meta-regression, SUCRA/P-score и component attribution не заявлены реализованными. Для них нужны расширенный контракт covariance, независимый протокол анализа и отдельная валидация. Сеть не строится автоматически из названий препаратов или контрастов разных нозологий.

## Survival, RMST и competing risks

KM применяется только к независимым observations с общим time zero и неинформативным правым цензурированием. В tied момент события учитываются до цензурирования из общего risk set. Greenwood log-log CI точечный; он не является simultaneous confidence band. При S=0 или S=1 обычный asymptotic CI вырождается, поэтому программа оставляет CI неизвестным, а не доказывает отсутствие неопределённости [M12, M13].

RMST — площадь под KM до явно заданного tau. Дисперсия использует интегральную Greenwood covariance: сумма квадратов оставшейся площади после каждого события, умноженных на d/[Y(Y−d)]. Tau за пределами максимального наблюдавшегося времени отклоняется. Предельная точность в хвосте и выбор tau по данным должны обсуждаться отдельно; функция не утверждает пропорциональность hazards и не подбирает tau ради значимого эффекта [M14].

Aalen–Johansen обновляет CIF каждого типа события через S(t−)·d_j/Y, а общую event-free survival — через все события. Поэтому смерть, мешающая прогрессированию, не маскируется как обычное цензурирование. Причинно-специфический hazard, Fine–Gray subdistribution hazard и CIF — различные estimands. Требуется event_codes_complete=true; без полноценной классификации данных расчёт блокируется [M15].

Point CIF доступна без внешних библиотек. Optional percentile bootstrap требует явных числа повторов и seed. При утрате поддержки горизонта хотя бы в одном повторе CI не выдаётся; conditional-on-accepted bootstrap не подставляется молча. Все одинаковые bootstrap draws, в том числе отсутствие наблюдавшейся cause, не дают CI [0,0] или [1,1]. Для таких границ требуется отдельный метод неопределённости, а не видимость доказанного нулевого риска.

Cox regression, Fine–Gray regression, left truncation, recurrent events, clustered observations, informative-censoring adjustment и реконструкция IPD из изображений здесь не реализованы. Отсутствие опубликованных individual times/events не заполняется искусственными пациентами.

## Causal inference, переносимость и прогноз исхода испытания

Изучен target-trial подход Hernán–Robins: до оценки эффекта определяются eligibility, стратегии, assignment, time zero, follow-up, outcome, causal contrast и analysis plan. Для наблюдательных данных нужны измеренные confounders и обоснование consistency/exchangeability/positivity. На основе агрегатного HR или registry status этот набор не восстанавливается. Текущая ветка не заявляет оценку каузального эффекта через IPW/g-formula/TMLE без таких данных [M20].

Переносимость trial effect в новую популяцию требует baseline covariates участников и целевой популяции, поддержки распределений и допущений о selection/effect modifiers. Методы standardization, inverse odds of participation и doubly robust estimators исследованы как следующий исполнимый уровень при наличии данных. Совпадение показания или страны не заменяет эти предпосылки. Нужны diagnostics overlap/weights, чувствительность к неизмеренным модификаторам и внешний validation set [M21].

HINT изучен как открыто описанный multimodal подход к trial-outcome prediction. Его README и статья ограничивают code/dataset non-commercial use; labels исходят от IQVIA. Код, данные и веса не переносились в коммерческий PHARMA RADAR. Метрика из статьи не представлена как качество нашей системы [M22, M23].

Для собственной модели прежде требуются разрешённый исторический датасет с label provenance, дата среза каждого признака и разделение failure причин. Completion/termination, efficacy success и regulatory approval — различные labels. Сначала нужны temporal holdout, разделение по trial/drug family и sponsor, сравнение с простым baseline, Brier/log loss, calibration slope/intercept и клинически осмысленная subgroup evaluation. Эти требования — проект будущего эксперимента; в текущей ветке не создана выдуманная вероятность успеха.

## Трансляционные и механистические модели

Изучены QSP-IO и Open Systems Pharmacology. Они полезны для проверяемых механистических гипотез, PK/PD, exposure-response и virtual experiments при наличии модели, параметров и context-specific validation. QSP-IO использует MATLAB/SimBiology; наличие открытого репозитория не означает, что весь runtime свободен или подходит данному кандидату [M24–M27].

Для применения к клеточным продуктам потребуются продукт-специфические expansion/persistence, antigen/target biology, клеточные фенотипы, tumor burden, trafficking, dose/manufacturing параметры и клиническая калибровка. Модель checkpoint blockade или small molecule PBPK нельзя автоматически перенести на CD19/CD22 CAR-T. Без измерений и идентифицируемых параметров научно честный статус — mechanistic hypothesis, с точным перечнем нужных исследований. Механистический plausibility не заменяет comparative efficacy или safety.

Эта ветка не запускает неидентифицируемый QSP simulator ради численного прогноза. Уравнения, units, источники параметров, sensitivity/uncertainty analysis и independent validation должны стать версионируемыми evidence objects до влияния на решение.

## Выбор анализа по типу терапии и стадии

| Контекст | Допустимый анализ сейчас | Что нельзя выводить автоматически |
|---|---|---|
| Рандомизированная фаза III | Сопоставимые arm counts; опубликованные HR/CI; common-time S(t); pooling независимых совместимых испытаний | Приписывание комбинированного режима компоненту; HR из медиан; перенос на другую линию/biomarker |
| Ранняя фаза, dose escalation | Доли с exact CI; отдельные dose cohorts; явная beta prior sensitivity | Доказанное сравнительное преимущество, NNT против исторической несопоставимой когорты |
| Single-arm expansion | ORR/CR CI, опубликованные DOR/PFS/OS; последовательная зрелость follow-up | Контрольная группа из другого исследования без causal design; отсутствие AE как доказанный нулевой риск |
| CAR-T/TIL/другие клетки | Отдельные denominators screened/enrolled/leukapheresed/manufactured/infused/evaluable; CRS/ICANS/grade≥3; competing events при IPD | Смешение infused-only efficacy с ITT; объединение разных constructs как одного продукта |
| Нерандомизированное сравнение | Описательные факты и явный план target-trial/transportability | Causal benefit из matching country/indication или без confounders |
| Остановленное/отозванное исследование | Датированный status, точная причина, доступные результаты с cutoff | Приравнивание любой остановки к доказанной неэффективности или к нулевому эффекту |

Окончательная maturity определяется не фазой как баллом, а сочетанием дизайна, endpoint, числа событий, follow-up, риска смещения, полноты отчётности, confirmatory status и релевантности целевой когорте. FDA oncology endpoint guidance и CAR-T guidance изучены как контекст требований, а не как утверждение о регистрации конкретного продукта [M18, M19].

## Проверки и воспроизводимость

test_clinical_statistics.py написан до модуля; исходный red log показывает отсутствие реализации. После реализации выполняются 40 unit tests: условия отказа, zero cells, неоднозначный NNT interval, safety exposure guard, изолированное отсутствие SciPy, sparse single-arm boundary, опубликованные HR/CI, independent meta/NMA, survival ties, запрет экстраполяции и competing-risk bootstrap boundaries. Red и green логи находятся в каталоге результатов изолированного цикла.

Дополнительный runner reproduce_methods.py вычисляет только искусственные математические примеры. Он не использует реальные пациенты, не обучает outcome predictor и не отправляет проект наружу. Проверки включают точную биномиальную repeated-sampling coverage, независимый SciPy KM oracle, Aalen–Johansen identity при полном follow-up и прямую двухмерную posterior integration, независимую от analytic-mu алгоритма модуля.

На проверенной сетке min Wilson coverage = 0.9105646869, min Clopper–Pearson coverage = 0.9586105347. Это демонстрирует конечновыборочную приближённость Wilson; показатель не назван клинической точностью. Максимальные отличия KM вероятностей и CI от SciPy составили 2.22e−16 и 3.33e−16; AJ identity — 1.11e−16. Bayesian posterior mu_mean, mu_sd и tau_mean совпали с независимой refined 2D сеткой до 7.86e−12. Это численная проверка алгоритмов, не валидация прогноза лекарственной эффективности.

Пример запуска из stage с уже установленными optional dependencies:

~~~bash
RADAR_AUTO_RUN=0 ../venv/bin/python -m unittest -v test_clinical_statistics
RADAR_AUTO_RUN=0 ../venv/bin/python clinical_intelligence_docs/reproduce_methods.py \
  --output ../results/methods
~~~

Для устранения предупреждения Python о относительном sys.prefix можно использовать абсолютный путь к собственному venv/bin/python. Runner записывает numerical_validation.json с версиями, хешами исходника/тестов, точными параметрами и результатами. Новые clinical facts должны проходить отдельный provenance/cohort/arm contract, после чего вычислительные результаты можно повторно воспроизвести на тех же входах.

## Источники и пределы завершения

Полный датированный реестр — method_sources.json, идентификаторы M01–M27. Здесь реализованы прозрачные aggregate/IPD методы в пределах перечисленных контрактов. Нет клинически откалиброванного прогноза успеха, каузального transport estimator, валидированной QSP модели, complex/random-effects NMA, IPD reconstruction, автоматической GRADE оценки или допустимости произвольного pooled набора. Эти ограничения сохранены в результатах функций и не маскируются баллами.

Первый следующий эксперимент после получения подходящих данных: отдельный protocol для одной показанной популяции с заранее зафиксированными estimand, dataset/cutoff, risk-of-bias review и отрицательными контролями; затем независимая проверка sensitivity/transportability. До общей приёмки код не изменяет опубликованный сервис и не читает рабочую базу.
