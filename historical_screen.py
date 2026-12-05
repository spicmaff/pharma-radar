"""Pharma Radar. Descriptive reconstruction, no clinical advice or prospective claims.

run() is read-only. python historical_screen.py > historical_report.json
"""
import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit, unquote

ROOT = Path(__file__).resolve().parent
RULES = ("strict", "any_positive", "always_positive")
GROUPS = ("company", "committee")
SPECS = {
    "strict": "Все опубликованные основные результаты положительны → +1, все отрицательны → −1, смешанные → воздержание.",
    "any_positive": "Хотя бы один положительный основной результат → +1, иначе −1.",
    "always_positive": "Постоянный ориентир +1 независимо от данных. Показывает влияние состава выборки.",
}


def predict(endpoints):
    """No identifiers, titles, narratives, dates, or labels enter the screen."""
    if not isinstance(endpoints, list) or not endpoints or any(
            type(x) is not int or x not in (0, 1) for x in endpoints):
        return dict.fromkeys(RULES)
    return {"strict": (1 if all(endpoints) else None if any(endpoints) else -1),
            "any_positive": 1 if any(endpoints) else -1, "always_positive": 1}


def _date(s):
    try:
        result = date.fromisoformat(s)
        return result if result.isoformat() == s else None
    except (TypeError, ValueError):
        return None


def _doc(s):
    # Conservative URL identity, not a content hash or mirror detector.
    if not isinstance(s, str):
        return None
    try:
        u = urlsplit(s.strip())
        if u.scheme != "https" or not u.hostname or u.username or not u.path.strip("/"):
            return None
        return u.hostname.removeprefix("www.") + unquote(u.path).rstrip("/").lower()
    except ValueError:
        return None


def _outcome(group, label):
    if group == "company":
        y = label.get("outcome")
        return y if type(y) is int and y in (-1, 1) else None
    counts = [label.get(k) for k in ("yes", "no", "other")]
    if any(type(n) is not int or n < 0 for n in counts):
        return None
    yes, no, other = counts
    return 1 if yes > no + other else -1 if no > yes + other else None


def _score(rows, method):
    valid = [r for r in rows if r["status"] == "eligible"]
    pairs = [(r["predictions"][method], r["outcome"]) for r in valid]
    counts = Counter(pairs)
    tp, tn, fp, fn = [counts[t] for t in [(1, 1), (-1, -1), (1, -1), (-1, 1)]]
    n, k, m = len(valid), tp + tn + fp + fn, tp + tn
    return dict(total=len(rows), eligible=n, excluded=len(rows)-n,
                scored=k, abstained=n-k, matched=m, mismatched=k-m,
                positive=sum(y == 1 for _, y in pairs), negative=sum(y == -1 for _, y in pairs),
                agreement=m/k if k else None, coverage=k/n if n else None,
                matched_of_eligible=m/n if n else None, tp=tp, tn=tn, fp=fp, fn=fn,
                mismatch_ids=[r["id"] for r in valid if r["predictions"][method] == -r["outcome"]],
                abstain_ids=[r["id"] for r in valid if r["predictions"][method] is None])


def _metrics(rows):
    return {method: _score(rows, method) for method in RULES}


def _prepare(inputs):
    seen = set()
    frozen = []
    for x in inputs:
        if set(x) - {"id","asset","study","cutoff","source","endpoints","endpoint"}:
            raise ValueError("Unexpected input field")
        key = x["id"]
        if not isinstance(key, str) or not key or key in seen:
            raise ValueError("Missing or duplicate case id")
        seen.add(key)
        src = x.get("source") or {}
        if set(src) - {"url", "date", "title"}:
            raise ValueError("Unexpected source field")
        cutoff, pub = _date(x.get("cutoff")), _date(src.get("date"))
        problems = []
        if not cutoff or not pub:
            problems.append("missing_input_date")
        elif pub > cutoff:
            problems.append("input_after_cutoff")
        if not _doc(src.get("url")):
            problems.append("missing_input_source")
        predictions = predict(x.get("endpoints"))
        if predictions["always_positive"] is None:
            problems.append("missing_or_invalid_endpoints")
        if problems:
            predictions = dict.fromkeys(RULES)
        frozen.append({**x, "source":src, "predictions":predictions, "input_errors":problems})
    return frozen


