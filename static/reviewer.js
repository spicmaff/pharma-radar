"use strict";

(() => {
  const work = document.getElementById("review-work");
  const screen = document.getElementById("review-screen");
  const message = document.getElementById("review-message");
  const login = document.getElementById("review-login");
  const auth = document.getElementById("review-auth");
  const end = document.getElementById("end-session");
  const texts = {
    support: "Поддерживаю вывод",
    challenge: "Оспариваю вывод",
    insufficient: "Недостаточно данных",
    request_changes: "Нужны изменения",
    open: "Открыто",
    queued: "В очереди",
    assigned: "Назначено",
    responded: "Получен ответ",
    returned: "Возвращено",
    accepted: "Принято",
    withdrawn: "Отозвано",
    legal: "Юридическая",
    clinical: "Клиническая",
    regulatory: "Регуляторная",
    cmc: "CMC",
    economics: "Экономическая",
    portfolio: "Портфельная"
  };
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[c]);
  const showValue = v => v == null ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v);
  const title = v => texts[v] || showValue(v);
  const pairs = a => '<dl class="sc-kv">' + a.map(([k, v]) => '<dt>' + esc(k) + '</dt><dd>' + esc(showValue(v)) + '</dd>').join("") + '</dl>';
  const items = v => Array.isArray(v) ? v : [];
  let credential = "",
    active = null,
    listing = [],
    revisionConflict = false,
    generation = 0,
    draft = null, screening = null;
  function notice(msg, error = false) {
    message.className = msg ? error ? "sc-error" : "sc-note" : "";
    message.textContent = msg;
  }
  async function rpc(op, body = {}) {
    const res = await fetch("/api/review/" + op, {
      method: "POST",
      credentials: "omit",
      cache: "no-store",
      referrerPolicy: "no-referrer",
      headers: {
        "X-Radar-UI": "1",
        "Content-Type": "application/json",
        "Authorization": "Bearer " + credential
      },
      body: JSON.stringify(body)
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const error = Error(data.error || "HTTP " + res.status);
      error.status = res.status;
      throw error;
    }
    return data;
  }
  function logout() {
    generation++;
    credential = "";
    active = null;
    listing = [];
    draft = null;
    screening = null;
    screen.hidden = true;
    screen.replaceChildren();
    revisionConflict = false;
    auth.reset();
    work.replaceChildren();
    login.hidden = false;
    end.hidden = true;
    auth.elements.credential.focus();
    notice("");
  }
  function draw() {
    if (screening) {
      work.replaceChildren();
      drawScreen();
      return;
    }
    const choices = listing.map(item => '<option value="' + esc(item.id) + '" ' + (active?.id === item.id ? 'selected' : '') + '>' + esc([item.question || item.id, title(item.status)].join(" · ")) + '</option>').join("");
    const list = '<section class="sc-panel"><h2>Мои назначения</h2>' + (choices ? '<label>Вопрос<select id="review-selection">' + choices + '</select></label>' : '<p class="sc-muted">Для этого ключа нет назначенных вопросов.</p>') + '<div class="sc-actions"><button type="button" data-review="refresh">Обновить назначения</button></div></section>';
    if (!active) {
      work.innerHTML = list;
      return;
    }
    const a = active,
      scope = a.scope || {},
      saved = a.latest_response;
    const context = pairs([["Актив", scope.asset_id || a.asset_id], ["Роль", title(a.role)], ["Назначение", a.assignee], ["Территория", scope.territory], ["Показание", scope.indication], ["Срез", scope.as_of], ["Версия досье", scope.dossier_revision ?? a.dossier_revision], ["Версия запроса", a.revision], ["Текущая версия досье", a.current_dossier_revision], ["Срок ответа", a.due_at], ["Состояние", title(a.status)], ["Дата пересмотра", a.revisit_on], ["Источник", scope.source_ref || a.source_ref], ["Решение", a.decision], ["Ссылка на решение", scope.decision_ref || a.decision_ref], ["Что отсутствует", a.missing_evidence], ["Возражение", a.challenge]]);
    const inputs = draft && draft.id === a.id ? draft : {};
    const options = ["support", "challenge", "insufficient", "request_changes"].map(k => '<option value="' + k + '" ' + (inputs.position === k ? 'selected' : '') + '>' + esc(texts[k]) + '</option>').join("");
    const response = '<form id="review-response"><label>Позиция<select name="position">' + options + '</select></label><div class="sc-fields"><label class="sc-wide">Ответ и ограничения<textarea name="statement" required maxlength="3000">' + esc(inputs.statement) + '</textarea></label><label class="sc-wide">Ссылки на основания · одна ссылка в строке<textarea name="refs">' + esc(inputs.refs) + '</textarea></label></div><div class="sc-actions"><button class="sc-primary" type="submit" ' + (revisionConflict ? 'disabled' : '') + '>Передать ответ</button></div></form>';
    const open = ["open", "returned"].includes(a.status) && !a.scope_stale;
    work.innerHTML = list + '<section class="sc-panel"><div class="sc-titlebar"><h2>' + esc(a.question || a.id) + '</h2><span class="sc-pill">' + esc(title(a.status)) + '</span></div>' + context + '</section>' + (saved ? '<section class="sc-panel"><h2>Последний ответ</h2>' + pairs([["Позиция", title(saved.position)], ["Ответ", saved.statement], ["Основания", saved.evidence_refs]]) + '</section>' : "") + (open ? '<section class="sc-panel"><h2>Ответ рецензента</h2>' + response + '</section>' : "") + '<section class="sc-panel"><details><summary>История запроса</summary><pre>' + esc(JSON.stringify(a.history || [], null, 2)) + '</pre></details></section>';
  }
  function drawScreen(selectedId) {
    const rows = screening.items;
    const row = rows.find(r => r.record_id === selectedId) || rows.find(r => !r.submitted) || rows[0];
    screen.hidden = false;
    const options = rows.map(r => '<option value="' + esc(r.record_id) + '" ' + (r === row ? 'selected' : '') + '>' + esc(r.record_id + (r.submitted ? ' · отправлено' : '')) + '</option>').join('');
    const info = row ? pairs([['Исследование', row.name],['Источник', row.url],['Срез источника',row.source_ref],['Архивные поля',row.archived_trial]]) : '';
    const form = row && !row.submitted && screening.status === 'open' ?
      '<form id="screen-label"><label>Решение<select name="decision" required><option value="">Выберите</option><option value="relevant">Релевантно</option><option value="irrelevant">Нерелевантно</option><option value="unresolved">Недостаточно данных</option></select></label>' +
      '<label>Обоснование решения<textarea name="rationale" required maxlength="1500"></textarea></label><label>Источник и место в документе<input name="evidence_ref" required maxlength="600"></label>' +
      '<label>Сведения из источника или описание недостающих данных<textarea name="evidence_note" required maxlength="2000"></textarea></label>' +
      '<button class="sc-primary" type="submit">Зафиксировать разметку</button></form>' : '';
    screen.innerHTML = '<div class="sc-titlebar"><h2>Слепая разметка выборки</h2><button type="button" data-screen-refresh>Обновить</button></div>' +
      pairs([['Роль', screening.role === 'screen' ? 'Первичная разметка' : 'Независимый арбитр'],['Критерии',screening.rubric],['Основа SHA-256',screening.frame_sha256],['Срок',screening.due_at]]) +
      (row ? '<label>Назначенные записи<select id="screen-row">' + options + '</select></label>' + info + form : '<p>Доступных для оценки записей пока нет.</p>');
  }
  async function load(id) {
    const t = ++generation;
    work.setAttribute("aria-busy", "true");
    const result = await rpc("list");
    const review = result.screening_assigned ? await rpc('screen-worklist') : null;
    const rows = items(result.items || result),
      selected = rows.find(r => r.id === id) || rows[0];
    const record = selected ? await rpc("get", {
      id: selected.id
    }) : null;
    if (t !== generation) return;
    listing = rows;
    active = record?.item || record;
    screening = review;
    screen.hidden = !screening;
    if (!screening) screen.replaceChildren();
    revisionConflict = false;
    work.setAttribute("aria-busy", "false");
    login.hidden = true;
    end.hidden = false;
    draw();
  }
  function failure(error) {
    if (error.status === 401 || (screening && [403,404,412].includes(error.status))) logout();
    if (error.status === 412 || error.status === 409) {
      revisionConflict = true;
      draw();
      notice("Версия или состояние запроса изменились. Обновите назначения и проверьте текст ответа. " + error.message, true);
      return;
    }
    work.setAttribute("aria-busy", "false");
    notice(error.message, true);
  }
  screen.addEventListener('change', e => {
    if (e.target.id === 'screen-row' && screening) drawScreen(e.target.value);
  });
  screen.addEventListener('click', async e => {
    if (!e.target.closest('[data-screen-refresh]')) return;
    try { await load(); notice('Назначение обновлено.'); } catch (error) { failure(error); }
  });
  screen.addEventListener('submit', async e => {
    if (e.target.id !== 'screen-label' || !screening) return;
    e.preventDefault();
    const button = e.submitter;
    button.disabled = true;
    try {
      await rpc('screen-label', {request_id:screening.request_id,frame_sha256:screening.frame_sha256,
        record_id:document.getElementById('screen-row').value,...Object.fromEntries(new FormData(e.target))});
      await load();
      notice('Разметка сохранена.');
    } catch (error) { failure(error); } finally { button.disabled = false; }
  });
  auth.addEventListener("submit", async e => {
    e.preventDefault();
    const button = e.submitter;
    button.disabled = true;
    credential = auth.elements.credential.value.trim();
    try {
      await load();
      auth.reset();
      notice("Назначения загружены.");
    } catch (error) {
      credential = "";
      failure(error);
    } finally {
      button.disabled = false;
    }
  });
  work.addEventListener("change", async e => {
    if (e.target.id !== "review-selection") return;
    draft = null;
    try {
      await load(e.target.value);
      notice("");
    } catch (error) {
      failure(error);
    }
  });
  work.addEventListener("click", async e => {
    if (!e.target.closest('[data-review="refresh"]')) return;
    const f = work.querySelector("#review-response");
    if (f && active) draft = {
      id: active.id,
      ...Object.fromEntries(new FormData(f))
    };
    try {
      await load(active?.id);
      notice("Текущая версия загружена.");
    } catch (error) {
      failure(error);
    }
  });
  work.addEventListener("submit", async e => {
    if (e.target.id !== "review-response" || !active) return;
    e.preventDefault();
    const f = e.target,
      b = e.submitter;
    const values = Object.fromEntries(new FormData(f));
    draft = {
      id: active.id,
      ...values
    };
    b.disabled = true;
    try {
      const payload = {
        id: active.id,
        expected_revision: active.revision,
        idempotency_key: window.crypto?.randomUUID?.() || Date.now().toString(36) + Math.random().toString(36).slice(2),
        position: values.position,
        statement: values.statement,
        evidence_refs: values.refs.split(/\r?\n/).map(x => x.trim()).filter(Boolean)
      };
      await rpc("respond", payload);
      draft = null;
      await load(active.id);
      notice("Ответ передан.");
    } catch (error) {
      failure(error);
    } finally {
      if (!revisionConflict) b.disabled = false;
    }
  });
  end.addEventListener("click", logout);
})();
