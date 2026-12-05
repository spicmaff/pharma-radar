"""Deterministic, read-only presentation adapter for PHARMA RADAR saved cards.

No imports from decision_hub, model backend, database or source acquisition.
Paths and references in input are labels only: this module never opens them.
It is a context projection, not a clinical admission or execution verifier.
Archived demonstrations use a separate entry point and cannot enter a candidate
view through an illustrative economics/benchmark block in a saved card.
"""
from __future__ import annotations

from copy import deepcopy
from collections import Counter
from datetime import date
import hashlib
import ipaddress
import json
import math
import re
from urllib.parse import parse_qsl, urlsplit
from result_dossier_admission import require_admission

SCHEMA_VERSION = "radar.result-view/1"
ADAPTER_VERSION = "1.1.0"
AUDITED_SOURCE_COMMIT = "8a1ef804632210f8e7186882f406cc01a79f9a2d"
MAX_NODES = 1_250_000
MAX_VIEW_NODES = 2_500_000  # Saved ordinary cards have hundreds of tagged claim/calculation rows.
MAX_DEPTH = 45
MAX_STRING = 250_000
MAX_BYTES = 32 * 1024 * 1024
MAX_VIEW_BYTES = 64 * 1024 * 1024
KINDS = {"observed", "derived", "forecast", "scenario", "llm_assessment"}
SECTIONS = {"results", "models", "economy"}
SHA = re.compile(r"[0-9a-f]{64}")
NCT = re.compile(r"NCT[0-9]{8}")
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
CONTEXT_REASON = "Адаптер отображает сохранённые сведения; независимый механизм допуска решения здесь не выполнялся."


class ResultDossierValidationError(ValueError):
    """Malformed input or unsafe/inconsistent result-view contract."""


def _fail(message):
    raise ResultDossierValidationError(message)


