/* A saved-result overview inside the existing dossier; no research actions. */
(() => {
  "use strict";
  const pending = new Map();
  function readSummary(call, request) {
    const body = {id: request.id, key: request.key};
    if (!/^[a-f0-9]{64}$/.test(request.trace || "") || !/^[a-f0-9]{64}$/.test(request.run || "") ||
        typeof request.version !== "string") return call("results-dossier/summary", body);
    // A new authentication context or saved revision always makes its own request.
    let principal;
    try { principal = sessionStorage.getItem("radarToken") || ""; }
    catch { return call("results-dossier/summary", body); }
    const key = JSON.stringify([principal, request.id, request.key, request.trace, request.run, request.version]);
    if (pending.has(key)) return pending.get(key);
    const work = Promise.resolve().then(() => call("results-dossier/summary", body));
    pending.set(key, work);
    const release = () => { if (pending.get(key) === work) pending.delete(key); };
    work.then(release, release);
    return work;
  }
  async function mount(node, call, request) {
    if (!node || typeof call !== "function") return;
    const generation = Symbol("dossier-information");
    node.__informationGeneration = generation;
    node.setAttribute("aria-busy", "true");
    node.textContent = "Проверяю источники и сохранённые клинические расчёты. Большое досье может открываться дольше.";
    try {
      const result = await readSummary(call, request);
      if (!node.isConnected || node.__informationGeneration !== generation) return;
      if (result?.schema !== "result-dossier-information/1" ||
          result.question_id !== request.id || result.candidate_key !== request.key ||
          result.read_only !== true || result.scientific_execution !== false ||
          typeof result.html !== "string" || result.html.length > 500000) {
        throw new Error("Сводка не соответствует выбранному сохранённому досье.");
      }
      // HTML is emitted by the escaping server renderer, never by a model.
      node.innerHTML = result.html;
    } catch (error) {
      if (!node.isConnected || node.__informationGeneration !== generation) return;
      node.replaceChildren();
      const message = document.createElement("p");
      message.textContent = "Сводка сохранённого выпуска недоступна. " +
        (error instanceof Error ? error.message : "Проверьте состояние досье.");
      node.append(message);
      const retry = document.createElement("button");
      retry.type = "button";
      retry.textContent = "Повторить чтение сводки";
      retry.addEventListener("click", () => mount(node, call, request), {once: true});
      node.append(retry);
    } finally {
      if (node.__informationGeneration === generation) node.setAttribute("aria-busy", "false");
    }
  }
  function showArchive(node, archive, id, key) {
    if (archive?.schema !== "archived-publication-card/1" || archive.id !== id || archive.key !== key) {
      throw new Error("Архивная карточка не соответствует запросу.");
    }
    const article = document.createElement("section");
    article.dataset.archivedDossier = "";
    function append(tag, text) {
      const element = document.createElement(tag);
      element.textContent = text;
      article.append(element);
      return element;
    }
    append("h2", "Архивное досье · " + archive.name);
    append("p", archive.question);
    const created = new Date(archive.created);
    if (archive.created && !Number.isNaN(created.getTime())) {
      append("p", "Сохранено " + created.toLocaleString("ru-RU", {timeZone: "Europe/Moscow"}) + " мск");
    }
    append("p", "Срез данных " + archive.cutoff + " · режим " + (archive.speed || "").toUpperCase());
    append("p", "Проверка первичной публикации изменилась после сохранения этого досье. Его расчёты и рекомендации требуют повторной проверки.");
    const next = archive.replacement;
    if (next && /^[a-f0-9]{32}$/.test(next.id) && next.key === key && /^[a-f0-9]{18}$/.test(key)) {
      const link = append("a", "Открыть проверенное досье по этому вопросу · " + (next.speed || "").toUpperCase());
      link.href = "#atlas/ask/" + next.id + "/" + key;
    } else {
      const link = append("a", "Открыть историю запросов");
      link.href = "#atlas/ask";
    }
    node.replaceChildren(article);
  }
  window.radarDossierInformation = Object.freeze({mount, showArchive});
})();
