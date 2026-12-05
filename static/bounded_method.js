"use strict";
(() => {
  const purposes = {
    bounded_mean: "Среднее одной группы",
    group_mean_difference: "Разность средних двух групп"
  };
  const directions = {
    "": "Без ограничения",
    missing_mean_ge_observed: "Среднее пропущенных ≥ среднего наблюдавшихся",
    missing_mean_le_observed: "Среднее пропущенных ≤ среднего наблюдавшихся"
  };
  const units = {fraction: "доля", points: "баллы"};
  const numbers = new Intl.NumberFormat("ru-RU", {maximumSignificantDigits: 12});
  const interval = pair => "[" + pair.map(value => numbers.format(value)).join(" … ") + "]";

  function node(tag, text, attrs = {}) {
    const result = document.createElement(tag);
    if (text != null) result.textContent = text;
    for (const [name, value] of Object.entries(attrs)) result.setAttribute(name, value);
    return result;
  }

  function field(parent, label, control) {
    const wrap = node("label", label);
    wrap.append(control);
    parent.append(wrap);
    return control;
  }

  function select(entries, value, attrs) {
    const input = node("select", null, attrs);
    for (const [id, label] of Object.entries(entries)) input.append(node("option", label, {value: id}));
    input.value = value;
    return input;
  }

  function input(name, value, type = "text") {
    const control = node("input", null, {name, type});
    if (type === "number") control.step = "any";
    else control.maxLength = 160;
    control.value = value ?? "";
    return control;
  }

  function groupForm(parent, group, index) {
    const section = node("section");
    const grid = node("div", null, {class: "sc-fields"});
    section.append(node("h4", "Группа " + index), grid);
    parent.append(section);
    const controls = {};
    for (const [key, label] of Object.entries({
      id: "Идентификатор группы", n_total: "Всего в группе (N)", n_observed: "С известным исходом (n)",
      lower: "Минимум шкалы (L)", upper: "Максимум шкалы (U)",
      observed_mean: "Среднее наблюдавшихся (m)", observed_events: "Событий среди наблюдавшихся"
    })) {
      controls[key] = field(grid, label, input("group_" + index + "_" + key, group[key], key === "id" ? "text" : "number"));
    }
    controls.direction = field(grid, "Ограничение для пропусков", select(directions, "", {name: "group_" + index + "_direction"}));
    return controls;
  }

  function renderResult(host, output) {
    const unit = units[output.outcome.unit] || output.outcome.unit;
    const target = output.contrast_order ? output.contrast_order.join(" − ") : output.groups[0].id;
    host.replaceChildren(
      node("h4", "Идентификационные границы · " + target),
      node("p", interval(output.bounds) + " · " + unit, {"data-bounded": "bounds"}),
      node("p", output.outcome.id + " · " + output.outcome.time + ". Точные границы " + output.bounds_exact.join(" … ") + "."),
      node("p", "Выборочная неопределённость не оценивалась. Доверительный интервал и причинный эффект не вычислялись.")
    );
    if (output.monotonicity) {
      const m = output.monotonicity;
      host.append(node("p", "Без дополнительного ограничения " + interval(output.unrestricted_bounds) + " · " + unit +
        ". Ограничение " + m.id + " · версия " + m.version + " · " + m.source_ref + "."));
    }
    const table = node("table");
    const head = node("tr");
    for (const label of ["Группа", "Наблюдалось / всего", "Пропущено", "Диапазон исхода", "Границы среднего", "Ограничение"]) {
      head.append(node("th", label, {scope: "col"}));
    }
    const header = table.createTHead();
    header.append(head);
    const body = table.createTBody();
    for (const row of output.groups) {
      const tr = node("tr");
      for (const value of [row.id, row.n_observed + " / " + row.n_total, row.n_missing,
        interval(row.support), interval(row.bounds), directions[row.monotonicity_direction || ""]]) tr.append(node("td", value));
      body.append(tr);
    }
    const frame = node("div", null, {class: "sc-scroll", role: "region", tabindex: "0", "aria-label": "Границы по группам"});
    frame.append(table);
    host.append(frame);
  }

  window.renderBoundedMethod = async function(host, registryRow) {
    if (!host) return;
    const status = node("p", "", {"data-bounded": "status", role: "status"});
    host.replaceChildren(node("h3", "Границы при пропущенных исходах"), status);
    let row = registryRow;
    try {
      if (!row?.examples) row = (await api("science/methods", {})).find(method => method.id === "M06");
      if (!host.isConnected) return;
      if (!row?.examples?.bounded_mean || !row.examples.group_mean_difference) throw Error("В реестре отсутствуют примеры M06.");
    } catch (e) {
      status.textContent = e.message;
      return;
    }
    const purpose = select(purposes, "bounded_mean", {name: "bounded_purpose", "data-bounded": "purpose"});
    const choices = node("div", null, {class: "sc-fields"});
    field(choices, "Цель расчёта", purpose);
    const form = node("form");
    const result = node("div", null, {"data-bounded": "result"});
    host.append(node("p", "Для каждой цели загружается учебный пример. Исход, время измерения и единица общие для всех групп."),
      choices, form, result);
    let generation = 0;
    function draw() {
      generation++;
      result.replaceChildren();
      status.textContent = "";
      const example = row.examples[purpose.value];
      const outcome = example.outcome;
      const summary = node("div", null, {class: "sc-fields"});
      const id = field(summary, "Исход", input("outcome_id", outcome.id));
      const time = field(summary, "Время измерения", input("outcome_time", outcome.time));
      const unit = field(summary, "Единица исхода", input("outcome_unit", outcome.unit));
      const scale = field(summary, "Шкала", select({binary_01: "Бинарная (0 или 1)", bounded_real: "Ограниченная непрерывная"},
        outcome.scale, {name: "outcome_scale", "data-bounded": "scale"}));
      const groupsHost = node("div");
      const groups = example.groups.map((g, index) => groupForm(groupsHost, g, index + 1));
      const assumptionFields = node("div", null, {class: "sc-fields"});
      const jointTypes = purpose.value === "bounded_mean" ? {single_group: "Одна группа"} : {
        cartesian_product: "Все сочетания допустимых заполнений двух групп возможны",
        unknown_or_coupled: "Совместные ограничения неизвестны или связывают группы"
      };
      const joint = field(assumptionFields, "Совместная допустимость заполнений",
        select(jointTypes, example.assumptions.joint_support, {name: "joint_support", "data-bounded": "joint"}));
      const assumption = node("section");
      const assumptionGrid = node("div", null, {class: "sc-fields"});
      assumption.append(node("h4", "Основание ограничения для пропусков"), assumptionGrid);
      const monId = field(assumptionGrid, "Идентификатор допущения", input("assumption_id", ""));
      const version = field(assumptionGrid, "Версия допущения", input("assumption_version", "", "number"));
      const source = field(assumptionGrid, "Источник допущения", input("assumption_source", ""));
      const run = node("button", "Рассчитать границы", {type: "submit", class: "sc-primary", "data-bounded": "run"});
      form.replaceChildren(summary, groupsHost, assumptionFields, assumption, run);
      function updateControls() {
        const binary = scale.value === "binary_01";
        for (const g of groups) {
          g.observed_mean.parentElement.style.display = binary ? "none" : "";
          g.observed_events.parentElement.style.display = binary ? "" : "none";
          g.lower.readOnly = g.upper.readOnly = binary;
          if (binary) {g.lower.value = "0"; g.upper.value = "1";}
        }
        assumption.hidden = !groups.some(g => g.direction.value);
      }
      function edited() {
        generation++;
        result.replaceChildren();
        status.textContent = "";
        run.disabled = false;
      }
      updateControls();
      scale.addEventListener("change", () => {
        if (scale.value === "binary_01") unit.value = "fraction";
        updateControls();
      });
      for (const g of groups) g.direction.addEventListener("change", updateControls);
      form.oninput = form.onchange = edited;
      form.onsubmit = async event => {
        event.preventDefault();
        const current = ++generation;
        result.replaceChildren();
        status.textContent = "Выполняется расчёт…";
        run.disabled = true;
        try {
          const restrictions = Object.fromEntries(groups.filter(g => g.direction.value).map(g => [g.id.value.trim(), g.direction.value]));
          const assumptions = {joint_support: joint.value};
          if (Object.keys(restrictions).length) {
            assumptions.monotonicity = {id: monId.value, version: version.valueAsNumber, source_ref: source.value, directions: restrictions};
          }
          const inputs = {purpose: purpose.value, outcome: {id: id.value, unit: unit.value, time: time.value, scale: scale.value},
            assumptions, groups: groups.map(g => {
              const entry = {id: g.id.value};
              for (const key of ["n_total", "n_observed", "lower", "upper"]) entry[key] = g[key].value === "" ? null : g[key].valueAsNumber;
              const key = scale.value === "binary_01" ? "observed_events" : "observed_mean";
              if (g[key].value !== "") entry[key] = g[key].valueAsNumber;
              return entry;
            })};
          const response = await api("science/method", {id: "M06", inputs});
          if (current !== generation || !host.isConnected) return;
          if (response.status !== "calculated") {
            status.textContent = "Расчёт отклонён. " + response.reason;
            return;
          }
          renderResult(result, response.result);
          status.textContent = "Расчёт выполнен.";
        } catch (e) {
          if (current === generation) status.textContent = e.message;
        } finally {
          if (current === generation) run.disabled = false;
        }
      };
    }
    purpose.addEventListener("change", draw);
    draw();
  };
})();