def _json_copy(value, *, max_nodes=MAX_NODES, max_bytes=MAX_BYTES):
    """Reject non-JSON, cyclic, oversized and non-finite input before processing."""
    # A bound PubMed HTTP snapshot can contain a full 2 MiB source response.
    # Its own verifier checks the exact byte length and digest before projection.
    from publication_evidence_runtime import MAX_BYTES as publication_max_bytes, SNAPSHOT
    raw_limit = 4 * ((publication_max_bytes + 2) // 3)
    publication = value.get("publication_evidence") if type(value) is dict else None
    snapshots = publication.get("snapshots") if type(publication) is dict else None
    source_snapshots = {id(s) for s in snapshots if type(s) is dict and s.get("schema") == SNAPSHOT} if type(snapshots) is list else set()
    active = set()
    count = 0
    def walk(v, depth, string_limit=MAX_STRING):
        nonlocal count
        count += 1
        if count > max_nodes or depth > MAX_DEPTH:
            _fail("JSON structure exceeds the bounded adapter contract")
        if v is None or type(v) in (str, bool, int, float):
            if type(v) is str and len(v) > string_limit:
                _fail("String exceeds the adapter limit")
            if type(v) is float and not math.isfinite(v):
                _fail("Non-finite number is not JSON evidence")
            if type(v) is int and v.bit_length() > 1024:
                _fail("Integer exceeds the adapter limit")
            return
        if type(v) not in (dict, list):
            _fail("Only plain JSON dict/list/scalar values are accepted")
        if id(v) in active:
            _fail("Cyclic input is not JSON")
        active.add(id(v))
        if isinstance(v, dict):
            for k, item in v.items():
                if type(k) is not str:
                    _fail("JSON object keys must be strings")
                if k in ("__proto__", "prototype", "constructor"):
                    _fail("Reserved object key is not accepted")
                walk(k, depth + 1)
                limit = raw_limit if k == "raw_base64" and id(v) in source_snapshots else MAX_STRING
                walk(item, depth + 1, limit)
        else:
            for item in v:
                walk(item, depth + 1)
        active.remove(id(v))
    walk(value, 0)
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    try:
        size = len(raw.encode("utf-8"))
    except UnicodeError:
        _fail("Invalid Unicode input")
    if size > max_bytes:
        _fail("JSON input exceeds the byte limit")
    return json.loads(raw)


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _dict(value):
    return value if type(value) is dict else {}


def _rows(value):
    return [v for v in value if type(v) is dict] if type(value) is list else []


def _strings(value):
    return [v for v in value if type(v) is str] if type(value) is list else []


def _text(value):
    return value if type(value) is str else None


def _number(value):
    if type(value) in (int, float):
        try:
            return value if math.isfinite(value) else None
        except OverflowError:
            return None
    if type(value) is str and len(value) < 100 and NUMBER.fullmatch(value.strip()):
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    return None


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _iso_day(value):
    if type(value) is not str:
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _sha(value):
    return value if type(value) is str and SHA.fullmatch(value) else None


def _public_url(value):
    if type(value) is not str or len(value) > 4000 or any(ord(c) < 33 for c in value) or "\\" in value:
        return None
    try:
        u = urlsplit(value)
        host = u.hostname or ""
        if u.scheme not in ("http", "https") or not host or u.username or u.password:
            return None
        if host.lower() == "localhost" or host.lower().endswith((".localhost", ".local")):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            pass
        if any(re.search(r"token|secret|auth|api.?key|password|signature", k, re.I)
               for k, _ in parse_qsl(u.query)):
            return None
        return value
    except (ValueError, TypeError):
        return None


def _nct_from_url(url):
    if not url:
        return None
    u = urlsplit(url)
    if u.hostname not in ("clinicaltrials.gov", "www.clinicaltrials.gov"):
        return None
    m = re.fullmatch(r"/(?:study|api/v2/studies)/(NCT[0-9]{8})/?", u.path)
    return m.group(1) if m else None


def _scope(*, population=None, intervention=None, comparator=None, outcome=None,
           study_ids=None, group_ids=None, territory=None, as_of=None, period=None,
           origin=None, target=None, horizon=None, basis=None):
    return dict(population=population, intervention=intervention, comparator=comparator,
                outcome=outcome, study_ids=study_ids or [], group_ids=group_ids or [],
                territory=territory, time=dict(as_of=as_of, period=period, origin=origin,
                                              target=target, horizon=horizon), basis=basis)


def _interval(lower, upper, level, *, kind="confidence_interval", method=None, status="source_reported"):
    lo, hi, mass = _number(lower), _number(upper), _number(level)
    if lo is None or hi is None or lo > hi or mass is None or not 0 < mass < 1:
        return None
    return dict(kind=kind, lower=lo, upper=hi, level=mass, method=method, status=status)


def _recorded_ci(row):
    # ci_pct explicitly means percent in dossier-evidence/ctgov-published-groups.
    pct = _number(row.get("ci_pct"))
    if row.get("interval_valid") is False:
        return None
    return _interval(row.get("ci_low"), row.get("ci_high"), pct / 100 if pct is not None else None,
                     method=row.get("statistical_method"))


def _published_endpoint_interval(row):
    """Project typed source CI fields; never infer a level or bound from prose."""
    ci, level = row.get("ci95"), row.get("ci_level")
    if (type(ci) is not list or len(ci) != 2 or
            type(level) not in (int, float) or not 0 < level < 1):
        return None
    low, high = ci
    if type(low) not in (int, float):
        return None
    upper_status = row.get("upper_ci_status")
    if upper_status is not None and type(upper_status) is not str:
        return None
    if high is None and upper_status in ("not_estimable", "not_reached"):
        return dict(kind="confidence_interval", lower=low, upper=None, level=level,
                    method=_text(row.get("method")), status="source_reported",
                    lower_status="reported", upper_status=upper_status)
    if type(high) not in (int, float) or upper_status in ("not_estimable", "not_reached"):
        return None
    return _interval(low, high, level, method=_text(row.get("method")))


def _ratio_unit(measure):
    normalized = re.sub(r"[^a-z]", "", (measure or "").lower())
    return "ratio" if normalized in {"hazardratiohr", "hazardratio", "riskratio", "oddsratio", "relativerisk", "hr", "or", "rr"} else None


class _Builder:
    def __init__(self, card, run_id, view_type):
        research, evidence = _dict(card.get("research_scope")), _dict(card.get("evidence"))
        query, plan = _dict(research.get("query")), _dict(card.get("research_plan"))
        # Match science_runtime.request_binding for clinical scope. A date in
        # an already derived quantitative block is only a display fallback.
        self.dossier_as_of = evidence.get("as_of") or query.get("end") or _dict(card.get("economics")).get("as_of")
        as_of = self.dossier_as_of or _dict(card.get("quantitative_analysis")).get("as_of")
        self.card, self.as_of = card, as_of
        self.sources = {}
        card_hash = _digest(card)
        self.view = dict(
            schema_version=SCHEMA_VERSION, view_type=view_type,
            dossier_id="dossier-" + _digest([view_type, card_hash, run_id])[:24],
            candidate=dict(key=_text(card.get("key")), name=_text(card.get("name")),
                           kind=_text(card.get("kind")), aliases=_strings(card.get("aliases"))),
            scope=_scope(population=query.get("indication"), intervention=_text(card.get("name")),
                         study_ids=_strings(card.get("ncts")), as_of=as_of, basis="candidate_query_context"),
            executive={}, execution={}, sections={k: [] for k in ("results", "models", "economy")},
            results=[], source_inventory=[], missing=[], limitations=[],
            metadata=dict(adapter_version=ADAPTER_VERSION, audited_source_commit=AUDITED_SOURCE_COMMIT,
                          input_sha256=card_hash, input_hash_basis="canonical_json_utf8",
                          input_schema=card.get("version") or card.get("schema"),
                          recorded_run_hash=card.get("run_hash"), read_only=True,
                          independent_replay_performed=False, scientific_validation=False))
        self.card_source = self.source(dict(title="Сохранённая карточка", sha256=card_hash,
                                            hash_basis="canonical_json_utf8", version=card.get("version")), "/")

    def source(self, raw, path, *, record_id=None, locator=None):
        raw = _dict(raw)
        url = _public_url(raw.get("url") or raw.get("source_url"))
        inferred = _nct_from_url(url)
        explicit = raw.get("record_id") or raw.get("nct") or record_id
        ident = _text(explicit) or inferred
        mismatch = bool(inferred and ident and inferred != ident)
        # A mismatched source is kept as context, never silently rebound.
        sha = (_sha(raw.get("source_sha256")) or _sha(raw.get("sha256")) or
               _sha(raw.get("source_hash")) or _sha(raw.get("source_snapshot_sha256")))
        location = _text(locator or raw.get("locator") or raw.get("source_path"))
        version = raw.get("version") or raw.get("record_version") or raw.get("source_version")
        identity = dict(url=url, sha256=sha, locator=location, version=version, record_id=ident,
                        input_path=path if not (url or sha) else None)
        sid = "source-" + _digest(identity)[:24]
        if sid not in self.sources:
            item = dict(id=sid, title=_text(raw.get("title")), url=url, sha256=sha,
                        hash_basis=_text(raw.get("hash_basis")) or "not_recorded",
                        normalized_sha256=_sha(raw.get("normalized_sha256")),
                        locator=location, version=version, record_id=ident,
                        capture_metadata={k: deepcopy(raw.get(k)) for k in (
                            "retrieved_at", "captured_at", "historical_snapshot", "version_basis",
                            "record_revision_date_bounds", "public_by", "date", "verification") if k in raw},
                        archive=dict(availability="not_resolved", reference=None),
                        status="identity_mismatch" if mismatch else "recorded_not_independently_verified",
                        input_paths=[path])
            self.sources[sid] = item
            self.view["source_inventory"].append(item)
        elif path not in self.sources[sid]["input_paths"]:
            self.sources[sid]["input_paths"].append(path)
        return dict(source_id=sid, locator=location, input_path=path)

    def add(self, path, metric, value, *, title=None, unit=None, kind="observed", scope=None,
            sources=None, section="results", uncertainty=None, method=None, validation=None,
            source_eligible=None, limitations=None, attributes=None, missing=None, execution=None):
        scalar = value if value is None or type(value) in (str, int, float, bool) else None
        result_missing = list(missing or [])
        if scalar is None and not any(m.get("field") == "value" for m in result_missing):
            result_missing.append(dict(field="value", reason="Значение не сохранено или не имеет допустимого типа."))
        result = dict(
            id="result-" + _digest([self.view["dossier_id"], path, metric])[:24], kind=kind,
            title=title or metric, metric=metric, value=scalar, unit=unit,
            scope=deepcopy(scope or self.view["scope"]),
            provenance=deepcopy(sources or [dict(self.card_source, input_path=path)]),
            method=deepcopy(method or dict(name="saved_value_projection", version=ADAPTER_VERSION, parameters={})),
            uncertainty=deepcopy(uncertainty),
            validation=deepcopy(validation or dict(status="source_reported", metrics={}, protocol={}, limitations=[])),
            eligibility=dict(decision_eligible=False, status="context_only", reason=CONTEXT_REASON,
                             source_value=source_eligible),
            origin=dict(type="archived_demo" if self.view["view_type"] == "archived_demo" else "saved_card",
                        path=path, schema=self.view["metadata"]["input_schema"]),
            execution_evidence=deepcopy(execution or {}), missing=result_missing,
            limitations=list(limitations or []), attributes=deepcopy(attributes or {}))
        self.view["results"].append(result)
        self.view["sections"][section].append(result["id"])
        return result


def _executive(b, action_guide=None):
    action = _dict(b.card.get("action_guide")) if action_guide is None else _dict(action_guide)
    triage = _dict(b.card.get("triage"))
    mapping = {
        "label": (action.get("label"), "/action_guide/label", triage.get("title"), "/triage/title"),
        "reason": (action.get("reason"), "/action_guide/reason", triage.get("why"), "/triage/why"),
        "next": (action.get("next"), "/action_guide/next", triage.get("next"), "/triage/next"),
        "change_if": (action.get("change_if"), "/action_guide/change_if", triage.get("change_if"), "/triage/change_if"),
        "main_gap": (action.get("main_gap"), "/action_guide/main_gap", triage.get("main_gap"), "/triage/main_gap")}
    out = dict(origin=dict(type="saved_card", status="recorded_not_reassessed"), provenance=[])
    for field, (a, ap, t, tp) in mapping.items():
        value, path = (a, ap) if type(a) is str else (t, tp)
        out[field] = _text(value)
        if out[field] is not None:
            if action_guide is not None and type(a) is str:
                out["origin"] = dict(type="read_only_policy_projection", method="decision_export.action_guide")
                out["provenance"].append(dict(field=field, source_id=b.card_source["source_id"], input_path="/",
                                              projection_method="decision_export.action_guide", projection_field=field))
            else:
                out["provenance"].append(dict(field=field, source_id=b.card_source["source_id"], input_path=path))
    b.view["executive"] = out


def _execution(b, run_id):
    card = b.card
    plan, integration = _dict(card.get("research_plan")), _dict(card.get("integration_research"))
    orchestra = _dict(card.get("orchestra"))
    native = _dict(integration.get("native"))
    evidence = {}
    # Whitelist receipt metadata. Never embed raw source bodies/base64 or opaque payloads.
    scalar_fields = ("id", "schema", "schema_version", "tool", "kind", "method_id", "operation", "status", "phase",
                     "mode", "route", "requested_mode", "orchestra_execution_mode", "run_id", "tool_name",
                     "reason", "outcome", "invoked", "executed", "required", "elapsed_ms", "stop_reason", "error",
                     "model", "backend", "model_calls", "input_tokens", "output_tokens", "role", "source_path",
                     "input_sha256", "result_sha256", "artifact_hash", "request_hash", "code_hash",
                     "invocation_model_calls", "invocation_network_requests", "cache_hit", "execution_stage", "cache_scope")
    def safe_record(raw):
        raw = _dict(raw)
        return {k: raw[k] for k in scalar_fields if k in raw and (raw[k] is None or type(raw[k]) in (str, bool, int, float))}
    for name in ("research_plan", "integration_research", "orchestra", "lab_runtime", "science_runtime",
                 "scientific_tool_results", "agent_research", "native_research"):
        if name in card:
            raw = card[name]
            record = safe_record(raw)
            for key in ("steps", "executions", "actions", "method_executions", "availability", "trace"):
                rows = _dict(raw).get(key)
                if type(rows) is list:
                    record[key] = [safe_record(row) for row in _rows(rows)]
                    record[key + "_count"] = len(rows)
            if type(raw) is list:
                record["items"] = [safe_record(row) for row in _rows(raw)]
                record["item_count"] = len(raw)
            evidence[name] = dict(input_path="/" + name, recorded_sha256=_digest(card[name]),
                                  verification="recorded_not_replayed", record=record)
    b.view["execution"] = dict(
        label="Сохранённые события исполнения", summary=None,
        run_id=run_id, mode=integration.get("requested_mode") or plan.get("mode") or orchestra.get("mode"),
        status=native.get("status") or orchestra.get("status") or plan.get("status") or integration.get("status"),
        stop_reason=native.get("stop_reason") or orchestra.get("stop_reason") or plan.get("stop"),
        recorded_status_origin="/integration_research/native" if native else "/orchestra" if orchestra else "/research_plan" if plan else "/integration_research",
        model=safe_record(plan.get("model") or integration.get("model_review") or {}), evidence=evidence,
        native=safe_record(native),
        independent_replay_performed=False, scientific_validation=False,
        limitations=["Сохранённые журналы не доказывают качество модели или полноту исследования; вызовы и токены не являются метриками научной валидности."])
    review = _dict(integration.get("model_review"))
    content = review.get("content")
    if type(content) is str and content:
        b.add("/integration_research/model_review/content", "model_review", content,
              title="Сохранённая оценка модели", kind="llm_assessment", section="models",
              validation=dict(status="not_evaluated", metrics={}, protocol={}, limitations=[]),
              attributes={k: review.get(k) for k in ("status", "model", "backend", "request_hash", "artifact_hash")},
              execution=dict(status="recorded_not_replayed", model_calls=review.get("model_calls")),
              limitations=["Текст модели не подтверждает клинические выводы; авторство и выполнение отдельно не перепроверены."])


def _protocols(b, clinical):
    for i, row in enumerate(_rows(clinical.get("protocols"))):
        path = f"/quantitative_analysis/clinical/protocols/{i}"
        study = [row["nct"]] if type(row.get("nct")) is str else []
        scope = _scope(population=row.get("conditions"), study_ids=study, as_of=b.as_of, basis="whole_protocol")
        enrollment_type = row.get("enrollment_type")
        b.add(path + "/enrollment", "enrollment", _count(row.get("enrollment")),
              title="Число участников всего протокола", unit="participants", scope=scope,
              sources=[b.source(row.get("enrollment_source"), path + "/enrollment_source", record_id=row.get("nct"))],
              attributes=dict(enrollment_type=enrollment_type, protocol_status=row.get("status")),
              limitations=["Общий размер протокола не является знаменателем отдельной группы."] +
              (["Сохранён плановый набор; фактическое число участников неизвестно."] if enrollment_type != "ACTUAL" else []))
        for field in ("primary_completion", "study_completion"):
            point = _dict(row.get(field))
            if not point:
                continue
            b.add(path + "/" + field, field, _text(point.get("date")), title="Дата из карточки протокола: " + field,
                  unit="date", scope=scope, sources=[b.source(point.get("source"), path + "/" + field + "/source", record_id=row.get("nct"))],
                  attributes=dict(date_type=point.get("type"), precision=point.get("precision")),
                  limitations=["Это запись даты в реестре. ESTIMATED означает план спонсора, а не наблюдённое завершение или прогноз модели; дата публикации не устанавливается."])


def _contrast(b, row, path, source, scope, *, source_eligible=None):
    measure = _text(row.get("measure"))
    unit = _ratio_unit(measure)
    scope["outcome"] = row.get("endpoint")
    scope["time"]["period"] = row.get("timeframe")
    groups = row.get("group_ids") or row.get("group_ids_in_source_order") or []
    scope["group_ids"] = _strings(groups)
    # Even a resolved pair is not an established numerator/reference orientation.
    scope["intervention"] = None
    scope["comparator"] = None
    uncertainty = _recorded_ci(row)
    missing = []
    if unit is None:
        missing.append(dict(field="unit", reason="Единица статистики не установлена; единица исхода не подставлена вместо неё."))
    if uncertainty is None:
        missing.append(dict(field="uncertainty", reason="Полный допустимый типизированный интервал не сохранён."))
    b.add(path, "reported_contrast", _number(row.get("estimate")), title=measure or "Опубликованная статистика сравнения",
          unit=unit, scope=scope, sources=[source], uncertainty=uncertainty,
          source_eligible=source_eligible, missing=missing,
          attributes={k: row.get(k) for k in ("endpoint", "unit", "groups", "pair_ids_resolved", "candidate_arm", "other_arm",
                                             "candidate_group_id", "other_group_id", "ci_low", "ci_high", "ci_pct", "ci_sides",
                                             "p_value", "orientation", "interval_valid")},
          limitations=["Сохранённая статистика источника; направление контраста, вклад компонента, клиническая значимость и сопоставимость групп здесь не проверяются."])


def _single_group(b, row, path, source, scope, *, source_eligible=None):
    x, n = _count(row.get("affected")), _count(row.get("at_risk"))
    unit = row.get("unit") or "participants"  # ctgov-published-groups/1 affected is participants.
    valid = unit == "participants" and x is not None and n is not None and n > 0 and x <= n
    group = row.get("group_id") or row.get("group")
    scope["group_ids"] = [group] if type(group) is str else []
    scope["time"]["period"] = row.get("timeframe")
    scope["outcome"] = row.get("endpoint") or "participants_with_serious_adverse_events"
    label = row.get("title") or row.get("arm") or group
    attrs = dict(group_label=label, numerator=dict(value=x, unit=unit, label="Числитель из источника"),
                 denominator=dict(value=n, unit="participants", label="Участники под наблюдением"),
                 population_basis="single_registry_group", event_definition=scope["outcome"],
                 source_counts=dict(affected=row.get("affected"), at_risk=row.get("at_risk")))
    note = "Доля внутри одной сохранённой группы; группы не объединяются, сравнительный эффект и принадлежность отдельному препарату не выводятся."
    b.add(path + "/affected", "affected_participants" if unit == "participants" else "source_event_count", x,
          title=("Участники с событием: " if unit == "participants" else "Сохранённое число: ") + str(label or "группа не указана"),
          unit=unit, scope=deepcopy(scope), sources=[source], attributes=attrs,
          source_eligible=source_eligible, limitations=[note])
    b.add(path + "/proportion", "single_group_proportion", x / n if valid else None,
          title="Доля участников с событием: " + str(label or "группа не указана"), unit="fraction", kind="derived",
          scope=scope, sources=[source], attributes=attrs, source_eligible=source_eligible,
          method=dict(name="single_group_arithmetic", version=ADAPTER_VERSION,
                      parameters=dict(formula="affected_participants / at_risk_participants")),
          validation=dict(status="arithmetic_only", metrics={}, protocol={}, limitations=[note]),
          limitations=[note] + ([] if valid else ["Числитель или знаменатель отсутствует, имеет недопустимый тип либо выходит за границы."]))


def _registry(b):
    for i, clinical in enumerate(_rows(b.card.get("clinical"))):
        reg = _dict(clinical.get("registry_observations"))
        if not reg:
            continue
        path = f"/clinical/{i}/registry_observations"
        if reg.get("schema") != "ctgov-published-groups/1":
            b.view["missing"].append(dict(field=path, reason="Неподдерживаемая схема реестровых наблюдений."))
            continue
        for key in ("contrasts", "safety_groups"):
            for j, row in enumerate(_rows(reg.get(key))):
                p = f"{path}/{key}/{j}"
                raw = dict(source_url=reg.get("source_url"), source_sha256=reg.get("source_sha256"),
                           record_version=reg.get("record_version"), locator=row.get("source_path"))
                source = b.source(raw, p, record_id=clinical.get("nct"))
                scope = _scope(population=row.get("analysis_set") or row.get("population"),
                               study_ids=[clinical["nct"]] if type(clinical.get("nct")) is str else [],
                               as_of=reg.get("as_of"), basis="registry_group")
                if key == "contrasts":
                    _contrast(b, row, p, source, scope, source_eligible=reg.get("decision_eligible"))
                else:
                    _single_group(b, row, p, source, scope, source_eligible=reg.get("decision_eligible"))


def _quantitative(b, clinical):
    # Preserve supplied validated-calculation outputs without recalculating/joining.
    for i, row in enumerate(_rows(clinical.get("risks"))):
        p = f"/quantitative_analysis/clinical/risks/{i}"
        ci = row.get("ci95")
        uncertainty = _interval(*ci, .95, method=row.get("method")) if type(ci) is list and len(ci) == 2 else None
        scope = _scope(population=row.get("population"), study_ids=[row["study"]] if row.get("study") else [],
                       as_of=b.as_of, period=row.get("timeframe"), basis=row.get("scope"))
        b.add(p, "saved_single_group_percent", _number(row.get("percent")), title="Сохранённая доля внутри группы",
              unit="%", kind="derived", scope=scope, sources=[b.source(row.get("source"), p + "/source", record_id=row.get("study"))],
              uncertainty=uncertainty, method=dict(name=row.get("method"), version=None, parameters={}),
              attributes=dict(group_label=row.get("arm"), numerator=dict(value=_count(row.get("affected")), unit="participants"),
                              denominator=dict(value=_count(row.get("at_risk")), unit="participants")),
              limitations=[row.get("limitation") or "Сохранённый расчёт; повторная проверка не выполнялась."])
    for i, row in enumerate(_rows(clinical.get("differences"))):
        p = f"/quantitative_analysis/clinical/differences/{i}"
        ci = row.get("ci95_pp")
        uncertainty = _interval(*ci, .95, method=row.get("method")) if type(ci) is list and len(ci) == 2 else None
        b.add(p, "saved_difference_pp", _number(row.get("difference_pp")), title="Сохранённая разность долей", unit="percentage_points", kind="derived",
              scope=_scope(population=row.get("population"), intervention=row.get("candidate_arm"), comparator=row.get("other_arm"),
                           study_ids=[row["study"]] if row.get("study") else [], as_of=b.as_of, period=row.get("timeframe"), basis="saved_comparison"),
              sources=[b.source(s, p + f"/sources/{j}", record_id=row.get("study")) for j, s in enumerate(_rows(row.get("sources")))],
              uncertainty=uncertainty, method=dict(name=row.get("method"), version=None, parameters={}),
              limitations=[row.get("limitation") or "Сохранённая разность: сопоставимость групп и вычисление здесь не перепроверены."])
    for i, row in enumerate(_rows(clinical.get("design_scenarios"))):
        p = f"/quantitative_analysis/clinical/design_scenarios/{i}"
        b.add(p, "conditional_zero_event_upper_bound", _number(row.get("upper95_percent")),
              title=_text(row.get("label")) or "Условный сценарий нулевых событий", unit="%", kind="scenario",
              scope=_scope(study_ids=[row["study"]] if row.get("study") else [], as_of=b.as_of, basis="conditional_design"),
              sources=[b.source(row.get("source"), p + "/source", record_id=row.get("study"))],
              method=dict(name=row.get("method"), version=None, parameters=dict(formula=row.get("formula"))),
              attributes={k: row.get(k) for k in ("assumed_evaluable", "assumed_events", "observed_events", "denominator_basis", "assumptions")},
              validation=dict(status="conditional_only", metrics={}, protocol={}, limitations=[]),
              limitations=["Гипотеза нулевых событий не является наблюдением безопасности."])
    seen = set()
    claims = [(f"/evidence/claims/{i}", r) for i, r in enumerate(_rows(_dict(b.card.get("evidence")).get("claims")))]
    claims += [(f"/quantitative_analysis/clinical/reported_effects/{i}", r) for i, r in enumerate(_rows(clinical.get("reported_effects")))]
    for p, row in claims:
        if row.get("kind") not in ("contrast", "safety_counts"):
            continue
        signature = _digest([row.get("id"), row.get("source"), row.get("value"), row.get("study")])
        if signature in seen:
            continue
        seen.add(signature)
        v = _dict(row.get("value"))
        source = b.source(row.get("source"), p + "/source", record_id=row.get("study"))
        scope = _scope(population=row.get("population"), study_ids=[row["study"]] if row.get("study") else [],
                       as_of=b.as_of, basis=row.get("scope"))
        if row.get("kind") == "contrast":
            _contrast(b, v, p, source, scope, source_eligible=row.get("decision_eligible"))
        else:
            _single_group(b, v, p, source, scope, source_eligible=row.get("decision_eligible"))


def _endpoint_proportion(b, row, path, source, scope, *, attribution_scope=None, source_eligible=None):
    """Counts and arithmetic from exactly one typed source claim and analysis set."""
    x, n = _count(row.get("events")), _count(row.get("total"))
    unit, arm = _text(row.get("unit")), _text(row.get("arm"))
    valid = unit == "participants" and x is not None and n is not None and n > 0 and x <= n
    if arm and not scope["group_ids"]:
        scope["group_ids"] = [arm]
    attrs = dict(arm=arm, analysis_set=deepcopy(row.get("analysis_set")),
                 attribution_scope=attribution_scope, population_basis="single_source_claim",
                 numerator=dict(value=x, unit=unit, label="Числитель из источника для этой группы"),
                 denominator=dict(value=n, unit="participants" if unit == "participants" else None,
                                  label="Сохранённая анализируемая выборка той же группы"),
                 source_counts=dict(events=row.get("events"), total=row.get("total")),
                 endpoint_role=row.get("endpoint_role"), event_type=row.get("event_type"))
    note = "Числитель и знаменатель относятся к одному исходному наблюдению и одной анализируемой группе; общая численность исследования и соседние группы не используются, эффект отдельного компонента не выводится."
    b.add(path + "/events", "endpoint_participants" if unit == "participants" else "source_endpoint_count", x,
          title=("Участники с исходом: " if unit == "participants" else "Исходное число: ") + str(row.get("endpoint") or "исход не указан"),
          unit=unit, scope=deepcopy(scope), sources=[source], source_eligible=source_eligible,
          attributes=attrs, limitations=[note])
    b.add(path + "/proportion", "endpoint_proportion", x / n if valid else None,
          title="Доля участников с исходом: " + str(row.get("endpoint") or "исход не указан"),
          unit="fraction", kind="derived", scope=scope, sources=[source], source_eligible=source_eligible,
          attributes=attrs, method=dict(name="single_group_arithmetic", version=ADAPTER_VERSION,
                                       parameters=dict(formula="events / total", input_basis="same_source_claim")),
          validation=dict(status="arithmetic_only", metrics={}, protocol={}, limitations=[note]),
          limitations=[note] + ([] if valid else ["Для доли нужны целые неотрицательные числа участников, положительный знаменатель и число участников с исходом не больше знаменателя в том же наблюдении."]))


def _survival_event_accounting(b, row, path, source, scope, *, attribution_scope=None, source_eligible=None):
    """Censored-trial event totals are recorded facts, never binomial risks."""
    arm = _text(row.get("arm_id")) or _text(row.get("arm"))
    if arm and not scope["group_ids"]:
        scope["group_ids"] = [arm]
    b.add(path + "/events", "survival_event_accounting", _count(row.get("events")),
          title="Учёт событий при цензурировании: " + str(row.get("endpoint") or "исход не указан"),
          unit="events", scope=scope, sources=[source], source_eligible=source_eligible,
          attributes=dict(arm=arm, analysis_set=deepcopy(row.get("analysis_set")),
                          attribution_scope=attribution_scope, population_basis="censored_event_accounting",
                          reported_total=_count(row.get("total")), total_unit="participants",
                          source_counts=dict(events=row.get("events"), total=row.get("total")),
                          censoring_accounted=row.get("censoring_accounted")),
          limitations=["Сохранён учёт событий исследования с цензурированием; events / total не вычисляется и не является биномиальным риском, вероятностью OS/PFS/DOR или оценкой Kaplan–Meier."])


def _clinical_intelligence(b):
    block = _dict(b.card.get("clinical_intelligence"))
    if not block:
        return
    if block.get("schema") != "clinical-intelligence/1" or block.get("asset") != b.card.get("key"):
        b.view["missing"].append(dict(field="clinical_intelligence", reason="Схема или привязка clinical_intelligence к кандидату не согласована."))
        return
    reasons = []
    if not _iso_day(b.dossier_as_of):
        reasons.append("dossier_cutoff_missing_or_invalid")
    if not _iso_day(block.get("as_of")):
        reasons.append("clinical_cutoff_missing_or_invalid")
    if block.get("as_of") != b.dossier_as_of:
        reasons.append("clinical_contract_scope_mismatch")
    if reasons:
        b.view["missing"].append(dict(
            field="clinical_intelligence.typed_result_projection",
            reason="Дата клинического контракта не имеет согласованной привязки к дате досье; его числовые значения не перенесены.",
            reason_codes=reasons, projection_status="quarantined",
            recorded_as_of=block.get("as_of"), dossier_as_of=b.dossier_as_of))
        return
    by_id = {}
    for i, claim in enumerate(_rows(block.get("claims"))):
        p = f"/clinical_intelligence/claims/{i}"
        row = _dict(claim.get("value"))
        source = b.source(claim.get("source"), p + "/source", record_id=claim.get("study"))
        group_ids = row.get("group_ids") or row.get("group_ids_in_source_order") or ([row.get("group_id") or row.get("group")] if row.get("group_id") or row.get("group") else [])
        scope = _scope(population=claim.get("population"), study_ids=[claim["study"]] if claim.get("study") else [],
                       group_ids=_strings(group_ids), outcome=row.get("endpoint"), period=row.get("timeframe"),
                       as_of=block.get("as_of"), basis=claim.get("scope"))
        if claim.get("kind") in ("endpoint_proportion", "survival_event_accounting", "published_endpoint"):
            scope["analysis_set"] = deepcopy(row.get("analysis_set"))
            arm = _text(row.get("arm")) or _text(row.get("arm_id"))
            if arm and not scope["group_ids"]:
                scope["group_ids"] = [arm]
        if claim.get("kind") in ("endpoint_proportion", "survival_event_accounting"):
            counts = dict(events=row.get("events"), total=row.get("total"), unit=row.get("unit"),
                          analysis_set=deepcopy(row.get("analysis_set")), arm=arm,
                          attribution_scope=claim.get("scope"))
        else:
            counts = dict(affected=row.get("affected"), at_risk=row.get("at_risk"), unit=row.get("unit"))
        if claim.get("id"):
            by_id[claim["id"]] = dict(scope=deepcopy(scope), provenance=source, source_claim_path=p,
                                     kind=claim.get("kind"), counts=counts,
                                     flags={k: claim.get(k) for k in ("status", "validated", "decision_eligible")})
        before = len(b.view["results"])
        if claim.get("kind") == "contrast":
            _contrast(b, row, p, source, scope, source_eligible=claim.get("decision_eligible"))
        elif claim.get("kind") == "safety_counts":
            _single_group(b, row, p, source, scope, source_eligible=claim.get("decision_eligible"))
        elif claim.get("kind") == "endpoint_proportion":
            _endpoint_proportion(b, row, p, source, scope, attribution_scope=claim.get("scope"),
                                 source_eligible=claim.get("decision_eligible"))
        elif claim.get("kind") == "survival_event_accounting":
            _survival_event_accounting(b, row, p, source, scope, attribution_scope=claim.get("scope"),
                                       source_eligible=claim.get("decision_eligible"))
        elif claim.get("kind") == "published_endpoint":
            value = row.get("numeric_value") if row.get("numeric_value") is not None else row.get("value")
            uncertainty = _published_endpoint_interval(row)
            missing, notes = [], ["Описательная строка сохранённой таблицы; значения и группы не объединяются."]
            if "ci95" in row and uncertainty is None:
                missing.append(dict(field="uncertainty", reason="Полный допустимый типизированный интервал или явный статус его верхней границы не сохранён; границы и уровень не восстанавливались.",
                                    reason_codes=["reported_interval_incomplete_or_invalid"]))
            if uncertainty is not None and uncertainty.get("upper") is None:
                notes.append("Верхняя граница интервала в источнике " +
                             ("не оценима" if uncertainty["upper_status"] == "not_estimable" else "не достигнута") +
                             "; численная граница не подставлена.")
            if value is None and row.get("value_status") == "not_reached":
                missing.append(dict(field="value", reason="Опубликованный исход не достигнут; численное значение не подставлено.",
                                    source_status="not_reached"))
            attrs = {k: row.get(k) for k in ("statistic", "metric", "arm", "arm_id", "category", "stratum", "analysis_set", "estimand", "intercurrent_strategy", "time_origin", "multiplicity_adjusted", "dispersion", "spread", "ci_low", "ci_high", "ci95", "ci_level", "upper_ci_status", "value_status", "method", "timepoint_months", "denominator", "events", "qualifiers")}
            attrs["attribution_scope"] = claim.get("scope")
            b.add(p, "published_endpoint", _number(value), title=_text(row.get("endpoint")) or "Опубликованный исход",
                  unit=_text(row.get("unit")), scope=scope, sources=[source], uncertainty=uncertainty,
                  attributes=attrs, source_eligible=claim.get("decision_eligible"), missing=missing, limitations=notes)
        else:
            b.view["missing"].append(dict(field=p, reason="Тип claim не имеет числовой проекции в этой версии адаптера: " + str(claim.get("kind"))))
        for projected in b.view["results"][before:]:
            projected["attributes"]["source_flags"] = {k: claim.get(k) for k in ("status", "validated", "decision_eligible")}
    for i, calculation in enumerate(_rows(block.get("calculations"))):
        p = f"/clinical_intelligence/calculations/{i}"
        result = _dict(calculation.get("result"))
        if calculation.get("status") != "calculated" or result.get("schema") != "clinical-statistics/1":
            b.view["missing"].append(dict(field=p, reason="Сохранённый расчёт без численного результата: " + str(calculation.get("status")),
                                          reason_codes=deepcopy(result.get("reason_codes") or [])))
            continue
        input_ids = _strings(calculation.get("input_claim_ids"))
        inputs = [by_id[x] for x in input_ids if x in by_id]
        if (calculation.get("operation") in ("binary_single", "binary_comparison") and
                any(r["kind"] == "survival_event_accounting" for r in inputs)):
            b.view["missing"].append(dict(field=p, reason="Учёт событий при цензурировании не допускает проекцию биномиального расчёта.",
                                          reason_codes=["censored_event_accounting_not_binomial"]))
            continue
        # A calculation with missing claim linkage has no safe population binding.
        linked = bool(input_ids) and len(inputs) == len(input_ids)
        scope = deepcopy(inputs[0]["scope"]) if linked and len(inputs) == 1 else _scope(as_of=block.get("as_of"), basis="multiple_or_unresolved_input_scopes")
        refs = [r["provenance"] for r in inputs] or [dict(b.card_source, input_path=p)]
        for key, estimate in _dict(result.get("estimates")).items():
            estimate = _dict(estimate)
            ci = estimate.get("ci")
            interval_kind = {"confidence_interval": "confidence_interval", "reported_confidence_interval": "confidence_interval",
                             "credible_interval": "credible_interval", "prediction_interval": "prediction_interval"}.get(estimate.get("interval_type"), "unknown")
            uncertainty = _interval(*ci, estimate.get("ci_level"), kind=interval_kind, method=estimate.get("method")) if type(ci) is list and len(ci) == 2 else None
            unit = estimate.get("unit") or _ratio_unit(estimate.get("metric"))
            if unit is None and calculation.get("operation") == "binary_single" and key in ("proportion", "exact_proportion"):
                unit = "fraction"
            row = b.add(p + "/result/estimates/" + key, key, _number(estimate.get("value")),
                        title="Сохранённый расчёт: " + str(calculation.get("operation")) + " / " + key,
                        unit=unit, kind="derived",
                        scope=deepcopy(scope), sources=refs, uncertainty=uncertainty,
                        method=dict(name=calculation.get("method") or calculation.get("operation"),
                                    version=calculation.get("method_version"), parameters=deepcopy(calculation.get("parameters") or {})),
                        validation=dict(status="saved_calculation_not_replayed", metrics={}, protocol={}, limitations=_strings(result.get("limitations"))),
                        attributes=dict(input_claim_ids=input_ids, input_scope_binding="all_recorded" if linked else "unresolved",
                                        input_scopes=[r["scope"] for r in inputs], evidence_class=calculation.get("evidence_class"),
                                        input_count_units=[r["counts"] for r in inputs],
                                        source_reproducible=calculation.get("reproducible"),
                                        benefit_established=calculation.get("benefit_established"),
                                        number_needed_authorized=calculation.get("number_needed_authorized"),
                                        log_effect=result.get("log_effect"), standard_error=result.get("standard_error")),
                        execution=dict(status="saved_calculation_not_replayed", recorded_status=calculation.get("status"),
                                       result_sha256=_digest(result)),
                        limitations=_strings(result.get("limitations")) + ["Воспроизводимость заявлена сохранённым контрактом; этот адаптер не повторяет научный расчёт и не объединяет исходные группы."])
            if not linked:
                row["missing"].append(dict(field="input_claim_ids", reason="Не все входные claims найдены в том же clinical_intelligence блоке."))
    for gap in _rows(block.get("gaps")):
        b.view["missing"].append(dict(field="clinical_intelligence." + str(gap.get("code") or "gap"),
                                      reason=_text(gap.get("reason")) or "Сохранён пробел без описания."))


def _commercial(b, block):
    p = "/commercial"
    scope = _dict(block.get("scope"))
    bound = (block.get("schema") == "commercial-dossier/1" and scope.get("candidate_id") == b.card.get("key")
             and scope.get("name") == b.card.get("name") and scope.get("as_of") == b.as_of)
    if not bound:
        b.view["missing"].append(dict(field="commercial.typed_result_projection", reason="Версия или привязка коммерческого контракта к кандидату/дате не согласована; числовые значения не перенесены."))
        return
    finance, model = _dict(block.get("finance")), _dict(block.get("model"))
    sources = [b.source(s, p + f"/sources/{i}") for i, s in enumerate(_rows(block.get("sources")))]
    fields = (("eligible_incident", "Новая подходящая когорта", "participants"),
              ("starts", "Начатые курсы", "treatment_starts"), ("delivered_units", "Поставленный объём", "sku_units"),
              ("revenue_rub", "Условная выручка", "RUB"), ("payer_spend_rub", "Условные расходы плательщика", "RUB"),
              ("cashflow_rub", "Условный денежный поток", "RUB"), ("npv_rub", "Условная NPV", "RUB"))
    for key, title, unit in fields:
        b.add(p + "/finance/" + key, "commercial_" + key, _number(finance.get(key)), kind="scenario", section="economy",
              title=title, unit=unit, sources=sources,
              scope=_scope(population=scope.get("indication"), intervention=scope.get("name"), territory=scope.get("territory"),
                           as_of=scope.get("as_of"), origin=model.get("start_month"), horizon=model.get("horizon_months"),
                           basis="saved_commercial_case_conditional"),
              method=dict(name=block.get("method"), version=block.get("schema"), parameters=deepcopy(model)),
              source_eligible=block.get("commercial_ranking_eligible"),
              validation=dict(status="conditional_only", metrics={}, protocol={}, limitations=_strings(block.get("limitations"))),
              attributes=dict(recorded_status=block.get("status"), forecast_status=block.get("forecast_status"),
                              cohort_id=scope.get("cohort_id"), case_hash=block.get("case_hash"),
                              inputs=deepcopy(block.get("inputs") or {}), source_backed_inputs=block.get("source_backed_inputs"),
                              amount_period=dict(start=model.get("start_month"), horizon_months=model.get("horizon_months")),
                              sku=deepcopy(block.get("sku") or {})),
              missing=[dict(field="inputs", reason=s) for s in _strings(finance.get("missing"))],
              limitations=["Сохранённый условный коммерческий расчёт; результат не равен наблюдённым продажам или валидированному прогнозу."])


def _saved_courses(b):
    """Project only the original course result joined to its exact request and scope."""
    tool = "commercial.course_consumption"
    results = [(i, row) for i, row in enumerate(_rows(b.card.get("scientific_tool_results"))) if row.get("tool") == tool]
    if not results or b.view["view_type"] != "candidate":
        return
    from science_runtime import request_binding
    binding = request_binding(b.card)
    requests = {_digest(req): req for req in _rows(b.card.get("science_requests"))
                if req.get("tool") == tool and req.get("binding") == binding}
    for i, row in results:
        result, receipt = _dict(row.get("result")), _dict(row.get("receipt"))
        req = requests.get(receipt.get("input_sha256")) or {}
        path = f"/scientific_tool_results/{i}/result"
        if (not req or row.get("ok") is not True or row.get("implementation_allowed") is not False
                or receipt.get("tool") != tool or receipt.get("status") not in ("invoked", "cached")
                or receipt.get("result_sha256") != _digest(result) or result.get("schema") != "commercial-course/1"
                or result.get("status") != "conditional" or receipt.get("outcome") != "conditional"
                or result.get("forecast_approved") is not False or result.get("commercial_release") is not False
                or result.get("inputs") != _dict(req.get("inputs")).get("spec") or row.get("input_basis") != req.get("basis")
                or result.get("receipt_sha256") != _digest({k:v for k,v in result.items() if k != "receipt_sha256"})):
            b.view["missing"].append(dict(field=path, reason="Расход курса не перенесён: его условия, статус или контрольные суммы результата не подтверждены."))
            continue
        refs=[]
        for n, source in enumerate(_rows(_dict(row.get("input_basis")).get("sources"))):
            refs.append(b.source(dict(source, title=source.get("brand"), version=source.get("revision"),
                                      hash_basis="recorded_source_bytes"),
                                 f"/scientific_tool_results/{i}/input_basis/sources/{n}"))
        units = result.get("pack_unit")
        fields=(("administrations","Число введений","введений"),
                ("dose_mg_per_administration","Доза на одно введение","мг"),
                ("physical_units","Расход единиц препарата","флаконов" if units == "vial" else units),
                ("packs","Количество упаковок","упаковок"),("administered_mg","Введено за курс","мг"),
                ("supplied_mg","Поставлено за курс","мг"),("discarded_mg","Остаток к утилизации","мг"),
                ("cost_rub","Стоимость курса","руб."))
        for key,title,unit in fields:
            value = result.get(key)
            if type(value) is str:
                if not (NUMBER.fullmatch(value) or re.fullmatch(r"[0-9]+/[1-9][0-9]*",value)):
                    value = None
                elif re.fullmatch(r"[0-9]{1,15}", value):
                    value = int(value)  # Exact JSON and browser integer representation.

            b.add(path+"/"+key, "course_"+key, value, kind="scenario", section="economy", title=title,
                  unit=unit, sources=refs, scope=_scope(intervention=b.card.get("name"), as_of=b.as_of,
                    horizon=result.get("duration_days"), basis="one_saved_patient_course"),
                  validation=dict(status="conditional_only", metrics={}, protocol={}, limitations=[]),
                  method=dict(name=tool,version=result["schema"],parameters=deepcopy(result["inputs"])),
                  attributes=dict(exact_recorded_value=result.get(key), duration_days=result.get("duration_days")),
                  execution=dict(status="saved_receipt_bound",input_sha256=receipt["input_sha256"],result_sha256=receipt["result_sha256"]),
                  missing=[dict(field="value", reason="Цена упаковки и основание цены отсутствуют.")] if key=="cost_rub" and value is None else [],
                  limitations=["Условный расход на один курс по сохранённым параметрам пациента, дозирования и округления."])


def _economy(b):
    q = _dict(b.card.get("quantitative_analysis"))
    econ = _dict(q.get("economics"))
    legacy = _dict(b.card.get("economics"))
    forecast = _dict(econ.get("forecast")) or _dict(legacy.get("forecast"))
    path = "/quantitative_analysis/economics/forecast" if _dict(econ.get("forecast")) else "/economics/forecast"
    commercial = _dict(b.card.get("commercial"))
    if commercial:
        _commercial(b, commercial)
        b.view["execution"]["evidence"]["commercial"] = dict(input_path="/commercial", recorded_sha256=_digest(commercial),
                                                              verification="recorded_not_replayed",
                                                              record={k: commercial.get(k) for k in ("schema", "status", "forecast_status", "case_hash", "origin")})
        return
    # A missing forecast is useful evidence of a gap, not an invented model run.
    for key, title, unit in (("eligible", "Подходящая когорта", "participants"), ("packs", "Объём упаковок", "packs"),
                             ("revenue_rub", "Выручка", "RUB"), ("funding_rub", "Подтверждённое финансирование", "RUB"),
                             ("net_price_rub", "Чистая цена за упаковку", "RUB/pack")):
        value = _number(forecast.get(key))
        # Unknown saved forecast status cannot masquerade as an available prediction.
        allowed = forecast.get("status") not in (None, "unknown", "illustrative", "synthetic", "synthetic_fixture")
        b.add(path + "/" + key, key, value if allowed else None, title=title, unit=unit, kind="forecast", section="economy",
              scope=_scope(population=_dict(_dict(b.card.get("research_scope")).get("query")).get("indication"),
                           intervention=b.view["candidate"]["name"], as_of=b.as_of, basis="candidate_economic_forecast"),
              source_eligible=forecast.get("ranking_eligible"),
              validation=dict(status="not_evaluated", metrics={}, protocol={}, limitations=[]),
              attributes=dict(recorded_status=forecast.get("status"), recorded_value=forecast.get(key)),
              missing=[dict(field="inputs", reason=v) for v in _strings(forecast.get("missing"))],
              limitations=["Период, территория, когорта и валидация денежного прогноза должны быть подтверждены отдельными входами."])
    if legacy.get("scenarios") or legacy.get("illustrative") is True or legacy.get("status") == "illustrative":
        b.view["limitations"].append("Учебные или legacy-сценарии economics.scenarios не включены в результаты кандидата; для них существует отдельное archived_demo представление.")


def _inventory_sources(b):
    # Preserve source audit entries even if they produced no numeric result.
    for i, source in enumerate(_rows(_dict(b.card.get("research_scope")).get("sources"))):
        b.source(source, f"/research_scope/sources/{i}", record_id=source.get("source_record_id"))
    for i, row in enumerate(_rows(b.card.get("clinical"))):
        for j, source in enumerate(_rows(row.get("sources"))):
            b.source(source, f"/clinical/{i}/sources/{j}", record_id=row.get("nct"))

    # Bibliography is saved discovery metadata. It adds no clinical rows, reads
    # no document and cannot promote an entry to admitted/verified evidence.
    envelope = _dict(b.card.get("papers"))
    papers = envelope.get("papers")
    for i, paper in enumerate(papers if type(papers) is list else []):
        if type(paper) is not dict:
            continue
        path = f"/papers/papers/{i}"
        meta = {key: _text(paper.get(key)) for key in (
            "id", "record_id", "pmid", "pmcid", "doi", "title", "date", "indexed",
            "journal", "source", "relationship", "limits")}
        meta["provider"] = _text(paper.get("provider")) or _text(envelope.get("provider"))
        meta["scope"] = "saved_reference_metadata_only"
        # A provider's reused ID or a shared trial ID must not collapse distinct
        # publications. Preserve the originally recorded identifiers in meta.
        pmid, doi, pmcid = meta["pmid"], meta["doi"], meta["pmcid"]
        if pmid and re.fullmatch(r"[1-9][0-9]{0,11}", pmid):
            record_id = "PMID:" + pmid
        elif doi and re.fullmatch(r"10\.[0-9]{4,9}/\S+", doi):
            record_id = "DOI:" + doi.lower()
        elif pmcid and re.fullmatch(r"PMC[1-9][0-9]*", pmcid, re.I):
            record_id = pmcid.upper()
        else:
            label = meta["record_id"] or meta["id"]
            record_id = "bibliography:" + label if label else "bibliography"
        raw = {key: deepcopy(paper[key]) for key in (
            "title", "source_sha256", "sha256", "source_hash", "source_snapshot_sha256",
            "hash_basis", "normalized_sha256", "locator", "source_path", "version",
            "record_version", "source_version", "retrieved_at", "captured_at",
            "historical_snapshot", "version_basis", "record_revision_date_bounds",
            "public_by", "date") if key in paper}
        raw["url"] = _public_url(paper.get("url")) or _public_url(paper.get("source_url"))
        raw["record_id"] = record_id
        ref = b.source(raw, path)
        source = b.sources[ref["source_id"]]
        source["kind"] = "bibliography"
        if source["status"] != "identity_mismatch":
            source["status"] = "recorded_only"
        if "bibliography" not in source:
            source["bibliography"] = meta
        elif any(source["bibliography"].get(key) != value for key, value in meta.items()):
            # Same document identity can have conflicting saved metadata. Keep
            # each variant and its exact origin; do not silently overwrite it.
            source["bibliography"].setdefault("additional_records", []).append(
                dict(meta, input_path=path))


def _finalize(b):
    # Only exact semantic duplicates are merged. Distinct outcomes, scopes,
    # intervals, methods, missing values and kinds always stay distinct.
    seen, remap, retained = {}, {}, []
    for row in b.view["results"]:
        signature = _digest({k: row[k] for k in ("kind", "metric", "value", "unit", "scope", "method", "uncertainty", "validation", "attributes", "missing", "eligibility")}
                            | {"sources": sorted({p["source_id"] for p in row["provenance"]})})
        if signature not in seen:
            seen[signature] = row
            retained.append(row)
            continue
        prior = seen[signature]
        remap[row["id"]] = prior["id"]
        for field in ("provenance", "limitations"):
            for item in row[field]:
                if item not in prior[field]:
                    prior[field].append(item)
        prior["attributes"].setdefault("additional_origins", []).append(row["origin"])
    b.view["results"] = retained
    for name, ids in b.view["sections"].items():
        b.view["sections"][name] = list(dict.fromkeys(remap.get(i, i) for i in ids))
    lookup = {r["id"]: r for r in retained}
    b.view["section_summary"] = {
        name: dict(result_count=len(ids), by_kind=dict(Counter(lookup[i]["kind"] for i in ids)),
                   null_values=sum(lookup[i]["value"] is None for i in ids),
                   context_only_count=sum(lookup[i]["eligibility"]["status"] == "context_only" for i in ids))
        for name, ids in b.view["sections"].items()}
    b.view["metadata"]["projection_counts"] = dict(
        clinical_claim_records=len(_rows(_dict(b.card.get("clinical_intelligence")).get("claims"))),
        clinical_calculation_records=len(_rows(_dict(b.card.get("clinical_intelligence")).get("calculations"))),
        result_rows=len(retained), exact_duplicate_rows_merged=len(remap),
        count_meaning="Records and presentation rows; not independent studies, completeness or quality scores.")
    validate_result_dossier(b.view)
    return b.view


def build_result_dossier(card, *, run_id=None, admission=None, action_guide=None):
    """Pure candidate projection; clinical inputs require verified admission.

    Admission must come from verify_saved_clinical, not a persisted valid flag.
    Verification happens before this pure function; no scientific calls or I/O
    occur here. A missing grant fails before any result/recommendation section.
    """
    card = _json_copy(card)
    if type(card) is not dict:
        _fail("Saved card must be a JSON object")
    if run_id is not None and (type(run_id) is not str or len(run_id) > 200):
        _fail("run_id must be a bounded string or null")
    report = require_admission(card, admission)
    guide = _json_copy(action_guide) if action_guide is not None else None
    if guide is not None and type(guide) is not dict:
        _fail("action_guide must be a plain presentation object")
    return _project_saved_card(card, run_id, "candidate", report=report, action_guide=guide)


def _project_saved_card(card, run_id, view_type, *, report=None, action_guide=None, archive_id=None):
    b = _Builder(card, run_id, view_type)
    if view_type == "candidate":
        _executive(b, action_guide)
        b.view["metadata"]["clinical_admission"] = report
    else:
        b.view["metadata"].update(archive_id=archive_id, archived_saved_projection=True,
            clinical_admission=dict(status="not_verified_historical_projection", saved_calculation_verification=False),
            recorded_candidate=deepcopy(b.view["candidate"]))
        b.view["executive"] = dict(label="Архивная проекция — клинический допуск не проверен",
            reason="Сохранённые строки для аудита; не текущая рекомендация и не допущенное досье кандидата.",
            next=None, change_if=None, main_gap=None, origin=dict(type="archived_demo"), provenance=[])
    _execution(b, run_id)
    clinical = _dict(_dict(card.get("quantitative_analysis")).get("clinical"))
    _protocols(b, clinical)
    _registry(b)
    _quantitative(b, clinical)
    _clinical_intelligence(b)
    _economy(b)
    _saved_courses(b)
    _inventory_sources(b)
    q = _dict(card.get("quantitative_analysis"))
    for i, gap in enumerate(_strings(q.get("gaps"))):
        b.view["missing"].append(dict(field=f"quantitative_analysis.gaps[{i}]", reason=gap))
    if not b.view["candidate"]["key"]:
        b.view["missing"].append(dict(field="candidate.key", reason="Идентификатор кандидата не сохранён."))
    b.view["limitations"].append(CONTEXT_REASON)
    if view_type == "candidate" and report.get("saved_calculation_verification"):
        b.view["execution"]["saved_calculation_verification"] = deepcopy(report)
        for row in b.view["results"]:
            if (row["origin"].get("path", "").startswith("/clinical_intelligence/calculations/")
                    and row["validation"].get("status") == "saved_calculation_not_replayed"):
                row["validation"]["status"] = "saved_calculation_deterministically_verified"
                row["execution_evidence"]["status"] = "saved_calculation_deterministically_verified"
                row["limitations"] = [text for text in row["limitations"]
                    if "этот адаптер не повторяет научный расчёт" not in text]
                row["limitations"].append("Общий verifier детерминированно проверил сохранённый расчёт; это не независимая научная валидация.")
    if view_type != "candidate":
        b.view["candidate"] = dict(key=None, name=None, kind=None, aliases=[])
        b.view["scope"]["basis"] = "archived_saved_projection_not_admitted"
        b.view["execution"]["recorded_status"] = b.view["execution"].get("status")
        b.view["execution"]["status"] = "archived_unverified"
        b.view["limitations"].append("Архивная проекция сохранённых данных без текущего клинического допуска; рекомендации отключены.")
    return _finalize(b)


def build_archived_saved_projection(card, *, archive_id, run_id=None):
    """Explicit historical audit, never the candidate view/archive API.

    This preserves saved numeric rows for inspection, not scientific admission.
    It has no candidate identity or current recommendations and never invokes
    the common verifier. Use build_result_dossier for admitted candidate output.
    """
    card = _json_copy(card)
    if type(card) is not dict or type(archive_id) is not str or not archive_id or len(archive_id) > 200:
        _fail("Saved card and explicit archive_id are required")
    if run_id is not None and (type(run_id) is not str or len(run_id) > 200):
        _fail("run_id must be a bounded string or null")
    return _project_saved_card(card, run_id, "archived_demo", archive_id=archive_id)


def build_archived_demonstration(archive, *, archive_id, run_id=None):
    """Explicit archived design-data projection, physically separate from candidate API.

    Accepts the saved design-data.json structure; no benchmark/source joins, quote
    parsing, recalculation, current forecasting or new model execution. Intervals
    absent from typed claims remain absent even when prose contains a CI.
    """
    archive = _json_copy(archive)
    if type(archive) is not dict or type(archive_id) is not str or not archive_id or len(archive_id) > 200:
        _fail("Archive object and explicit archive_id are required")
    if run_id is not None and (type(run_id) is not str or len(run_id) > 200):
        _fail("run_id must be a bounded string or null")
    b = _Builder(archive, run_id, "archived_demo")
    b.as_of = archive.get("as_of")
    b.view["candidate"] = dict(key=None, name=None, kind=None, aliases=[])
    b.view["scope"] = _scope(as_of=b.as_of, basis="archived_composite_demonstration")
    b.view["metadata"].update(archive_id=archive_id, archive_sha256=_digest(archive),
                              archive_hash_basis="canonical_json_utf8", recorded_candidate=archive.get("candidate"))
    b.view["executive"] = dict(label="Архивный демонстрационный срез", reason=_text(archive.get("scope")), next=None,
                               change_if=None, main_gap=None, origin=dict(type="archived_demo"), provenance=[])
    b.view["execution"] = dict(run_id=run_id, mode=None, status="archived", stop_reason=None, model={}, evidence={},
                               independent_replay_performed=False, scientific_validation=False)
    b.view["limitations"] = ["Составной архивный пример. Историческая модель C50 и учебная экономика не относятся к прогнозу кандидата."]
    for i, claim in enumerate(_rows(archive.get("curated_clinical_claims"))):
        data = _dict(claim.get("data")); fact = _dict(data.get("fact")); s = _dict(fact.get("scope"))
        p = f"/curated_clinical_claims/{i}"
        source = b.source(dict(source_hash=data.get("source_hash"), locator=data.get("locator"), record_id=data.get("source_id")), p + "/data")
        b.add(p, fact.get("metric") or "curated_claim", fact.get("value"), title=_text(claim.get("label")), unit=fact.get("unit"),
              scope=_scope(population=s.get("population"), intervention=s.get("intervention"), comparator=s.get("comparator"),
                           outcome=s.get("outcome"), study_ids=[s["study"]] if s.get("study") else [], as_of=b.as_of,
                           basis=s.get("analysis")), sources=[source],
              attributes=dict(origin=data.get("origin"), saved_status=claim.get("status"), source_quote=data.get("quote")),
              missing=[dict(field="uncertainty", reason="В этом сохранённом fact нет типизированного интервала; числа из цитаты не разбирались.")],
              limitations=["accepted — сохранённый статус записи, не независимая экспертная валидация."])
    diag = _dict(archive.get("forecast_diagnostic")); series = _dict(diag.get("series")); metric = _dict(series.get("source_metric"))
    source = b.source(diag.get("source"), "/forecast_diagnostic/source", locator="table " + str(metric.get("table")) + ", page " + str(metric.get("print_page")))
    protocol = _dict(diag.get("protocol"))
    for i, fold in enumerate(_rows(series.get("folds"))):
        path = f"/forecast_diagnostic/series/folds/{i}"
        scope = _scope(population=metric.get("icd10"), outcome=metric.get("metric"), territory=metric.get("territory"),
                       as_of=b.as_of, period=fold.get("test_period"), origin=fold.get("train_end"), target=fold.get("test_period"),
                       horizon=protocol.get("horizon_periods"), basis="historical_aggregate_series_not_candidate")
        attrs = dict(train_periods=fold.get("train_periods"), vintage_status=diag.get("vintage_status"),
                     count_basis=metric.get("metric"), flow_or_stock="annual_recorded_neoplasms",
                     source_metric=metric, deployment_decision=diag.get("deployment_decision"))
        b.add(path + "/actual", "historical_actual", _number(fold.get("actual")), title="Историческое наблюдение общей статистики " + str(metric.get("icd10") or ""),
              unit=series.get("unit"), scope=deepcopy(scope), sources=[source], section="models", attributes=attrs)
        for model, prediction in _dict(fold.get("predictions")).items():
            prediction = _dict(prediction)
            interval = prediction.get("interval")
            u = _interval(*interval, protocol.get("interval_mass"), kind="prediction_interval", status=prediction.get("interval_status")) if type(interval) is list and len(interval) == 2 else None
            b.add(path + "/predictions/" + model, "historical_prediction", _number(prediction.get("mean")),
                  title="Историческая модель общей статистики " + str(metric.get("icd10") or "") + ": " + model, unit=series.get("unit"), kind="forecast",
                  scope=deepcopy(scope), sources=[source], section="models", uncertainty=u,
                  method=dict(name=model, version=diag.get("method"), parameters=deepcopy(protocol)),
                  validation=dict(status="diagnostic_only", metrics=deepcopy(_dict(series.get("metrics")).get(model) or {}),
                                  protocol=deepcopy(protocol), limitations=_strings(series.get("warnings"))),
                  attributes=attrs, limitations=["Не прогноз кандидата, целевой когорты, продаж или инвестиций; историческая доступность vintages не подтверждена."])
    economic = _dict(archive.get("economic_forecast"))
    for i, scenario in enumerate(_rows(economic.get("scenarios"))):
        path = f"/economic_forecast/scenarios/{i}"
        for key, unit in (("packs", "packs"), ("revenue", "RUB"), ("budget", "RUB"), ("payback_months", "months")):
            b.add(path + "/" + key, key, _number(scenario.get(key)), kind="scenario", section="economy", unit=unit,
                  title="Учебный сценарий «" + str(scenario.get("label") or scenario.get("id") or "без имени") + "»: " + key,
                  scope=_scope(as_of=b.as_of, basis="illustrative_scenario_not_candidate"),
                  attributes=dict(scenario_id=scenario.get("id"), scenario_name=scenario.get("label"),
                                  inputs={k: scenario.get(k) for k in ("eligible", "access", "share", "launch", "duration", "packsPerMonth", "price", "horizon", "unitCost", "upfront", "fixed")},
                                  amount_period=None, horizon_role="not_typed_in_saved_record"),
                  validation=dict(status="conditional_only", metrics={}, protocol={}, limitations=[]),
                  limitations=["Учебные значения, не данные кандидата. Период суммы не типизирован в записи и не подменяется полем horizon."])
    return _finalize(b)


def validate_result_dossier(view):
    """Return True, or raise ResultDossierValidationError; performs no external I/O."""
    v = _json_copy(view, max_nodes=MAX_VIEW_NODES, max_bytes=MAX_VIEW_BYTES)
    if type(v) is not dict or v.get("schema_version") != SCHEMA_VERSION:
        _fail("Unsupported result dossier schema")
    if v.get("view_type") not in ("candidate", "archived_demo"):
        _fail("Invalid view_type")
    for key in ("candidate", "scope", "executive", "execution", "sections", "metadata"):
        if type(v.get(key)) is not dict:
            _fail("Missing object: " + key)
    for key in ("results", "source_inventory", "missing", "limitations"):
        if type(v.get(key)) is not list:
            _fail("Missing list: " + key)
    if v["metadata"].get("read_only") is not True:
        _fail("Result dossier must be read-only")
    sources = {}
    for source in v["source_inventory"]:
        if type(source) is not dict or not isinstance(source.get("id"), str) or source["id"] in sources:
            _fail("Source IDs must be unique strings")
        sources[source["id"]] = source
        if source.get("url") is not None and _public_url(source["url"]) != source["url"]:
            _fail("Invalid public source URL")
        if source.get("sha256") is not None and _sha(source["sha256"]) is None:
            _fail("Invalid source sha256")
        archive = _dict(source.get("archive"))
        if archive.get("availability") not in {"not_resolved", "unavailable", "verified"}:
            _fail("Archive availability must be explicit")
        relative = archive.get("relative_url")
        if relative is not None and not re.fullmatch(r"sources/[0-9a-f]{64}\.json", relative):
            _fail("Archive URL outside the fixed bundle namespace")
        if relative and archive.get("availability") != "verified":
            _fail("Only a verified archive may expose a relative URL")
        if archive.get("availability") == "verified":
            if not _sha(archive.get("sha256")):
                _fail("Verified archive requires its exact byte sha256")
            if relative and relative != "sources/" + archive["sha256"] + ".json":
                _fail("Archive URL and byte hash disagree")
            if source.get("status") == "identity_mismatch":
                _fail("Mismatched source identity cannot carry a verified archive")
            if archive.get("nct") and archive["nct"] != source.get("record_id"):
                _fail("Archive NCT does not match the source record")
            if source.get("hash_basis") == "original_http_response_bytes" and source.get("sha256") != archive["sha256"]:
                _fail("Raw source and archive byte hashes disagree")
    result_ids = set()
    scope_fields = {"population", "intervention", "comparator", "outcome", "study_ids", "group_ids", "territory", "time", "basis"}
    for row in v["results"]:
        if type(row) is not dict or type(row.get("id")) is not str or row["id"] in result_ids:
            _fail("Result IDs must be unique strings")
        result_ids.add(row["id"])
        if row.get("kind") not in KINDS:
            _fail("Invalid result kind")
        if row.get("value") is not None and type(row["value"]) not in (str, bool, int, float):
            _fail("Result value must be scalar or null")
        if row.get("unit") in {"participants", "events", "packs", "treatment_starts", "sku_units", "neoplasm_cases"} and row["value"] is not None:
            if type(row["value"]) not in (int, float) or row["value"] < 0:
                _fail("A count quantity must be numeric, nonnegative, and never boolean")
        scope = _dict(row.get("scope"))
        if not scope_fields <= set(scope) or type(scope.get("time")) is not dict:
            _fail("Exact result scope is required")
        if type(scope.get("study_ids")) is not list or type(scope.get("group_ids")) is not list:
            _fail("Scope study_ids/group_ids must be lists")
        if any(type(x) is not str for x in scope["study_ids"] + scope["group_ids"]):
            _fail("Scope identifiers must be strings")
        cutoff = scope["time"].get("as_of")
        if cutoff is not None:
            try:
                if type(cutoff) is not str or date.fromisoformat(cutoff).isoformat() != cutoff:
                    _fail("Scope as_of must be an ISO calendar date")
            except (TypeError, ValueError):
                _fail("Scope as_of must be an ISO calendar date")
        eligibility = _dict(row.get("eligibility"))
        if eligibility.get("decision_eligible") is not False or eligibility.get("status") != "context_only":
            _fail("This presentation contract cannot promote decision eligibility")
        refs = row.get("provenance")
        if type(refs) is not list or not refs:
            _fail("Every result requires provenance")
        for ref in refs:
            if type(ref) is not dict or ref.get("source_id") not in sources or type(ref.get("input_path")) is not str:
                _fail("Unresolved result provenance")
        if row["value"] is None and not row.get("missing"):
            _fail("Null value requires an explicit missing reason")
        uncertainty = row.get("uncertainty")
        if uncertainty is not None:
            if type(uncertainty) is not dict or uncertainty.get("kind") not in {"confidence_interval", "prediction_interval", "scenario_range", "credible_interval", "unknown"}:
                _fail("Invalid uncertainty kind")
            low, high, mass = uncertainty.get("lower"), uncertainty.get("upper"), uncertainty.get("level")
            partial_reported = (uncertainty.get("kind") == "confidence_interval" and
                                uncertainty.get("status") == "source_reported" and
                                uncertainty.get("lower_status") == "reported" and
                                uncertainty.get("upper_status") in ("not_estimable", "not_reached") and
                                type(low) in (int, float) and high is None and
                                type(mass) in (int, float) and 0 < mass < 1)
            if not partial_reported and (type(low) not in (int, float) or type(high) not in (int, float) or low > high):
                _fail("Invalid uncertainty bounds")
            if high is not None and uncertainty.get("upper_status") in ("not_estimable", "not_reached"):
                _fail("Non-estimable upper bound cannot have a numeric value")
            if mass is not None and (type(mass) not in (int, float) or not 0 < mass < 1):
                _fail("Uncertainty level must be a fraction in (0,1)")
        for key in ("method", "validation", "origin", "execution_evidence", "attributes"):
            if type(row.get(key)) is not dict:
                _fail("Result field must be an object: " + key)
        for key in ("missing", "limitations"):
            if type(row.get(key)) is not list:
                _fail("Result field must be a list: " + key)
        if v["view_type"] == "candidate" and row["origin"].get("type") == "archived_demo":
            _fail("Archived demonstration result cannot enter a candidate view")
    if set(v["sections"]) != SECTIONS:
        _fail("sections must contain results/models/economy ID lists")
    indexed = []
    for ids in v["sections"].values():
        if type(ids) is not list or any(type(i) is not str or i not in result_ids for i in ids):
            _fail("Section contains an unknown result ID")
        indexed.extend(ids)
    if len(indexed) != len(set(indexed)) or set(indexed) != result_ids:
        _fail("Each result must belong to exactly one section")
    for name, summary in _dict(v.get("section_summary")).items():
        if name not in SECTIONS or summary.get("result_count") != len(v["sections"][name]):
            _fail("Section summary count does not match result IDs")
    return True