def _compare(frozen, labels):
    cases = {r["id"] for r in frozen}
    sources = {_doc(r["source"].get("url")) for r in frozen} - {None}
    if set(labels) - set(GROUPS):
        raise ValueError("Unknown comparison group")
    result = {}
    for group in GROUPS:
        registry = labels.get(group, {})
        if set(registry) - cases:
            raise ValueError("Label without known case")
        rows = []
        for case in frozen:
            label = registry.get(case["id"])
            problems = list(case["input_errors"])
            y, delta = None, None
            if not label:
                problems.append("missing_label")
            else:
                cutoff = _date(case.get("cutoff"))
                action = _date(label.get("date"))
                if not action:
                    problems.append("missing_label_date")
                elif cutoff:
                    delta = (action - cutoff).days
                    if delta <= 0:
                        problems.append("label_not_later")
                doc = _doc(label.get("url"))
                if not doc:
                    problems.append("missing_label_source")
                elif doc in sources:
                    problems.append("source_overlap")
                y = _outcome(group, label)
                if y is None:
                    problems.append("unknown_or_no_absolute_majority")
            rows.append({**case, "label":label, "outcome":y,
                         "status":"excluded" if problems else "eligible",
                         "reason":",".join(problems), "lag_days":delta})
        result[group] = {"rows":rows, "metrics":_metrics(rows),
                         "exclusions":dict(Counter(r["reason"] for r in rows if r["reason"]))}
        if group == "committee":
            result[group]["by_question"] = {
                q:_metrics([r for r in rows if (r["label"] or {}).get("question")==q])
                for q in ("efficacy", "benefit_risk")}
    return result


def _unique(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return d


def run(directory=None):
    """Return a JSON-compatible report, with labels loaded after predictions."""
    root = Path(directory) if directory is not None else ROOT
    raw = (root / "historical_inputs.json").read_bytes()
    frozen = _prepare(json.loads(raw, object_pairs_hook=_unique))
    pred_hash = hashlib.sha256(json.dumps(
        [(r["id"],r["predictions"]) for r in frozen],sort_keys=True).encode()).hexdigest()
    target = (root / "historical_labels.json").read_bytes()
    labels = json.loads(target, object_pairs_hook=_unique)
    return {
        "schema":"historical-screen/1", "kind":"descriptive_reconstruction",
        "n":len(frozen), "rules":SPECS, "groups":_compare(frozen,labels),
        "sha256":{"inputs":hashlib.sha256(raw).hexdigest(),"labels":hashlib.sha256(target).hexdigest(),
                  "predictions_before_labels":pred_hash},
        "notes":[
            "Ручная ретроспективная подборка известных исходов фазы III. Нет случайной выборки, архивов на дату отсечки, слепой проверки или общей длительности наблюдения.",
            "Правила используют только бинарные отметки достижения основных точек. Вложенные популяции не считаются отдельными программами. Это не статистический повторный анализ испытаний.",
            "Компании: +1 означает наблюдаемое продвижение заявки, −1 означает сворачивание указанной программы или рыночного маршрута. Даты относятся к действиям или их указанным публичным подтверждениям. Выбранное событие не обязательно первое после среза.",
            "Комитеты: +1 и −1 по абсолютному большинству всех голосов за и против. Неопределённые голоса включены в знаменатель. Вопросы о пользе и риске выделены отдельно. Это не опрос экспертов компании и не решение регулятора.",
            "Два разных сравнения нельзя суммировать. Совпадения делятся на число ответов, охват — на число допустимых пар. При нулевом знаменателе значение отсутствует.",
            "Пропуск голосования означает отсутствие разметки в наборе. Дата результата должна быть позже отсечки, дата исходной публикации не позже неё. Проверяется совпадение адресов без параметров, не зеркала и не содержание.",
            "Заявления спонсоров иногда содержат планы. Текст, наименование, источники и будущие действия в правила не поступают. Результаты не измеряют качество W/O/L/D/H, пригодность препарата или эффективность лечения."
        ]}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2, allow_nan=False))
