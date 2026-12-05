"use strict";

(() => {
  const tabs = {
    runs: ["Центр исследований", "Прогоны", "Политика поиска, бюджет и история принятых решений."],
    sources: ["Атлас событий", "События", "Кандидаты, события и покрытие источников на выбранную дату."],
    clinical: ["Клинический ландшафт", "Клиника", "Популяция, компаратор, конечная точка и условия переноса."],
    evidence: ["Атлас доказательств", "Основания", "Связи от снимка документа до экспертного решения."],
    market: ["Рынок РФ", "Рынок РФ", "Цены и количества с указанием стадии сделки, версии документа и даты валютного курса."],
    economics: ["Календарь когорт", "Экономика", "Начала терапии, потребление упаковок и денежные потоки по месяцам."],
    portfolio: ["Портфель проектов", "Портфель", "Допустимые комбинации и ресурсные ограничения."],
    routes: ["Маршруты в РФ", "Маршруты", "Условия доступа, требования к выбранному маршруту и экспертное решение."],
    reviews: ["Экспертная очередь", "Экспертиза", "Назначение вопроса рецензенту и рассмотрение ответа в зафиксированной области решения."],
    methods: ["Лаборатория методов", "Методы", "Исполняемые методики, ограничения и контрольные примеры."]
  };
  const names = {
    notice: "Извещение",
    bid: "Заявка на закупку",
    contract: "Контракт",
    delivery: "Поставка",
    acceptance: "Приёмка",
    invoice: "Счёт",
    payment: "Оплата",
    retail_listing: "Розничное предложение",
    registered_ceiling: "Зарегистрированный предел",
    manufacturer_gross: "Исходная цена производителя",
    phase_as_recorded: "Фаза в записи",
    unresolved: "Недостаточно данных",
    abstain: "Воздержание от вывода",
    eligible_for_review: "Возможно экспертное рассмотрение",
    left_proper_subset: "A строго включено в B",
    right_proper_subset: "B строго включено в A",
    equal: "Равенство",
    overlap: "Частичное пересечение",
    disjoint: "Непересекающиеся множества",
    open: "Открыто",
    responded: "Ответ получен",
    returned: "Возвращено",
    withdrawn: "Отозвано",
    support: "Поддержка",
    challenge: "Возражение",
    insufficient: "Недостаточно данных",
    request_changes: "Нужны изменения",
    operator: "Оператор",
    reviewer: "Рецензент",
    queued: "В очереди",
    running: "В работе",
    completed: "Завершён",
    complete: "Завершён",
    paused: "На паузе",
    budget_exhausted: "Бюджет исчерпан",
    deadline: "Истёк срок",
    cancelled: "Остановлен",
    failed: "Ошибка",
    pending: "Ожидает",
    ready: "Готово",
    done: "Выполнено",
    blocked: "Заблокировано",
    unknown: "Неизвестно",
    conditional: "Условно",
    verified: "Проверено",
    supported: "Подтверждено",
    challenged: "Оспорено",
    stale: "Требует пересмотра",
    assumed: "Допущение",
    observed: "Наблюдение",
    derived: "Расчёт",
    synthetic: "Учебный пример",
    eligible: "Подходящая популяция",
    access: "Доступ",
    share: "Доля назначений",
    launch: "Месяц запуска",
    duration: "Месяцев терапии",
    packs: "Упаковок за пациент-месяц",
    price: "Чистая цена упаковки, ₽",
    study_id: "Исследование",
    population: "Популяция",
    intervention: "Вмешательство",
    comparator: "Компаратор",
    endpoint: "Конечная точка",
    time_zero: "Начало отсчёта",
    horizon: "Горизонт",
    intercurrent_strategy: "Интеркуррентные события",
    summary_measure: "Сводная мера",
    effect_scale: "Шкала эффекта",
    source: "Источник",
    asset: "Актив",
    claim: "Утверждение",
    snapshot: "Снимок",
    binding: "Связь с параметром",
    calculation: "Расчёт",
    route_decision: "Решение",
    decision: "Решение",
    parameter: "Параметр",
    clinical: "Клиника",
    economics: "Экономика",
    territory: "Территория",
    route: "Маршрут",
    locator: "Локатор",
    scope: "Область применимости",
    version: "Версия",
    status: "Статус",
    value: "Значение",
    unit: "Единица",
    reason: "Основание",
    first_observed: "Первое наблюдение",
    captured: "Время захвата",
    budget: "Бюджет",
    authority: "Юрисдикция",
    study: "Исследование",
    true: "Да",
    false: "Нет"
  };
  const text = v => String(v ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[c]);
  Object.assign(names,{
    EARLY_PHASE1:"Ранняя фаза I",PHASE1:"Фаза I",PHASE2:"Фаза II",PHASE3:"Фаза III",PHASE4:"Фаза IV",NA:"Фаза неприменима",
    TERMINATED:"Досрочно прекращено",COMPLETED:"Завершено",WITHDRAWN:"Отозвано до начала набора",SUSPENDED:"Приостановлено",
    RECRUITING:"Идёт набор",NOT_YET_RECRUITING:"Набор не начат",ENROLLING_BY_INVITATION:"Набор по приглашению",
    ACTIVE_NOT_RECRUITING:"Активно, набор закончен",UNKNOWN:"Статус неизвестен",AVAILABLE:"Доступно",NO_LONGER_AVAILABLE:"Доступ завершён",
    APPROVED_FOR_MARKETING:"Разрешено к обращению",TEMPORARILY_NOT_AVAILABLE:"Временно недоступно",
    US:"США",JP:"Япония",CN:"Китай",RU:"Россия",EU:"ЕС",ACTUAL:"Фактическое число",ESTIMATED:"Планируемое число",
    EXPERIMENTAL:"Экспериментальная группа",ACTIVE_COMPARATOR:"Активный контроль",PLACEBO_COMPARATOR:"Контроль плацебо",
    NO_INTERVENTION:"Без вмешательства",SHAM_COMPARATOR:"Имитационный контроль",OTHER:"Другая группа",
    PRIMARY:"Первичная",SECONDARY:"Вторичная",OTHER_PRE_SPECIFIED:"Другая предзаданная",participants:"участников",
    minimumAge:"Минимальный возраст",maximumAge:"Максимальный возраст",stdAges:"Возрастные группы",sex:"Пол",healthyVolunteers:"Здоровые добровольцы",ALL:"Все",FEMALE:"Женский",MALE:"Мужской",ADULT:"Взрослые",OLDER_ADULT:"Пожилые",CHILD:"Дети",INTERVENTIONAL:"Интервенционное",OBSERVATIONAL:"Наблюдательное",RANDOMIZED:"Рандомизированное",NON_RANDOMIZED:"Нерандомизированное",PARALLEL:"Параллельные группы",CROSSOVER:"Перекрёстное",SINGLE_GROUP:"Одна группа",TREATMENT:"Лечение",PREVENTION:"Профилактика",DIAGNOSTIC:"Диагностика",NONE:"Открытое",SINGLE:"Одинарное ослепление",DOUBLE:"Двойное ослепление",TRIPLE:"Тройное ослепление",QUADRUPLE:"Четверное ослепление",PARTICIPANT:"Участник",CARE_PROVIDER:"Лечащая команда",INVESTIGATOR:"Исследователь",OUTCOMES_ASSESSOR:"Эксперт по оценке исходов",
    registry_admin:"Сведения реестра",registered_design:"Зарегистрированный дизайн",enrollment_count:"Набор",
    registered_condition:"Зарегистрированное состояние",intervention_label:"Название вмешательства",
    protocol_documented:"Архивный протокол",study_selection_required:"Требуется выбор исследования"
  });
  const tr = v => names[v] || String(v ?? "—");
  function displayTerms(value) {
    return (Array.isArray(value)?value:[value]).flatMap(v=>v==null?[]:String(v).split(/[,;|]/))
      .map(x=>x.trim()).filter(x=>x&&x!=="—").map(tr).join(", ");
  }
  const nf = new Intl.NumberFormat("ru-RU", {
    maximumFractionDigits: 2
  });
  const fmt = v => typeof v === "number" && Number.isFinite(v) ? nf.format(v) : v == null ? "—" : String(v);
  const val = v => v == null || v === "" ? "—" : Array.isArray(v) ? v.map(x => typeof x === "object" ? JSON.stringify(x) : fmt(x)).join(" · ") : typeof v === "object" ? JSON.stringify(v) : fmt(v);
  const entries = v => Array.isArray(v) ? v : [];
  const pretty = v => '<pre>' + text(JSON.stringify(v, null, 2)) + '</pre>';
  const fold = (label, html) => '<details><summary>' + text(label) + '</summary>' + html + '</details>';
  const bare = (v, cl = "sc-muted") => '<p class="' + cl + '">' + text(v) + '</p>';
  const note = v => bare(v, "sc-note");
  const pill = (v, warn = false) => '<span class="sc-pill' + (warn ? ' warn' : '') + '">' + text(tr(v)) + '</span>';
  const panel = (label, body, cls = "") => '<section class="sc-panel ' + cls + '"><h2>' + text(label) + '</h2>' + body + '</section>';
  const desc = v => bare(v, "sc-caption");
  const stats = items => '<div class="sc-stats">' + items.map(([l, v]) => '<div class="sc-stat' + (typeof v === 'number' ? ' sc-numeric' : '') + '"><span>' + text(l) + '</span><strong>' + text(fmt(v)) + '</strong></div>').join("") + '</div>';
  const kv = pairs => '<dl class="sc-kv">' + pairs.map(([k, v]) => '<dt>' + text(tr(k)) + '</dt><dd>' + text(val(v)) + '</dd>').join("") + '</dl>';
  const ext = (href, label) => {
    try {
      const u = new URL(String(href));
      if (!["http:", "https:"].includes(u.protocol)) return text(label);
      return '<a rel="noopener noreferrer" target="_blank" href="' + text(u.href) + '">' + text(label) + '</a>';
    } catch {
      return text(label);
    }
  };
  const action = (id, label, value = "", cl = "", extra = "") => '<button type="button" class="' + cl + '" data-sc-action="' + text(id) + '" data-value="' + text(value) + '" ' + extra + '>' + text(label) + '</button>';
  const submit = (label, cl = "sc-primary") => '<button type="submit" class="' + cl + '">' + text(label) + '</button>';
  const field = (name, label, value = "", type = "text", attr = "") => '<label>' + text(label) + '<input name="' + text(name) + '" type="' + type + '" value="' + text(value) + '" ' + attr + '></label>';
  const select = (name, label, opts, value = "", attr = "") => '<label>' + text(label) + '<select name="' + text(name) + '" ' + attr + '>' + opts.map(o => {
    const [key, label] = Array.isArray(o) ? o : [o, tr(o)];
    return '<option value="' + text(key) + '"' + (String(key) === String(value) ? ' selected' : '') + '>' + text(label) + '</option>';
  }).join("") + '</select></label>';
  const area = (n, l, v = "", attr = "") => '<label class="sc-wide">' + text(l) + '<textarea name="' + text(n) + '" ' + attr + '>' + text(v) + '</textarea></label>';
  const instantField = (name, label, value, required = false) => field(name, label + " · дата или время ISO", value || "", "text", 'placeholder="ГГГГ-ММ-ДД или ISO с UTC" ' + (required ? "required" : ""));
  const fields = html => '<div class="sc-fields">' + html + '</div>';
  const form = (id, body, label) => '<form data-sc-form="' + id + '">' + body + '<div class="sc-actions">' + submit(label) + '</div></form>';
  const table = (heads, rows, label = "Таблица") => rows.length ? '<div class="sc-scroll" tabindex="0" role="region" aria-label="' + text(label) + '"><table><thead><tr>' + heads.map(h => '<th scope="col">' + text(h) + '</th>').join("") + '</tr></thead><tbody>' + rows.map(r => '<tr>' + r.map(v => '<td' + (/^(?:[+-]?[\d\s.,]+|\d{4}-\d{2}-\d{2}(?:T[\d:.+Z-]+)?)$/u.test(v) ? ' class="sc-atomic"' : '') + '>' + v + '</td>').join("") + '</tr>').join("") + '</tbody></table></div>' : bare("Нет записей для выбранных условий.");
  const list = a => entries(a).length ? '<ul class="sc-list">' + a.map(v => '<li>' + text(val(v)) + '</li>').join("") + '</ul>' : bare("Нет записей.");
  const rpc = (route, data = {}) => api("science/" + route, data);
  const rid = () => window.crypto?.randomUUID?.() || Date.now().toString(36) + Math.random().toString(36).slice(2);
  function payload(formEl) {
    const inputs = {};
    for (const [k, v] of new FormData(formEl)) {
      if (v === "") continue;
      const el = formEl.elements.namedItem(k);
      inputs[k] = el?.type === "number" ? Number(v) : v;
    }
    return inputs;
  }
  const routeUrl = (tab, aid) => "#science/" + encodeURIComponent(tab) + (aid ? "/" + encodeURIComponent(aid) : "");
  const units = {
    eligible: "persons/year",
    access: "fraction",
    share: "fraction",
    duration: "months",
    packs: "packs/person-month",
    price: "RUB/pack",
    launch: "calendar_month"
  };
  Object.assign(names, {
    ClinicalCohort: "Годовая когорта",
    SourceSnapshot: "Снимок источника",
    ClaimVersion: "Версия утверждения",
    ParameterBinding: "Привязка параметра",
    Calculation: "Расчёт",
    Decision: "Решение",
    ExpertReview: "Экспертная проверка",
    archived: "В архиве",
    accepted: "Принято",
    contested: "Оспорено",
    recorded: "Зафиксировано",
    superseded: "Заменено",
    stale: "Требует пересмотра"
  });
  const record = () => ({
    runId: "",
    runView: "tasks",
    filters: {},
    cutoff: "",
    evidenceType: "",
    evidenceFilter: "",
    selected: "",
    econInputs: {
      case_id: "B",
      scenario: "BASE"
    },
    routeInputs: {},
    methodsId: "",
    folioInputs: null
  });
  const sessions = new Map();
  let active = null;
  function show(m, html) {
    if(!alive(m))return;
    m.content.innerHTML=html;
    if(m.tab==="evidence"){
      const host=document.createElement("div");host.id="claim-compare";m.content.append(host);window.renderClaimCompare?.(host,m.aid);
      const lineage=document.createElement("div");lineage.id="lineage-impact";m.content.append(lineage);
    }
    if(m.tab==="methods"){
      window.renderAcceptanceRegistry?.(m.content.querySelector("#acceptance-registry"),location.hash.endsWith("/reports"));
      window.renderBoundedMethod?.(m.content.querySelector("#bounded-method"),m.methodList?.find(row=>row.id==="M06"));
    }
    if(m.tab==="economics"){
      const price=document.createElement("section");price.id="price-bridge";m.content.append(price);window.renderPriceBridge?.(price,m.aid,()=>({...m.s.econInputs}));
    }
    if(m.tab==="evidence")window.renderLineageImpact?.(m.content.querySelector("#lineage-impact"),m.aid,m.s.selected);
    if(m.tab==="portfolio"){
      const host=document.getElementById("linked-portfolio");
      if(host)window.renderLinkedPortfolio?.(host);
    }
  }
  function alive(m) {
    return m === active && m.el.isConnected && location.hash === m.hash;
  }
  function report(m, msg, error = false) {
    if (!alive(m)) return;
    m.msg.innerHTML = msg ? bare(msg, error ? "sc-error" : "sc-note") : "";
    if (error) m.msg.scrollIntoView({
      block: "nearest"
    });
  }
  function shell(m, assets) {
    const [title,, subtitle] = tabs[m.tab];
    return '<div class="sc-top"><div><h1>' + text(title) + '</h1><p>' + text(subtitle) + '</p></div><div class="sc-top-tools">' + select("workspace_asset", "Досье", assets.map(a => [a.id, a.name]), m.aid, 'data-sc-change="asset"') + action("theme", "Тема", "", "", 'aria-label="Переключить светлую и тёмную тему"') + '</div></div><div class="sc-tabs" aria-label="Разделы научного центра">' + Object.entries(tabs).map(([id, t]) => '<a href="' + text(routeUrl(id, m.aid)) + '" ' + (m.tab === id ? 'aria-current="page"' : '') + '>' + text(t[1]) + '</a>').join("") + '</div><div class="sc-message" role="status" aria-live="polite"></div><div class="sc-content" aria-busy="true">' + bare("Загрузка данных…") + '</div>';
  }
  const homeCache = new Map();
  function latestWindow(providers) {
    const times = entries(providers).map(r => Date.parse(r.last)).filter(Number.isFinite);
    if (!times.length) return null;
    const latest = Math.max(...times),
      after = new Date(latest).toISOString().slice(0, 10);
    const before = new Date(Date.parse(after + "T00:00:00Z") - 86400000).toISOString().slice(0, 10);
    return {
      before,
      after,
      latest
    };
  }
  window.scienceHome = async function scienceHome() {
    if (!root || !["", "#radar"].includes(location.hash.split("/")[0]) || root.querySelector(".sc-home")) return;
    const assets = entries(state.assets);
    const aid = assets.find(a => a.brand)?.id || assets[0]?.id;
    if (!aid) return;
    const win = latestWindow(state.providers),
      host = document.createElement("section");
    const link = (area, tail, label) => '<a class="sc-home-link" href="' + text(routeUrl(area, aid) + (tail ? "/" + tail : "")) + '">' + text(label) + '</a>';
    host.className = "sc-app sc-home";
    host.setAttribute("aria-label", "Исследовательские инструменты");
    const issuePath = "issue" + (win ? "/" + win.before + "/" + win.after : "");
    host.innerHTML = '<div class="sc-home-grid"><div class="sc-home-signals"><div class="sc-titlebar"><h2>Кандидаты на экспертизу</h2>' + link("sources", issuePath, "Открыть выпуск") + '</div><p class="sc-caption">' + text(win ? "Локальные наблюдения за " + win.after + " · UTC" : "Сохранённых наблюдений пока нет.") + '</p><div data-home-rows aria-live="polite"></div></div><div class="sc-home-tools"><h2>Инструменты исследования</h2>' + link("sources", "phase2", "Записи фазы II") + link("clinical", "geometry", "Сопоставить клинические когорты") + link("methods", "validation", "Открыть контрольные эксперименты") + link("methods", "reports", "Посмотреть отчёт испытаний") + '</div></div>';
    const after = root.querySelector(".stats") || root.querySelector(".heading");
    if (after) after.after(host);else root.prepend(host);
    if (!win) return;
    const out = host.querySelector("[data-home-rows]");
    out.textContent = "Загрузка выпуска…";
    try {
      let issue = homeCache.get(win.latest);
      if (!issue) {
        issue = await rpc("decision-issue", {
          before: win.before,
          after: win.after
        });
        homeCache.clear();
        homeCache.set(win.latest, issue);
      }
      if (!host.isConnected) return;
      const candidates = entries(issue.selected);
      out.innerHTML = candidates.length ? '<ul class="sc-home-list">' + candidates.map(c => '<li><a href="#asset/' + text(encodeURIComponent(c.asset)) + '">' + text(c.name || c.id) + '</a><small>' + text([displayTerms(c.phase),displayTerms(c.status),displayTerms(c.jurisdiction)].filter(Boolean).join(" · ") || displayTerms(c.disposition)) + '</small></li>').join("") + '</ul>' : bare("За выбранный день кандидатов не отобрано.");
    } catch (error) {
      if (host.isConnected) out.innerHTML = bare("Выпуск не загружен. " + error.message, "sc-error");
    }
  };
  async function resolveDeepLink(m, path) {
    const target = path[3];
    if (m.tab === "sources" && target === "phase2") {
      m.s.filters = {
        phase: "PHASE2"
      };
      m.s.issue = null;
      m.s.decisionIssue = null;
    }
    if (m.tab === "sources" && target === "issue") {
      const win = latestWindow(state.providers);
      const before = path[4] || win?.before,
        after = path[5] || win?.after;
      if (/^\d{4}-\d{2}-\d{2}$/.test(before) && /^\d{4}-\d{2}-\d{2}$/.test(after) && before < after) {
        m.s.filters = {};
        m.s.issueDates = {
          before,
          after
        };
        m.s.decisionIssue = await rpc("decision-issue", m.s.issueDates);
      }
    }
    if(m.tab==="sources"&&target==="screening"){
      m.s.screeningOpen=true;
      m.s.screeningList=await rpc("screening/list",{});
      const pick=path[4]||m.s.screeningId||m.s.screeningList.audits?.[0]?.id;
      await loadScreenAudit(m,pick);
    }
    if(m.tab==="routes"&&target==="patents")m.s.patents=await rpc("patents/status",{asset_id:m.aid,...(m.s.routeInputs.as_of?{as_of:m.s.routeInputs.as_of}:{})});
    if (m.tab === "sources" && target === "identity") m.s.identityData = await rpc("entity/list", {
      asset_id: m.aid
    });
    if (m.tab === "economics" && target === "competition") m.s.competition = await rpc("competition", {
      example: true
    });
    if (m.tab === "clinical" && target === "geometry" && !m.s.geometry) m.s.geometry = await rpc("cohort_geometry", {});
  }
  async function sciencePage(section, argAsset) {
    const hash = location.hash;
    const path = hash.slice(1).split("/").map(decodeURIComponent);
    const tab = Object.hasOwn(tabs, section) ? section : Object.hasOwn(tabs, path[1]) ? path[1] : "runs";
    const assets = entries(state.assets);
    const aid = argAsset || path[2] || assets.find(a => a.brand)?.id || assets[0]?.id || "";
    if (!sessions.has(aid)) sessions.set(aid, record());
    const m = {
      tab,
      aid,
      hash,
      s: sessions.get(aid),
      el: document.createElement("div"),
      generation: 0
    };
    if (active?.stream) stopLive(active);
    active = m;
    m.el.className = "sc-app";
    m.el.dataset.theme = localStorage.getItem("radar:science:theme") || "dark";
    m.el.innerHTML = shell(m, assets);
    root.replaceChildren(m.el);
    m.content = m.el.querySelector(".sc-content");
    m.msg = m.el.querySelector(".sc-message");
    bind(m);
    try {
      await resolveDeepLink(m, path);
    } catch (error) {
      report(m, error.message, true);
    }
    await load(m);
    if (alive(m) && path[3]) {
      if(path[3]==="legal"&&m.tab==="reviews"){
        const draft=m.content.querySelector('[data-sc-form="expertCreate"]');if(draft){const group=draft.closest("details");if(group)group.open=true;draft.elements.assignee?.focus();return}
      }
      const heads = {
        competition: "Вход конкурента в ту же линию",
        identity: "Идентификация и новизна",
        geometry: "Пересечение клинических когорт",
        validation: "Контрольные эксперименты",
        reports: "Проверки выпуска",
        patents:"Патенты и эксклюзивность в США",
        screening:"Выборочный аудит отбора",
        issue: "Выпуск кандидатов на экспертизу"
      };
      const heading = [...m.content.querySelectorAll("h2")].find(h => h.textContent === heads[path[3]]);
      if (heading) {
        heading.tabIndex = -1;
        heading.focus({
          preventScroll: true
        });
        heading.scrollIntoView({
          block: "start"
        });
      }
    }
  }
  window.sciencePage = sciencePage;
  async function load(m) {
    const generation = ++m.generation;
    if (!alive(m)) return;
    m.content.setAttribute("aria-busy", "true");
    try {
      const draw = await loaders[m.tab](m);
      if (alive(m) && generation === m.generation) show(m, draw);
    } catch (e) {
      if (alive(m) && generation === m.generation) show(m, bare(e.message, "sc-error") + action("retry", "Повторить"));
    } finally {
      if (alive(m) && generation === m.generation) m.content.setAttribute("aria-busy", "false");
    }
  }
  const actions = {},
    submissions = {},
    changes = {},
    loaders = {};
  function bind(m) {
    async function perform(el, fn) {
      if (el.disabled) return;
      const wasFocused = document.activeElement === el;
      const origin = el.closest("form[data-sc-form]")?.dataset.scForm;
      el.disabled = true;
      try {
        await fn();
      } catch (e) {
        report(m, e.message, true);
      } finally {
        el.disabled = false;
        if (wasFocused && !el.isConnected && alive(m) && !m.el.contains(document.activeElement)) {
          const candidates = m.el.querySelectorAll("[data-sc-action],button[type=submit]");
          const replacement = [...candidates].find(c => el.dataset.scAction ? c.tagName === el.tagName && c.dataset.scAction === el.dataset.scAction && c.dataset.value === el.dataset.value : c.type === "submit" && c.closest("form")?.dataset.scForm === origin);
          replacement?.focus({
            preventScroll: true
          });
        }
      }
    }
    m.el.addEventListener("click", e => {
      const b = e.target.closest("[data-sc-action]");
      if (!b) return;
      e.stopPropagation();
      const fn = actions[b.dataset.scAction];
      if (fn) perform(b, () => fn(m, b.dataset.value, b));
    });
    m.el.addEventListener("submit", e => {
      const f = e.target.closest("form[data-sc-form]");
      if (!f) return;
      e.stopPropagation();
      e.preventDefault();
      const p = payload(f),
        fn = submissions[f.dataset.scForm];
      if (fn) perform(e.submitter || f.querySelector("button"), () => fn(m, p, f));
    });
    m.el.addEventListener("change", e => {
      const el = e.target,
        fn = changes[el.dataset.scChange];
      if (fn) Promise.resolve(fn(m, el.value, el)).catch(err => report(m, err.message, true));
    });
    m.el.addEventListener("keydown", e => {
      const g = e.target.closest("g[data-sc-action]");
      if (g && ["Enter", " "].includes(e.key)) {
        e.preventDefault();
        g.dispatchEvent(new MouseEvent("click", {
          bubbles: true
        }));
      }
    });
    graphGestures(m);
  }
  actions.retry = load;
  actions.theme = m => {
    const v = m.el.dataset.theme === "dark" ? "light" : "dark";
    m.el.dataset.theme = v;
    localStorage.setItem("radar:science:theme", v);
  };
  changes.asset = (m, v) => {
    location.hash = routeUrl(m.tab, v);
  };
  function graph(m, nodes, edges, selected, mode, title) {
    if (!nodes.length) return bare("В выбранной выборке нет узлов.");
    const idSet = new Set(nodes.map(n => n.id));
    const links = edges.filter(e => idSet.has(e.from) && idSet.has(e.to));
    const depth = new Map(),
      layers = new Map(),
      pos = new Map();
    const ranks = {
      ClinicalCohort: 1,
      SourceSnapshot: 0,
      ClaimVersion: 1,
      ParameterBinding: 2,
      Calculation: 3,
      Decision: 4,
      ExpertReview: 2,
      asset: 0,
      snapshot: 0,
      source: 0,
      study: 0,
      claim: 1,
      binding: 2,
      calculation: 3,
      decision: 4,
      route_decision: 4
    };
    const incoming = new Map(nodes.map(n => [n.id, []]));
    links.forEach(e => incoming.get(e.to).push(e.from));
    function layer(n, seen) {
      if (depth.has(n.id)) return depth.get(n.id);
      if (seen.has(n.id)) return 0;
      const parents = incoming.get(n.id);
      const path = new Set(seen);
      path.add(n.id);
      const d = parents.length ? Math.min(8, 1 + Math.max(...parents.map(id => layer({
        id
      }, path)))) : 0;
      depth.set(n.id, d);
      return d;
    }
    nodes.forEach(n => {
      const d = mode === "evidence" ? ranks[n.type] ?? layer(n, new Set()) : layer(n, new Set());
      if (!layers.has(d)) layers.set(d, []);
      layers.get(d).push(n);
    });
    const sorted = [...layers.keys()].sort((a, b) => a - b);
    const maxRows = Math.max(...[...layers.values()].map(l => l.length));
    const width = Math.max(460, sorted.length * 204 + 32),
      height = Math.max(240, maxRows * 69 + 34);
    sorted.forEach((d, i) => layers.get(d).forEach((n, j) => pos.set(n.id, {
      x: 20 + i * 204,
      y: 18 + (maxRows - layers.get(d).length) * 32 + j * 69
    })));
    const line = links.map(e => {
      const a = pos.get(e.from),
        b = pos.get(e.to),
        x = a.x + 159,
        y = a.y + 22,
        tx = b.x,
        ty = b.y + 22;
      return '<path class="sc-linkline" marker-end="url(#sc-arrow)" d="M' + x + ' ' + y + ' C' + (x + 26) + ' ' + y + ' ' + (tx - 26) + ' ' + ty + ' ' + tx + ' ' + ty + '"><title>' + text(e.relation) + '</title></path>';
    }).join("");
    const glyphs = nodes.map(n => {
      const p = pos.get(n.id),
        label = String(n.label || n.id),
        s = tr(n.status || n.type || "");
      return '<g class="sc-node" transform="translate(' + p.x + ' ' + p.y + ')" role="button" tabindex="0" aria-label="' + text(label + ' · ' + s) + '" aria-pressed="' + (selected === n.id) + '" data-sc-action="' + mode + 'Node" data-value="' + text(n.id) + '"><title>' + text(label + ' · ' + s) + '</title><rect width="159" height="44" rx="5"/><rect class="sc-marker' + (/block|stale|challenge|fail/i.test(s + " " + n.status) ? ' warn' : '') + '" x="0" y="6" width="4" height="32" rx="1"/><text x="10" y="18">' + text(label.length > 21 ? label.slice(0, 20) + "…" : label) + '</text><text x="10" y="34" class="sc-dim">' + text(s.slice(0, 23)) + '</text></g>';
    }).join("");
    return '<div class="sc-map-tools">' + action("zoom", "−", "out", "", "aria-label=\"Уменьшить граф\"") + action("zoom", "+", "in", "", "aria-label=\"Увеличить граф\"") + action("zoom", "Вписать", "fit") + action("zoom", "←", "left", "", "aria-label=\"Сдвинуть влево\"") + action("zoom", "→", "right", "", "aria-label=\"Сдвинуть вправо\"") + action("zoom", "↑", "up", "", "aria-label=\"Сдвинуть вверх\"") + action("zoom", "↓", "down", "", "aria-label=\"Сдвинуть вниз\"") + '<output class="sc-scale" aria-live="polite">100%</output></div><div class="sc-mapbox"><svg class="sc-map" role="group" aria-label="' + text(title) + '" viewBox="0 0 ' + width + ' ' + height + '" data-w="' + width + '" data-h="' + height + '" tabindex="0"><defs><marker id="sc-arrow" viewBox="0 0 6 6" refX="5" refY="3" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path fill="var(--sc-axis)" d="M0 0L6 3L0 6Z"/></marker></defs>' + line + glyphs + '</svg></div>';
  }
  function changeView(svg, x, y, width, height) {
    svg.setAttribute("viewBox", [x, y, width, height].join(" "));
    const out = svg.closest(".sc-panel")?.querySelector(".sc-scale");
    if (out) out.value = Math.round(Number(svg.dataset.w) / width * 100) + "%";
  }
  function zoom(m, op) {
    const svg = m.el.querySelector(".sc-map");
    if (!svg) return;
    const {
      x,
      y,
      width: w,
      height: h
    } = svg.viewBox.baseVal;
    if (op === "fit") return changeView(svg, 0, 0, +svg.dataset.w, +svg.dataset.h);
    if (["left", "right", "up", "down"].includes(op)) return changeView(svg, x + ({
      left: -.18,
      right: .18
    }[op] || 0) * w, y + ({
      up: -.18,
      down: .18
    }[op] || 0) * h, w, h);
    const scale = op === "in" ? .8 : 1.25,
      nw = w * scale,
      nh = h * scale;
    if (nw < +svg.dataset.w / 12 || nw > +svg.dataset.w * 3) return;
    changeView(svg, x + (w - nw) / 2, y + (h - nh) / 2, nw, nh);
  }
  actions.zoom = zoom;
  function graphGestures(m) {
    let drag;
    m.el.addEventListener("pointerdown", e => {
      const svg = e.target.closest(".sc-map");
      if (!svg || e.target.closest(".sc-node")) return;
      const matrix = svg.getScreenCTM();
      if (!matrix) return;
      const b = svg.viewBox.baseVal;
      drag = {
        svg,
        id: e.pointerId,
        x: e.clientX,
        y: e.clientY,
        left: b.x,
        top: b.y,
        w: b.width,
        h: b.height,
        scale: matrix.a
      };
      svg.setPointerCapture(e.pointerId);
    });
    m.el.addEventListener("pointermove", e => {
      if (drag && e.pointerId === drag.id) changeView(drag.svg, drag.left - (e.clientX - drag.x) / drag.scale, drag.top - (e.clientY - drag.y) / drag.scale, drag.w, drag.h);
    });
    ["pointerup", "pointercancel", "lostpointercapture"].forEach(t => m.el.addEventListener(t, () => drag = null));
    m.el.addEventListener("keydown", e => {
      if (!e.target.matches("svg.sc-map")) return;
      const op = {
        ArrowLeft: "left",
        ArrowRight: "right",
        ArrowUp: "up",
        ArrowDown: "down",
        "+": "in",
        "=": "in",
        "-": "out",
        Home: "fit"
      }[e.key];
      if (op) {
        e.preventDefault();
        zoom(m, op);
      }
    });
  }
  function refList(graphObj) {
    return entries(graphObj.edges).map(e => ({
      from: e.from || e.source,
      to: e.to || e.target,
      relation: e.relation || ""
    }));
  }
  function evidenceDiff(m) {
    const s = m.s,
      d = s.evidenceDiff;
    const dates = form("evidenceDiff", fields(instantField("before", "Первый срез оснований", d?.before, true) + instantField("after", "Второй срез оснований", d?.after, true)), "Сопоставить основания");
    if (!d) return dates;
    const rows = d.rows;
    return dates + stats([["Добавлено", rows.filter(r => !r.a).length], ["Изменилось", rows.filter(r => r.a && r.b).length], ["Выбыло", rows.filter(r => !r.b).length]]) + table(["Основание", "Было", "Стало", "Срез"], rows.map(r => [text((r.b || r.a).label), text(tr(r.a?.status || "—")), text(tr(r.b?.status || "—")), action("diffNode", "Открыть узел", (r.b ? d.after : d.before) + "|" + (r.b || r.a).id, "sc-link")]));
  }
  submissions.evidenceDiff = async (m, p) => {
    if (p.before === p.after || Date.parse(p.before) > Date.parse(p.after)) throw Error("Первый срез должен предшествовать второму.");
    const [a, b] = await Promise.all([rpc("evidence", {
      asset_id: m.aid,
      as_of: p.before
    }), rpc("evidence", {
      asset_id: m.aid,
      as_of: p.after
    })]);
    const first = new Map(a.nodes.map(n => [n.id, n])),
      last = new Map(b.nodes.map(n => [n.id, n]));
    const keys = new Set([...first.keys(), ...last.keys()]);
    const rows = [...keys].map(id => ({
      a: first.get(id),
      b: last.get(id)
    })).filter(r => !r.a || !r.b || r.a.status !== r.b.status || r.a.version !== r.b.version);
    m.s.evidenceDiff = {
      ...p,
      rows
    };
    show(m, drawEvidence(m));
    report(m, "Срезы оснований сопоставлены.");
  };
  actions.diffNode = async (m, v) => {
    const [cut, id] = v.split("|");
    m.s.cutoff = cut;
    m.s.selected = id;
    m.s.evidenceFilter = "";
    m.s.evidenceType = "";
    await load(m);
  };
  function drawEvidence(m) {
    const g = m.graph,
      nodes = entries(g.nodes),
      edges = refList(g);
    const filter = m.s.evidenceFilter.toLocaleLowerCase("ru");
    const subset = nodes.filter(n => (!m.s.evidenceType || n.type === m.s.evidenceType) && (!filter || [n.label, n.id, n.status, n.data?.locator].join(" ").toLocaleLowerCase("ru").includes(filter)));
    const selected = subset.find(n => n.id === m.s.selected) || subset.find(n => n.type === "ClaimVersion") || subset[0];
    m.s.selected = selected?.id || "";
    const connected = edges.filter(e => e.from === selected?.id || e.to === selected?.id);
    const nearIds = new Set([selected?.id, ...connected.flatMap(e => [e.from, e.to])]);
    const vicinity = nodes.filter(n => nearIds.has(n.id));
    const index = new Map(nodes.map(n => [n.id, n]));
    const query = form("evidenceFilter", fields(select("kind", "Тип узла", [["", "Все типы"], ...new Set(nodes.map(n => n.type))], m.s.evidenceType) + field("query", "Найти узел", m.s.evidenceFilter, "search") + instantField("as_of", "Срез доказательств", m.s.cutoff)), "Применить");
    const edgeTable = table(["Откуда", "Связь", "Куда"], connected.map(e => [action("evidenceJump", index.get(e.from)?.label || e.from, e.from, "sc-link"), text(e.relation), action("evidenceJump", index.get(e.to)?.label || e.to, e.to, "sc-link")]), "Рёбра выбранного узла");
    let inspector = bare("Узел не выбран.");
    if (selected) {
      const o = selected,
        d = o.data || {},
        link = o.url || d.url;
      const id = o.id;
      inspector = '<div class="sc-titlebar"><h3>' + text(o.label) + '</h3>' + pill(o.status || o.type) + '</div>' + kv([["Тип", tr(o.type)], ["ID", o.id], ["Версия", o.version ?? d.version], ["Локатор", o.locator || d.locator], ["SHA-256", o.hash || d.hash || d.source_hash]]) + (d.text ? note(d.text) : "") + (link ? '<p>' + ext(link, "Открыть первичный документ ↗") + '</p>' : "") + fold("Данные узла", pretty(o));
      if (o.type === "Calculation" && !m.s.cutoff) {
        inspector += '<div class="sc-actions">' + action("recalcPreview", "Предпросмотр пересчёта", o.id) + '</div>';
        const r = m.s.recalc;
        if (r?.previous_id === o.id) {
          const old = r.old_summary || {},
            next = r.new_summary || {},
            keys = [...new Set([...Object.keys(old), ...Object.keys(next)])];
          inspector += pill(r.status) + (r.status === "blocked" ? note("Пересчёт заблокирован. Требуется новая проверка основания.") + pretty(r.blockers) : r.status === "unchanged" ? note("Входы и сохранённая версия актуальны.") : note("Предпросмотр изменения входов для сохранённого расчёта.") + fold("Изменения входов", pretty(r.changed_inputs)) + table(["Показатель", "Было", "Пересчитано"], keys.filter(k => old[k] !== next[k]).map(k => [text(tr(k)), text(fmt(old[k])), text(fmt(next[k]))])) + fold("Границы идентификации до и после", pretty([r.old_bounds, r.new_bounds])) + (r.old_ledger || r.new_ledger ? fold("Денежный и материальный баланс до и после", pretty([r.old_ledger, r.new_ledger])) : "") + action("recalcAccept", "Принять пересчёт как новую версию", o.id, "sc-primary"));
        }
      }
      if (o.type === "ClaimVersion" && !m.s.cutoff) inspector += fold("Предложить исправление области", form("scopeReview", '<input type="hidden" name="claim_id" value="' + text(id) + '">' + fields(area("corrected_scope", "Предлагаемая область · JSON", JSON.stringify(Object.fromEntries(Object.entries(d.scope || d.fact?.scope || {}).filter(([, v]) => typeof v === "string")), null, 2), "required") + area("reason", "Причина исправления", "", "required maxlength=2500")), "Зарегистрировать исправление"));
      if (o.type === "ClaimVersion" && o.status === "accepted" && !m.s.cutoff) {
        inspector += form("challenge", '<input type="hidden" name="claim_id" value="' + text(id) + '">' + area("reason", "Основание оспаривания", "", "required maxlength=4000"), "Оспорить утверждение");
        inspector += fold("Связать с параметром", form("bind", '<input type="hidden" name="claim_id" value="' + text(id) + '">' + fields(select("target", "Параметр и единица", Object.entries(units).map(([k, u]) => [k, tr(k) + " · " + u])) + select("kind", "Тип основания", [["assumption", "Условное допущение"], ["exact", "Точное соответствие"]]) + field("value", "Числовое значение", "", "number", "required step=any min=0") + area("reason", "Обоснование", "", "required")), "Сохранить связь"));
      }
    }
    return panel("Выбор основания", query) + stats([["Узлов в выборке", subset.length], ["Всего связей", edges.length], ["Редакция досье", g.revision]]) + '<div class="sc-grid"><div>' + panel("Окрестность выбранного узла", graph(m, vicinity, connected, selected?.id, "evidence", "Граф оснований") + desc("Один переход от выбранного узла. Стрелка задаёт направление связи. Отбор определяет список доступных для выбора узлов.") + fold("Список связей", edgeTable)) + '</div>' + panel("Инспектор основания", inspector, "sc-inspect") + '</div>' + panel("Индекс узлов", '<div class="sc-workset">' + table(["Узел", "Тип", "Состояние"], subset.map(n => [action("evidenceNode", n.label, n.id, "sc-link"), text(tr(n.type)), pill(n.status || "unknown")]), "Индекс узлов") + '</div>') + panel("Сравнение версий оснований", evidenceDiff(m)) + exportPanel(m, m.s.cutoff);
  }
  loaders.evidence = async m => {
    m.graph = await rpc("evidence", {
      asset_id: m.aid,
      ...(m.s.cutoff ? {
        as_of: m.s.cutoff
      } : {})
    });
    return drawEvidence(m);
  };
  actions.evidenceJump = (m, id) => {
    m.s.evidenceType = "";
    m.s.evidenceFilter = "";
    m.s.selected = id;
    show(m, drawEvidence(m));
  };
  actions.evidenceNode = (m, id) => {
    m.s.selected = id;
    const n = m.graph.nodes.find(x => x.id === id);
    if (!n) return;
    const q = m.s.evidenceFilter.toLocaleLowerCase("ru");
    if (m.s.evidenceType && m.s.evidenceType !== n.type || q && ![n.label, n.id, n.status, n.data?.locator].join(" ").toLocaleLowerCase("ru").includes(q)) return actions.evidenceJump(m, id);
    show(m, drawEvidence(m));
  };
  submissions.evidenceFilter = async (m, p) => {
    m.s.evidenceType = p.kind || "";
    m.s.evidenceFilter = p.query || "";
    m.s.cutoff = p.as_of || "";
    await load(m);
  };
  for (const name of ["challenge", "bind"]) submissions[name] = async (m, p) => {
    if (name === "bind") {
      p.unit = units[p.target];
      const prev = entries(m.graph.nodes).filter(n => n.type === "ParameterBinding" && n.data?.kind !== "derived_interval" && n.data?.target === p.target && (!n.logical_key || n.logical_key === p.target)).sort((a, b) => b.version - a.version)[0];
      if (prev) p.previous_id = prev.id;
      if (p.kind === "exact") p.scope = m.graph.nodes.find(n => n.id === p.claim_id)?.data?.fact?.scope;
    }
    await rpc(name, {
      ...p,
      asset_id: m.aid,
      request_id: rid()
    });
    await load(m);
    report(m, name === "challenge" ? "Оспаривание зарегистрировано. Проверьте состояния зависимых узлов." : "Связь с параметром сохранена.");
  };
  function methodGatePanel(m) {
    const c = m.clin,
      s = m.s,
      gate = s.gateResult;
    const methods = [["direct", "Прямое сравнение"], ["indirect", "Якорное непрямое сравнение"], ["nma", "Сетевой метаанализ"], ["maic", "MAIC"], ["stc", "STC"], ["transport", "Перенос эффекта"], ["rmst", "Ограниченное среднее время выживания"], ["surrogate", "Суррогатная конечная точка"]];
    const valScope = Object.fromEntries(["population", "intervention", "comparator", "endpoint", "time_zero", "horizon", "intercurrent_strategy", "summary_measure", "effect_scale"].map(k => [k, c.scope?.[k] ?? null]));
    const prev = s.gateInputs || {};
    return panel("Условия допустимости сравнения", form("methodGate", fields(select("method", "Метод сравнения", methods, prev.method || "direct") + area("target_scope", "Целевая область сравнения · JSON", JSON.stringify(prev.target_scope || valScope, null, 2), "required") + area("evidence", "Проверенные предпосылки · JSON", JSON.stringify(prev.evidence || {}, null, 2), "required")), "Проверить допустимость") + (gate ? pill(gate.status) + note(gate.limit) + kv([["Требуемые предпосылки", gate.required_evidence], ["Невыполненные условия", gate.reasons], ["Оценка эффекта", gate.effect_estimate]]) : ""));
  }
  submissions.methodGate = async (m, p) => {
    const a = {
      method: p.method,
      source_scope: m.clin.scope || {},
      target_scope: JSON.parse(p.target_scope),
      evidence: JSON.parse(p.evidence)
    };
    m.s.gateResult = await rpc("method_gate", a);
    m.s.gateInputs = a;
    show(m, drawClinical(m));
    report(m, tr(m.s.gateResult.status));
  };
  actions.recalcPreview = async (m, id) => {
    m.s.recalc = await rpc("recalculate", {
      asset_id: m.aid,
      calculation_id: id,
      accept_changes: false
    });
    show(m, drawEvidence(m));
    report(m, "Предпросмотр пересчёта загружен.");
  };
  actions.recalcAccept = async (m, id) => {
    const r = await rpc("recalculate", {
      asset_id: m.aid,
      calculation_id: id,
      accept_changes: true,
      request_id: rid()
    });
    m.s.recalc = null;
    m.s.selected = r.calculation_id || id;
    m.s.evidenceFilter = "";
    m.s.evidenceType = "";
    await load(m);
    report(m, "Сохранена версия пересчёта " + (r.calculation_id || "") + ".");
  };
  submissions.scopeReview = async (m, p) => {
    const corrected_scope = JSON.parse(p.corrected_scope);
    await rpc("scope_review", {
      asset_id: m.aid,
      claim_id: p.claim_id,
      reason: p.reason,
      corrected_scope,
      request_id: rid()
    });
    await load(m);
    report(m, "Изменение области передано на проверку.");
  };
  function geometryPanel(m) {
    const g = m.s.geometry;
    if (!g) return panel("Пересечение клинических когорт", desc("Допустимость пересечения проверяется по критериям включения и границам признаков. Отдельно оценивается число подходящих среди представленных уникальных пациентов.") + action("geometryExample", "Открыть учебную геометрию когорт"));
    const rel = g.relation || {},
      regions = g.regions || {},
      obs = g.observed || {},
      counts = obs.counts || {},
      names = {
        left_only: "Только A",
        intersection: "Пересечение A и B",
        right_only: "Только B",
        neither: "Вне A и B"
      };
    function cell(id) {
      const r = regions[id];
      return r ? action("geometryRegion", r.nonempty ? "Возможно" : "Пусто", id, r.nonempty ? "" : "sc-muted", 'aria-label="' + text(names[id] + ", " + (r.nonempty ? "возможно" : "пусто")) + '"') : "—";
    }
    const cur = m.s.geometryRegion || "intersection",
      sel = regions[cur];
    const geometryTable = '<div class="sc-scroll" tabindex="0" role="region" aria-label="Разбиение пространства критериями A и B"><table><thead><tr><th scope="col">Критерии</th><th scope="col">B выполняется</th><th scope="col">B не выполняется</th></tr></thead><tbody><tr><th scope="row">A выполняется</th><td>' + cell("intersection") + '</td><td>' + cell("left_only") + '</td></tr><tr><th scope="row">A не выполняется</th><td>' + cell("right_only") + '</td><td>' + cell("neither") + '</td></tr></tbody></table></div>';
    return panel("Пересечение клинических когорт", (g.reason ? note(g.reason) : "") + note("Учебное пространство заданных признаков. Существование допустимого сочетания определяют правила модели.") + geometryTable + kv([["Тип отношения", rel.kind], ["A входит в B", tr(rel.left_subset_right)], ["B входит в A", tr(rel.right_subset_left)], ["Непересекающиеся", tr(rel.disjoint)]]) + (sel ? fold(names[cur] + " · допустимое сочетание", sel.nonempty ? pretty(sel.witness) : bare("При указанных условиях область пуста.")) : "") + stats([["Уникальных пациентов в наборе", obs.distinct_patients], ["Конфликты наблюдений", Array.isArray(obs.conflicts) ? obs.conflicts.length : obs.conflicts]]) + table(["Когорта в представленном наборе", "Нижняя граница, чел.", "Верхняя граница, чел."], Object.entries(counts).map(([k, v]) => [text({
      left: "A",
      right: "B",
      intersection: "A ∩ B",
      union: "A ∪ B"
    }[k] || k), text(fmt(v.lower)), text(fmt(v.upper))])) + fold("Критерии, область и обезличенные записи", form("geometry", area("inputs", "Формальная модель и данные · JSON", JSON.stringify(g.inputs, null, 2), "required"), "Рассчитать пересечение")) + fold("Классификация пациентов", pretty(obs.patients || [])));
  }
  actions.geometryExample = async m => {
    m.s.geometry = await rpc("cohort_geometry", {});
    show(m, drawClinical(m));
    report(m, "Учебное пространство рассчитано.");
  };
  actions.geometryRegion = (m, id) => {
    m.s.geometryRegion = id;
    show(m, drawClinical(m));
    const h = [...m.content.querySelectorAll("details")].find(d => d.querySelector("summary")?.textContent.endsWith("· допустимое сочетание"));
    if (h) h.open = true;
  };
  submissions.geometry = async (m, p) => {
    m.s.geometry = await rpc("cohort_geometry", JSON.parse(p.inputs));
    show(m, drawClinical(m));
    report(m, "Пересечение пересчитано.");
  };
  function clinicalResult(c) {
    return stats([["Всего пациентов", c.total], ["Обследовано", c.tested], ["Тест положительный", c.positive], ["Границы числа положительных", c.bounds?.map(fmt).join(" – ")]]) + '<div role="img" aria-label="Результаты обследований" class="sc-band">' + [[c.positive, ""], [c.tested - c.positive, "sc-band-other"], [c.untested, "sc-band-unknown"]].map(([n, cl]) => '<span class="' + cl + '" style="width:' + (c.total ? n / c.total * 100 : 0) + '%"></span>').join("") + '</div>' + desc("Положительный результат · отрицательный результат · без обследования. " + c.assumption);
  }
  function protocolLink(src) {
    if(!src || !src.url) return bare("Локатор отсутствует.");
    return '<span class="sc-protocol-ref">'+ext(src.url,src.locator || "ClinicalTrials.gov") + (src.hash?'<small>SHA-256 · '+text(src.hash)+'</small>':"")+'</span>';
  }
  function clinicalDateForm(m){
    return form("clinicalDate",fields(field("as_of","Дата клинического среза",m.s.clinDate||"","date")),"Открыть срез");
  }
  function protocolStudySelect(clin){
    const choices=entries(clin.available_studies).map(row=>typeof row==="string"?[row,row]:[row.study_id||row.nct||row.id,row.label||row.study_id||row.nct||row.id]);
    return (choices.length>1||clin.status==="study_selection_required"&&choices.length)?form("protocolStudy",fields(select("study_id","Протокол исследования",choices,clin.study_id||choices[0][0])),"Открыть протокол"):"";
  }
  function registryProtocol(m){
    const c=m.clin,facts=entries(c.protocol_facts),outcomes=entries(c.planned_outcomes),arms=entries(c.arms);
    const dates=clinicalDateForm(m),selectStudy=protocolStudySelect(c);
    if(c.status==="study_selection_required")return panel("Клинический профиль",dates+note("В данном досье обнаружено несколько протоколов. Выберите регистрационный номер для проверки популяции и исходов.")+selectStudy);
    if(c.status!=="protocol_documented")return panel("Клинический профиль",dates+selectStudy+note("Для выбранного исследования на этом срезе нет доступного архивного протокола.")+list(c.unknowns));
    const enrollment=facts.find(f=>f.role==="enrollment_count");
    const unknown=bare("В архивной записи соответствующие поля отсутствуют.");
    const treatment=c.semantic_binding||{};
    const src=c.provenance?.[0]||c.archived_sources?.[0]||facts.find(x=>x.source)?.source;
    const enrolled=enrollment ? fmt(enrollment.value)+" "+tr(enrollment.unit||"participants") : "Не указано";
    const category=v=>({primary:"Первичная",secondary:"Вторичная",other:"Другая предзаданная"})[v]||tr(v);
    const factRows=facts.filter(f=>["registry_admin","registered_design","registered_condition","intervention_label"].includes(f.role)).map(f=>[
      text(f.label),text(displayTerms(f.value)||val(f.value)),protocolLink(f.source)
    ]);
    const eligibility=c.eligibility||{},rules=entries(eligibility.structured_rules),excerpts=entries(eligibility.original_excerpts);
    return panel("Клинический профиль",dates+selectStudy+stats([["Регистр",c.study_id],["Первичный источник","ClinicalTrials.gov"],[enrollment?.enrollment_type?tr(enrollment.enrollment_type):"Набор",enrolled],["Заявлено исходов",outcomes.length]])+
      (src?'<p>'+ext(src.url,"Открыть регистрацию ClinicalTrials.gov")+'</p>':"")+fold("Версия источника",kv([["Локатор",src?.locator],["Локальный снимок",src?.captured],["Первое наблюдение версии",src?.version_observed_at],["SHA-256",src?.hash]])))+
      panel("Дизайн по реестру",factRows.length?table(["Поле", "Записано в протоколе", "Источник"],factRows):unknown)+
      panel("Популяция и набор",(enrollment?kv([["Набор",enrolled],["Тип количества",tr(enrollment.enrollment_type||"unknown")]])+protocolLink(enrollment.source):bare("Число участников не указано."))+
        (rules.length?table(["Структурированный критерий","Значение","Локатор"],rules.map(r=>[text(tr(r.field)),text(displayTerms(r.value)||val(r.value)),protocolLink(r.source)])):bare("Структурированные критерии отбора не установлены."))+
        (excerpts.length?fold("Фрагменты критериев участия",table(["Раздел", "Критерий в источнике", "Локатор"],excerpts.map(e=>[text(e.section==="inclusion"?"Включение":"Исключение"),text(e.text),protocolLink(e.source)]))):"")+
        desc(eligibility.complete?"Доступна полная структурированная запись критериев.":"Структурировано только то, что указано в доступных полях реестра. Полный текст критериев доступен в карточке исследования."))+
      panel("Группы протокола",arms.length?table(["Группа","Тип / роль","Названия вмешательств","Источник"],arms.map(a=>[text(a.label),text(displayTerms(a.type)||displayTerms(a.role?.toUpperCase())||"Не указано"),text(entries(a.intervention_names).join(", ")||"Не указано"),protocolLink(a.source)])):unknown)+
      panel("Запланированные исходы",outcomes.length?table(["Категория","Название исхода","Горизонт измерения","Локаторы"],outcomes.map(o=>[text(category(o.category)),text(o.measure),text(o.time_frame||"Не указан"),protocolLink(o.source)+(o.time_frame_source?.locator&&o.time_frame_source.locator!==o.source?.locator?'<br>'+ext(o.time_frame_source.url,o.time_frame_source.locator):"")])):unknown)+
      panel("Опубликованные оценки",kv([["Статистический estimand",treatment.estimand??"Не установлен"],["Оценка эффекта лечения",treatment.treatment_effect??"Нет в данном извлечении"],["Перенос на целевую популяцию",treatment.population_transfer??"Не установлен"]])+
        desc("Набор относится к участникам исследования. Названия запланированных исходов описывают измерения. Для численной оценки эффекта нужны опубликованные результаты с анализируемыми группами и знаменателями."))+
      (entries(c.registry_signals).length?panel("Сигналы реестра",table(["Сигнал","Основание"],c.registry_signals.map(r=>[text(r.label||tr(r.code)),protocolLink(r.source)]))):"");
  }
  submissions.protocolStudy=async(m,p)=>{m.s.protocolStudy=p.study_id;await load(m)};
  function drawClinical(m) {
    const c = m.clin;
    if(c.kind==="registry_protocol"||c.status==="study_selection_required")return registryProtocol(m)+clinicalTools(m);
    const g = c.graph || {},
      nodes = entries(g.nodes).map(n => ({
        ...n,
        type: n.kind
      }));
    const obs = entries(c.observations),
      selected = nodes.find(n => n.id === m.s.clinNode) || nodes.find(n => n.kind === "trial") || nodes[0];
    const node = obs.find(n => n.id === selected?.id);
    const inspector = node ? kv([["Значение", node.value], ["Единица", node.unit], ["Знаменатель", node.denominator], ["Популяция", node.population], ["95% ДИ", node.ci95], ["Локатор", node.source?.locator]]) + ext(node.source?.url,c.kind==="verified_primary_publication"?"Открыть первичную публикацию ↗":"Открыть документ FDA ↗") : selected ? kv([["Объект", selected.label], ["Тип", tr(selected.kind)], ["Связи", refList(g).filter(e => e.from === selected.id || e.to === selected.id).map(e => e.relation)]]) : bare("Нет данных для текущего среза.");
    return panel("Клинический профиль", form("clinicalDate", fields(field("as_of", "Дата клинического среза", m.s.clinDate || "", "date")), "Открыть срез") + stats([["Исследование", c.status === "documented" ? c.study_id : null], c.kind?.includes("publication")?["Первичный источник","Публикация · PubMed"]:["Регистрационное решение FDA · США", c.status === "documented" ? c.regulatory_action_date : null], ["Наблюдения", obs.length]]) + fold("Популяция, вмешательство и исход", kv(Object.entries(c.scope || {})))) + '<div class="sc-grid">' + panel("Связи исследования", graph(m, nodes, refList(g), selected?.id, "clinical", "Клинический граф") + fold("Табличный список узлов", table(["Узел", "Тип"], nodes.map(n => [action("clinicalNode", n.label, n.id, "sc-link"), text(tr(n.kind))])))) + panel("Инспектор клинического узла", inspector, "sc-inspect") + '</div>' + panel("Наблюдения в первичном документе", table(["Показатель", "Значение", "Популяция / знаменатель", "Локатор"], obs.map(o => [action("clinicalNode", o.label, o.id, "sc-link"), text(val(o.value) + " " + o.unit), text(o.population) + '<small>N = ' + text(val(o.denominator)) + '</small>', ext(o.source?.url, o.source?.locator)])) + fold("Ограничения интерпретации", list(c.unknowns)) + fold("Проверки привязки", pretty(c.bindings))) + clinicalTools(m);
  }
  function clinicalTools(m){
    const co = m.s.cohort || {
      total: 1000,
      tested: 500,
      positive: 150,
      perfect_test: true
    };
    const cohortForm = form("cohort", fields(field("total", "Всего пациентов", co.total, "number", "required min=0 step=1") + field("tested", "Обследовано", co.tested, "number", "required min=0 step=1") + field("positive", "Положительный результат", co.positive, "number", "required min=0 step=1") + select("perfect_test", "Точность теста", [["true", "Идеальная у обследованных"], ["false", "Не установлена"]], String(co.perfect_test))), "Рассчитать границы");
    const saved = entries(m.clinGraph?.nodes).filter(n => n.type === "ClinicalCohort" && (!n.logical_key || n.logical_key === "annual_cohort")).sort((a, b) => b.version - a.version)[0];
    const versioned = m.s.cohortResult?.perfect_test && !m.s.clinDate ? form("saveCohort", note("Будет сохранён последний рассчитанный набор: " + fmt(co.total) + " пациентов, " + fmt(co.tested) + " обследованных, " + fmt(co.positive) + " с положительным тестом. Перенос этого набора в годовой приток — допущение оператора.") + fields(field("year", "Год входа когорты", saved?.data?.year || new Date().getFullYear(), "number", "required min=1900 max=2200 step=1") + area("reason", "Основание переноса в годовую популяцию", "", "required maxlength=2500")), "Сохранить версию когорты") : "";
    const latest = saved && !m.s.clinDate ? kv([["Версия годовой когорты", saved.version], ["Год", saved.data?.year], ["Обоснование", saved.data?.rationale]]) + action("openCohortModel", "Открыть границы в экономике", saved.id) : "";
    return panel("Идентификация когорты", note("Учебный пример. Введите агрегированные количества и укажите предположение о точности теста.") + cohortForm + (m.s.cohortResult ? clinicalResult(m.s.cohortResult) : "") + versioned + latest) + geometryPanel(m) + methodGatePanel(m);
  }
  loaders.clinical = async m => {
    [m.clin, m.clinGraph] = await Promise.all([rpc("clinical", {
      asset_id: m.aid,
      ...(m.s.protocolStudy?{study_id:m.s.protocolStudy}:{}),
      ...(m.s.clinDate ? {
        as_of: m.s.clinDate
      } : {})
    }), rpc("evidence", {
      asset_id: m.aid,
      ...(m.s.clinDate ? {
        as_of: m.s.clinDate
      } : {})
    })]);
    return drawClinical(m);
  };
  actions.clinicalNode = (m, id) => {
    m.s.clinNode = id;
    show(m, drawClinical(m));
  };
  submissions.clinicalDate = async (m, p) => {
    m.s.clinDate = p.as_of || ""; m.s.protocolStudy="";
    await load(m);
  };
  submissions.cohort = async (m, p) => {
    p.perfect_test = p.perfect_test === "true";
    m.s.cohortResult = await rpc("cohort", p);
    m.s.cohort = p;
    show(m, drawClinical(m));
    report(m, "Границы пересчитаны.");
  };
  submissions.saveCohort = async (m, p) => {
    const prev = entries(m.clinGraph.nodes).filter(n => n.type === "ClinicalCohort" && (!n.logical_key || n.logical_key === "annual_cohort")).sort((a, b) => b.version - a.version)[0];
    const r = await rpc("cohort/save", {
      ...m.s.cohort,
      ...p,
      asset_id: m.aid,
      request_id: rid(),
      ...(prev ? {
        previous_id: prev.id
      } : {})
    });
    m.s.bindingId = r.binding_id;
    await load(m);
    report(m, "Сохранена годовая когорта с границами " + r.bounds.map(fmt).join(" – ") + ".");
  };
  actions.openCohortModel = (m, id) => {
    const edge = m.clinGraph.edges.find(e => e.from === id && m.clinGraph.nodes.some(n => n.id === e.to && n.type === "ParameterBinding"));
    const n = m.clinGraph.nodes.find(x => x.id === edge?.to);
    if (!n || !["accepted", "conditional"].includes(n.status)) return report(m, "Связь требует пересмотра.", true);
    m.s.bindingId = n.id;
    applyCohort(m, n);
    location.hash = routeUrl("economics", m.aid);
  };
  function applyCohort(m, node) {
    const q = node.data;
    m.s.econInputs = {
      case_id: "C",
      scenario: m.s.econInputs.scenario || "BASE",
      population: q.counts.total,
      tested: q.counts.tested,
      positive: q.counts.positive,
      start_year: q.year
    };
    m.s.endpointIndex = 0;
  }
  actions.applyBinding = async (m, id) => {
    const node = m.econGraph.nodes.find(n => n.id === id);
    applyCohort(m, node);
    m.s.bindingId = id;
    await load(m);
    report(m, "Календарь пересчитан по границам годовой когорты.");
  };
  function drawRuns(m) {
    const s = m.s,
      r = m.run,
      rs = m.runList;
    const runOpts = rs.map(i => [i.id, [i.mode, i.policy, tr(i.status), String(i.id).slice(0, 12)].join(" · ")]);
    const setup = form("runCreate", fields(select("mode", "Режим исследования", ["FAST", "DEEP", "COMPARE", "UPDATE", "MONITOR", "AS-OF", "BENCHMARK"], s.runForm?.mode || "FAST", 'data-sc-change="mode"') + select("policy", "Политика", Object.entries(m.runCaps.policies).map(([v, n]) => [v, v + " · " + n]), s.runForm?.policy || "W") + field("budget", "Лимит работы, ед.", s.runForm?.budget || 32, "number", "min=1 step=1 required") + field("cutoff", "Срез AS-OF", s.runForm?.cutoff || "", "date") + select("parent_id", "Исходный прогон", [["", "Без родителя"], ...runOpts], s.runForm?.parent_id || "") + select("verify_full", "Контроль UPDATE", [["false", "Инкрементальный"], ["true", "С полным пересчётом"]], String(s.runForm?.verify_full || false))) + fold("Вопрос и область применимости", fields(field("question", "Исследовательский вопрос", s.runForm?.question || "") + select("route", "Продуктовый маршрут", m.runCaps.routes.map(r => [r, tr(r)]), s.runForm?.route || "license_import") + field("company", "Компания", s.runForm?.company || "") + field("site", "Площадка", s.runForm?.site || "") + field("territory", "Территория", s.runForm?.territory || "RU") + field("population", "Целевая популяция", s.runForm?.population || "") + field("horizon", "Горизонт", s.runForm?.horizon || ""))) + fold("Получение публичных данных", fields(select("acquisition", "Режим получения", [["frozen", "Только локальные снимки"], ["public_registry", "Обновить запись ClinicalTrials.gov"],["public_registry_protocol","Обновить метаданные протокола ClinicalTrials.gov"]], s.runForm?.acquisition || "frozen") + field("public_record_id", "Регистрационный номер NCT", s.runForm?.public_record_id || "", "text", 'pattern="NCT[0-9]{8}" placeholder="NCT00000000"') + field("max_requests", "Лимит сетевых запросов", s.runForm?.max_requests || 1, "number", "min=1 max=3 step=1") + select("auto_advance", "Исполнение", [[0, "Управлять шагами вручную"], [1, "Продвигать автоматически"]], s.runForm?.auto_advance ? 1 : 0)) + desc("Публичное обновление доступно для FAST, DEEP, UPDATE и MONITOR без исторического среза. В реестр передаётся только запрос к выбранной записи.")), "Создать прогон");
    let result = panel("Новый прогон", setup);
    if (runOpts.length) result += panel("Сохранённые прогоны", select("run_id", "Открыть прогон", runOpts, r?.id, 'data-sc-change="run"'));
    if (!r) return result + bare("Для этого досье пока нет прогонов.");
    const st = r.state || {},
      budget = st.B || {},
      tasks = entries(r.tasks),
      events = entries(r.events),
      res = r.result || {};
    const ready = ["queued", "running"].includes(r.status),
      paused = r.status === "paused";
    const controls = '<div class="sc-actions">' + (ready ? action("runOp", "Выполнить один шаг", "advance", "sc-primary") + action("runOp", "Выполнить пакет шагов", "batch") + action("runOp", "Пауза", "pause") : "") + (paused ? action("runOp", "Продолжить", "resume", "sc-primary") : "") + (ready || paused ? action("runOp", "Остановить прогон", "cancel") : "") + action("retry", "Обновить состояние") + '</div>';
    const selTask = tasks.find(t => t.id === s.taskId) || tasks[0];
    const edges = tasks.flatMap(t => entries(t.dependencies || t.depends_on || t.deps).map(k => tasks.find(n => n.id === k || n.domain === k && n.branch === t.branch)).filter(Boolean).map(n => ({
      from: n.id,
      to: t.id,
      relation: "зависит от"
    })));
    const nodes = tasks.map(t => ({
      id: t.id,
      label: t.domain || t.kind || t.id,
      status: t.status,
      type: t.branch
    }));
    const eventRows = events.filter(e => !s.eventText || JSON.stringify(e).toLowerCase().includes(s.eventText.toLowerCase()));
    result += panel("Состояние и бюджет", '<div class="sc-titlebar"><b>' + text(r.mode + " / " + r.policy) + '</b>' + pill(r.status) + '</div>' + stats([["Лимит, ед.", budget.cap ?? r.budget], ["Израсходовано", budget.spent], ["Резерв аудита", budget.audit_reserve], ["Доступно", budget.available]]) + controls + (Object.keys(res).length ? note([tr(res.disposition || r.status), res.stop_reason || r.stop_reason, res.revision_condition].filter(Boolean).join(" · ")) + fold("Результат и открытые вопросы", pretty(res)) : "") + fold("Полное состояние исследования", pretty(st)));
    const acq = r.acquisition;
    if (acq?.mode === "public_registry") {
      result += panel("Получение записи ClinicalTrials.gov", kv([["Режим", tr(acq.status)], ["Запросов / лимит", fmt(acq.requests) + " / " + fmt(acq.cap)], ["Покрытие", acq.coverage], ["Нормализованный снимок", acq.normalized_snapshot_hash], ["SHA-256 ответа", acq.artifact_hash]]) + (acq.record_url ? ext(acq.record_url, "Открыть запись реестра") : "") + table(["Попытка", "Статус", "HTTP", "мс", "Байт", "Причина"], entries(acq.receipts).map(q => [q.number, tr(q.state), q.http_status, q.elapsed_ms, q.body_bytes, q.reason].map(v => text(fmt(v))))) + (acq.artifact_hash ? action("acquisitionArtifact", "Скачать ответ реестра", acq.artifact_hash) : ""));
    }
    if (res.comparison) {
      const comp = res.comparison;
      result += panel("Сопоставление политик", table(["Ветка / политика", "Израсходовано / лимит", "Выполнено", "Переиспользовано", "Пропущено", "Вывод"], Object.entries(comp.branches || {}).map(([k, b]) => [text(k + " / " + b.policy), text(fmt(b.budget?.spent) + " / " + fmt(b.budget?.cap)), text(entries(b.executed).length), text(entries(b.reused).length), text(entries(b.skipped).length), text(tr(b.disposition))])) + desc("Ветви используют один замороженный набор сведений. Единица ресурса — локальная детерминированная попытка задания."));
    }
    if (res.delta) result += panel("Пересмотр относительно исходного прогона", kv(Object.entries(res.delta)));
    result += '<div class="sc-grid">' + panel("Граф заданий", graph(m, nodes, edges, selTask?.id, "task", "Зависимости заданий") + desc("Рёбра соответствуют сохранённым зависимостям. Порядок событий указан в журнале.") + fold("Список заданий", table(["Задание", "Ветка", "Статус", "Стоимость"], tasks.map(t => [action("taskNode", t.domain || t.id, t.id, "sc-link"), text(t.branch), pill(t.status), text(fmt(t.cost))])))) + panel("Инспектор задания", selTask ? kv([["Вопрос", selTask.question], ["ID", selTask.id], ["Домен", selTask.domain], ["Ветка", selTask.branch], ["Статус", tr(selTask.status)], ["Попытки", selTask.attempts], ["Стоимость", selTask.cost]]) + fold("Результат задания", pretty(selTask)) : bare("Задания ещё не сформированы."), "sc-inspect") + '</div>';
    return result + panel("Журнал прогона", streamPanel(m) + form("runLog", fields(field("query", "Найти событие, агента или причину", s.eventText || "", "search")), "Фильтровать") + table(["№", "Время", "Событие", "Описание"], eventRows.map(e => [text(e.seq), text(e.at), text(e.kind), text(val(e.detail))])));
  }
  function streamPanel(m) {
    return '<div class="sc-actions">' + action("runLive", m.stream ? "Остановить поток" : "Следить за журналом", "") + '</div><div data-live-journal aria-live="polite"></div>';
  }
  function stopLive(m) {
    m.stream?.controller.abort();
    m.stream = null;
    const toggle = m.el.querySelector('[data-sc-action="runLive"]');
    if (toggle) toggle.textContent = "Следить за журналом";
  }
  window.addEventListener("hashchange", () => {
    if (active?.stream && active.hash !== location.hash) stopLive(active);
  });
  function streamStatus(m, sub, noteText) {
    if (!alive(m) || m.stream !== sub) return;
    const box = m.el.querySelector("[data-live-journal]");
    if (!box) return;
    box.innerHTML = desc(noteText + " · курсор " + sub.cursor + " · " + tr(sub.status)) + (sub.rows.length ? table(["№", "Событие", "Время"], sub.rows.slice(-12).reverse().map(e => [text(e.seq), text(e.kind), text(e.at)])) : "");
  }
  async function followStream(m, sub) {
    const signal = sub.controller.signal;
    let delay = 1500;
    while (alive(m) && m.stream === sub && !signal.aborted) {
      try {
        const headers = {
          "X-Radar-UI": "1",
          "Accept": "text/event-stream",
          "Last-Event-ID": String(sub.cursor)
        };
        if (token) headers.Authorization = "Bearer " + token;
        const response = await fetch("/api/research/" + encodeURIComponent(sub.id) + "/stream?after=" + sub.cursor, {
          headers,
          signal,
          cache: "no-store"
        });
        if (response.status === 401 || response.status === 403) throw Object.assign(Error("Доступ к журналу завершён."), {
          terminal: true
        });
        if (!response.ok || !response.body) throw Error("HTTP " + response.status);
        const reader = response.body.getReader(),
          decoder = new TextDecoder();
        let pending = "";
        try {
          while (!signal.aborted) {
            const r = await reader.read();
            if (r.done) break;
            pending += decoder.decode(r.value, {
              stream: true
            }).replace(/\r/g, "");
            let stop;
            while ((stop = pending.indexOf("\n\n")) !== -1) {
              const frame = pending.slice(0, stop);
              pending = pending.slice(stop + 2);
              const lines = frame.split("\n"),
                kind = lines.find(l => l.startsWith("event:"))?.slice(6).trim();
              const body = lines.filter(l => l.startsWith("data:")).map(l => l.slice(5).trimStart()).join("\n");
              if (!kind || !body) continue;
              const parsed = JSON.parse(body);
              if (kind === "resync") {
                sub.cursor = 0;
                sub.rows = [];
                streamStatus(m, sub, "Сервер запросил повторное чтение с начала");
                break;
              }
              if (kind === "journal" && parsed.seq > sub.cursor) {
                sub.cursor = parsed.seq;
                sub.rows.push(parsed);
                if (sub.rows.length > 40) sub.rows.shift();
                streamStatus(m, sub, "Новые события");
              }
              if (kind === "checkpoint") {
                sub.status = parsed.status;
                delay = 1500;
                streamStatus(m, sub, "Синхронизировано");
                if (["completed", "cancelled", "budget_exhausted", "deadline", "failed"].includes(parsed.status)) {
                  stopLive(m);
                  await load(m);
                  report(m, "Прогон завершён: " + tr(parsed.status) + ".");
                  return;
                }
              }
            }
          }
        } finally {
          reader.releaseLock();
        }
      } catch (error) {
        if (signal.aborted || m.stream !== sub) return;
        if (error.terminal) {
          stopLive(m);
          report(m, error.message, true);
          return;
        }
        streamStatus(m, sub, "Соединение прервано. Ожидание повторного подключения");
        delay = Math.min(15000, Math.max(1500, delay * 2));
      }
      if (signal.aborted || m.stream !== sub) return;
      await new Promise(resolve => {
        const done = () => {
          clearTimeout(timer);
          signal.removeEventListener("abort", done);
          resolve();
        };
        const timer = setTimeout(done, delay);
        signal.addEventListener("abort", done, {
          once: true
        });
      });
    }
  }
  actions.runLive = (m, v, b) => {
    if (m.stream) {
      stopLive(m);
      report(m, "Получение новых событий остановлено.");
      return;
    }
    const rows = entries(m.run.events);
    const sub = {
      id: m.run.id,
      cursor: rows.length ? rows[rows.length - 1].seq : 0,
      status: m.run.status,
      rows: [],
      controller: new AbortController()
    };
    m.stream = sub;
    b.textContent = "Остановить поток";
    streamStatus(m, sub, "Подключение");
    void followStream(m, sub).catch(e => {
      if (m.stream === sub) {
        stopLive(m);
        report(m, e.message, true);
      }
    });
  };
  loaders.runs = async m => {
    const [out, caps] = await Promise.all([rpc("run/list"), rpc("run/capabilities")]);
    m.runCaps = caps;
    m.runList = entries(Array.isArray(out) ? out : out.runs).filter(r => !r.asset_id || r.asset_id === m.aid);
    const id = m.s.runId || m.runList[0]?.id;
    m.run = id ? await rpc("run/status", {
      id
    }) : null;
    return drawRuns(m);
  };
  changes.run = async (m, id) => {
    if (m.stream) stopLive(m);
    m.s.runId = id;
    await load(m);
  };
  changes.mode = (m, v, e) => {
    const f = e.form;
    f.elements.cutoff.required = v === "AS-OF";
    f.elements.parent_id.required = v === "UPDATE";
    f.elements.budget.value = v === "COMPARE" ? 60 : 32;
    if (["UPDATE", "MONITOR"].includes(v)) f.elements.policy.value = "L";
    if (!["UPDATE", "MONITOR", "COMPARE"].includes(v)) f.elements.parent_id.value = "";
  };
  submissions.runCreate = async (m, p) => {
    p.verify_full = p.verify_full === "true";
    p.auto_advance = p.auto_advance === "1";
    if (!["public_registry","public_registry_protocol"].includes(p.acquisition)) {
      delete p.public_record_id;
      delete p.max_requests;
    }
    if (p.mode !== "UPDATE") delete p.verify_full;
    const r = await rpc("run/create", {
      ...p,
      asset_id: m.aid,
      request_id: rid()
    });
    m.s.runId = r.id;
    m.s.runForm = p;
    await load(m);
    report(m, "Прогон создан.");
  };
  actions.runOp = async (m, v) => {
    const op = v === "batch" ? "advance" : v;
    await rpc("run/" + op, {
      id: m.run.id,
      expected_version: m.run.version,
      request_id: rid(),
      ...(op === "advance" ? {
        steps: v === "batch" ? 20 : 1
      } : {})
    });
    await load(m);
    report(m, "Состояние прогона обновлено.");
  };
  actions.acquisitionArtifact = async (m, hash) => {
    const a = await rpc("run/acquisition_artifact", {
      id: m.run.id,
      hash
    });
    const bytes = Uint8Array.from(atob(a.data), ch => ch.charCodeAt(0));
    if (a.hash !== hash) throw Error("Идентификатор ответа изменился.");
    if (window.crypto?.subtle) {
      const digest = await window.crypto.subtle.digest("SHA-256", bytes),
        sum = Array.from(new Uint8Array(digest), c => c.toString(16).padStart(2, "0")).join("");
      if (sum !== hash) throw Error("Контрольная сумма ответа расходится с квитанцией.");
    }
    download(new Blob([bytes], {
      type: a.mime || "application/json"
    }), hash + ".json");
  };
  actions.taskNode = (m, id) => {
    m.s.taskId = id;
    show(m, drawRuns(m));
  };
  submissions.runLog = (m, p) => {
    m.s.eventText = p.query || "";
    show(m, drawRuns(m));
  };
  function calendarMatrix(a) {
    if (!a.length) return bare("Матрица недоступна на этом срезе.");
    const max = Math.max(0, ...a.flat());
    return '<div class="sc-scroll" tabindex="0" role="region" aria-label="Когорты по месяцу начала и календарному месяцу"><table class="sc-matrix sc-calendar" style="min-width:' + Math.max(410, 92 + 36 * a[0].length) + 'px"><colgroup><col style="width:92px"><col span="' + a[0].length + '"></colgroup><thead><tr><th scope="col">Старт / месяц</th>' + a[0].map((_, i) => '<th scope="col">' + (i + 1) + '</th>').join("") + '</tr></thead><tbody>' + a.map((row, j) => '<tr><th scope="row">' + (j + 1) + '</th>' + row.map((v, i) => '<td' + (i === 12 ? ' class="sc-future"' : '') + '>' + (v ? '<button type="button" data-sc-action="matrixCell" data-value="' + j + ',' + i + '" style="--density:' + Math.round(15 + 42 * v / max) + '%" aria-label="Когорта ' + (j + 1) + ', месяц ' + (i + 1) + ', ' + text(fmt(v)) + ' упаковок">' + text(fmt(v)) + '</button>' : '<span class="sc-off">0</span>') + '</td>').join("") + '</tr>').join("") + '</tbody></table></div><p class="sc-caption" data-sc-readout="matrix" aria-live="polite">Строка — месяц начала курса. Столбец — месяц потребления. Граница года проходит после месяца 12.</p>';
  }
  function tornado(rows, base) {
    const data = rows.filter(r => Number.isFinite(r.low_value) && Number.isFinite(r.high_value));
    if (!data.length) return bare("Недостаточно данных для оценки чувствительности.");
    const lo = Math.min(base, ...data.flatMap(r => [r.low_value, r.high_value])),
      hi = Math.max(base, ...data.flatMap(r => [r.low_value, r.high_value])),
      scale = v => 100 * (v - lo) / (hi - lo || 1);
    const unit = data[0].metric === "revenue_y1_rub" ? "₽" : "уп.";
    return '<ul class="sc-tornado">' + data.map(r => {
      const left = Math.min(r.low_value, r.high_value),
        right = Math.max(r.low_value, r.high_value);
      return '<li><span>' + text(r.label) + '</span><div class="sc-track" aria-hidden="true"><div class="sc-range" style="left:' + scale(left) + '%;width:' + (scale(right) - scale(left)) + '%"></div><i class="sc-origin" style="left:' + scale(base) + '%"></i></div><small>' + text(fmt(left) + " – " + fmt(right) + " " + unit) + '</small></li>';
    }).join("") + '</ul>' + desc("Вертикальная отметка — базовый результат " + fmt(base) + " " + unit + ".") + fold("Значения входов и результаты", table(["Параметр", "Нижний вход", "Результат", "Верхний вход", "Результат"], rows.map(r => [text(r.label), ...["low_input", "low_value", "high_input", "high_value"].map(k => text(fmt(r[k])))])));
  }
  function twoWay(rows) {
    if (!rows.length) return bare("Для сетки требуется чистая цена.");
    const months = [...new Set(rows.map(r => r.launch))],
      prices = [...new Set(rows.map(r => r.price))],
      max = Math.max(...rows.map(r => r.revenue_y1_rub));
    return '<div class="sc-scroll" tabindex="0" role="region" aria-label="Выручка при изменении месяца запуска и цены"><table class="sc-matrix"><thead><tr><th scope="col">Цена, ₽/уп. / месяц запуска</th>' + months.map(m => '<th scope="col">' + text(m) + '</th>').join("") + '</tr></thead><tbody>' + prices.map(p => '<tr><th scope="row">' + text(fmt(p)) + '</th>' + months.map(m => {
      const ix = rows.findIndex(r => r.launch === m && r.price === p),
        r = rows[ix];
      return '<td>' + (r ? action("surfaceCell", fmt(r.revenue_y1_rub / 1e6), ix, "", 'style="--density:' + Math.round(47 * r.revenue_y1_rub / (max || 1)) + '%" aria-label="' + text("Месяц " + m + ", цена " + fmt(p) + ", выручка " + fmt(r.revenue_y1_rub) + " рублей") + '"') : "—") + '</td>';
    }).join("") + '</tr>').join("") + '</tbody></table></div><p class="sc-caption" data-sc-readout="surface" aria-live="polite">Ячейка — условная выручка первого года, млн ₽.</p>';
  }
  function competitionPanel(m) {
    const d = m.s.competition;
    if (!d) return panel("Вход конкурента в ту же линию", desc("Сопоставление двух сценариев с общей исходной популяцией, клиническим корпусом и ценой.") + action("competitorExample", "Открыть учебное сравнение"));
    const metricNames = {
      candidate_new: "Новые назначения",
      candidate_switches: "Переходы на препарат",
      candidate_continuers: "Продолжающие пациенты",
      candidate_active: "Активные пациенты",
      other_new: "Новые назначения других препаратов",
      planned_packs: "Потребность, уп.",
      sales_packs: "Продажи, уп.",
      fulfilled_packs: "Отпуск, уп.",
      revenue_rub: "Выручка, ₽",
      collections_rub: "Поступления, ₽",
      cashflow_rub: "Денежный поток, ₽",
      npv_rub: "NPV, ₽",
      rnpv_rub: "rNPV, ₽"
    };
    const clean = rows => table(["Показатель", "Без входа", "При входе", "Изменение"], Object.entries(rows || {}).map(([k, v]) => [text(metricNames[k] || tr(k)), text(fmt(v.without)), text(fmt(v.with_event)), text(fmt(v.delta))]));
    const all = entries(d.monthly),
      month = all.find(r => r.month === m.s.competitionMonth) || all.find(r => r.month === d.summary?.first_changed_month) || all[0];
    const fieldsData = form("competition", area("inputs", "Сценарные предпосылки, событие и клинический корпус · JSON", JSON.stringify(d.inputs, null, 2), "required"), "Пересчитать эффект события");
    return panel("Вход конкурента в ту же линию", note("Условное сценарное сравнение. Изменение назначений задаётся явно для указанной линии и популяции.") + kv([["Конкурент", d.event?.competitor], ["Вход в календаре", d.event?.entry_date || d.event?.entry_month], ["Источник события", d.event?.source_id], ["Первый изменённый месяц", d.summary?.first_changed_month], ["Территория", d.scope?.territory]]) + clean(d.summary?.metrics) + (month ? select("competition_month", "Разбор месяца", all.map(r => [r.month, r.month_end || r.month]), month.month, 'data-sc-change="competitionMonth"') + clean(month.metrics) : "") + fold("Сохранённые условия и ограничения", kv(Object.entries(d.invariants || {})) + list(d.limitations) + pretty(d.lineage)) + fold("Изменить месяц входа и долю назначений", fieldsData));
  }
  actions.competitorExample = async m => {
    m.s.competition = await rpc("competition", {
      example: true
    });
    show(m, drawEconomics(m));
    report(m, "Сценарии сопоставлены.");
  };
  changes.competitionMonth = (m, v) => {
    m.s.competitionMonth = Number(v);
    show(m, drawEconomics(m));
  };
  submissions.competition = async (m, p) => {
    m.s.competition = await rpc("competition", JSON.parse(p.inputs));
    show(m, drawEconomics(m));
    report(m, "Сценарное сравнение пересчитано.");
  };
  function ledgerPanel(m) {
    const s = m.s,
      e = m.econ,
      l = m.projection.ledger,
      template = s.ledgerDraft,
      ledgerKeys = [["pricing", "Цена, налоги и скидки"], ["patient_flow", "Переходы между линиями терапии"], ["procurement", "Заказы, поставки и запасы"], ["risk_paths", "Сценарные пути и выплаты"]];
    const edit = template ? form("ledger", fields(ledgerKeys.map(([k, label]) => area(k, label + " · JSON", JSON.stringify(template[k], null, 2), "required")).join("") + select("financials", "Финансовая база", [["none", "Без финансовых допущений"], ["illustrative", "Учебные затраты и лаг оплаты"], ["custom", "Собственные входы"]], typeof s.econInputs.finance === "object" ? "custom" : s.econInputs.finance || "none") + area("finance_terms", "Собственные финансовые входы · JSON", JSON.stringify(e.finance || {}, null, 2))), "Рассчитать расширенный сценарий") : "";
    let view = "";
    if (l) {
      const a = l.summary,
        r = l.risk || {},
        rows = entries(l.monthly);
      const physical = rows.map(k => [k.month_end, k.patient?.candidate_new, k.patient?.candidate_switches, k.patient?.candidate_continuers, k.planned_packs, k.inventory?.orders_packs, k.inventory?.delivery_packs, k.fulfilled_packs, k.inventory?.unmet_packs, k.inventory?.closing_inventory_packs].map(v => text(fmt(v))));
      view = note(l.model_scope) + (e.identification?.advanced_scope ? note(e.identification.advanced_scope) : "") + stats([["Требуется, уп. · год 1", a.planned_packs_y1], ["Получено пациентами, уп. · год 1", a.fulfilled_packs_y1], ["Продано покупателю, уп. · год 1", a.sold_packs_y1], ["Выручка, ₽ · год 1", a.revenue_y1_rub], ["Оплата, ₽ · год 1", a.collection_y1_rub], ["NPV горизонта, ₽", a.npv_rub], ["rNPV, ₽", a.rnpv_rub], ["Конечный запас, уп.", a.closing_inventory_packs]]) + fold("Переходы пациентов, потребность и физический баланс", table(["Месяц", "Новые пациенты", "Переходы на препарат", "Продолжают", "Потребность, уп.", "Заказы, уп.", "Поставки, уп.", "Отпуск, уп.", "Дефицит, уп.", "Остаток, уп."], physical)) + fold("Продажи и денежный поток", table(["Месяц", "Продано, уп.", "Выручка, ₽", "Получено, ₽", "Денежный поток, ₽", "Приведённый поток, ₽"], rows.map(k => [k.month_end, k.sales_packs, k.revenue_rub, k.collections_rub, k.cashflow_rub, k.discounted_cashflow_rub].map(v => text(fmt(v)))))) + fold("Формирование чистой цены", kv(Object.entries(l.price_trace || {}))) + fold("Риск и сценарные пути", kv([["Статус", r.status], ["Границы условного NPV, ₽", r.conditional_bounds_rub]]) + table(["Путь", "Вероятность", "Условный NPV, ₽"], entries(r.paths).map(p => [text(p.id), text(fmt(p.probability)), text(fmt(p.conditional_npv_rub))]))) + fold("Сверка балансов и предпосылки", pretty(l.checks) + list(l.assumptions));
    }
    return panel("Спрос, запасы и оплата", desc("Расширенная модель отдельно учитывает переходы пациентов, поставки покупателю и оплату.") + view + action("ledgerExample", template ? "Восстановить учебные входы" : "Загрузить учебные входы расширенной модели") + (template ? fold("Входы расширенного сценария", edit) : ""));
  }
  actions.ledgerExample = async m => {
    const x = m.econ.inputs;
    m.s.ledgerDraft = await rpc("ledger_example", {
      horizon: x.horizon_months,
      duration: x.duration,
      year: x.start_year
    });
    show(m, drawEconomics(m));
    const f = m.content.querySelector('[data-sc-form=ledger]');
    if (f) {
      f.closest("details").open = true;
      f.scrollIntoView({
        block: "start"
      });
      f.querySelector("textarea").focus({
        preventScroll: true
      });
    }
  };
  submissions.ledger = async (m, p) => {
    const d = {};
    for (const k of ["pricing", "patient_flow", "procurement", "risk_paths"]) d[k] = JSON.parse(p[k]);
    const inp = {
      ...m.s.econInputs,
      ...d
    };
    delete inp.price;
    if (p.financials === "none") delete inp.finance;else inp.finance = p.financials === "custom" ? JSON.parse(p.finance_terms || "{}") : "illustrative";
    const out = await rpc("economy", inp);
    m.s.econInputs = inp;
    m.s.ledgerDraft = d;
    m.econ = out;
    show(m, drawEconomics(m));
    report(m, "Расширенный сценарий пересчитан.");
  };
  function drawEconomics(m) {
    const e = m.econ,
      s = m.s,
      parameters = e.inputs || {},
      cases = e.case_id === "C",
      endpoints = e.identification?.endpoints || [],
      which = s.endpointIndex || 0,
      proj = cases ? endpoints[which] : e;
    if (!proj) return bare("Для выбранных условий расчёт недоступен.");
    m.projection = proj;
    const a = proj.summary || {};
    const presets = select("case_id", "Учебный случай", [["A", "A · календарь и перенос запуска"], ["B", "B · LOW / BASE / HIGH"], ["C", "C · неполная диагностика"]], e.case_id, 'data-sc-change="econCase"') + select("scenario", "Сценарий", ["LOW", "BASE", "HIGH"], e.scenario, 'data-sc-change="econPreset"');
    const inputs = (cases ? ["population", "tested", "positive"] : ["eligible"]).concat(["access", "share", "launch", "duration", "packs", "price", "start_year", "horizon_months"]);
    const fieldLabels = {
      population: "Пациентов в популяции",
      tested: "Обследовано",
      positive: "Положительных",
      start_year: "Первый год модели",
      horizon_months: "Горизонт, мес."
    };
    const econForm = fields(inputs.map(k => field(k, fieldLabels[k] || tr(k), parameters[k] ?? e.identification?.[k] ?? "", "number", (["start_year", "horizon_months", "launch", "duration", "population", "tested", "positive"].includes(k) ? "step=1" : "step=any") + (k === "start_year" ? " min=1900" : k === "horizon_months" ? " min=12" : k === "price" ? " min=0" : " min=0 required") + (['share', 'access'].includes(k) ? ' max=1' : ''))).join("") + select("finance", "Финансовые условия", [["", "Нет условий для NPV"], ["illustrative", "Учебные затраты и лаг оплаты"]], s.econInputs.finance || ""));
    const ident = cases ? note(e.identification.assumption) + kv([["Допустимая популяция", e.identification.eligible_bounds], ["Упаковок за год 1", e.identification.bounds.packs_y1], ["Выручка года 1, ₽", e.identification.bounds.revenue_y1_rub]]) + select("endpoint", "Показать календарь границы", endpoints.map((r, i) => [i, (i ? "Верхняя" : "Нижняя") + " · " + fmt(r.eligible) + " пациентов"]), which, 'data-sc-change="endpoint"') : "";
    let out = panel("Входы сценария", note(entries(e.assumptions)[0] || "Условный экономический расчёт.") + fields(presets) + form("economy", econForm, "Пересчитать сценарий") + ident);
    out += stats([["Начала терапии · год 1", a.starts_y1], ["Упаковок · год 1", a.packs_y1], ["Упаковок · полные курсы", a.course_packs], ["Перенос за год 1 · уп.", a.carry_packs], ["Выручка года 1, ₽", a.revenue_y1_rub], ["NPV горизонта, ₽", a.npv_rub]]);
    out += panel("Упаковки по когортам и месяцам", calendarMatrix(proj.cohort_matrix || []));
    if (entries(e.scenarios).length) out += panel("Согласованные сценарии", table(["Сценарий", "Начала", "Упаковок, год 1", "Полный курс, уп.", "Выручка года 1, ₽", "NPV, ₽"], e.scenarios.map(r => [action("econScenario", r.scenario, r.scenario, "sc-link"), ...["starts_y1", "packs_y1", "course_packs", "revenue_y1_rub", "npv_rub"].map(k => text(fmt(r.summary[k])))])) + desc("LOW, BASE и HIGH обозначают наборы предпосылок. Вероятности сценариям не присвоены."));
    if (e.launch_stress) out += panel("Стресс запуска в июле", kv([["Начала в году 1", e.launch_stress.summary.starts_y1], ["Выручка года 1, ₽", e.launch_stress.summary.revenue_y1_rub]]));
    out += panel("Чувствительность к одному входу", tornado(entries(proj.tornado), a[proj.tornado?.[0]?.metric]) + desc(e.sensitivity_basis || "")) + panel("Поверхность «месяц запуска × чистая цена»", twoWay(entries(proj.two_way)));
    out += panel("Денежный поток и пороги", stats([["Цена безубыточности, ₽/уп.", a.break_even_net_price_rub], ["Максимальный аванс, ₽", a.max_upfront_rub]]) + (e.missing_finance_inputs?.length ? note("Для полной финансовой оценки неизвестны входы: " + e.missing_finance_inputs.map(tr).join(", ")) : "") + fold("Помесячная ведомость", table(["Месяц", "Стартов", "Упаковок", "Выручка, ₽", "Поступления, ₽", "Денежный поток, ₽"], proj.monthly.map(r => [text(r.month_end), ...["starts", "packs", "revenue_rub", "collections_rub", "cashflow_rub"].map(k => text(fmt(r[k])))]))) + fold("Предпосылки и источники", list(e.assumptions) + list(e.sources)));
    out += ledgerPanel(m) + competitionPanel(m);
    const evidenceNodes = entries(m.econGraph?.nodes),
      bindings = evidenceNodes.filter(n => n.type === "ParameterBinding" && ["accepted", "conditional"].includes(n.status)),
      claims = evidenceNodes.filter(n => n.type === "ClaimVersion" && n.status === "accepted");
    function checks(group, nodes) {
      return '<div class="sc-checklist">' + nodes.map(n => '<label class="sc-check"><input type="checkbox" name="' + group + '" value="' + text(n.id) + '" ' + (n.id === s.bindingId ? 'checked' : '') + '>' + text(n.label) + " · v" + text(n.version) + '</label>').join("") + '</div>';
    }
    const annual = bindings.filter(b => b.data?.kind === "derived_interval");
    if (annual.length) out += panel("Годовые когорты досье", table(["Версия", "Год", "Допустимый годовой приток", "Календарь"], annual.map(n => [text(n.version), text(n.data.year), text(n.data.value.map(fmt).join(" – ")), action("applyBinding", "Применить к случаю C", n.id, "sc-link")])) + desc("Границы описывают потенциально подходящих. Назначения, потребление упаковок и оплата зависят от отдельных входов."));
    out += panel("Версия расчёта в досье", m.econGraph ? form("saveCalculation", (bindings.length ? '<h3>Привязки входов</h3>' + checks("binding_ids", bindings) : bare("Доступных привязок входов нет.")) + (claims.length ? fold("Клинический контекст", checks("claim_ids", claims)) : "") + desc("Сохраняются входы последнего пересчёта. Выбранные привязки задают значения соответствующих параметров."), "Сохранить версию расчёта") : bare("Граф досье недоступен."));
    return out;
  }
  loaders.economics = async m => {
    [m.econ, m.econGraph] = await Promise.all([rpc("economy", m.s.econInputs), rpc("evidence", {
      asset_id: m.aid
    })]);
    return drawEconomics(m);
  };
  actions.econScenario = changes.econPreset = async (m, v) => {
    m.s.econInputs = {
      case_id: m.econ.case_id,
      scenario: v
    };
    m.s.ledgerDraft = null;
    m.s.bindingId = "";
    await load(m);
  };
  changes.econCase = async (m, v) => {
    m.s.econInputs = {
      case_id: v,
      scenario: m.econ.scenario
    };
    m.s.endpointIndex = 0;
    m.s.ledgerDraft = null;
    m.s.bindingId = "";
    await load(m);
  };
  changes.endpoint = (m, v) => {
    m.s.endpointIndex = Number(v);
    show(m, drawEconomics(m));
  };
  submissions.economy = async (m, p) => {
    const next = {
      case_id: m.econ.case_id,
      scenario: m.econ.scenario,
      ...p
    };
    if (!("price" in p)) next.price = null;
    const result = await rpc("economy", next);
    m.s.econInputs = next;
    m.econ = result;
    show(m, drawEconomics(m));
    report(m, "Сценарий пересчитан.");
  };
  actions.matrixCell = (m, v) => {
    const [r, c] = v.split(",").map(Number);
    m.content.querySelector('[data-sc-readout=matrix]').textContent = "Начало курса в месяце " + (r + 1) + ", календарный месяц " + (c + 1) + ", потребление " + fmt(m.projection.cohort_matrix[r][c]) + " уп.";
  };
  actions.surfaceCell = (m, v) => {
    const r = m.projection.two_way[+v];
    m.content.querySelector('[data-sc-readout=surface]').textContent = "Месяц запуска " + r.launch + " · " + fmt(r.price) + " ₽/уп. · " + fmt(r.packs_y1) + " уп. · выручка " + fmt(r.revenue_y1_rub) + " ₽ за год 1.";
  };
  submissions.saveCalculation = async (m, p, f) => {
    const data = new FormData(f),
      binding_ids = data.getAll("binding_ids"),
      claim_ids = data.getAll("claim_ids"),
      inputs = {
        ...m.s.econInputs
      };
    for (const id of binding_ids) {
      const n = m.econGraph.nodes.find(n => n.id === id);
      if (n?.data?.kind === "derived_interval" && inputs.case_id !== "C") throw Error("Примените годовую когорту к случаю C перед сохранением.");
      const target = n?.data?.target;
      if (target) delete inputs[target];
    }
    const out = await rpc("save_calculation", {
      asset_id: m.aid,
      inputs,
      binding_ids,
      claim_ids,
      request_id: rid()
    });
    m.s.calcId = out.id;
    report(m, "Сохранена версия расчёта " + out.id + ". Она доступна на вкладке «Маршруты».");
  };
  Object.assign(names, {
    request_expert: "Запросить экспертизу",
    defer_route: "Отложить маршрут",
    defer_route_under_scenario: "Отложить при условиях сценария",
    shortlist_for_review: "Передать на экспертизу",
    unit_cost_rub: "себестоимость, ₽/уп.",
    monthly_fixed_rub: "постоянные расходы, ₽/мес.",
    upfront_rub: "первоначальная выплата, ₽",
    annual_discount: "годовая ставка дисконтирования",
    collection_lag_months: "лаг оплаты, мес.",
    EvidenceLink: "Связь с доказательством",
    license_import: "Лицензирование и импорт",
    license_local_manufacture: "Лицензирование и локальное производство",
    own_development: "Собственная разработка",
    contract_manufacture: "Контрактное производство",
    trial: "Исследование",
    cohort: "Когорта",
    observation: "Наблюдение",
    calculated: "Рассчитано",
    abstained: "Недостаточно оснований",
    documentary: "Документарная проверка",
    bounded_calculation: "Ограниченный расчёт",
    documentary_gate: "Проверка условий",
    registry_record: "Запись реестра",
    trial_first_posted: "Первая публикация",
    phase_as_recorded: "Зарегистрирована фаза",
    recruiting_as_recorded: "Открыт набор",
    results_posted: "Опубликованы результаты",
    approval_reported: "Сообщение об одобрении",
    adverse_events_reported: "Сообщены нежелательные явления",
    review_document: "Документ экспертизы",
    regulator_publication: "Публикация регулятора",
    label_document: "Инструкция",
    assessment_document: "Отчёт оценки",
    not_observed: "Не наблюдался",
    partial: "Частично",
    review_required: "Требуется экспертиза",
    documented_for_review: "Материалы для экспертизы собраны",
    missing: "Нет основания",
    attested: "Подтверждено экспертом",
    adverse: "Отрицательное заключение",
    conflict: "Противоречие",
    uncertain: "Неопределённо",
    capacity: "Мощность",
    same_asset: "Один актив",
    mutual_exclusion: "Взаимоисключение",
    ineligible: "Недопуск",
    low_floor: "Ниже порога LOW",
    rights: "Права",
    budget: "Бюджет",
    cap_y1: "Мощность, год 1",
    cap_y2: "Мощность, год 2",
    demand_ab: "Спрос A/B",
    demand_bc: "Спрос B/C"
  });
  function eventMap(rows, basis) {
    const labels = [...new Set(rows.map(r => r[basis]?.slice(0, 7)).filter(Boolean))].sort(),
      sources = [...new Set(rows.map(r => r.source))];
    if (!labels.length) return bare("На странице нет дат выбранного вида.");
    const cells = sources.map(s => labels.map(l => rows.filter(r => r.source === s && r[basis]?.slice(0, 7) === l)));
    const max = Math.max(1, ...cells.flat().map(x => x.length));
    return '<div class="sc-scroll" tabindex="0" role="region" aria-label="Записи по источнику и дате"><table class="sc-matrix"><thead><tr><th scope="col">Источник / период</th>' + labels.map(x => '<th scope="col">' + text(x) + '</th>').join("") + '</tr></thead><tbody>' + cells.map((a, i) => '<tr><th scope="row">' + text(sources[i]) + '</th>' + a.map((c, j) => '<td>' + (c.length ? action("eventCell", c.length, [i, j].join(","), "", 'style="--density:' + Math.round(15 + 42 * c.length / max) + '%" aria-label="' + text(sources[i] + " " + labels[j] + ", записей " + c.length) + '"') : '<span class="sc-off">0</span>') + '</td>').join("") + '</tr>').join("") + '</tbody></table></div><p data-sc-readout="events" class="sc-caption" aria-live="polite">Число записей на текущей странице. Пустая ячейка означает ноль датированных записей в показанной выборке.</p>';
  }
  function familyPanel(m) {
    const f = m.s.families,
      c = m.s.publications;
    return panel("Семейства доказательств", '<div class="sc-actions">' + action("families", "Показать семейства досье") + action("publications", "Получить метаданные трёх опорных публикаций") + '</div>' + (c ? note("Обновление PubMed · " + tr(c.state || c.status) + " · " + fmt(c.found ?? c.records?.length ?? c.archived) + " записей.") + fold("Квитанция получения", pretty(c)) : "") + (f ? stats([["Семейства NCT", f.registry_trial_ids], ["Независимые исследования", f.independent_studies]]) + desc(f.scope) + entries(f.families).map(g => fold(g.id + " · " + g.document_count + " документов", table(["Роль", "Документ", "Локатор", "Язык"], g.records.map(r => [text(r.role), ext(r.url, r.id), text(r.locator), text(val(r.language))])))).join("") : ""));
  }
  actions.families = async m => {
    m.s.families = await rpc("families", {
      asset: m.aid,
      ...(m.s.filters.as_of ? {
        as_of: m.s.filters.as_of
      } : {})
    });
    show(m, drawSources(m));
    report(m, "Семейства загружены.");
  };
  actions.publications = async m => {
    m.s.publications = await rpc("publications", {});
    m.s.families = null;
    m.s.facetBase = null;
    await load(m);
    report(m, m.s.publications.error || "Получена квитанция PubMed.", !!m.s.publications.error);
  };
  function identityPanel(m) {
    const s = m.s,
      d = s.identityData;
    if (!d) return panel("Идентификация и новизна", desc("Сопоставление регистрационных идентификаторов, альтернативных названий, молекул и составов вмешательства.") + action("identityLoad", "Открыть реестр идентичности"));
    const records = entries(d.records),
      opts = records.map(r => [r.id, [r.name, r.kind, r.native_id].filter(Boolean).join(" · ")]),
      cmp = s.entityPair,
      nov = s.novelty,
      asof = s.filters.as_of;
    const main = form("identityScope", fields(select("scope", "Набор записей", [["asset", "Текущее досье"], ["all", "Все доступные записи"]], s.identityScope || "asset")), "Загрузить набор");
    const rows = table(["Узел", "Тип", "Регистрационное имя / ID", "Оригинальные названия", "Основания"], records.map(o => [text(o.name), text(tr(o.kind)), text([o.namespace, o.native_id].filter(Boolean).join(" · ")), text(entries(o.aliases).map(a => [a.language, a.text].filter(Boolean).join(" · ")).join(", ")), text(val(o.source_refs))]));
    const compare = opts.length >= 2 ? form("entityCompare", fields(select("left_id", "Левая запись", opts, cmp?.left?.id || opts[0][0]) + select("right_id", "Правая запись", opts, cmp?.right?.id || opts[1][0])), "Сопоставить записи") : bare("Для сопоставления требуются две записи.");
    const adjudicate = cmp && !asof ? form("entityReview", fields(select("decision", "Экспертное решение", [["confirm", "Подтвердить связь"], ["decline", "Отклонить связь"], ["split", "Разделить записи"]]) + area("reason", "Основание решения по идентичности", "", "required")), "Зарегистрировать решение") : "";
    const history = entries(d.history),
      revert = !asof && history.length ? form("entityRevert", fields(select("review_id", "Пересматриваемая запись", history.filter(h => h.review_id || h.id).map(h => [h.review_id || h.id, [h.revision, h.state || h.decision, h.reason].filter(Boolean).join(" · ")])) + area("reason", "Причина отмены решения", "", "required")), "Отменить решение") : "";
    const propose = asof ? "" : fold("Предложить новую запись", form("entityPropose", fields(select("kind", "Тип сущности", [["trial", "Исследование"], ["product", "Продукт"], ["component", "Компонент"], ["regimen", "Схема терапии"]]) + field("name", "Исходное наименование", "", "text", "required") + field("namespace", "Реестр или система идентификаторов") + field("native_id", "Идентификатор в источнике") + field("sponsor", "Спонсор") + field("component_ids", "Идентификаторы компонентов через запятую") + area("aliases", "Другие написания · JSON с language и text", "[]") + area("reason", "Основание предложения", "", "required")), "Зарегистрировать предложение"));
    const novelty = opts.length ? form("entityNovelty", fields(select("entity_id", "Объект оценки новизны", opts, s.entityFocus || opts[0][0]) + field("before", "Сравнить с состоянием на дату", s.noveltyDate || "", "date", "required") + select("own_capacity", "Собственные мощности", [["unknown", "Неизвестны"], ["available", "Доступны"], ["blocked", "Недоступны"]], s.ownCapacity || "unknown")), "Оценить новизну") : "";
    return panel("Идентификация и новизна", main + stats([["Записи в выборке", records.length], ["Сохранённые сопоставления", entries(d.pairs).length], ["Версия реестра", d.revision]]) + fold("Список записей и синонимы", rows) + compare + (cmp ? kv([["Отношение", tr(cmp.relation)], ["Основание", cmp.reason], ["Действующая связь", cmp.effective]]) + fold("Документированные признаки", pretty(cmp.basis)) : "") + adjudicate + (history.length ? fold("История решений", pretty(history) + revert) : "") + propose + novelty + (nov ? kv([["Классификация", tr(nov.classification)], ["Новые молекулы в локальной выборке", nov.new_molecules_local], ["Новизна в мире", tr(nov.world_novelty)], ["Неидентифицированные компоненты", nov.unresolved_components], ["Маршруты для проверки", nov.feasible_review_routes], ["Конкурентный мониторинг", nov.competitive_monitoring]]) + fold("События схем лечения", pretty(nov.regimen_events)) : ""));
  }
  async function identityReload(m) {
    const s = m.s;
    s.identityData = await rpc("entity/list", {
      ...(s.identityScope === "all" ? {} : {
        asset_id: m.aid
      }),
      ...(s.filters.as_of ? {
        as_of: s.filters.as_of
      } : {})
    });
    show(m, drawSources(m));
  }
  actions.identityLoad = identityReload;
  submissions.identityScope = async (m, p) => {
    m.s.identityScope = p.scope;
    m.s.entityPair = null;
    m.s.novelty = null;
    await identityReload(m);
  };
  submissions.entityCompare = async (m, p) => {
    m.s.entityPair = await rpc("entity/compare", {
      ...p,
      ...(m.s.filters.as_of ? {
        as_of: m.s.filters.as_of
      } : {})
    });
    m.s.pairInputs = p;
    show(m, drawSources(m));
    report(m, "Записи сопоставлены.");
  };
  submissions.entityPropose = async (m, p) => {
    const {
      reason,
      aliases,
      component_ids,
      ...other
    } = p;
    const descriptor = {
      ...other,
      asset_id: m.aid,
      aliases: JSON.parse(aliases || "[]"),
      ...(component_ids ? {
        component_ids: component_ids.split(",").map(s => s.trim()).filter(Boolean)
      } : {})
    };
    await rpc("entity/propose", {
      descriptor,
      reason,
      previous_revision: m.s.identityData.revision,
      request_id: rid()
    });
    await identityReload(m);
    report(m, "Предложение записано с операторским происхождением.");
  };
  submissions.entityReview = async (m, p) => {
    await rpc("entity/review", {
      ...m.s.pairInputs,
      ...p,
      previous_revision: m.s.identityData.revision,
      request_id: rid()
    });
    m.s.entityPair = null;
    await identityReload(m);
    report(m, "Решение по идентичности зарегистрировано.");
  };
  submissions.entityRevert = async (m, p) => {
    await rpc("entity/revert", {
      ...p,
      previous_revision: m.s.identityData.revision,
      request_id: rid()
    });
    m.s.entityPair = null;
    await identityReload(m);
    report(m, "Отмена зарегистрирована.");
  };
  submissions.entityNovelty = async (m, p) => {
    m.s.entityFocus = p.entity_id;
    m.s.noveltyDate = p.before;
    m.s.ownCapacity = p.own_capacity;
    m.s.novelty = await rpc("entity/novelty", {
      ...p,
      ...(m.s.filters.as_of ? {
        as_of: m.s.filters.as_of
      } : {})
    });
    show(m, drawSources(m));
    report(m, "Оценка новизны выполнена.");
  };
  function candidateIssuePanel(m) {
    const s = m.s,
      out = s.decisionIssue,
      national = s.national;
    const dates = s.issueDates || {};
    const query = form("decisionIssue", fields(instantField("before", "Начало периода выпуска", dates.before, true) + instantField("after", "Конец периода выпуска", dates.after, true)), "Сформировать выпуск");
    let view = "";
    if (out) {
      view = stats([["Направлено на экспертизу", out.summary?.selected], ["Отклонено", out.summary?.rejected], ["Технические изменения", out.technical]]) + desc(out.eligible_scope || "") + table(["Кандидат", "Основание отбора", "Клинический вывод", "Действие", "Источники"], entries(out.selected).map(x => ['<a href="#asset/' + text(encodeURIComponent(x.asset)) + '">' + text(x.name || x.id) + '</a><small>' + text(x.id) + '</small>', text(x.reason), text(val(x.clinical_effect)), text(tr(x.disposition)), entries(x.evidence).map(v => ext(v.url, v.source + " · " + v.locator)).join("<br>")])) + fold("Исключённые кандидаты", table(["Запись", "Причина"], entries(out.rejected).map(r => [ext(r.url, r.id), text(tr(r.reason))])));
    }
    const nationalView = national ? stats([["Национальные записи", national.total], ["Знаменатель покрытия", national.denominator]]) + table(["Юрисдикция", "Источник", "Датировка", "Основание"], entries(national.records).map(r => [text(r.jurisdiction), ext(r.url, r.title || r.source), text(r.event_date || r.public_available_at), text(val(r.events))])) + fold("Ссылки без проверенного снимка", table(["Документ", "Дата события", "Причина"], entries(national.references).map(r => [ext(r.url, r.name), text(r.action_date), text(r.reason)]))) : "";
    return panel("Выпуск кандидатов на экспертизу", query + view) + panel("Национальные решения и контрольные случаи", '<div class="sc-actions">' + action("national", "Показать национальные записи") + action("acquirePanel", "Получить документы регуляторов", "regulatory") + action("acquirePanel", "Обновить исторические контрольные случаи", "cases") + "</div>" + nationalView + (s.panelReceipt ? fold("Квитанция загрузки", pretty(s.panelReceipt)) : ""));
  }
  actions.national = async m => {
    m.s.national = await rpc("national", m.s.filters.as_of ? {
      as_of: m.s.filters.as_of
    } : {});
    show(m, drawSources(m));
    report(m, "Срез национальных записей загружен.");
  };
  actions.acquirePanel = async (m, v) => {
    m.s.panelReceipt = await rpc(v, {});
    m.s.facetBase = null;
    m.s.national = null;
    await load(m);
    report(m, "Статус получения: " + tr(m.s.panelReceipt.state || m.s.panelReceipt.status));
  };
  submissions.decisionIssue = async (m, p) => {
    const {
      as_of,
      offset,
      limit,
      ...filters
    } = m.s.filters;
    m.s.decisionIssue = await rpc("decision-issue", {
      ...filters,
      ...p
    });
    m.s.issueDates = p;
    show(m, drawSources(m));
    report(m, "Выпуск сформирован.");
  };
  const auditStrata={selected:"Отобранные",rejected:"Отклонённые"};
  const auditStates={
    zero_support:"В страте нет наблюдаемой выборки",incomplete_or_unresolved:"Есть незавершённые или неопределённые оценки",
    zero_estimated_relevant_denominator:"Оценено ноль релевантных записей",estimated_on_frozen_frame:"Оценено для фиксированного выпуска",
    empty:"Пустая страта",empty_stratum:"Пустая страта",no_sampling_support:"Нулевая вероятность включения",incomplete_adjudication:"Арбитраж не завершён",
    census:"Сплошная проверка",sample_complete:"Разметка выборки завершена",relevant:"Релевантна",irrelevant:"Нерелевантна",unresolved:"Недостаточно данных"
  };
  const auditVal=v=>v==null?"Не определено":fmt(v);
  function auditRange(bounds){
    if(!bounds)return "Не определено";
    const [lo,hi]=Array.isArray(bounds)?bounds:[bounds.lower,bounds.upper];
    return lo==null||hi==null?"Не определено":fmt(lo)+" – "+fmt(hi);
  }
  function auditMetrics(a){
    const est=a.estimates||{},totals=est.totals||{},design=a.design?.strata||{};
    const rows=Object.entries(auditStrata).map(([k,label])=>{
      const stratum=design[k]||{},t=totals[k==="selected"?"true_positive":"false_negative"]||{};
      return [text(label),text(auditVal(stratum.N)),text(auditVal(stratum.n)),text(stratum.probability_fraction?.join("/")||"Не определено"),
        text(auditVal(stratum.weight)),text(auditVal(t.adjudicated_relevant)),text(auditVal(t.adjudicated_irrelevant)),text(auditVal(t.pending)),text(auditVal(t.unresolved))];
    });
    const performance=(metric,field,unit)=>{
      const x=field||{};
      return [text(metric),text(unit),text(auditVal(x.estimate)),text(auditRange(x.bounds)),text(auditVal(x.sampling_se))];
    };
    return stats([["В выборке",a.progress?.sampled],["Первичная оценка",a.progress?.screened],["Арбитраж",a.progress?.adjudicated],["Исход неопределён",a.progress?.unresolved]])+
      table(["Страта","В основе N","Отобрано n","Вероятность n/N","Вес N/n","Релевантно","Нерелевантно","Ожидает арбитража","Неопределённо"],rows,"Страты и ход разметки")+
      table(["Показатель","Единица","Точечная оценка","Идентификационные границы","Стандартная ошибка выборки"],[
        performance("Релевантные среди отобранных",totals.true_positive,"записей"),performance("Релевантные среди отклонённых",totals.false_negative,"записей"),
        performance("Точность отбора (precision)",est.precision,"доля"),performance("Полнота отбора (recall)",est.recall,"доля")
      ],"Оценки качества на фиксированном выпуске")+
      note((auditStates[est.recall?.state]||est.recall?.state||"Статус полноты не определён.")+
        (est.recall?.bounds?.denominator_may_be_zero?" При допустимом заполнении знаменатель полноты может равняться нулю.":""))+
      fold("Как читать оценки",desc("Границы допускают все совместимые значения неизвестных меток в зафиксированной совокупности. Предположения MCAR и MAR о механизме пропусков не используются. Точечные итоги Хорвица—Томпсона требуют положительной вероятности отбора и определённой арбитражной метки для всей выборки непустой страты. Полнота — отношение двух стратифицированных оценок. Стандартная ошибка отражает только вариабельность выборки; для полноты применяется линейная аппроксимация.")+
        desc("Единица анализа — уникальная запись NCT в журнале этого выпуска. Показатели не определяют охват мирового реестра."));
  }
  function screenFilter(s) {
    const {as_of,offset,limit,...filters}=s.filters||{};
    return filters;
  }
  async function loadScreeningReview(id){
    try{return await rpc("screen-review/status",{id})}
    catch(e){if(e.status===404||e.message==="HTTP 404")return null;throw e}
  }
  function assignedScreening(a,review){
    if(!review)return desc("Статус назначений по персональным ключам недоступен.");
    const states={unassigned:"Персональные назначения ещё не созданы",assigned:"Персональные назначения созданы",closed_after_return_or_withdrawal:"Задание закрыто после возврата или отзыва"};
    const rows=entries(review.assignments).map(r=>[text(r.role==="screen"?"Первичная оценка":"Арбитраж"),text(r.assignee),text(tr(r.status)),text(r.request_revision),text(r.request_id)]);
    const labels=entries(review.judgments).map(j=>[text(j.record_id),text(j.role==="screen"?"Первичная оценка":"Арбитраж"),text(j.reviewer),text(auditStates[j.decision]||j.decision),text(j.submitted),text(j.rationale)+"<small>"+text(j.evidence_ref)+" · "+text(j.evidence_sha256)+"</small>"]);
    const assignment=review.status==="unassigned"?form("screenReviewAssign",desc("Журнал назначений будет привязан к текущей версии выбранного досье. Владелец системы выдаёт каждому назначенному эксперту отдельный ключ.")+
      fields(field("due_at","Срок ответа · местное время","","datetime-local","required")+field("revisit_on","Дата пересмотра","","date","required")),"Назначить первичную оценку и арбитраж"):"";
    return '<section class="sc-panel" id="screen-review"><h3>Разметка по персональным назначениям</h3>'+pill(states[review.status]||tr(review.status))+
      kv([["Первичная роль",a.screen_assignee],["Арбитраж",a.adjudicator],["SHA-256 основы",review.frame_sha256],["Отдельно внесено оператором",review.legacy_attributed_count]])+
      assignment+'<div class="sc-actions">'+action("screenReviewRefresh","Обновить статус назначений")+'<a class="sc-button" href="/review" target="_blank" rel="noopener noreferrer">Вход для назначенного эксперта ↗</a></div>'+
      (rows.length?table(["Тип разметки","Исполнитель","Статус","Версия задания","Задание"],rows):"")+
      auditMetrics({...a,progress:review.progress,estimates:review.estimates})+
      fold("Заключения по персональным ключам",table(["Исследование","Роль","Исполнитель","Вывод","Время","Обоснование и документ"],labels))+
      desc("Итоги этого раздела рассчитаны по ответам, внесённым через отдельные ключи по закреплённым назначениям. Связь ключа с человеком подтверждает локальный администратор.")+"</section>";
  }
  actions.screenReviewRefresh=async m=>{m.s.screenReview=await loadScreeningReview(m.s.screeningId);show(m,drawSources(m));report(m,"Статус персональных назначений обновлён.")};
  submissions.screenReviewAssign=async(m,p)=>{
    const dossier=await api("dossier/"+encodeURIComponent(m.aid));
    const due=new Date(p.due_at);if(!Number.isFinite(due.getTime()))throw Error("Укажите срок ответа.");
    m.s.screenReview=await rpc("screen-review/assign",{id:m.s.screeningId,asset_id:m.aid,dossier_revision:dossier.revision,due_at:due.toISOString(),revisit_on:p.revisit_on});
    show(m,drawSources(m));report(m,"Персональные задания зарегистрированы.");
  };
  function screeningPanel(m) {
    const s=m.s;
    if(!s.screeningOpen)return panel("Выборочный аудит отбора",desc("Случайные выборки из отобранных и отклонённых записей NCT одного архивного выпуска.")+action("screeningOpen","Открыть аудит отбора"));
    const rows=entries(s.screeningList?.audits),a=s.screeningAudit,dates=s.issueDates||{};
    const selectAudit=rows.length?select("audit_id","Зафиксированный аудит",rows.map(r=>[r.id,r.before+" → "+r.after+" · "+r.sample_size+" из "+r.frame_size+" · "+r.id.slice(0,12)]),a?.id||rows[0].id,'data-sc-change="auditSelect"'):bare("Сохранённых аудитов пока нет.");
    const setup=form("screeningCreate",fields(instantField("before","Первый срез выпуска",dates.before,true)+instantField("after","Второй срез выпуска",dates.after,true)+
      field("selected_n","Объём выборки отобранных","","number","min=0 step=1 required")+field("rejected_n","Объём выборки отклонённых","","number","min=0 step=1 required")+
      field("seed","Seed отбора · пусто для системного случайного значения","","text","maxlength=200")+
      field("screen_assignee","Метка первичного оценщика","","text",'required pattern="[a-z0-9](?:[a-z0-9._]|-){1,63}"')+
      field("adjudicator","Метка независимого арбитра","","text",'required pattern="[a-z0-9](?:[a-z0-9._]|-){1,63}"')+
      area("rubric","Критерии релевантности для оценщиков","","required maxlength=2200"))+
      desc("Для каждой страты укажите целое число от 0 до числа записей в ней. Отбор выполняется без возвращения. Ноль оставляет непустую страту без выборочных наблюдений.")+fold("Фильтры текущего выпуска",kv(Object.entries(screenFilter(s)))),"Зафиксировать основу и выборку");
    let summary="";
    if(a){
      const ctx=a.context||{},frame=entries(a.frame),sample=entries(a.sample);
      const blind=form("screeningWork",fields(select("assignee","Назначенный рабочий список",[[a.screen_assignee,"Первичная разметка · "+a.screen_assignee],[a.adjudicator,"Арбитраж · "+a.adjudicator]])),"Открыть рабочий список");
      summary=assignedScreening(a,s.screenReview)+'<h3>Заключения, внесённые оператором</h3>'+auditMetrics(a)+kv([["Фиксированный период",ctx.before+" → "+ctx.after],["Критерии",a.rubric],["SHA-256 основы",a.frame_sha256],["Seed",a.design?.seed],["Основа вне архива выпуска","Знаменатель не установлен"]])+
        blind+desc("Оператор заносит внешние заключения под назначенными ролевыми метками. SHA-256 связывает запись с представленным заключением. Личность и независимость эксперта подтверждаются вне системы.")+
        fold("Основа и реализованная выборка",table(["NCT","Наименование","Страта","В выборке"],frame.map(r=>[ext(r.url,r.record_id),text(r.name),text(auditStrata[r.stratum]||r.stratum),text(sample.some(x=>x.record_id===r.record_id)?"Да":"Нет")])))+
        fold("Зафиксированные основания оператора",table(["NCT","Роль","Метка","Решение","Основание и SHA-256"],entries(a.judgments).map(j=>[text(j.record_id),text(j.role==="screen"?"Первичная оценка":"Арбитраж"),text(j.assignee),text(auditStates[j.decision]||j.decision),text(j.rationale)+"<small>"+text(j.evidence_ref)+" · "+text(j.evidence_sha256)+"</small>"])));
    }
    return panel("Выборочный аудит отбора",selectAudit+'<div class="sc-actions">'+action("screeningOpen","Обновить список аудитов")+'</div>'+summary+fold("Создать аудит архивного выпуска",setup));
  }
  function screeningWork(m){
    const w=m.s.screeningWork,items=entries(w.items),available=items.filter(r=>!r.submitted);
    const chosen=available.find(r=>r.record_id===m.s.screenRecord)||available[0];
    const role=w.role==="screen"?"Первичная оценка":"Арбитраж";
    const switchItem=chosen?select("record_id","Назначенная запись",available.map(r=>[r.record_id,r.record_id+" · "+r.name]),chosen.record_id,'data-sc-change="screenRecord"'):"";
    const label=chosen?form("screeningLabel",fields(select("decision","Вывод",[["","Выберите исход"],["relevant","Релевантна"],["irrelevant","Нерелевантна"],["unresolved","Недостаточно данных"]],"","required")+
      area("rationale","Основание внешнего вывода","","required maxlength=1200")+field("evidence_ref","Ссылка на исходное экспертное заключение","","text","required maxlength=500")+
      field("evidence_sha256","SHA-256 исходного экспертного заключения","","text",'required pattern="[a-f0-9]{64}" minlength=64 maxlength=64')),"Зафиксировать внешнее заключение"):"";
    return panel("Рабочий список оценщика",kv([["Роль",role],["Назначено",m.s.screenActor],["Критерии",w.rubric],["SHA-256 основы",w.frame_sha256],["Доступно для оценки",available.length]])+
      desc("Список скрывает решения алгоритма и предыдущего оценщика. Оператор переносит документированное заключение указанного исполнителя.")+
      switchItem+(chosen?'<h3>'+text(chosen.name||chosen.record_id)+'</h3>'+ext(chosen.url,"Открыть "+chosen.record_id+" в ClinicalTrials.gov")+fold("Версия исходной регистрационной записи",pretty(chosen.source_ref))+label:
        note(w.role==="adjudication"?"Для арбитража сейчас нет открытых записей после первичной оценки.":"Для первичной разметки сейчас нет открытых записей."))+
      fold("Доступные назначения",table(["NCT","Наименование","Заключение"],items.map(r=>[ext(r.url,r.record_id),text(r.name),text(r.submitted?"Внесено":"Ожидается")])))+
      '<div class="sc-actions">'+action("screeningBack","Вернуться к сводке аудита")+'</div>');
  }
  async function loadScreenAudit(m,id){
    m.s.screeningWork=null;m.s.screeningId=id||"";
    m.s.screeningAudit=null;m.s.screenReview=null;
    if(id)[m.s.screeningAudit,m.s.screenReview]=await Promise.all([rpc("screening/status",{id}),loadScreeningReview(id)]);
  }
  actions.screeningOpen=async m=>{
    const listing=await rpc("screening/list",{});
    m.s.screeningOpen=true;m.s.screeningList=listing;
    await loadScreenAudit(m,m.s.screeningId||listing.audits?.[0]?.id);show(m,drawSources(m));
  };
  changes.auditSelect=async(m,id)=>{await loadScreenAudit(m,id);show(m,drawSources(m))};
  submissions.screeningCreate=async(m,p)=>{
    const {selected_n,rejected_n,...rest}=p;
    const r=await rpc("screening/create",{...rest,filters:screenFilter(m.s),sample_sizes:{selected:selected_n,rejected:rejected_n}});
    m.s.screeningList=await rpc("screening/list",{});m.s.screeningId=r.id;m.s.screeningAudit=r;m.s.screeningWork=null;m.s.screenReview=await loadScreeningReview(r.id);
    m.s.issueDates={before:p.before,after:p.after};show(m,drawSources(m));report(m,"Основа и выборка зафиксированы.");
  };
  submissions.screeningWork=async(m,p)=>{
    m.s.screeningWork=await rpc("screening/worklist",{id:m.s.screeningId,assignee:p.assignee});m.s.screenActor=p.assignee;m.s.screenRecord="";
    show(m,drawSources(m));report(m,"Рабочий список загружен.");
  };
  changes.screenRecord=(m,v)=>{m.s.screenRecord=v;show(m,drawSources(m))};
  actions.screeningBack=async m=>{await loadScreenAudit(m,m.s.screeningId);show(m,drawSources(m))};
  submissions.screeningLabel=async(m,p)=>{
    const w=m.s.screeningWork,open=entries(w.items).filter(r=>!r.submitted),r=open.find(row=>row.record_id===m.s.screenRecord)||open[0];
    if(!r)throw Error("Нет открытой записи для оценки.");
    await rpc("screening/label",{id:w.id,record_id:r.record_id,assignee:m.s.screenActor,role:w.role,frame_sha256:w.frame_sha256,...p});
    m.s.screeningWork=await rpc("screening/worklist",{id:w.id,assignee:m.s.screenActor});m.s.screenRecord="";
    show(m,drawSources(m));report(m,"Внешнее заключение зарегистрировано.");
  };
  function drawSources(m) {
    if(m.s.screeningWork)return screeningWork(m);
    const data = m.radar,
      rows = entries(data.records),
      agg = m.facets || data.aggregates || {},
      p = m.s.filters;
    const dim = (k, l) => {
      const a = entries(agg[k]).map(x => x.value);
      if (p[k] && !a.includes(p[k])) a.push(p[k]);
      return select(k, l, [["", "Все"], ...a.map(v => [v, tr(v)])], p[k] || "");
    };
    const filters = fields(field("q", "Название, показание, идентификатор", p.q || "", "search") + field("as_of", "Наблюдения по дату", p.as_of || "", "date") + dim("source", "Источник") + dim("phase", "Фаза") + dim("event", "Событие") + dim("site_country", "Страна площадки") + dim("jurisdiction", "Юрисдикция регулятора") + dim("status", "Статус исследования"));
    const more = fold("Дополнительные фильтры", fields(dim("area", "Область") + dim("modality", "Тип вмешательства") + dim("identity", "Связь с досье") + dim("adverse", "Нежелательные явления") + field("observed_from", "Впервые наблюдалось с", p.observed_from || "", "date") + field("published_from", "Публикация с", p.published_from || "", "date") + field("published_to", "Публикация по", p.published_to || "", "date")));
    const sel = rows.find(r => r.id === m.s.radarId) || rows[0],
      basis = m.s.dateBasis || "first_observed";
    const sourceRows = table(["Запись", "Источник", "Фаза / статус", "События"], rows.map(r => [action("radarNode", r.title || r.id, r.id, "sc-link") + '<small>' + text(r.id) + '</small>', text(r.source), text(displayTerms(r.phases)||"—") + '<small>' + text(tr(r.status)) + '</small>', text(entries(r.events).map(tr).join(" · "))]));
    const moreNext = data.offset + rows.length < data.total,
      morePrev = data.offset > 0;
    const pager = '<div class="sc-actions">' + action("sourcePage", "Предыдущие", "prev", "", morePrev ? "" : "disabled") + action("sourcePage", "Следующие", "next", "", moreNext ? "" : "disabled") + '<small>' + text(rows.length ? data.offset + 1 + "–" + (data.offset + rows.length) + " из " + data.total : "0 записей") + '</small></div>';
    const dates = select("basis", "Основание времени", [["first_observed", "Первое локальное наблюдение"], ["event_date", "Дата события"], ["public_available_at", "Дата публикации"], ["captured", "Дата снимка"]], basis, 'data-sc-change="dateBasis"');
    const info = sel ? '<h3>' + text(sel.title) + '</h3>' + kv([["ID", sel.id], ["Источник", sel.source], ["Дата события", sel.event_date], ["Дата публикации", sel.public_available_at], ["Первое наблюдение", sel.first_observed], ["Юрисдикция", sel.jurisdiction], ["Страны площадок", entries(sel.site_countries).join(", ")], ["SHA-256", sel.hash]]) + '<p>' + ext(sel.url, "Открыть источник ↗") + '</p><p><a href="' + text(routeUrl("evidence", sel.asset)) + '">Открыть основания досье</a></p>' + fold("Идентификация и пропуски", pretty({
      identity: sel.identity,
      missing: sel.missing,
      provenance: sel.provenance
    })) : bare("Запись не выбрана.");
    const i = m.s.issue || {},
      ij = i.summary;
    const issueOut = ij ? stats([["До", ij.before], ["После", ij.after], ["Добавлено", ij.added], ["Изменилось", ij.changed], ["Вышло из выборки", ij.left]]) + ["added", "changed", "left", "technical"].map((k, j) => fold(["Новые записи", "Содержательные изменения", "Вышли из выборки", "Технические изменения"][j], table(["Запись", "Изменение", "Основание"], entries(i[k]).map(v => [text(v.title || v.id), text(v.change) + " " + text(val(v.changed_fields || "")), ext(v.url, v.source)])))).join("") : "";
    const discoverRes = m.s.discover ? stats([["Статус", tr(m.s.discover.state)], ["Получено", m.s.discover.found], ["Снимки", m.s.discover.snapshots], ["Запросы", m.s.discover.requests]]) + (m.s.discover.error ? note(m.s.discover.error) : "") + fold("Ответ и параметры реестра", pretty(m.s.discover)) : "";
    return panel("Поиск по локальным снимкам", form("sourceFilter", filters + more, "Найти записи")) + panel("Временная матрица источников", dates + eventMap(rows, basis)) + '<div class="sc-grid">' + panel("Результаты · " + fmt(data.total), sourceRows + pager) + panel("Инспектор записи", info, "sc-inspect") + '</div>' + panel("Покрытие источников", table(["Источник", "Юрисдикция / роль", "Состояние", "Записей", "Условия"], entries(data.coverage).map(c => [text(c.source), text([c.jurisdiction, c.geo_role].filter(Boolean).join(" · ")), pill(c.state, c.state === "not_observed"), text(fmt(c.count)), text(c.reason)]))) + candidateIssuePanel(m) + screeningPanel(m) + identityPanel(m) + familyPanel(m) + panel("Сравнение двух срезов", form("issue", fields(instantField("before", "Первый срез", m.s.issueDates?.before, true) + instantField("after", "Второй срез", m.s.issueDates?.after, true)), "Сравнить срезы") + issueOut) + panel("Поиск новых регистраций в ClinicalTrials.gov", form("discover", fields(field("posted_from", "Первая публикация с", "", "date") + field("posted_to", "Первая публикация по", "", "date") + field("condition", "Публичное показание", "", "text", "maxlength=130") + select("phase", "Фаза нового исследования", [["", "Ранние фазы"], "ALL", "EARLY_PHASE1", "PHASE1", "PHASE2", "PHASE3", "PHASE4"]) + select("country", "Страна площадки", [["", "Все страны"], ["US", "США"], ["JP", "Япония"], ["CN", "Китай"], ["RU", "Россия"]]) + select("mode", "Глубина поиска", ["FAST", "DEEP"]) + field("limit", "Лимит записей", 10, "number", "required min=1 max=50 step=1")), "Получить регистрации") + discoverRes);
  }
  loaders.sources = async m => {
    m.radar = await rpc("radar", {
      limit: 25,
      ...m.s.filters
    });
    const key = m.s.filters.as_of || "";
    if (!m.s.facetBase || m.s.facetKey !== key) {
      m.s.facetBase = Object.keys(m.s.filters).some(k => !["as_of", "offset", "limit"].includes(k)) ? (await rpc("radar", {
        limit: 1,
        ...(key ? {
          as_of: key
        } : {})
      })).aggregates : m.radar.aggregates;
      m.s.facetKey = key;
    }
    m.facets = m.s.facetBase;
    return drawSources(m);
  };
  actions.radarNode = (m, id) => {
    m.s.radarId = id;
    show(m, drawSources(m));
  };
  actions.eventCell = (m, v) => {
    const rows = entries(m.radar.records),
      basis = m.s.dateBasis || "first_observed",
      sources = [...new Set(rows.map(r => r.source))],
      periods = [...new Set(rows.map(r => r[basis]?.slice(0, 7)).filter(Boolean))].sort(),
      [i, j] = v.split(",").map(Number),
      hits = rows.filter(r => r.source === sources[i] && r[basis]?.slice(0, 7) === periods[j]);
    m.content.querySelector('[data-sc-readout=events]').innerHTML = hits.map(r => action("radarNode", r.id, r.id, "sc-link")).join(" · ");
  };
  changes.dateBasis = (m, v) => {
    m.s.dateBasis = v;
    show(m, drawSources(m));
  };
  submissions.sourceFilter = async (m, p) => {
    m.s.filters = p;
    m.s.issue = null;
    m.s.decisionIssue = null;
    m.s.national = null;
    m.s.identityData = null;
    m.s.entityPair = null;
    m.s.novelty = null;
    m.s.families = null;
    await load(m);
  };
  actions.sourcePage = async (m, v) => {
    m.s.filters.offset = Math.max(0, m.radar.offset + (v === "next" ? 1 : -1) * m.radar.limit);
    await load(m);
  };
  submissions.issue = async (m, p) => {
    const {
      as_of,
      offset,
      limit,
      ...filters
    } = m.s.filters;
    m.s.issue = await rpc("issue", {
      ...filters,
      ...p
    });
    m.s.issueDates = p;
    show(m, drawSources(m));
    report(m, "Срезы сопоставлены.");
  };
  submissions.discover = async (m, p) => {
    m.s.discover = await rpc("discover", p);
    m.s.facetBase = null;
    await load(m);
    report(m, m.s.discover.state === "failed" ? m.s.discover.error || "Источник не ответил." : "Поиск регистраций завершён.", m.s.discover.state === "failed");
  };
  function scatter(rows, advanced, selected, cap) {
    const x = r => advanced ? r.low : r.used,
      y = r => advanced ? r.base : r.value;
    const minX = Math.min(0, ...rows.map(x)),
      maxX = Math.max(minX + 1, ...rows.map(x)),
      minY = Math.min(0, ...rows.map(y)),
      maxY = Math.max(minY + 1, ...rows.map(y));
    const px = v => 64 + (v - minX) / (maxX - minX) * 482,
      py = v => 200 - (v - minY) / (maxY - minY) * 170;
    const grid = Array.from({
      length: 5
    }, (_, i) => {
      const xx = minX + (maxX - minX) * i / 4,
        yy = minY + (maxY - minY) * i / 4;
      return '<path class="sc-line" d="M64 ' + py(yy) + 'h482"/><text class="sc-dim" x="55" y="' + (py(yy) + 4) + '" text-anchor="end">' + text(fmt(yy)) + '</text><text class="sc-dim" x="' + px(xx) + '" y="221" text-anchor="middle">' + text(fmt(xx)) + '</text>';
    }).join("");
    const glyphs = rows.map(r => {
      const cx = px(x(r)),
        cy = py(y(r)),
        selectedRow = r.id === selected,
        title = r.id + " · " + fmt(x(r)) + " / " + fmt(y(r));
      return '<g role="button" tabindex="0" aria-label="' + text(title) + '" data-sc-action="folioNode" data-value="' + text(r.id) + '"><title>' + text(title) + '</title><circle cx="' + cx + '" cy="' + cy + '" r="' + (selectedRow ? 7 : r.nondominated ? 5 : 3.3) + '" fill="' + (r.feasible ? 'var(--sc-fill)' : 'var(--sc-paper)') + '" stroke="' + (selectedRow ? 'var(--sc-ink)' : r.feasible ? 'var(--sc-fill)' : 'var(--sc-warm)') + '" stroke-width="' + (selectedRow ? 2.5 : 1.5) + '"/></g>';
    }).join("");
    const front = rows.filter(r => r.nondominated).sort((a, b) => x(a) - x(b)),
      line = front.map(r => px(x(r)) + "," + py(y(r))).join(" ");
    const ref = Number.isFinite(cap) && cap >= minX && cap <= maxX ? '<path d="M' + px(cap) + ' 20V200" stroke="var(--sc-warm)" stroke-dasharray="4 4"><title>' + text(advanced ? "Порог LOW" : "Лимит ресурса") + '</title></path>' : "";
    return '<div class="sc-scroll sc-scatter" tabindex="0" role="region" aria-label="Координаты портфелей"><svg class="sc-chart" viewBox="0 0 620 248" role="group" aria-label="Пространство портфельных комбинаций"><text x="64" y="13">' + text(advanced ? "BASE · млн ₽" : "NPV · млн ₽") + '</text>' + grid + '<path class="sc-axis" d="M64 20V200H546"/>' + ref + '<polyline points="' + line + '" fill="none" stroke="var(--sc-fill)" stroke-width="1.5"/>' + glyphs + '<text x="545" y="244" text-anchor="end">' + text(advanced ? "LOW · млн ₽" : "Использованный ресурс · ед.") + '</text></svg></div>' + desc("Закрашенные точки допустимы. Контурные точки нарушают ограничение. Пунктир — " + (advanced ? "порог LOW, " + fmt(cap) + " млн ₽." : "лимит мощности, " + fmt(cap) + " ед.") + " Линия соединяет недоминируемые варианты.") + (advanced ? desc("Граница до применения порога, (LOW, BASE), млн ₽: " + front.map(r => "(" + fmt(r.low) + ", " + fmt(r.base) + ")").join(" · ")) : "");
  }
  function projectRow(p = {}) {
    return '<div class="sc-fields" data-sc-project>' + field("id", "Проект", p.id || "", "text", "required maxlength=60") + field("asset", "Актив", p.asset || "", "text", "maxlength=100") + field("route", "Маршрут", p.route || "", "text", "maxlength=100") + field("value", "NPV, млн ₽", p.value ?? "", "number", "required step=any") + field("resource", "Ресурс, ед.", p.resource ?? "", "number", "required step=any min=0") + field("groups", "Группы исключения", entries(p.exclusion_groups).join(", ")) + select("eligible", "Допуск проекта", [["true", "Допущен"], ["false", "Исключён"]], String(p.eligible !== false)) + action("removeProject", "Удалить проект") + '</div>';
  }
  function drawPortfolio(m) {
    const d = m.folio,
      a = entries(d.alternatives),
      adv = d.case_id === "routes81",
      s = m.s;
    const focus = a.find(r => r.id === s.folioNode) || a.find(r => r.id === d.optimal_ties?.[0]) || a[0];
    const mode = select("portfolio_case", "Модель портфеля", [["minimal", "Один ресурс и альтернативы"], ["routes81", "81 комбинация маршрутов"]], adv ? "routes81" : "minimal", 'data-sc-change="portfolioCase"');
    const config = adv ? fields(Object.entries(d.limits).map(([k, v]) => field(k, tr(k), v, "number", "required min=0 step=any")).join("") + field("min_low", "Минимум LOW, млн ₽", d.min_low, "number", "required step=any")) : field("capacity", "Общая мощность, ед.", d.capacity, "number", "required min=0 step=any") + '<div data-sc-projects>' + d.projects.map(projectRow).join("") + '</div>' + action("addProject", "Добавить проект");
    const filters = select("folioFilter", "Показать комбинации", [["", "Все"], ["feasible", "Допустимые"], ["blocked", "Недопустимые"], ["frontier", "Недоминируемые"]], s.folioFilter || "", 'data-sc-change="folioFilter"');
    const filtered = a.filter(r => s.folioFilter === "feasible" ? r.feasible : s.folioFilter === "blocked" ? !r.feasible : s.folioFilter === "frontier" ? r.nondominated : true);
    const head = adv ? ["Комбинация", "LOW", "BASE", "HIGH", "Лимиты и риск"] : ["Комбинация", "Ресурс", "NPV, млн ₽", "Ограничения"];
    const rowValues = r => adv ? [r.low, r.base, r.high] : [r.used, r.value],
      limit = 100,
      offset = Math.max(0, Math.min(s.folioOffset || 0, Math.floor(Math.max(0, filtered.length - 1) / limit) * limit));
    const grid = table(head, filtered.slice(offset, offset + limit).map(r => [action("folioNode", r.id, r.id, "sc-link"), ...rowValues(r).map(v => text(fmt(v))), text((adv ? r.risk_reasons : r.reasons).map(tr).join(", ") || "Выполнены")]));
    const out = panel("Условия и проекты", mode + form("portfolio", config, "Перебрать комбинации")) + stats([["Выбранная комбинация", d.selected?.join(" + ") || "Отказ"], [adv ? "BASE, млн ₽" : "NPV, млн ₽", d.value], ["Допустимы", d.feasible_count ?? a.filter(r => r.feasible).length], [adv ? "Прошли порог LOW" : "На границе Парето", adv ? d.risk_count : d.frontier.length]]);
    const detail = focus ? kv([["Комбинация", focus.id], ["Выбранные проекты", focus.selected], ["Допустимость", focus.feasible ? "Да" : "Нет"], ["Ограничения", (focus.risk_reasons || focus.reasons).map(tr).join(", ") || "Выполнены"], ...(adv ? [["LOW, млн ₽", focus.low], ["BASE, млн ₽", focus.base], ["HIGH, млн ₽", focus.high], ...Object.entries(focus.slack || {}).map(([k, v]) => ["Резерв · " + tr(k), v])] : [["Ресурс", focus.used], ["NPV, млн ₽", focus.value]])]) : bare("Нет сочетаний.");
    return '<section id="linked-portfolio"></section>' + out + '<div class="sc-grid">' + panel("Пространство допустимых решений", scatter(a, adv, focus?.id, adv ? d.min_low : d.capacity)) + panel("Паспорт комбинации", detail, "sc-inspect") + '</div>' + panel("Реестр комбинаций", filters + grid + (filtered.length > limit ? '<div class="sc-actions">' + action("folioPage", "Предыдущие", Math.max(0, offset - limit), "", offset ? "" : "disabled") + action("folioPage", "Следующие", offset + limit, "", offset + limit < filtered.length ? "" : "disabled") + '<small>' + text(offset + 1 + "–" + Math.min(offset + limit, filtered.length) + " из " + filtered.length) + '</small></div>' : "") + desc(d.policy) + fold("Основания расчёта", list(d.sources)));
  }
  loaders.portfolio = async m => {
    m.folio = await rpc("portfolio", m.s.folioInputs || {});
    return drawPortfolio(m);
  };
  changes.portfolioCase = async (m, v) => {
    m.s.folioInputs = v === "routes81" ? {
      case_id: "routes81"
    } : {};
    m.s.folioOffset = 0;
    await load(m);
  };
  changes.folioFilter = (m, v) => {
    m.s.folioFilter = v;
    m.s.folioOffset = 0;
    show(m, drawPortfolio(m));
  };
  actions.folioPage = (m, v) => {
    m.s.folioOffset = +v;
    show(m, drawPortfolio(m));
  };
  actions.folioNode = (m, id) => {
    m.s.folioNode = id;
    show(m, drawPortfolio(m));
  };
  actions.addProject = m => {
    const rows = m.content.querySelector("[data-sc-projects]");
    if (rows.children.length >= 12) {
      report(m, "Предел полного перебора — 12 проектов.");
      return;
    }
    rows.insertAdjacentHTML("beforeend", projectRow());
    rows.lastElementChild.querySelector("input").focus();
  };
  actions.removeProject = (m, v, b) => b.closest("[data-sc-project]").remove();
  submissions.portfolio = async (m, p, f) => {
    let args;
    if (m.folio.case_id === "routes81") {
      args = {
        case_id: "routes81",
        ...p
      };
    } else {
      args = {
        capacity: Number(f.elements.capacity.value),
        projects: [...f.querySelectorAll("[data-sc-project]")].map(row => {
          const obj = {};
          row.querySelectorAll("input,select").forEach(i => {
            if (i.value === "") return;
            if (i.name === "groups") obj.exclusion_groups = i.value.split(",").map(s => s.trim()).filter(Boolean);else obj[i.name] = i.name === "eligible" ? i.value === "true" : i.type === "number" ? Number(i.value) : i.value;
          });
          return obj;
        })
      };
    }
    const result = await rpc("portfolio", args);
    m.folio = result;
    m.s.folioInputs = args;
    m.s.folioOffset = 0;
    show(m, drawPortfolio(m));
    report(m, "Перебор завершён.");
  };
  function drawMarket(m) {
    const d = m.market,
      s = m.s,
      rows = entries(d.observations),
      fx = entries(d.fx),
      receipt = s.marketValue;
    const obs = new Map(rows.map(o => [o.id, o]));
    const chosen = obs.get(s.marketObservation) || rows[0];
    const fieldsRow = r => [action("marketObservation", [r.sku, tr(r.stage)].filter(Boolean).join(" · ") || r.id, r.id, "sc-link"), text(r.effective_date), text([fmt(r.quantity), r.unit].filter(Boolean).join(" ")), text([r.price_low, r.price_high].map(fmt).join(" – ")), text([r.pack_price_low, r.pack_price_high].map(fmt).join(" – ")), text(fmt(r.version))];
    const source = chosen ? kv([["Источник", chosen.source_ref], ["Локатор", chosen.locator], ["SKU", chosen.sku], ["Стадия", tr(chosen.stage)], ["Дата", chosen.effective_date], ["Версия", chosen.version]]) + ext(chosen.source_ref, "Открыть источник") : "";
    const marketForm = form("marketScope", fields(field("as_of", "Срез российского рынка", s.marketDate || "", "date")), "Открыть срез");
    const imports = d.template && !s.marketDate ? fold("Внести наблюдения по документу", form("marketImport", fields(field("key", "Идентификатор пакета источника", "", "text", "required maxlength=120") + area("rows", "Строки документа · JSON", JSON.stringify(Array.isArray(d.template) ? d.template : [d.template], null, 2), "required")), "Принять наблюдения")) : "";
    const csvForm = s.marketDate ? "" : fold("Импорт CSV", form("marketImportCSV", fields(field("key", "Идентификатор пакета CSV", "", "text", "required") + field("file", "Файл наблюдений CSV", "", "file", 'required accept=".csv,text/csv"')), "Импортировать CSV"));
    const publicSource = d.public_record && !s.marketDate ? action("marketPublic", "Включить подтверждённое публичное предложение", d.public_record) : "";
    const fxForm = form("marketFX", fields(field("date", "Дата валютного курса", s.marketDate || "", "date", "required") + field("currencies", "Коды валют через запятую", "USD, CNY, JPY", "text", "required")), "Получить курсы Банка России");
    const quotes = table(["Валюта", "Номинал", "Курс за номинал, ₽", "За единицу, ₽", "Действует с", "Источник"], fx.map(r => [text(r.currency), text(fmt(r.nominal)), text(fmt(r.value_rub)), text(fmt(r.unit_rate_rub)), text(r.effective_date), ext(r.source_url, "Банк России ↗")]));
    const monetary = form("marketValueFX", fields(field("amount_low", "Нижняя выплата", "", "number", "min=0 step=any required") + field("amount_high", "Верхняя выплата", "", "number", "min=0 step=any required") + select("fx_id", "Валюта и датированный курс", [["", "RUB"], ...fx.map(r => [r.id, r.currency + " · " + r.effective_date + " · " + fmt(r.unit_rate_rub) + " ₽"])]) + field("source_ref", "Основание сценарной выплаты", "", "text", "required")), "Оценить интервал аванса");
    const net = rows.length ? form("marketValueNet", fields(select("observation_id", "Ценовое наблюдение", rows.map(r => [r.id, r.sku + " · " + r.stage + " · " + r.effective_date]), chosen?.id) + field("discount", "Скидка как доля", "", "number", "required min=0 max=1 step=any") + field("discount_source", "Источник скидки", "", "text", "required")), "Проверить цену производителя") : bare("Для расчёта чистой цены требуется ценовое наблюдение.");
    let chains = "";
    if (entries(d.chains).length) chains = panel("Стадии цепочки поставки", table(["Цепочка", "SKU", "Стадия", "Эквивалент упаковок", "Стоимость, диапазон ₽"], d.chains.flatMap(c => Object.entries(c.stages || {}).map(([k, v]) => [text(c.chain_id), text(c.sku), text(tr(k)), text(fmt(v.pack_equivalents)), text([v.value_low, v.value_high].map(fmt).join(" – "))]))) + desc("Наблюдения на разных стадиях одной цепочки представлены раздельно."));
    return panel("Российский срез", marketForm + stats([["Наблюдения", rows.length], ["Цепочки", entries(d.chains).length], ["Курсы валют", fx.length]]) + fold("Доступность источников", table(["Источник", "Состояние", "Причина"], entries(d.references).map(r => [ext(r.url, r.name || r.url), pill(r.state), text(r.reason)])))) + '<div class="sc-grid">' + panel("Реестр цен и объёмов", table(["Позиция / стадия", "Дата", "Количество", "Цена в исходной единице", "Цена за уп.", "Версия"], rows.map(fieldsRow)) + publicSource + imports + csvForm) + panel("Инспектор рыночного наблюдения", source || bare("Нет наблюдений в заданной области."), "sc-inspect") + '</div>' + chains + panel("Валютный курс", fxForm + quotes + (s.fxReceipt ? fold("Квитанция получения курса", pretty(s.fxReceipt)) : "")) + panel("Оценка платежа и чистой цены", monetary + fold("Цена производителя", net) + (receipt ? stats([["Состояние", tr(receipt.state || receipt.status)], ["Нижняя граница, ₽", receipt.low_rub], ["Верхняя граница, ₽", receipt.high_rub]]) + (receipt.reason ? note(receipt.reason) : "") + fold("Расчёт и основания", pretty(receipt)) : ""));
  }
  loaders.market = async m => {
    m.market = await rpc("ru-market", {
      asset_id: m.aid,
      ...(m.s.marketDate ? {
        as_of: m.s.marketDate
      } : {})
    });
    return drawMarket(m);
  };
  actions.marketObservation = (m, id) => {
    m.s.marketObservation = id;
    show(m, drawMarket(m));
  };
  submissions.marketScope = async (m, p) => {
    m.s.marketDate = p.as_of || "";
    m.s.marketValue = null;
    await load(m);
  };
  submissions.marketImport = async (m, p) => {
    const a = JSON.parse(p.rows);
    if (!Array.isArray(a)) throw Error("Ожидается массив строк источника.");
    await rpc("ru-market/import", {
      asset_id: m.aid,
      key: p.key,
      rows: a
    });
    await load(m);
    report(m, "Пакет наблюдений обработан.");
  };
  actions.marketPublic = async (m, key) => {
    await rpc("ru-market/import", {
      asset_id: m.aid,
      key: "public-" + key,
      public_record: key
    });
    await load(m);
    report(m, "Публичное предложение включено в реестр.");
  };
  submissions.marketImportCSV = async (m, p, f) => {
    const file = f.elements.file.files[0];
    if (!file) throw Error("Выберите CSV.");
    const csv = await file.text();
    await rpc("ru-market/import", {
      asset_id: m.aid,
      key: p.key,
      csv
    });
    await load(m);
    report(m, "Наблюдения из CSV обработаны.");
  };
  submissions.marketFX = async (m, p) => {
    m.s.fxReceipt = await rpc("ru-market/fx", {
      date: p.date,
      currencies: p.currencies.split(",").map(x => x.trim().toUpperCase()).filter(Boolean)
    });
    await load(m);
    report(m, "Статус получения курса: " + tr(m.s.fxReceipt.state || m.s.fxReceipt.status));
  };
  submissions.marketValueFX = async (m, p) => {
    const q = entries(m.market.fx).find(v => v.id === p.fx_id);
    const request = {
      asset_id: m.aid,
      kind: "license_upfront",
      amount_low: String(p.amount_low),
      amount_high: String(p.amount_high),
      currency: q?.currency || "RUB",
      basis: "scenario",
      source_ref: p.source_ref,
      ...(q ? {
        fx_id: q.id,
        valuation_date: q.effective_date
      } : {}),
      ...(m.s.marketDate ? {
        as_of: m.s.marketDate
      } : {})
    };
    m.s.marketValue = await rpc("ru-market/value", request);
    show(m, drawMarket(m));
    report(m, "Оценка аванса получена.");
  };
  submissions.marketValueNet = async (m, p) => {
    m.s.marketValue = await rpc("ru-market/value", {
      asset_id: m.aid,
      kind: "manufacturer_net",
      ...p,
      discount: String(p.discount),
      ...(m.s.marketDate ? {
        as_of: m.s.marketDate
      } : {})
    });
    show(m, drawMarket(m));
    report(m, "Цена проверена по указанным основаниям.");
  };
  function drawReviews(m) {
    const s = m.s,
      items = entries(m.reviewList?.items),
      d = m.reviewDossier,
      r = m.reviewItem,
      scope = r?.scope || {};
    const roles = [["market", "Рынок"], ["legal", "Юридическая"], ["clinical", "Клиническая"], ["regulatory", "Регуляторная"], ["cmc", "CMC"], ["economics", "Экономическая"], ["portfolio", "Портфельная"]];
    const states = [["", "Все"], ["open", "Открыто"], ["responded", "Ответ получен"], ["returned", "Возвращено"], ["accepted", "Принято"], ["withdrawn", "Отозвано"]];
    const listing = form("reviewFilter", fields(select("status", "Состояние задания", states, s.reviewFilter || "")), "Применить") + table(["Вопрос", "Назначено", "Статус", "Срок", "Версия"], items.map(x => [action("reviewItem", x.question, x.id, "sc-link"), text(x.assignee), pill(x.status, !!x.scope_stale), text(x.due_at), text(x.revision)])) + '<div class="sc-actions">' + action("retry", "Обновить очередь") + '<a class="sc-button" href="/review" target="_blank" rel="noopener noreferrer">Рабочее место рецензента ↗</a></div>';
    const create = form("expertCreate", fields(select("role", "Профиль экспертизы", roles,s.legalDraft?.role||"") + field("assignee", "Идентификатор рецензента", "", "text", "required") + field("territory", "Территория", "RU", "text", "required") + field("indication", "Показание", d.indication || "", "text", "required") + field("as_of", "Дата исходного среза", "", "date", "required") + field("due_at", "Срок ответа · местное время", "", "datetime-local", "required") + field("revisit_on", "Дата пересмотра", "", "date", "required") + field("decision_ref", "Ссылка на решение", s.lastDecisionId || "", "text", "required") + field("source_ref", "Источник и версия", s.legalDraft?.source_ref||"", "text", "required") + area("question", "Вопрос рецензенту", s.legalDraft?.question||"", "required") + area("missing_evidence", "Недостающие доказательства", s.legalDraft?.missing_evidence||"", "required") + area("decision", "Решение на экспертизе", "", "required") + area("challenge", "Возражение для проверки", s.legalDraft?.challenge||"", "required")), "Зарегистрировать запрос");
    const fresh = panel("Новый запрос на экспертизу", fold("Оформить запрос · версия досье " + d.revision, create));
    if (!r) return panel("Назначения", listing) + fresh;
    const terminal = ["accepted", "withdrawn"].includes(r.status);
    const data = kv([["Идентификатор", r.id], ["Вопрос", r.question], ["Ответственный", r.assignee], ["Статус", tr(r.status)], ["Ожидается от", tr(r.pending_with)], ["Статус срока", tr(r.deadline_state)], ["География", scope.territory], ["Показание", scope.indication], ["Дата среза", scope.as_of], ["Исходная / текущая версия досье", scope.dossier_revision + " / " + r.current_dossier_revision], ["Источник", scope.source_ref], ["Ссылка на решение", scope.decision_ref], ["Решение", r.decision], ["Недостающие сведения", r.missing_evidence], ["Возражение", r.challenge], ["Дата пересмотра", r.revisit_on]]);
    const resp = r.latest_response;
    const response = resp ? kv([["Позиция рецензента", tr(resp.position)], ["Ответ", resp.statement], ["Основания", resp.evidence_refs], ["Рецензент", resp.reviewer], ["Дата", resp.at]]) : bare("Ответ рецензента ещё не зарегистрирован.");
    const adjudicate = terminal ? "" : form("expertAction", fields(select("op", "Действие", [...(r.status === "responded" ? [["accept", "Принять ответ"], ["return", "Вернуть рецензенту"]] : []), ["withdraw", "Отозвать запрос"]]) + area("reason", "Причина действия", "", "required")), "Зафиксировать действие");
    const revise = terminal ? "" : fold("Пересмотреть основание запроса", form("expertRevise", fields(field("source_ref", "Новое основание", scope.source_ref || "", "text", "required") + field("decision_ref", "Ссылка на обновлённое решение", scope.decision_ref || "", "text", "required") + area("decision", "Обновлённое решение", r.decision || "", "required") + area("retained_evidence", "Сохраняемые ссылки · по одной на строку", "") + area("reason", "Причина пересмотра", "", "required")), "Сохранить новую версию запроса"));
    return panel("Назначения", listing) + fresh + panel("Паспорт запроса", data + (r.scope_stale ? note("Исходная версия досье изменилась. Для рассмотрения актуального решения пересмотрите основание запроса.") : "")) + panel("Ответ и решение оператора", response + adjudicate + revise) + panel("Журнал версий", table(["Версия", "Дата", "Участник", "Действие", "Подробности"], entries(r.history).map(h => [text(h.revision), text(h.at), text(h.actor_type + " · " + h.actor_id), text(tr(h.action)), fold("Запись", pretty(h.details))])));
  }
  loaders.reviews = async m => {
    [m.reviewList, m.reviewDossier] = await Promise.all([rpc("expert/list", {
      asset_id: m.aid,
      ...(m.s.reviewFilter ? {
        status: m.s.reviewFilter
      } : {})
    }), api("dossier/" + encodeURIComponent(m.aid))]);
    const rows = entries(m.reviewList.items);
    const id = rows.some(r => r.id === m.s.expertId) ? m.s.expertId : rows[0]?.id;
    m.reviewItem = id ? await rpc("expert/get", {
      id
    }) : null;
    return drawReviews(m);
  };
  actions.reviewItem = async (m, id) => {
    m.s.expertId = id;
    await load(m);
  };
  submissions.reviewFilter = async (m, p) => {
    m.s.reviewFilter = p.status || "";
    await load(m);
  };
  submissions.expertCreate = async (m, p) => {
    const due = new Date(p.due_at);
    if (!Number.isFinite(due.getTime())) throw Error("Некорректный срок ответа.");
    const r = await rpc("expert/create", {
      ...p,
      asset_id: m.aid,
      dossier_revision: m.reviewDossier.revision,
      due_at: due.toISOString(),
      idempotency_key: rid()
    });
    m.s.legalDraft=null;
    m.s.expertId = r.id;
    m.s.reviewFilter = "";
    await load(m);
    report(m, "Экспертный запрос зарегистрирован.");
  };
  submissions.expertAction = async (m, p) => {
    await rpc("expert/" + p.op, {
      id: m.reviewItem.id,
      expected_revision: m.reviewItem.revision,
      idempotency_key: rid(),
      reason: p.reason
    });
    await load(m);
    report(m, "Действие зарегистрировано.");
  };
  submissions.expertRevise = async (m, p) => {
    await rpc("expert/revise", {
      ...p,
      id: m.reviewItem.id,
      expected_revision: m.reviewItem.revision,
      dossier_revision: m.reviewItem.current_dossier_revision,
      retained_evidence: p.retained_evidence.split(/\r?\n/).map(x => x.trim()).filter(Boolean),
      idempotency_key: rid()
    });
    await load(m);
    report(m, "Новая версия запроса зарегистрирована.");
  };
  const patentStatus={listed:"Есть американские записи",no_matching_product:"Продукт в этом выпуске не найден",observed_no_patent_rows:"Опубликованных патентных строк для продукта нет",not_captured:"Допустимый снимок отсутствует",out_of_scope_biologic:"Биопрепарат вне области Orange Book",unsupported_asset:"Актив вне области данного поиска",source_unavailable:"Источник недоступен",source_edition_regression:"Получена более ранняя редакция FDA",source_edition_unverified:"Редакцию поступивших данных установить не удалось"};
  const patentFields={product_no:"Номер продукта",trade_name:"Торговое название",strength:"Дозировка",dosage_form_route:"Лекарственная форма / путь введения",ingredient:"Действующее вещество",applicant:"Заявитель",approval_date:"Одобрение FDA",patent_number:"Номер патента",reported_expiry:"Сообщённая дата истечения",submitted_to_fda:"Дата подачи в FDA",drug_substance_flag:"Вещество",drug_product_flag:"Готовый продукт",use_code:"Код применения",delist_request_flag:"Запрос об исключении",code:"Код эксклюзивности"};
  function patentChanges(change){
    if(!change)return "";
    const rows=[];
    for(const [key,label] of [["products","Продукт"],["patents","Патент"],["exclusivities","Эксклюзивность"]]){
      const diff=change[key]||{};
      for(const [action,lang] of [["added","Добавлена строка"],["no_longer_listed","Строка отсутствует в новом выпуске"]]){
        for(const row of entries(diff[action]))rows.push([text(label),text(lang),kv(Object.entries(row).map(([field,value])=>[patentFields[field]||field,value]))]);
      }
      for(const row of entries(diff.modified))rows.push([text(label),text("Изменены поля"),kv(Object.entries(row.key||{}).map(([k,v])=>[patentFields[k]||k,v]))+
        table(["Поле","Предыдущее значение","Новое наблюдение"],Object.entries(row.fields||{}).map(([k,v])=>[text(patentFields[k]||k),text(val(v.previous)),text(val(v.observed))]))]);
    }
    return fold("Изменения относительно предыдущего снимка FDA",desc(change.meaning||"")+table(["Тип записи","Изменение","Наблюдаемые поля"],rows));
  }
  function patentPanel(m){
    const p=m.s.patents,at=m.s.routeInputs.as_of;
    const controls='<div class="sc-actions">'+action("patentsStatus","Показать патентный срез США")+(at?"":action("patentsRefresh","Получить выпуск FDA Orange Book"))+'</div>';
    if(!p)return panel("Патенты и эксклюзивность в США",desc("Сведения по продуктам и номерам заявок из FDA Orange Book. Территориальные права в России требуют отдельной юридической экспертизы.")+controls);
    const snap=p.snapshot||{},r=p.russia||{},sum=p.summary||{};
    const status=patentStatus[p.status]||tr(p.status),dateBasis=kv([["Юрисдикция","США"],["Корпус",p.scope?.corpus||"FDA Orange Book"],["Выпуск FDA",snap.edition],["Изменение источника",snap.source_last_modified],["Зафиксировано локально",snap.as_observed_at],["SHA-256 архива",snap.transport_sha256],["SHA-256 проекции",snap.projection_sha256]]);
    const productRows=entries(p.products).map(x=>[text(x.product_no),text(x.trade_name),text(x.strength),text(x.dosage_form_route),text(x.applicant),text(x.approval_date)]);
    const patentRows=entries(p.patents).map(x=>[text(x.product_no),text(x.patent_number),text(x.reported_expiry),text(x.submitted_to_fda),text(x.use_code||"—"),text(x.drug_substance_flag==="Y"?"Да":"Не указано"),text(x.drug_product_flag==="Y"?"Да":"Не указано"),text(x.delist_request_flag==="Y"?"Да":"Не указано")]);
    const exclRows=entries(p.exclusivities).map(x=>[text(x.product_no),text(x.code),text(x.reported_expiry)]);
    return panel("Патенты и эксклюзивность в США",controls+pill(status)+stats([["Продукты",sum.product_count],["Различные патенты",sum.distinct_patents],["Патентные строки",sum.patent_row_count],["Строки эксклюзивности",sum.exclusivity_row_count]])+dateBasis+(p.received_at?note("Оставлена предыдущая принятая проекция. Дата получения "+p.received_at+", заявленная редакция "+(p.received_edition||"не указана")+"."):"")+(snap.url?ext(snap.url,"Выпуск FDA Orange Book ↗"):"")+
      fold("Продукты и одобрения FDA",table(["Номер продукта","Торговое название","Дозировка","Форма / путь введения","Заявитель","Одобрение FDA"],productRows))+
      fold("Патентные строки заявителя",table(["Продукт","Патент США","Сообщённая дата истечения","Подано в FDA","Код применения","Вещество","Готовый продукт","Запрос об исключении"],patentRows))+
      fold("Отдельные периоды эксклюзивности",table(["Продукт","Код","Сообщённая дата истечения"],exclRows))+
      patentChanges(p.change)+fold("Пределы интерпретации",list(p.limits))+(r.historical_registration_pointer?fold("Историческая ссылка на регистрацию в РФ",kv([["Продукт",r.historical_registration_pointer.product],["Сообщённая дата регистрации",r.historical_registration_pointer.reported_registration_date],["Документ",r.historical_registration_pointer.document_type]])+ext(r.historical_registration_pointer.source,r.historical_registration_pointer.locator)+desc(r.historical_registration_pointer.scope)):"")+note("Российская территория · "+(r.status==="unresolved"?"права не установлены":tr(r.status||"unknown"))+". Для решения о свободе использования требуется проверка действующих прав, территории и объёма притязаний.")+
      (p.expert_request?action("patentExpert","Подготовить вопрос юридическому эксперту"):""));
  }
  actions.patentsStatus=async m=>{m.s.patents=await rpc("patents/status",{asset_id:m.aid,...(m.s.routeInputs.as_of?{as_of:m.s.routeInputs.as_of}:{})});show(m,drawRoutes(m));report(m,"Патентный срез открыт.")};
  actions.patentsRefresh=async m=>{m.s.patents=await rpc("patents/refresh",{asset_id:m.aid});show(m,drawRoutes(m));report(m,patentStatus[m.s.patents.status]||tr(m.s.patents.status))};
  actions.patentExpert=(m)=>{m.s.legalDraft=m.s.patents.expert_request;location.hash=routeUrl("reviews",m.aid)+"/legal"};
  function drawRoutes(m) {
    const d = m.routes,
      s = m.s,
      scope = d.scope || {},
      all = entries(d.routes),
      selected = all.find(r => r.id === s.routeId) || all[0],
      reqs = entries(selected?.requirements),
      g = reqs.find(q => q.id === s.requirement) || reqs[0],
      graphNodes = entries(m.routeGraph.nodes);
    const scopeForm = form("routes", fields(field("company", "Компания", scope.company || "") + field("territory", "Территория", scope.territory || "RU", "text", "required minlength=2 maxlength=2") + field("indication", "Показание", scope.indication || "") + field("site", "Площадка", scope.site || "") + field("as_of", "Дата экспертизы", s.routeInputs.as_of || "", "date") + field("capabilities", "Заявленные возможности, через запятую", (s.routeInputs.capabilities || []).join(", "))), "Оценить маршруты");
    const rows = table(["Маршрут", "Состояние", "Открыто требований", "Блокировки"], all.map(r => [action("routeNode", r.label, r.id, "sc-link"), pill(r.state, r.state !== "documented_for_review"), text(entries(r.missing).length), text(entries(r.blockers).map(tr).join(", ") || "—")]));
    const reqTable = table(["Требование", "Статус", "Ответственный", "Действие"], reqs.map(k => [action("requirementNode", k.label, k.id, "sc-link"), pill(k.state, k.state !== "attested"), text(k.owner), text(k.action)]));
    const calc = graphNodes.filter(n => n.type === "Calculation" && ["conditional", "accepted"].includes(n.status)),
      decisions = graphNodes.filter(n => n.type === "Decision");
    const hasDate = !!s.routeInputs.as_of;
    const att = !g ? "" : form("routeEvidence", fields(select("assessment", "Вывод", [["uncertain", "Требует уточнения"], ["supported", "Поддержано"], ["adverse", "Неблагоприятно"]]) + field("expert", "Эксперт", "", "text", "required") + field("role", "Роль эксперта", "", "text", "required") + field("effective_from", "Действует с", "", "date", "required") + field("expires", "Действует по", "", "date", "required") + field("site", "Площадка заключения", scope.site || "") + select("source_id", "Архивный снимок", [["", "Внешний документ"], ...entries(m.routeDossier.sources).map(o => [o.id, [o.source, o.locator || o.captured, o.hash.slice(0, 8)].join(" · ")])]) + field("source_ref", "Ссылка на внешний документ") + field("source_hash", "SHA-256 внешнего документа") + field("locator", "Локатор в документе", "", "text", "required") + area("note", "Основание экспертного вывода", "", "required")), "Зарегистрировать заключение");
    const decision = calc.length && !hasDate ? form("decision", fields(select("calculation_id", "Сохранённый расчёт", calc.map(c => [c.id, c.label + " · " + c.id.slice(0, 12)]), s.calcId || calc[calc.length - 1].id) + select("route", "Продуктовый маршрут", all.map(r => [r.id, r.label]), selected?.id) + area("reason", "Основание решения", "", "required") + area("risk", "Риск", "", "required") + area("missing", "Недостающие сведения", "", "required") + area("next_step", "Следующий шаг", "", "required") + area("revisit", "Условие пересмотра", "", "required")), "Сохранить решение") : hasDate ? note("Открыт исторический срез.") : bare("Для регистрации решения сначала сохраните версию расчёта на вкладке «Экономика».");
    return panel("Область оценки", scopeForm) + patentPanel(m) + panel("Сравнение маршрутов", rows + desc("Заключение относится к указанным компании, территории, показанию и площадке.")) + '<div class="sc-grid">' + panel(selected?.label || "Требования", reqTable) + panel("Требование и основания", g ? '<h3>' + text(g.label) + '</h3>' + kv([["Ответственный", g.owner], ["Статус", tr(g.state)], ["Следующее действие", g.action]]) + (g.evidence?.length ? fold("Сохранённые заключения", pretty(g.evidence)) : bare("Подходящие экспертные заключения отсутствуют.")) : bare("Требования отсутствуют."), "sc-inspect") + '</div>' + (selected && !hasDate ? panel("Экспертиза по требованию", !scope.company || !scope.indication ? note("Укажите компанию и показание в области оценки.") : '<p>' + text(selected.label + " · " + g?.label) + '</p>' + att) : "") + panel("Решение по продукту", decision + '<p><a href="' + text(routeUrl("economics", m.aid)) + '">Открыть календарную модель</a></p>') + panel("История решений", table(["Решение", "Статус", "Риск", "Условие пересмотра"], decisions.map(n => [text(n.data?.route || n.label), pill(n.status), text(n.data?.risk), text(n.data?.revisit)])) + action("export", "Скачать досье JSON")) + exportPanel(m, m.s.routeInputs.as_of);
  }
  loaders.routes = async m => {
    [m.routes, m.routeGraph, m.routeDossier] = await Promise.all([rpc("routes", {
      asset_id: m.aid,
      ...m.s.routeInputs
    }), rpc("evidence", {
      asset_id: m.aid,
      ...(m.s.routeInputs.as_of ? {
        as_of: m.s.routeInputs.as_of
      } : {})
    }), api("dossier/" + encodeURIComponent(m.aid))]);
    return drawRoutes(m);
  };
  actions.routeNode = (m, id) => {
    m.s.routeId = id;
    m.s.requirement = "";
    show(m, drawRoutes(m));
  };
  actions.requirementNode = (m, id) => {
    m.s.requirement = id;
    show(m, drawRoutes(m));
  };
  submissions.routes = async (m, p) => {
    if (p.capabilities) p.capabilities = p.capabilities.split(",").map(x => x.trim()).filter(Boolean);
    m.s.routeInputs = p; m.s.patents=null;
    await load(m);
  };
  submissions.decision = async (m, p) => {
    const receipt = await rpc("route_decision", {
      asset_id: m.aid,
      ...p,
      request_id: rid(),
      territory: m.routes.scope.territory,
      scope: [m.routes.scope.company, m.routes.scope.territory, m.routes.scope.indication, m.routes.scope.site].filter(Boolean).join(" · ")
    });
    await load(m);
    m.s.lastDecisionId = receipt.id;
    report(m, "Решение сохранено.");
  };
  submissions.routeEvidence = async (m, p) => {
    const s = m.s,
      d = m.routes,
      route = d.routes.find(r => r.id === s.routeId) || d.routes[0],
      g = route.requirements.find(r => r.id === s.requirement) || route.requirements[0];
    const {
      asset,
      company,
      indication,
      territory
    } = d.scope;
    await rpc("route_evidence", {
      asset_id: m.aid,
      request_id: rid(),
      version: m.routeDossier.revision,
      evidence: {
        ...p,
        asset,
        company,
        territory,
        indication,
        route_id: route.id,
        requirement: g.id
      }
    });
    await load(m);
    report(m, "Экспертное заключение зарегистрировано.");
  };
  function exportPanel(m, cutoff) {
    const r = m.s.exportReceipt;
    const receipt = r ? kv([["Идентификатор комплекта", r.id], ["Создан", r.created_at], ["Срез", r.as_of], ["Версия", r.revision], ["Срок хранения", r.expires_at]]) + '<div class="sc-actions">' + action("downloadExport", "Комплект доказательств ZIP", "zip", "sc-primary") + action("downloadExport", "Таблица CSV", "csv") + action("downloadExport", "Версия для печати HTML", "html") + '</div>' + fold("Манифест файлов и SHA-256", pretty(r.manifest)) : "";
    return panel("Комплект доказательств", desc("Состав комплекта фиксируется при формировании. Включены версии, локаторы источников, ограничения и контрольные суммы.") + '<div class="sc-actions">' + action("createExport", "Сформировать комплект", cutoff || "") + '</div>' + receipt);
  }
  actions.createExport = async (m, as_of) => {
    const args = {
      asset_id: m.aid,
      request_id: rid(),
      ...(as_of ? {
        as_of
      } : {})
    };
    m.s.exportReceipt = await rpc("export/create", args);
    show(m, m.tab === "evidence" ? drawEvidence(m) : drawRoutes(m));
    report(m, "Комплект сформирован. ZIP, CSV и версия для печати доступны для скачивания.");
  };
  actions.downloadExport = async (m, format) => {
    if (!["zip", "csv", "html"].includes(format)) throw Error("Неизвестный формат");
    const id = m.s.exportReceipt?.id;
    const blob = await api("exports/" + encodeURIComponent(id) + "/" + format, undefined, true);
    download(blob, m.aid + "-" + id + "." + format);
    report(m, "Файл подготовлен к скачиванию.");
  };
  actions.export = async m => {
    const out = await rpc("export", {
      asset_id: m.aid
    });
    download(new Blob([JSON.stringify(out, null, 2)], {
      type: "application/json"
    }), m.aid + "-science.json");
    report(m, "Досье подготовлено для скачивания.");
  };
  function typedFields(example) {
    return fields(Object.entries(example || {}).map(([k, v]) => typeof v === "boolean" ? select(k, tr(k), [["true", "Да"], ["false", "Нет"]], String(v)) : typeof v === "number" ? field(k, tr(k), v, "number", "required step=any") : typeof v === "string" ? field(k, tr(k), v, "text", "required") : area(k, tr(k) + " · JSON", JSON.stringify(v), "required")).join(""));
  }
  function typedPayload(p, example) {
    const res = {};
    for (const [k, v] of Object.entries(example || {})) {
      const x = p[k];
      res[k] = typeof v === "boolean" ? x === "true" : typeof v === "number" ? Number(x) : typeof v === "string" ? x : JSON.parse(x);
    }
    return res;
  }
  function scopeStudy(study) {
    if(!study?.labelled_numerator_denominator)return "";
    const groups=[["Архивные пары с разметкой",study.labelled_numerator_denominator.public],["Сконструированные контрпримеры",study.labelled_numerator_denominator.synthetic]];
    const rate=pair=>pair[1] ? pair.join(" / ") : "Знаменатель отсутствует";
    const comparisons=groups.map(([label,g])=>[text(label),text(rate(g.off.scope_decision_error)),text(rate(g.on.scope_decision_error)),text(rate(g.off.false_dispute)),text(rate(g.on.false_dispute))]);
    return panel("Можно ли сравнивать два результата?",stats([["Версии утверждений",study.real_claims],["Исходные документы",study.real_public_source_documents],["Архивные пары",study.unordered_public_pairs],["Вызовов на ветвь",study.first_run_calls_per_arm]])+
      desc("На одних и тех же данных отключали и включали проверку клинического контекста. В таблице показаны ошибки среди пар с заранее зафиксированной разметкой.")+
      table(["Выборка","Ошибка сопоставимости · выкл.","Ошибка сопоставимости · вкл.","Ложный конфликт · выкл.","Ложный конфликт · вкл."],comparisons)+
      note("Архивная разметка охватывает четыре ретроспективно выбранные пары. Все четыре несопоставимы. Чувствительность на реальных сопоставимых результатах и реальных противоречиях пока неизвестна.")+
      fold("Воспроизводимость и версии",kv([["Срез архива",study.archive_as_of],["Зафиксирована разметка",study.integrity?.oracle_sealed_at_server_utc],["Начало эксперимента",study.integrity?.arms_started_server_utc],["SHA-256 классификаций",study.integrity?.predictions_sha256]])));
  }
  function validationPage(m) {
    const v = m.validation || {},
      b = v.benchmark || {},
      h = b.H || {},
      i = b.I || {},
      suite = v.clinical_counterexamples || {},
      rows = entries(h.results),
      experiments = entries(suite.cases),
      s = m.s;
    const dataset = s.benchCase || rows[0]?.problem || "",
      sensitivity = entries(h.sensitivity).filter(r => r.problem === dataset),
      test = experiments.find(c => c.id === s.experimentId) || experiments[0];
    const tableH = table(["Политика", "Результат, усл. ед.", "Ожидаемые запросы", "Ресурс, ед.", "Первый шаг"], rows.filter(r => r.problem === dataset).map(r => [text(r.policy), text(fmt(r.expected_net_utility)), text(fmt(r.expected_query_count)), text(fmt(r.expected_resource_units)), text(r.first_query)]));
    return scopeStudy(v.scope_ablation)+panel("Контрольные эксперименты", stats([["Конечные задачи", h.cases], ["Политики", h.policies], ["Базовые строки", h.validation?.replicated_base_rows], ["Строки чувствительности", h.validation?.replicated_sensitivity_rows]]) + note("Расчёт в конечной синтетической модели. Полезность и ресурс заданы в условных единицах.") + select("benchCase", "Контрольная задача", [...new Set(rows.map(r => r.problem))], dataset, 'data-sc-change="benchCase"') + tableH + fold("Стоимость получения сведений", table(["Множитель стоимости", "Политика", "Чистая полезность"], sensitivity.map(r => [text(fmt(r.cost_scale)), text(r.policy), text(fmt(r.expected_net_utility))]))) + fold("Исторический пакет и допустимость воспроизведения", kv([["Исходные документы", i.original_source_count], ["Архивные оригиналы", i.archived_originals], ["Доступность на дату подтверждена", i.historical_availability_verified]]) + list(entries(i.events).map(e => [e.id || e.event_id || "", e.status || e.disposition || ""].filter(Boolean).join(" · "))) + pretty(i.events || []))) + panel("Научные контрпримеры", test ? select("experiment", "Контрпример", experiments.map(c => [c.id, c.title]), test.id, 'data-sc-change="experiment"') + desc(test.expected_behavior) + form("experiment", area("inputs", "Входы проверки · JSON", JSON.stringify(test.inputs, null, 2), "required"), "Выполнить проверку") + fold("Эталон и локатор", pretty({
      result: test.result,
      source: test.source
    })) + (s.experimentOutput ? note("Вычисленный результат") + pretty(s.experimentOutput) : "") : bare("Контрпримеры отсутствуют.")) + panel("Проверки выпуска", kv([["Состояние", v.status], ["Сохранённые проверки", Array.isArray(v.checks) ? v.checks.length : Object.keys(v.checks || {}).length]]) + fold("Отчёт испытаний", pretty(Object.fromEntries(Object.entries(v).filter(([k]) => !["benchmark", "clinical_counterexamples","scope_ablation"].includes(k))))) + fold("Научный аудит", pretty(suite.audit_controls)));
  }
  function releasePanel(m) {
    const s = m.s,
      r = m.releases || {},
      releases = entries(r.versions),
      selected = releases.find(o => o.hash === s.releaseHash) || releases[0],
      families = entries(r.families);
    if (!selected) return panel("Версии вычислителей", bare("В реестре ещё нет выпущенных версий.") + '<p><a href="#factory">Открыть фабрику модулей</a></p>');
    const current = families.find(x => x.family === selected.family);
    const test = m.factory?.releases?.find(x => x.hash === selected.hash || x.module === selected.module);
    const input = test ? Object.fromEntries(entries(test.inputs).map(row => [row[0], row[2]])) : {};
    const selectRelease = select("release", "Выпуск", releases.map(x => [x.hash, x.family + " · " + x.hash.slice(0, 16)]), selected.hash, 'data-sc-change="release"');
    return panel("Версии вычислителей", selectRelease + kv([["Семейство", selected.family], ["SHA-256", selected.hash], ["Активный SHA-256", current?.hash], ["Испытано примеров", selected.review?.tested], ["Единицы", selected.review?.unit_status]]) + form("releaseCalc", area("values", "Проверить значения по версии · JSON", JSON.stringify(input, null, 2), "required"), "Вычислить по версии") + (s.releaseOutput ? pretty(s.releaseOutput) : "") + (current?.hash !== selected.hash ? form("activateRelease", area("reason", "Основание выбора версии", "", "required"), "Назначить активной версией") : "") + fold("История переключений", table(["Семейство", "Дата", "Версия", "Основание"], entries(r.history).map(v => [text(v.family), text(v.at), text(v.hash), text(v.reason)]))) + '<p><a href="#factory">Открыть фабрику модулей</a></p>');
  }
  function drawMethods(m) {
    const opts = m.methodList || [],
      s = m.s,
      search = (s.methodSearch || "").toLocaleLowerCase(),
      list = opts.filter(k => [k.id, k.name, k.domain].join(" ").toLocaleLowerCase().includes(search)),
      method = list.find(q => q.id === s.methodsId) || list[0];
    const selector = form("methodSearch", fields(field("q", "Найти по идентификатору, теме или области", s.methodSearch || "", "search")), "Найти метод") + (method ? select("method_id", "Методика", list.map(k => [k.id, k.id + " · " + k.name]), method.id, 'data-sc-change="method"') : "");
    const body = method ? '<div class="sc-titlebar"><h3>' + text(method.id + " · " + method.name) + '</h3>' + pill(method.status) + '</div>' + desc(method.scope || method.limits || "") + (method.formula ? '<p class="sc-note"><code>' + text(method.formula) + '</code></p>' : "") + fold("Область, единицы и источники", kv([["Ограничения", method.limits], ["Единицы", method.units], ["Эталон", method.source_oracle]]) + pretty(method.sources)) + (method.inputs ? form("methodRun", typedFields(method.example), "Вычислить метод") : "") + (s.methodOutput?.id === method.id ? '<h3>Результат</h3>' + pill(s.methodOutput.status) + (s.methodOutput.reason ? note(s.methodOutput.reason) : "") + kv(Object.entries(s.methodOutput.result || {})) : "") : bare("Методы по фильтру отсутствуют.");
    return panel("Реестр методик · " + opts.length, selector + body + (method?.id==="M06"?'<div id="bounded-method"></div>':"")) + releasePanel(m) + validationPage(m) + '<section class="sc-panel" id="acceptance-registry"></section>';
  }
  loaders.methods = async m => {
    [m.methodList, m.validation, m.releases, m.factory] = await Promise.all([rpc("methods"), rpc("validation"), rpc("factory/versions"), api("factory")]);
    return drawMethods(m);
  };
  changes.method = (m, v) => {
    m.s.methodsId = v;
    m.s.methodOutput = null;
    show(m, drawMethods(m));
  };
  changes.release = (m, v) => {
    m.s.releaseHash = v;
    m.s.releaseOutput = null;
    show(m, drawMethods(m));
  };
  changes.benchCase = (m, v) => {
    m.s.benchCase = v;
    show(m, drawMethods(m));
  };
  changes.experiment = (m, v) => {
    m.s.experimentId = v;
    m.s.experimentOutput = null;
    show(m, drawMethods(m));
  };
  submissions.methodSearch = (m, p) => {
    m.s.methodSearch = p.q || "";
    m.s.methodsId = "";
    m.s.methodOutput = null;
    show(m, drawMethods(m));
  };
  submissions.methodRun = async (m, p) => {
    const id = m.content.querySelector('[name=method_id]').value,
      row = m.methodList.find(k => k.id === id);
    m.s.methodsId = id;
    m.s.methodOutput = await rpc("method", {
      id,
      inputs: typedPayload(p, row.example)
    });
    show(m, drawMethods(m));
    report(m, tr(m.s.methodOutput.status));
  };
  submissions.experiment = async (m, p) => {
    const id = m.content.querySelector('[name=experiment]').value,
      ref = m.validation.clinical_counterexamples.cases.find(x => x.id === id);
    m.s.experimentOutput = await rpc("clinical_experiment", {
      method: ref.method,
      inputs: JSON.parse(p.inputs)
    });
    show(m, drawMethods(m));
    report(m, "Проверка выполнена.");
  };
  submissions.releaseCalc = async (m, p) => {
    const hash = m.content.querySelector('[name=release]').value;
    m.s.releaseOutput = await rpc("factory/calculate", {
      hash,
      values: JSON.parse(p.values)
    });
    show(m, drawMethods(m));
    report(m, "Проверка версии выполнена.");
  };
  submissions.activateRelease = async (m, p) => {
    const hash = m.content.querySelector('[name=release]').value,
      version = m.releases.versions.find(v => v.hash === hash),
      prior = m.releases.families.find(v => v.family === version.family);
    await rpc("factory/activate", {
      hash,
      family: version.family,
      previous_hash: prior?.hash || null,
      reason: p.reason,
      request_id: rid()
    });
    await load(m);
    report(m, "Активная версия изменена.");
  };
})();
