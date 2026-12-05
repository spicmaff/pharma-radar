# Продолжение интеграционного выпуска PHARMA RADAR

Это отдельный worktree ветки integration/20261204-qualified, созданный от main 2a92410. Коммиты 26b3148 и 2a92410 сохранены в истории. Здесь объединены full-depth 877ea72, Orchestra c78e6d4, Retrieval 0049597, Biomedical d666a1f, Clinical 38580db, Commercial efd3f54 и Independent Validation e303c31. Чужие ветки не служат рабочей областью интеграции.

Текущий статус выполнения, результаты приёмки и запрет публикации сохраняются в ../ACTIVE_CHECKPOINT.json. Полный итоговый отчёт и артефакты квалификации располагаются в корне integration-qualified-20261204 и ../qa. Не считать этот текст свидетельством успешной приёмки до чтения фактических receipts и итогового SHA.

Для v6.0-integration.5 сначала читать docs/integration/INTEGRATION_R5_RU.md, INTEGRATION_R4_RU.md, INTEGRATION_R3_RU.md и FINAL_SEALED_VALIDATION_RU.md, затем SEMANTIC_COMPILER_RU.md, SCIENCE_RU.md, SEMANTIC_SOURCE_VERIFICATION_RU.md, RESEARCH_RU.md, JOBS_RU.md, TRACE_REPLAY_RU.md и VALIDATION_RU.md. Исходные handoffs сохранены в docs/integration/source-handoffs; первичные START_NEXT_CHAT_41a2f3d и CONTINUE_RU.md семи циклов остаются источниками их ограничений. Научные и коммерческие неизвестные не заменять нулями, модельные предложения не превращать в идентичность, существование модуля не считать выполненным расчётом.

Обычный путь: Semantic Query Compiler → bounded retrieval → первичные PubMed/FDA snapshots → source admission → lossless normalization → candidate-specific semantic scope → scoped clinical dossier → adaptive research → clinical/commercial scientific finalizer → unified gates → bounded native Orchestra / audit / memory → supplemental trace binding → report/export. Saved profiles являются только архивным контекстом нового вопроса. FAST/FULL/DEEP проходят этот путь с разными бюджетами.

Данные каждого запуска должны находиться в собственном RADAR_DATA. Использовать абсолютный ../runtime/venv/bin/python; отдельный ../runtime/ml-venv/bin/python обслуживает E5, ../runtime/browser-venv/bin/python — браузерную проверку. Локальные Qwen/E5 веса читаются из существующих runtime каталогов, не меняются и не включаются в release bundle. Общий RADAR_MODEL_LOCK относится только к интеграционному runtime.

Не запускать server.py напрямую: этот legacy launcher может слушать Tailscale. Для приёмки предназначен checks/preview_integration.py, binding только 127.0.0.1 и отдельный порт 18947. Он записывает server-info без секрета оператора. Публикация и переключение production требуют общей приёмки; они не выполнены этой интеграцией.
