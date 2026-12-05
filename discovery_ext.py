"""Point-in-time public discovery and scoped, evidence-limited route review."""
import calendar
import datetime as dt
import hashlib
import json
import re
import unicodedata
from collections import Counter
from urllib.parse import urlsplit

UTC = dt.timezone.utc
CTG = "ClinicalTrials.gov"
CTG_URL = "https://clinicaltrials.gov/api/v2/studies"
FIELDS = (
    "NCTId,BriefTitle,OverallStatus,Phase,LocationCountry,LastUpdatePostDate,Condition,"
    "InterventionName,InterventionType,InterventionOtherName,LeadSponsorName,StudyFirstPostDate,"
    "ResultsFirstPostDate,WhyStopped,StudyType,StartDate,CompletionDate,PrimaryOutcomeMeasure,"
    "ConditionMeshTerm,ConditionBrowseBranchName,SeriousEventTerm,OtherEventTerm,ArmGroupLabel,ArmGroupInterventionName"
)
COUNTRIES = {"US": "United States", "JP": "Japan", "CN": "China", "RU": "Russian Federation"}
PHASES = {"EARLY_PHASE1", "PHASE1", "PHASE2", "PHASE3", "PHASE4", "NA"}
REGULATORS = {
    "FDA": ("US", {"fda.gov"}, "label_document"),
    "EMA": ("EU", {"ema.europa.eu"}, "assessment_document"),
    "PMDA": ("JP", {"pmda.go.jp"}, "review_document"),
    "MHLW": ("JP", {"mhlw.go.jp"}, "regulator_publication"),
    "NMPA": ("CN", {"nmpa.gov.cn"}, "regulator_publication"),
    "Росздравнадзор": ("RU", {"roszdravnadzor.gov.ru"}, "regulator_publication"),
}
NMPA_NOTICE = "https://english.nmpa.gov.cn/2024-01/09/c_986529.htm"
NCT = re.compile(r"NCT[0-9]{8}")
DIMENSIONS = {
    "phase": "phases", "status": "status", "event": "events", "source": "source",
    "site_country": "site_countries", "jurisdiction": "jurisdiction", "identity": "identity_class",
    "condition": "conditions", "area": "areas", "modality": "modalities",
    "novelty": "novelty_class", "adverse": "adverse_state",
}
ALLOWED_QUERY = {*DIMENSIONS, "q", "asset", "record_id", "limit", "offset", "as_of",
                 "observed_from", "published_from", "published_to"}


def _key(value):
    return " ".join(unicodedata.normalize("NFKC", str(value)).casefold().split())


def _text(value, label, size=240, required=True):
    if value is None and not required:
        return ""
    if not isinstance(value, str) or len(value) > size or (required and not value.strip()):
        raise ValueError(f"Некорректное поле {label}")
    return value.strip()


def _integer(value, name, low, high):
    if isinstance(value, bool) or not re.fullmatch(r"[0-9]+", str(value)):
        raise ValueError(f"{name}: ожидается целое число")
    n = int(value)
    if not low <= n <= high:
        raise ValueError(f"{name}: допустимо {low}–{high}")
    return n


def _instant(value, end=True):
    if not isinstance(value, str):
        raise ValueError("Ожидается дата UTC или ISO timestamp с часовым поясом")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        clock = dt.time.max if end else dt.time.min
        return dt.datetime.combine(dt.date.fromisoformat(value), clock, UTC)
    stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Для времени укажите часовой пояс")
    return stamp.astimezone(UTC)


def _upper_date(value):
    """Last possible day for month/year precision. Never impute an event day."""
    if not value:
        return None
    if re.fullmatch(r"[0-9]{4}", value):
        return dt.date(int(value), 12, 31)
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
        year, month = map(int, value.split("-"))
        return dt.date(year, month, calendar.monthrange(year, month)[1])
    return dt.date.fromisoformat(value)


def _cutoff(value):
    return _instant(value) if value else dt.datetime.now(UTC)


def _strings(values):
    return sorted({v.strip() for v in values if isinstance(v, str) and v.strip()},
                  key=lambda v: (_key(v), v))


def _host_allowed(url, hosts):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    return parsed.scheme == "https" and any(host == h or host.endswith("." + h) for h in hosts)


def _evidence(row):
    return {key: row[key] for key in ("source", "url", "hash", "captured", "observation_id", "locator")}


def _study_record(raw, record):
    protocol = raw["protocolSection"]
    ident, status = protocol["identificationModule"], protocol.get("statusModule", {})
    nct = ident["nctId"]
    if not NCT.fullmatch(nct) or urlsplit(record["url"]).path.rstrip("/") != "/study/" + nct:
        raise ValueError("Несовместимые ID карточки и источника")
    design = protocol.get("designModule", {})
    interventions = protocol.get("armsInterventionsModule", {}).get("interventions", [])
    products = [{"name": i["name"], "type": i.get("type"), "aliases": _strings(i.get("otherNames", []))}
                for i in interventions if isinstance(i, dict) and i.get("name")]
    sponsor = protocol.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name")
    conditions = _strings(protocol.get("conditionsModule", {}).get("conditions", []))
    browse = raw.get("derivedSection", {}).get("conditionBrowseModule", {})
    terms = _strings(item.get("term") for item in browse.get("meshes", []))
    branches = _strings(item.get("name") for item in browse.get("browseBranches", []))
    adverse = raw.get("resultsSection", {}).get("adverseEventsModule", {})
    serious = _strings(x.get("term") for x in adverse.get("seriousEvents", []))
    other = _strings(x.get("term") for x in adverse.get("otherEvents", []))
    study_status = status.get("overallStatus")
    dates = {key: status.get(module + "Struct", {}).get("date") for key, module in (
        ("first_posted", "studyFirstPostDate"), ("last_update", "lastUpdatePostDate"),
        ("results_posted", "resultsFirstPostDate"))}
    events = ["registry_record"]
    if dates["first_posted"]:
        events.append("trial_first_posted")
    if design.get("phases"):
        events.append("phase_as_recorded")
    if study_status == "RECRUITING":
        events.append("recruiting_as_recorded")
    if study_status in {"TERMINATED", "WITHDRAWN", "SUSPENDED"}:
        events.append(study_status.lower())
    if dates["results_posted"]:
        events.append("results_posted")
    if serious or other:
        events.append("adverse_events_reported")
    curated = record["asset"] != nct.lower()
    identity_class = "linked_dossier_study" if curated else "unresolved_trial_signal"
    indications = _strings([*conditions, *terms])
    record.update(id=nct, title=ident.get("briefTitle") or nct, phases=design.get("phases", []),
                  status=study_status, site_countries=_strings(
                      loc.get("country") for loc in protocol.get("contactsLocationsModule", {}).get("locations", [])),
                  jurisdiction=None, geo_role="study_site", conditions=conditions, areas=branches or terms,
                  area_basis="registry_browse_branch" if branches else "registry_mesh_term",
                  indexed_conditions=indications, sponsor=sponsor, interventions=products, modalities=_strings(
                      i["type"] for i in products), events=events, public_available_at=dates["last_update"],
                  source_updated_at=dates["last_update"], event_date=dates["first_posted"], dates=dates,
                  title_field="protocolSection.identificationModule.briefTitle", why_stopped=status.get("whyStopped"),
                  adverse={"serious_terms": serious, "other_terms": other, "attribution": "not_assessed"},
                  adverse_state="reported_terms" if serious or other else "not_extracted_or_unreported",
                  identity_class=identity_class, novelty_class="first_observed_in_local_corpus",
                  identity={"classification": identity_class, "study_id": nct, "product_identity":
                            "dossier_association" if curated else "requires_review", "global_novelty": "unknown",
                            "review_reason": "Препарат, контроль, комбинация и процедура требуют разметки по плечам."})
    independent_dates = {
        "trial_first_posted": ("first_posted", "statusModule.studyFirstPostDateStruct"),
        "results_posted": ("results_posted", "statusModule.resultsFirstPostDateStruct"),
    }
    locators = {
        "registry_record": "identificationModule.nctId",
        "phase_as_recorded": "designModule.phases",
        "adverse_events_reported": "resultsSection.adverseEventsModule",
    }
    record["event_details"] = []
    for code in events:
        key, where = independent_dates.get(code, (None, locators.get(code, "statusModule.overallStatus")))
        record["event_details"].append(dict(type=code, event_date=dates.get(key), field=where,
                                            public_by=dates["last_update"], captured=record["captured"],
                                            date_basis="registry_post_date" if key else "effective_date_unknown"))
    # Individual state changes have independent timing. A record with multiple signals has no single event date.
    record["event_date"] = None
    record["missing"] = [f for f in ("phases", "status", "site_countries", "conditions", "areas",
                                      "sponsor", "interventions", "public_available_at") if not record[f]]
    if not (serious or other):
        record["missing"].append("adverse_event_terms")
    return record


def _regulator_record(record, summary, pdf=False, marker=False):
    territory, hosts, kind = REGULATORS.get(record["source"], (None, set(), "source_document"))
    official = bool(territory and _host_allowed(record["url"], hosts))
    # A PMDA review, FDA label, or generic page alone does not date a marketing decision.
    path = urlsplit(record["url"]).path.lower()
    if kind == "label_document" and not (pdf and "/label/" in path):
        kind = "regulator_publication"
    if kind == "assessment_document" and not (pdf and "/overview/" in path):
        kind = "regulator_publication"
    if kind == "review_document" and not (pdf and path in {"/files/000267068.pdf", "/files/000275604.pdf"}):
        kind = "regulator_publication"
    events = [kind if official else "source_document"]
    event_date = None
    public_date = summary.get("source_date")
    if record["source"] == "NMPA" and record["url"] == NMPA_NOTICE and marker:
        events.append("approval_reported")
        public_date = "2024-01-09"
    rid = hashlib.sha256(json.dumps([record["source"], record["asset"], record["url"]],
                                    ensure_ascii=False).encode()).hexdigest()[:24]
    record.update(id="doc-" + rid, title=summary.get("locator") or summary.get("label") or record["source"],
                  phases=[], status=None, site_countries=[], jurisdiction=territory if official else None,
                  geo_role="regulator" if official else "unspecified", conditions=[], areas=[], modalities=[],
                  interventions=[], sponsor=None, adverse_state="not_applicable", events=events, event_date=event_date,
                  public_available_at=public_date, source_updated_at=public_date,
                  identity_class="dossier_document", novelty_class="document_observed",
                  identity={"classification": "dossier_document", "global_novelty": "unknown"},
                  missing=[k for k, v in (("public_available_at", public_date), ("action_date", event_date),
                                          ("jurisdiction", territory if official else None)) if not v])
    record["event_details"] = [dict(type=code, event_date=None, public_by=public_date,
                                    captured=record["captured"], field=record["locator"],
                                    date_basis="effective_date_unknown") for code in events]
    return record


def record_reobservation(c, observation_id, at=None):
    """Call inside the writer transaction when an already-known snapshot becomes current again."""
    c.execute("""CREATE TABLE IF NOT EXISTS discovery_visit(
                 observation_id TEXT NOT NULL REFERENCES observation(id), at TEXT NOT NULL,
                 PRIMARY KEY(observation_id,at))""")
    stamp = _instant(at) if at else dt.datetime.now(UTC)
    c.execute("INSERT OR IGNORE INTO discovery_visit VALUES(?,?)",
              (observation_id, stamp.isoformat(timespec="microseconds")))


def _records(c, cutoff):
    has_visits = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_visit'").fetchone()
    visits = {}
    if has_visits:
        for oid, stamp in c.execute("SELECT observation_id,at FROM discovery_visit"):
            instant = _instant(stamp)
            if instant <= cutoff and instant > visits.get(oid, dt.datetime.min.replace(tzinfo=UTC)):
                visits[oid] = instant
    latest, first, problems = {}, {}, Counter()
    # Avoid bringing regulator PDFs or other unneeded large binary objects into Python.
    query = """SELECT o.id,o.asset,o.source,o.url,o.hash,o.captured,o.summary,s.mime,
               CASE WHEN o.source IN (?,?) OR s.mime='application/vnd.pharmaradar.action+json' THEN s.body END AS raw,
               CASE WHEN o.source='NMPA' AND o.url=? THEN
                 instr(s.body,CAST('Lecanemab Injection Approved for Marketing' AS BLOB)) > 0
               ELSE 0 END AS marker, substr(s.body,1,5)=CAST('%PDF-' AS BLOB) AS is_pdf
               FROM observation o LEFT JOIN snapshot s ON o.hash=s.hash"""
    for oid, asset, source, url, digest, captured, summary_json, mime, body, marker, is_pdf in c.execute(query, (CTG, PUBMED, NMPA_NOTICE)):
        try:
            seen = _instant(captured)
            if seen > cutoff:
                continue
            if mime is None:
                problems["missing_snapshot"] += 1
                continue
            summary = json.loads(summary_json)
            record = {"asset": asset, "source": source, "url": url, "hash": digest, "captured": captured,
                      "observation_id": oid, "locator": summary.get("locator") or url}
            if source == CTG:
                if not _host_allowed(url, {"clinicaltrials.gov"}):
                    raise ValueError("Unexpected registry origin")
                record = _study_record(json.loads(body), record)
            elif source == PUBMED:
                record = _publication_record(record, body)
            else:
                record = _regulator_record(record, summary, is_pdf, marker)
                if mime == "application/vnd.pharmaradar.action+json":
                    _regulatory_action_record(record, json.loads(body))
            _family_annotation(record)
            public = _upper_date(record["public_available_at"])
            reported_dates = [public, _upper_date(record["source_updated_at"])]
            if record.get("action"):
                reported_dates.append(_upper_date(record["event_date"]))
            if source == CTG:
                # The only CT.gov times here are completed public posting events, never planned trial dates.
                reported_dates.extend(_upper_date(v) for v in record["dates"].values() if v)
            elif source == PUBMED:
                reported_dates.append(_upper_date(record["dates"]["indexed_date"]))
                article_day = _upper_date(record["event_date"])
                if article_day and article_day > cutoff.date():
                    record["event_date"] = None
                    record["event_details"][0].update(event_date=None, date_basis="future_journal_issue")
            if any(day and day > cutoff.date() for day in reported_dates):
                problems["source_version_after_cutoff"] += 1
                continue
            rid = record["id"]
            valid_since = max(seen, visits.get(oid, seen))
            first[rid] = min(seen, first.get(rid, seen))
            order = (valid_since, oid)
            if rid not in latest or order > latest[rid][0]:
                record["version_observed_at"] = valid_since.isoformat()
                record["public_time_basis"] = "source_version_date" if public else "available_by_local_capture_only"
                latest[rid] = order, record
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeError):
            problems["malformed"] += 1
    records = []
    for rid, (_, row) in latest.items():
        row["first_observed"] = first[rid].isoformat()
        row["provenance"] = _evidence(row)
        records.append(row)
    return sorted(records, key=lambda x: (x["version_observed_at"], x["id"]), reverse=True), dict(problems)


def _country(value):
    val = _text(value, "страна", 90)
    return COUNTRIES.get(val.upper(), val)


def _matches(row, params):
    for key, field in DIMENSIONS.items():
        value = params.get(key)
        if value in ("", None):
            continue
        selected = value if isinstance(value, list) else [value]
        expected = {_key(_country(x) if key == "site_country" else _text(x, key, 220)) for x in selected}
        cell = row[field]
        values = cell if isinstance(cell, list) else [cell]
        if not expected.intersection(_key(v) for v in values if v):
            if "unknown" not in expected or any(values):
                return False
    if params.get("record_id") and row["id"] != params["record_id"]:
        return False
    if params.get("asset") and row["asset"] != params["asset"]:
        return False
    if params.get("observed_from") and _instant(row["first_observed"]) < _instant(params["observed_from"], False):
        return False
    if params.get("published_from") or params.get("published_to"):
        public = row.get("event_date") if row["source"] == PUBMED else row.get("public_available_at")
        # A partial date cannot establish inclusion in a narrower interval.
        if not public:
            return False
        end = _upper_date(public)
        start = dt.date.fromisoformat((public + "-01-01")[:10] if len(public) == 4 else (public + "-01")[:10])
        if params.get("published_from") and start < dt.date.fromisoformat(params["published_from"]):
            return False
        if params.get("published_to") and end > dt.date.fromisoformat(params["published_to"]):
            return False
    needle = _key(params.get("q") or "")
    if needle:
        searchable = [row["id"], row["asset"], row["title"], row.get("sponsor") or "",
                      *row["conditions"], *row["areas"], *row["events"]]
        for product in row["interventions"]:
            searchable.extend([product["name"], *product["aliases"]])
        if not any(needle in _key(word) for word in searchable):
            return False
    return True


def _aggregates(rows):
    out = {}
    for dimension, key in DIMENSIONS.items():
        counts = Counter()
        for row in rows:
            v = row[key]
            values = set(v) if isinstance(v, list) else {v}
            counts.update({item for item in values if item} or {"unknown"})
        out[dimension] = [{"value": value, "count": n} for value, n in sorted(counts.items(), key=lambda p: (-p[1], p[0]))]
    return out


def _coverage(rows):
    channels = [(CTG, None, "registry", "В базе только полученные снимки, знаменатель реестра неизвестен.")]
    channels += [(CTG, region, "study_site", "Число карточек с площадкой страны в международном реестре.")
                 for region in COUNTRIES]
    channels += [(name, region, "regulator", "Сохранённые отдельные документы ведомства. Полнота решений неизвестна.")
                 for name, (region, _, _) in REGULATORS.items()]
    channels.extend([
        (PUBMED, None, "bibliographic_index", "Метаданные выбранных первичных публикаций. Полнота литературы неизвестна."),
        ("jRCT/JPRN", "JP", "national_registry", "Для национального реестра нужен разрешённый проверенный источник."),
        ("CDE/ChiCTR", "CN", "national_registry", "Для национального реестра нужен разрешённый проверенный источник."),
        ("ГРЛС/ЕАЭС", "RU", "national_registry", "Действующая национальная запись и область показания требуют сверки."),
    ])
    out = []
    for source, region, role, reason in channels:
        records = [r for r in rows if r["source"] == source and (
            role in {"registry", "bibliographic_index"} or (role == "study_site" and COUNTRIES[region] in r["site_countries"])
            or (role == "regulator" and r["jurisdiction"] == region))]
        out.append(dict(source=source, jurisdiction=region, geo_role=role, state="partial" if records else "not_observed",
                        count=len(records), denominator=None, reason=reason,
                        last=max((r["version_observed_at"] for r in records), default=None)))
    return out


def _validate_query(params):
    if not isinstance(params, dict) or set(params) - ALLOWED_QUERY:
        raise ValueError("Неизвестный параметр поиска")
    for k in ("observed_from", "as_of"):
        if params.get(k):
            _instant(params[k], k != "observed_from")
    for k in ("published_from", "published_to"):
        if params.get(k):
            dt.date.fromisoformat(params[k])
    if params.get("published_from") and params.get("published_to") and params["published_from"] > params["published_to"]:
        raise ValueError("Обратный интервал публикации")
    for k in ("q", "asset", "record_id"):
        if k in params:
            _text(params[k], k, required=False)
    for k in DIMENSIONS:
        if k in params and params[k] not in ("", None):
            vals = params[k] if isinstance(params[k], list) else [params[k]]
            if not 1 <= len(vals) <= 64:
                raise ValueError("Ожидается 1–64 значения фильтра")
            for val in vals:
                _text(val, k, 220)


def radar_query(c, params=None):
    """Facet counts use the entire filtered result. Their unit is a distinct source record."""
    params = {} if params is None else params
    _validate_query(params)
    limit = _integer(params.get("limit", 25), "limit", 1, 200)
    offset = _integer(params.get("offset", 0), "offset", 0, 10000000)
    cutoff = _cutoff(params.get("as_of"))
    records, exclusions = _records(c, cutoff)
    matched = [r for r in records if _matches(r, params)]
    return dict(as_of=cutoff.isoformat(), total=len(matched), records=matched[offset:offset+limit],
                aggregates=_aggregates(matched), coverage=_coverage(records), offset=offset, limit=limit,
                exclusions=exclusions, unit="distinct_registry_record_or_source_document",
                coverage_scope="all_observed_records_as_of", history_basis="local_captures_and_recorded_reobservations")


def radar_issue(c, params):
    if not isinstance(params, dict) or not params.get("before") or not params.get("after"):
        raise ValueError("Укажите before и after")
    before, after = _instant(params["before"]), _instant(params["after"])
    if before >= after:
        raise ValueError("Дата первого среза должна предшествовать второму")
    filters = {k: v for k, v in params.items() if k not in ("before", "after")}
    if {"as_of", "offset", "limit"}.intersection(filters):
        raise ValueError("Сравнение срезов использует before и after, без пагинации")
    _validate_query(filters)
    old, exc_old = _records(c, before)
    new, exc_new = _records(c, after)
    old_all, new_all = {r["id"]: r for r in old}, {r["id"]: r for r in new}
    old_ids = {k for k, r in old_all.items() if _matches(r, filters)}
    new_ids = {k for k, r in new_all.items() if _matches(r, filters)}
    added = [dict(new_all[k], change="entered_filter" if k in old_all else "first_observed")
             for k in sorted(new_ids-old_ids)]
    left = [dict(old_all[k], change="left_filter" if k in new_all else "no_visible_version")
            for k in sorted(old_ids-new_ids)]
    changed, technical = [], []
    for k in sorted(old_ids & new_ids):
        a, b = old_all[k], new_all[k]
        if a["hash"] == b["hash"]:
            continue
        fields = {f: {"before": a.get(f), "after": b.get(f)} for f in (
            "phases", "status", "events", "conditions", "site_countries", "interventions", "why_stopped",
            "adverse", "sponsor", "dates") if a.get(f) != b.get(f)}
        if "dates" in fields and all(a["dates"].get(x) == b["dates"].get(x) for x in ("first_posted", "results_posted")):
            del fields["dates"]
        item = dict(b, change="observed_fields_changed" if fields else "other_source_revision",
                    before_provenance=a["provenance"], changed_fields=fields)
        (changed if fields else technical).append(item)
    priority = {"approval_reported", "results_posted", "terminated", "withdrawn", "suspended", "adverse_events_reported"}
    highlights = sorted(added + changed, key=lambda r: (bool(set(r["events"]) & priority), r["version_observed_at"], r["id"]), reverse=True)
    selected, selected_assets = [], set()
    for r in highlights:
        if r["asset"] not in selected_assets:
            selected_assets.add(r["asset"])
            selected.append(r)
            if len(selected) == 5:
                break
    return dict(before=before.isoformat(), after=after.isoformat(), added=added, changed=changed, left=left,
                technical=technical, selected=selected, coverage=_coverage(new), coverage_before=_coverage(old),
                exclusions={"before": exc_old, "after": exc_new},
                summary=dict(before=len(old_ids), after=len(new_ids), added=len(added), changed=len(changed),
                             left=len(left), technical=len(technical), selected=len(selected)),
                selection="До пяти разных ссылок досье по существенным сообщениям и времени наблюдения. Мировая новизна неизвестна.")


def resolve_identity(left, right):
    """Classify a proposed relation. Reconciliations remain separate from dossier assignment."""
    if not isinstance(left, dict) or not isinstance(right, dict):
        raise ValueError("Нужны две записи идентичности")
    kind = left.get("kind")
    if kind not in {"trial", "product", "regimen"} or right.get("kind") != kind:
        return {"relation": "different_entity_types", "merge": False}
    if kind == "trial":
        ids = [str(x.get("nct") or "") for x in (left, right)]
        if all(NCT.fullmatch(i) for i in ids):
            return {"relation": "same_registry_record" if ids[0] == ids[1] else "distinct_registry_records",
                    "merge": False, "basis": "ClinicalTrials.gov/NCT"}
    # Exact names, target, brand and sponsor codes alone cannot establish product identity.
    differences = [k for k in ("form", "product_type", "stereochemistry", "components", "manufacturer_product_id")
                   if left.get(k) and right.get(k) and left[k] != right[k]]
    if differences:
        return {"relation": "conflict", "fields": differences, "merge": False}
    keys = ("namespace", "native_id", "version", "source_hash")
    if all(left.get(k) and left[k] == right.get(k) for k in keys):
        return {"relation": "same_source_record", "merge": False, "basis": list(keys)}
    if left.get("name") and _key(left["name"]) == _key(right.get("name", "")):
        return {"relation": "proposed_name_match", "merge": False, "basis": "exact_normalized_name"}
    return {"relation": "unresolved", "merge": False}


def early_query(params):
    """Build the allow-listed, public CT.gov query. Date bounds apply to study first posting."""
    allowed = {"posted_from", "posted_to", "country", "phase", "condition", "limit", "mode"}
    if not isinstance(params, dict) or set(params) - allowed:
        raise ValueError("Неизвестный параметр публичного поиска")
    mode = str(params.get("mode") or "FAST").upper()
    if mode not in {"FAST", "DEEP"}:
        raise ValueError("Ожидается FAST или DEEP")
    today = dt.datetime.now(UTC).date()
    last = dt.date.fromisoformat(params["posted_to"]) if params.get("posted_to") else today
    first = dt.date.fromisoformat(params["posted_from"]) if params.get("posted_from") else last-dt.timedelta(days=13)
    if first > last:
        raise ValueError("Обратный интервал регистрации")
    selected = params.get("phase") or ["EARLY_PHASE1", "PHASE1", "PHASE2"]
    selected = selected if isinstance(selected, list) else [selected]
    if not selected or len(selected) > len(PHASES)+1 or any(x not in PHASES | {"ALL"} for x in selected):
        raise ValueError("Неизвестная фаза")
    terms = [f"AREA[StudyFirstPostDate]RANGE[{first}, {last}]"]
    if "ALL" not in selected:
        terms.append("(" + " OR ".join("AREA[Phase]" + x for x in sorted(set(selected))) + ")")
    country = _country(params["country"]) if params.get("country") else None
    if country:
        if not re.fullmatch(r"[\w .,'’()\-]+", country):
            raise ValueError("Некорректное название страны")
        terms.append(f'AREA[LocationCountry]"{country}"')
    limit = _integer(params.get("limit", 10 if mode == "FAST" else 30), "limit", 1, 50)
    query = {"query.term": " AND ".join(terms), "fields": FIELDS, "pageSize": min(limit, 10),
             "sort": "StudyFirstPostDate:desc", "countTotal": "true"}
    if params.get("condition"):
        value = _text(params["condition"], "публичное показание", 130)
        if not re.fullmatch(r"[\w .,'’()/+\-]+", value):
            raise ValueError("Некорректное публичное показание")
        query["query.cond"] = value
    return query, limit, mode


def discover_early(params, *, fetch=None):
    """Bounded public collection. Never hold a SQLite writer while waiting for a provider."""
    from research import ingest
    from store import db, dump, event, now, uid
    query, limit, mode = early_query(params)
    page_size = query["pageSize"]
    page_cap = min((limit+page_size-1)//page_size, 1 if mode == "FAST" else 5)
    def public_page(url, parameters):
        import httpx
        response = httpx.get(url, params=parameters, timeout=httpx.Timeout(25, connect=8),
                             headers={"User-Agent": "PharmaRadar/2 public-registry-research"})
        response.raise_for_status()
        return response

    getter = fetch or public_page
    rid, ids, new_snapshots, total, more = uid(), [], 0, None, False
    seen, requests, next_token = set(), 0, None
    with db(True) as c:
        c.execute("INSERT INTO run(id,kind,status,created,config,cap) VALUES(?,?,?,?,?,?)",
                  (rid, "discovery", "running", now(), dump(dict(params, query=query)), page_cap))
        event(c, rid, "started", "Поиск по датам первой публикации в ClinicalTrials.gov")
    state, error = "complete", None
    try:
        for index in range(page_cap):
            request = dict(query, pageSize=min(page_size, limit-len(ids)))
            if next_token:
                request["pageToken"] = next_token
            with db(True) as c:
                if c.execute("SELECT cancel FROM run WHERE id=?", (rid,)).fetchone()[0]:
                    state = "cancelled"
                    break
                c.execute("UPDATE run SET requests=requests+1 WHERE id=?", (rid,))
            requests += 1
            payload = getter(CTG_URL, request).json()
            if not isinstance(payload, dict) or not isinstance(payload.get("studies"), list):
                raise ValueError("Неверная схема ClinicalTrials.gov")
            page = payload["studies"]
            if len(page) > request["pageSize"]:
                raise ValueError("Источник превысил лимит страницы")
            staged = []
            started_page = now()
            with db(True) as c:
                for study in page:
                    nct = study["protocolSection"]["identificationModule"]["nctId"]
                    if not NCT.fullmatch(nct):
                        raise ValueError("Некорректный NCT")
                    if nct in seen or any(item[0] == nct for item in staged):
                        continue
                    nct, aid, oid, changed, version = ingest(c, study)
                    if version and not changed:
                        # Old writers need a receipt; integrated ingest may already have written it.
                        known = c.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_visit'").fetchone()
                        recorded = known and c.execute("SELECT 1 FROM discovery_visit WHERE observation_id=? AND at>=?",
                                                        (oid, started_page)).fetchone()
                        if not recorded:
                            record_reobservation(c, oid)
                    c.execute("INSERT OR IGNORE INTO members VALUES(?,?,?,?)", (rid, nct, aid, oid))
                    staged.append((nct, changed))
                event(c, rid, "page", f"Страница {index+1}, получено {len(staged)} записей")
            ids.extend(nct for nct, _ in staged)
            seen.update(ids)
            new_snapshots += sum(changed for _, changed in staged)
            if total is None:
                total = payload.get("totalCount")
            nxt = payload.get("nextPageToken")
            if nxt and nxt == next_token:
                raise ValueError("ClinicalTrials.gov повторил курсор")
            next_token, more = nxt, bool(nxt)
            if not more or len(ids) >= limit:
                break
    except Exception as exc:
        # Keep public query metadata, page receipts and committed records visible during provider outages.
        state, error = "failed", f"{type(exc).__name__}: {str(exc)[:280]}"
    result = dict(id=rid, source=CTG, url=CTG_URL, query=query, record_ids=ids, found=len(ids), snapshots=new_snapshots,
                  requests=requests, published_total=total, more=more, mode=mode, state=state,
                  coverage="partial" if state != "complete" or more else "complete_for_this_query_at_fetch",
                  geo_role="study_site", error=error)
    with db(True) as c:
        c.execute("UPDATE run SET finished=?,status=?,result=? WHERE id=?", (now(), state, dump(result), rid))
        event(c, rid, state, f"Сохранено {len(ids)} карточек, новых снимков {new_snapshots}")
    return result


# Requirements are documentary business inputs. They contain no procedure or production instructions.
REQUIREMENTS = {
    "rights": ("Договорные права на маршрут", "юрист по лицензированию",
               "Сверить правообладателя и договор по продукту, территории, виду деятельности, показанию и сроку."),
    "fto": ("Заключение по патентным ограничениям", "патентный поверенный",
             "Проверить территорию, семейства, действующие пункты формул и правовой статус на дату анализа."),
    "regulatory": ("Регуляторный путь и область продукта", "регуляторный эксперт",
                   "Сопоставить форму, показание и территорию с актуальным регуляторным основанием."),
    "access": ("Локальный доступ и конкуренты", "эксперт по доступу",
               "Сопоставить линию, когорту, действующие альтернативы, канал и условия финансирования."),
    "license_terms": ("Коммерческие условия лицензии", "лицензионный менеджер",
                      "Установить объём прав, платежи, обязанности, срок и основания прекращения договора."),
    "capability": ("Совместимость продукта и площадки", "эксперт CMC",
                   "Подтвердить класс продукта, область квалификации конкретной площадки и владельца данных."),
    "quality": ("Система качества и выпуск", "руководитель качества",
                "Проверить область и срок действующих подтверждений качества и ответственность за выпуск."),
    "capacity": ("Доступная мощность и инвестиции", "владелец площадки",
                 "Зафиксировать свободную мощность по периоду, единицы, обязательства, затраты и ответственного."),
    "transfer": ("Допустимость трансфера", "эксперт по трансферу",
                 "Проверить согласие сторон, права на документацию, распределение затрат и приёмку результата."),
    "partner": ("Квалификация партнёра", "менеджер партнёрства",
                "Подтвердить выбранного партнёра, договорную роль, квалификацию площадки и доступную мощность."),
}
ROUTES = {
    "license": ("Лицензирование", ("rights", "fto", "license_terms", "regulatory", "access"), ("licensing",)),
    "own": ("Собственная разработка и выпуск готовой формы",
            ("rights", "fto", "regulatory", "capability", "quality", "capacity", "access"), ("finished_product",)),
    "api": ("Производство АФС для поставки",
            ("rights", "fto", "regulatory", "capability", "quality", "capacity", "partner"), ("api_supply",)),
    "transfer": ("Локализация с трансфером",
                 ("rights", "fto", "transfer", "regulatory", "partner", "capability", "quality", "capacity"),
                 ("technology_transfer", "finished_product")),
    "partner": ("Партнёрское или контрактное производство",
                ("rights", "fto", "regulatory", "partner", "quality", "capacity"), ("partner_manufacturing",)),
}
ASSESSMENT = {"supported", "adverse", "uncertain"}
EVIDENCE_KEYS = {"asset", "company", "territory", "indication", "route_id", "requirement", "assessment",
                 "source_id", "source_hash", "source_ref", "locator", "expert", "role", "effective_from",
                 "expires", "note", "site", "supersedes"}


def validate_route_evidence(asset, payload):
    """Validate an operator's attributed expert record for the existing immutable revision ledger."""
    if not isinstance(asset, dict) or not isinstance(payload, dict) or set(payload)-EVIDENCE_KEYS:
        raise ValueError("Некорректная запись экспертизы маршрута")
    if payload.get("asset") != asset.get("id"):
        raise ValueError("Несовместимый актив")
    data = {}
    for k in ("asset", "company", "territory", "indication", "route_id", "requirement", "assessment", "locator",
              "expert", "role", "effective_from", "expires", "note"):
        data[k] = _text(payload.get(k), k, 1200 if k in {"indication", "note", "locator"} else 180)
    data["territory"] = data["territory"].upper()
    if not re.fullmatch(r"[A-Z]{2}", data["territory"]):
        raise ValueError("Укажите территорию кодом из двух букв")
    route = ROUTES.get(data["route_id"])
    if not route or data["requirement"] not in route[1] or data["assessment"] not in ASSESSMENT:
        raise ValueError("Неизвестный маршрут, критерий или вывод")
    start = dt.date.fromisoformat(data["effective_from"])
    stop = dt.date.fromisoformat(data["expires"])
    if stop < start:
        raise ValueError("Срок действия завершается до его начала")
    if data["requirement"] in {"quality", "capability", "capacity", "partner", "transfer"}:
        data["site"] = _text(payload.get("site"), "site")
    if payload.get("supersedes"):
        data["supersedes"] = _text(payload["supersedes"], "supersedes", 128)
    if payload.get("source_id"):
        src = next((s for s in asset.get("sources", []) if s["id"] == payload["source_id"]), None)
        if not src or not re.fullmatch(r"[a-f0-9]{64}", src.get("hash") or ""):
            raise ValueError("Снимок источника отсутствует в досье")
        if payload.get("source_hash") and payload["source_hash"] != src["hash"]:
            raise ValueError("Хеш не соответствует сохранённому снимку")
        data.update(source_id=src["id"], source_hash=src["hash"], source_ref=src["url"])
    else:
        data["source_ref"] = _text(payload.get("source_ref"), "source_ref", 500)
        sha = _text(payload.get("source_hash"), "source_hash", 64).lower()
        if not re.fullmatch(r"[a-f0-9]{64}", sha):
            raise ValueError("Укажите SHA-256 версии документа")
        data["source_hash"] = sha
    return data


def product_routes(asset, params=None):
    """The result is an attributed review aid. The software never issues FTO or site clearance."""
    params = {} if params is None else params
    if not isinstance(params, dict) or set(params)-{"company", "territory", "indication", "as_of", "capabilities", "evidence", "site"}:
        raise ValueError("Неизвестное поле оценки маршрута")
    cutoff = _cutoff(params.get("as_of"))
    aid = _text(asset.get("id"), "asset")
    scope = dict(asset=aid, company=_text(params.get("company"), "company", required=False),
                 territory=_text(params.get("territory") or "RU", "territory", 2).upper(),
                 indication=_text(params.get("indication") or asset.get("indication"), "indication", 1200, False),
                 site=_text(params.get("site"), "site", required=False))
    if not re.fullmatch(r"[A-Z]{2}", scope["territory"]):
        raise ValueError("Укажите территорию кодом из двух букв")
    capabilities, drafts = params.get("capabilities", []), params.get("evidence", [])
    if not isinstance(capabilities, list) or not isinstance(drafts, list) or len(capabilities)>50 or len(drafts)>50:
        raise ValueError("Некорректный список возможностей или свидетельств")
    capabilities = _strings(_text(k, "capability") for k in capabilities)
    gaps = [k for k in ("company", "indication") if not scope[k]]
    checks, discarded = {}, Counter()
    sources = {s["id"]: s for s in asset.get("sources", [])}
    scoped_keys = ("asset", "company", "territory", "indication")
    for item in asset.get("history", []):
        if item.get("kind") != "route_evidence":
            continue
        try:
            if _instant(item["at"]) > cutoff:
                continue
            e = validate_route_evidence(asset, item["data"])
            if any(_key(scope[k]) != _key(e[k]) for k in scoped_keys):
                continue
            if scope["site"] and e.get("site") and _key(e["site"]) != _key(scope["site"]):
                continue
            if e.get("source_id") and _instant(sources[e["source_id"]]["captured"]) > cutoff:
                continue
            if dt.date.fromisoformat(e["effective_from"]) > cutoff.date():
                discarded["outside_validity"] += 1
                continue
            checks[item["id"]] = dict(e, revision_id=item["id"], recorded_at=item["at"],
                                      source_basis="archived_snapshot" if e.get("source_id") else "operator_document_reference")
        except (ValueError, KeyError, TypeError):
            discarded["invalid"] += 1
    superseded = set()
    for e in checks.values():
        previous = checks.get(e.get("supersedes"))
        if previous and _instant(previous["recorded_at"]) < _instant(e["recorded_at"]) and all(
            _key(previous.get(k, "")) == _key(e.get(k, "")) for k in (*scoped_keys, "route_id", "requirement", "site", "expert")):
            superseded.add(previous["revision_id"])
    retained = [e for k, e in checks.items() if k not in superseded]
    current = [e for e in retained if cutoff.date() <= dt.date.fromisoformat(e["expires"])]
    discarded["expired"] += len(retained) - len(current)
    validated_drafts = [validate_route_evidence(asset, d) for d in drafts]
    routes = []
    for rid, (label, keys, tags) in ROUTES.items():
        gates = []
        for k in keys:
            entries = [e for e in current if e["route_id"] == rid and e["requirement"] == k]
            values = {e["assessment"] for e in entries}
            if "adverse" in values:
                state = "conflict" if "supported" in values else "adverse"
            elif "uncertain" in values:
                state = "uncertain"
            elif "supported" in values:
                state = "attested"
            else:
                state = "missing"
            title, owner, action = REQUIREMENTS[k]
            gates.append(dict(id=k, label=title, owner=owner, action=action, state=state, evidence=entries))
        blockers = [g["id"] for g in gates if g["state"] in {"adverse", "conflict"}]
        missing = [g["id"] for g in gates if g["state"] != "attested"]
        # Qualification of different sites must never be assembled into one affirmative route.
        sites = {_key(e["site"]) for g in gates for e in g["evidence"] if e.get("site")}
        mixed_site = len(sites) > 1 and not scope["site"]
        state = "blocked" if blockers else "review_required" if gaps or missing or mixed_site else "documented_for_review"
        routes.append(dict(id=rid, label=label, state=state, requirements=gates, blockers=blockers, missing=missing,
                           mixed_site=mixed_site, declared_capabilities=[v for v in capabilities if v in tags],
                           relevant_capability_codes=list(tags)))
    example = dict(asset=aid, company=scope["company"], territory=scope["territory"], indication=scope["indication"],
                   route_id="license", requirement="rights", assessment="uncertain", source_ref="", source_hash="",
                   locator="", expert="", role="", effective_from=cutoff.date().isoformat(),
                   expires="", note="")
    return dict(scope=dict(scope, as_of=cutoff.isoformat()), routes=routes, missing=gaps, draft_count=len(validated_drafts),
                coverage={"basis": "dated_local_reviewer_attestations", "current": len(current), "excluded": dict(discarded),
                          "rights_clearance": "expert_decision_required", "cmc_clearance": "expert_decision_required"},
                evidence_template=example, capability_codes=sorted({v for _, _, tags in ROUTES.values() for v in tags}))


PUBMED = "PubMed"
PUBMED_API = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
PAPER_POLICY = {"scope": "bibliographic_metadata", "raw_xml_stored": False, "abstract_stored": False,
                "full_text_fetched": False, "full_text_reuse": "not_assessed",
                "policy_url": "https://pubmed.ncbi.nlm.nih.gov/disclaimer/"}
# Verified against PubMed's ClinicalTrials.gov databank accessions and DOI. FDA links apply to the
# identified fragment of the exact archived label, never to the label's other studies or populations.
PIVOTAL = {
    "capivasertib": dict(pmid="37256976", doi="10.1056/NEJMoa2214131", nct="NCT04305496",
                         label_sha="87072e909d4e8d7052032f3e27a01d0a7b248f4a0e6c8d12fc5a4b2947afd202",
                         label_url="https://www.accessdata.fda.gov/drugsatfda_docs/label/2023/218197s000lbl.pdf",
                         label_locator="§14, p. 15, CAPItello-291 (NCT04305496)"),
    "lecanemab": dict(pmid="36449413", doi="10.1056/NEJMoa2212948", nct="NCT03887455",
                      label_sha="d1908d5e122ba1289c70e2fbf9f4185b32d6a6447c92672101a59b4fd8f1e53b",
                      label_url="https://www.accessdata.fda.gov/drugsatfda_docs/label/2023/761269Orig1s001lbl.pdf",
                      label_locator="§14, p. 15, Study 2 (NCT03887455)"),
    "donanemab": dict(pmid="37459141", doi="10.1001/jama.2023.13239", nct="NCT04437511",
                      label_sha="54cd9855816af3052ed621d37ed476ce69474d3e811fc21a0202b9c2c1cb7fa2",
                      label_url="https://www.accessdata.fda.gov/drugsatfda_docs/label/2024/761248s000lbl.pdf",
                      label_locator="§14, p. 12, Study 1 (NCT04437511)"),
}


EARLY_CASES = {
    "nct05051579": dict(name="Orforglipron", code="LY3502970", modality="small_molecule",
                        nct="NCT05051579", pmid="37351564", doi="10.1056/NEJMoa2302392"),
    "nct04881760": dict(name="Retatrutide", code="LY3437943", modality="peptide",
                        nct="NCT04881760", pmid="37366315", doi="10.1056/NEJMoa2301972"),
    "nct03318523": dict(name="Cinpanemab", code="BIIB054", modality="antibody",
                        nct="NCT03318523", pmid="35921450", doi="10.1056/NEJMoa2203395"),
}
PAPERS = {**PIVOTAL, **EARLY_CASES}


def _xml_date(node):
    if node is None or not node.findtext("Year"):
        return None
    year = int(node.findtext("Year"))
    raw_month = node.findtext("Month")
    if not raw_month:
        return f"{year:04}"
    month = int(raw_month) if raw_month.isdigit() else list(calendar.month_abbr).index(raw_month[:3].title())
    day = node.findtext("Day")
    return dt.date(year, month, int(day)).isoformat() if day else f"{year:04}-{month:02}"


def project_publications(xml, assets):
    """Admit each requested PMID only after the provider confirms both trial accession and DOI."""
    import xml.etree.ElementTree as ET
    if not isinstance(xml, bytes) or len(xml)>1_500_000 or b"<!ENTITY" in xml.upper():
        raise ValueError("Недопустимый формат или размер ответа PubMed")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError("PubMed вернул некорректный XML") from exc
    if root.tag != "PubmedArticleSet":
        raise ValueError("Неожиданный тип документа PubMed")
    articles = {}
    for entry in root.findall("PubmedArticle"):
        pmid = entry.findtext("./MedlineCitation/PMID")
        if pmid in articles:
            raise ValueError("Повтор PMID в одной выдаче PubMed")
        articles[pmid] = entry
    projections, skipped = {}, {}
    for aid in assets:
        expected = PAPERS[aid]
        pmid, nct = expected["pmid"], expected["nct"]
        article = articles.get(pmid)
        if article is None:
            skipped[aid] = "pmid_absent"
            continue
        data = article.find("./MedlineCitation/Article")
        if data is None:
            skipped[aid] = "article_metadata_absent"
            continue
        doi = article.findtext('./PubmedData/ArticleIdList/ArticleId[@IdType="doi"]') or ""
        accessions = _strings(
            acc.text for dbank in data.findall("./DataBankList/DataBank")
            if _key(dbank.findtext("DataBankName", "")) == "clinicaltrials.gov"
            for acc in dbank.findall("./AccessionNumberList/AccessionNumber"))
        if doi.casefold() != expected["doi"].casefold() or nct not in accessions:
            skipped[aid] = "doi_or_trial_accession_mismatch"
            continue
        title_node = data.find("ArticleTitle")
        if title_node is None:
            skipped[aid] = "missing_title"
            continue
        entry = dict(
            schema="pubmed.bibliography.v1", asset=aid, pmid=pmid, doi=doi, nct=nct, trial_accessions=accessions,
            title="".join(title_node.itertext()).strip(), journal=data.findtext("Journal/ISOAbbreviation"),
            languages=_strings(v.text for v in data.findall("Language")),
            publication_types=_strings(v.text for v in data.findall("PublicationTypeList/PublicationType")),
            journal_issue_date=_xml_date(data.find("Journal/JournalIssue/PubDate")),
            electronic_date=_xml_date(data.find('ArticleDate[@DateType="Electronic"]')),
            indexed_date=_xml_date(article.find('./PubmedData/History/PubMedPubDate[@PubStatus="pubmed"]')),
            source_revised_date=_xml_date(article.find("./MedlineCitation/DateRevised")),
            notices=[dict(type=v.get("RefType"), pmid=v.findtext("PMID"))
                     for v in article.findall("./MedlineCitation/CommentsCorrectionsList/CommentsCorrections")
                     if v.get("RefType") in {"RetractionIn","RetractionOf","ErratumIn","ErratumFor",
                                              "ExpressionOfConcernIn","ExpressionOfConcernFor","UpdateIn"}],
            rights=PAPER_POLICY)
        if aid in EARLY_CASES:
            from clinical_papers import extract_projection
            entry["clinical_projection"] = extract_projection(aid,article)
        projections[aid] = entry
    return projections, skipped


def _fetch_pubmed(url, params):
    import httpx
    chunks, size = [], 0
    with httpx.stream("GET", url, params=params, timeout=httpx.Timeout(25, connect=8),
                      headers={"User-Agent":"PharmaRadar/2 public-bibliographic-metadata"}) as response:
        response.raise_for_status()
        for block in response.iter_bytes():
            size += len(block)
            if size > 1_500_000:
                raise ValueError("Ответ PubMed превысил лимит")
            chunks.append(block)
    return b"".join(chunks)



def _latest_observation(c, asset, source, url):
    has_visits = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_visit'").fetchone()
    version_time = ("max(o.captured,coalesce((SELECT max(v.at) FROM discovery_visit v WHERE v.observation_id=o.id),o.captured))"
                    if has_visits else "o.captured")
    sql = f"SELECT o.id FROM observation o WHERE o.asset=? AND o.source=? AND o.url=? ORDER BY {version_time} DESC,o.id DESC LIMIT 1"
    result = c.execute(sql,(asset,source,url)).fetchone()
    return result[0] if result else None


def capture_publications(params=None, *, fetch=None):
    """Refresh prespecified primary reports in a single public request; default to the three pivotal trials."""
    from store import db, dump, event, now, snapshot, uid
    params = {} if params is None else params
    if not isinstance(params, dict) or set(params)-{"assets"}:
        raise ValueError("Допустим только выбор активов из каталога публикаций")
    selected = params.get("assets",list(PIVOTAL))
    if not isinstance(selected,list) or not 1<=len(selected)<=len(PAPERS) or any(not isinstance(a,str) or a not in PAPERS for a in selected):
        raise ValueError("Укажите поддерживаемые идентификаторы публикаций")
    assets = sorted(set(selected))
    rid = uid()
    query = {"db":"pubmed","retmode":"xml","id":",".join(PAPERS[k]["pmid"] for k in assets),
             "tool":"pharma_radar_public_metadata"}
    with db(True) as c:
        local_assets = {}
        for a in assets:
            row = c.execute("SELECT asset FROM study WHERE nct=?", (PAPERS[a]["nct"],)).fetchone()
            local_assets[a] = row[0] if row else a
        if any(not c.execute("SELECT 1 FROM asset WHERE id=?", (a,)).fetchone() for a in local_assets.values()):
            raise ValueError("Не все выбранные досье существуют")
        c.execute("INSERT INTO run(id,kind,status,created,config,cap,requests) VALUES(?,?,?,?,?,?,?)",
                  (rid,"publication_metadata","running",now(),dump({"assets":assets,"query":query}),1,1))
        event(c,rid,"started","PubMed: проверка DOI и номера исследования для выбранных публикаций")
    rows, skipped, state, error, response_hash = [], {}, "complete", None, None
    try:
        xml = (fetch or _fetch_pubmed)(PUBMED_API, query)
        response_hash = hashlib.sha256(xml).hexdigest()
        projections, skipped = project_publications(xml,assets)
        with db(True) as c:
            for aid, p in projections.items():
                url = "https://pubmed.ncbi.nlm.nih.gov/" + p["pmid"] + "/"
                locator = f"PMID {p['pmid']}; DOI {p['doi']}; ClinicalTrials.gov accession {p['nct']}"
                local_aid = local_assets[aid]
                prior = _latest_observation(c,local_aid,PUBMED,url)
                oid, changed = snapshot(c,local_aid,PUBMED,url,dump(p).encode(),"application/json",
                                        {"label":p["title"],"locator":locator,"nct":p["nct"],"scope":"bibliographic_metadata"})
                if prior and not changed and prior != oid:
                    record_reobservation(c,oid)
                if aid in EARLY_CASES and local_aid == aid:
                    _name_confirmed_dossier(c, aid, p)
                rows.append(dict(asset=local_aid,id="PMID"+p["pmid"],observation_id=oid,created=changed,doi=p["doi"],nct=p["nct"]))
        if skipped:
            state = "partial" if rows else "failed"
    except Exception as exc:
        rows, state, error = [], "failed", f"{type(exc).__name__}: {str(exc)[:280]}"
    result = dict(id=rid,state=state,source=PUBMED,url=PUBMED_API,query=query,found=len(rows),observations=rows,
                  snapshots=sum(r["created"] for r in rows),skipped=skipped,error=error,requests=1,
                  transport_sha256=response_hash,projection="pubmed.bibliography.v1",rights=PAPER_POLICY)
    with db(True) as c:
        c.execute("UPDATE run SET status=?,finished=?,result=? WHERE id=?", (state,now(),dump(result),rid))
        event(c,rid,state,f"Привязано публикаций: {len(rows)} из {len(assets)}")
    return result


def _publication_record(record, raw):
    p = json.loads(raw)
    expected = PAPERS.get(p.get("asset"))
    if not expected or p.get("schema")!="pubmed.bibliography.v1" or not all(
        _key(p.get(k,""))==_key(expected[k]) for k in ("pmid","doi","nct")) or (
        record["url"]!="https://pubmed.ncbi.nlm.nih.gov/"+expected["pmid"]+"/") or p["nct"] not in p["trial_accessions"]:
        raise ValueError("Отсутствует проверяемая связь PMID, DOI и реестрового номера")
    dates = {k:p.get(k) for k in ("journal_issue_date","electronic_date","indexed_date")}
    publication_date = p.get("electronic_date") or p.get("journal_issue_date")
    events = ["primary_publication_metadata"]
    if any(n["type"]=="RetractionIn" for n in p["notices"]):
        events.append("retraction_notice_indexed")
    if any(n["type"]=="ExpressionOfConcernIn" for n in p["notices"]):
        events.append("expression_of_concern_indexed")
    if any(n["type"]=="ErratumIn" for n in p["notices"]):
        events.append("erratum_indexed")
    record.update(id="PMID"+p["pmid"],title=p["title"],phases=[],status=None,site_countries=[],jurisdiction=None,
                  geo_role="bibliographic_index",conditions=[],areas=[],modalities=[],interventions=[],sponsor=None,
                  adverse_state="not_applicable",events=events,event_date=publication_date,public_available_at=None,
                  source_updated_at=p.get("source_revised_date"),dates=dates,publication=p,language=p["languages"],rights=p["rights"],
                  family_id=p["nct"],family_role="primary_publication_metadata",family_locator=record["locator"],
                  identity_class="primary_trial_publication",novelty_class="document_observed",
                  identity={"classification":"primary_trial_publication","global_novelty":"unknown","pmid":p["pmid"],"doi":p["doi"]},
                  missing=["public_availability_of_metadata_version","clinical_outcomes_not_extracted"])
    scoped = p.get("clinical_projection") or {}
    record["clinical_extraction"] = {"status": scoped.get("status", "not_extracted"),
                                     "scope": "selected_primary_abstract_fields",
                                     "full_text_reviewed": False}
    if scoped.get("status") == "verified":
        record["missing"] = ["public_availability_of_metadata_version", "full_text_review"]
    record["event_details"] = [dict(type=code,event_date=publication_date if code==events[0] else None,
                                    public_by=None,captured=record["captured"],field=record["locator"],
                                    date_basis="indexed_publication_date" if code==events[0] else "notice_date_unknown")
                               for code in events]
    return record


def _family_annotation(record):
    if record["source"] == CTG:
        record.update(family_id=record["id"],family_role="registry_record",family_locator=record["locator"])
    elif record["source"]=="FDA":
        paper = PIVOTAL.get(record["asset"],{})
        if paper.get("label_sha")==record["hash"] and paper.get("label_url")==record["url"]:
            record.update(family_id=paper["nct"],family_role="regulatory_summary_fragment",
                          family_locator=paper["label_locator"],language=["eng"])
    record.setdefault("family_id",None)
    record.setdefault("family_role",None)
    record.setdefault("family_locator",None)
    record.setdefault("language",[])
    record.setdefault("rights",{"scope":"existing_local_source_snapshot","full_text_reuse":"not_assessed"})


def evidence_families(c, params=None):
    params = {} if params is None else params
    if not isinstance(params,dict) or set(params)-{"asset","as_of","family_id"}:
        raise ValueError("Неизвестный параметр семейств")
    cutoff = _cutoff(params.get("as_of"))
    records, excluded = _records(c,cutoff)
    groups = {}
    for r in records:
        fid = r["family_id"]
        if not fid or (params.get("asset") and r["asset"]!=params["asset"]) or (params.get("family_id") and fid!=params["family_id"]):
            continue
        family = groups.setdefault(fid,dict(id=fid,asset=r["asset"],independent_studies=1,records=[]))
        entry = {k:r[k] for k in ("id","source","url","hash","captured","language","rights")}
        entry.update(role=r["family_role"],locator=r["family_locator"])
        family["records"].append(entry)
    for f in groups.values():
        f["document_count"] = len(f["records"])
        f["records"].sort(key=lambda row:(row["role"],row["id"]))
    return dict(as_of=cutoff.isoformat(),families=sorted(groups.values(),key=lambda f:(-f["document_count"],f["id"])),
                registry_trial_ids=len(groups),
                independent_studies=len(groups) if set(groups)<={p["nct"] for p in PAPERS.values()} else None,
                exclusions=excluded,
                scope="Одна семья на NCT. Ссылка раздела инструкции ограничена указанным исследованием; объединение численных результатов требует отдельной проверки.")

# These public agency fragments supply historical dates, not current local commercial permissions.
NATIONAL_DOCS = {
    "US": dict(source="FDA", asset="capivasertib", name="Truqap", jurisdiction="US",
               url="https://www.accessdata.fda.gov/drugsatfda_docs/nda/2023/218197Orig1s000Approv.pdf",
               sha="f4f80e670e3a15bd2cf73d7f0854115134094851f9c7fb9f7813a2dad40223cd",
               action="marketing_authorization", action_date="2023-11-16", publication_date=None,
               product_id="NDA 218197 Orig1 s000", language="eng",
               locator="FDA CDER, NDA 218197, p. 1, Approval Date",
               indication="Капивасертиб с фулвестрантом в указанной биомаркерной подгруппе рака молочной железы.",
               policy_url="https://www.fda.gov/about-fda/about-website/website-policies"),
    "JP": dict(source="MHLW", asset="lecanemab", name="レケンビ", jurisdiction="JP",
               url="https://www.mhlw.go.jp/content/12404000/001153595.pdf",
               sha="3bcf6be7bf0806cc113d06df0503962a6178a2b251334439294c1aa40523652b",
               action="marketing_authorization", action_date="2023-09-25", publication_date=None,
               product_id="レケンビ点滴静注200 mg / 500 mg", language="jpn",
               locator="MHLW, 中医協 総－3, p. 3, 医薬品の概要 / 承認日",
               indication="Леканемаб при обусловленных болезнью Альцгеймера умеренных когнитивных нарушениях (MCI) и лёгкой деменции.",
               policy_url="https://www.mhlw.go.jp/chosakuken/index.html"),
}
CDE_FORMULATION = {
    "source":"CDE/NMPA", "jurisdiction":"CN", "name":"Perampanel oral suspension",
    "url":"https://www.cde.org.cn/main/news/viewInfoCommon/3277365a6e943890d91fa3238290cbd3",
    "action":"formulation_approval", "action_date":"2023-05-12", "publication_date":"2023-06-30",
    "locator":"CDE, 国家药品监督管理局批准吡仑帕奈口服混悬液上市, абзац 1",
    "language":"zho", "mode":"reference_only", "included_in_ledger":False,
    "checked_at":"2026-12-03T23:10:45+00:00",
    "reason":"Национальная публикация указывает дату и существовавшую таблетированную форму. Прямой источник не вернул верифицируемую карточку при проверке.",
}


def _regulatory_action_record(record, sparse):
    expected = NATIONAL_DOCS.get(sparse.get("jurisdiction"))
    if not expected or sparse.get("schema")!="regulator.action.v1" or any(
        sparse.get(k)!=v for k,v in expected.items()) or any(record[k]!=expected[k] for k in ("source","asset","url")):
        raise ValueError("Несовместимая версия регуляторного источника")
    event = expected["action"]
    record.update(title=expected["name"]+" · "+expected["action_date"], jurisdiction=expected["jurisdiction"],
                  geo_role="regulator",conditions=[expected["indication"]],events=[event],event_date=expected["action_date"],
                  public_available_at=expected["publication_date"],source_updated_at=expected["publication_date"],
                  action=expected,language=[expected["language"]],missing=[] if expected["publication_date"] else ["public_available_at"],
                  rights={"scope":"attributed_factual_projection","policy_url":expected["policy_url"],"raw_document_stored":False})
    record["event_details"] = [dict(type=event,event_date=expected["action_date"],public_by=expected["publication_date"],
                                    captured=record["captured"],field=expected["locator"],date_basis="explicit_approval_date")]


def _fetch_document(url):
    import httpx
    chunks, total = [], 0
    with httpx.stream("GET",url,timeout=httpx.Timeout(25,connect=8),
                      headers={"User-Agent":"PharmaRadar/2 public-regulatory-metadata"}) as response:
        response.raise_for_status()
        for block in response.iter_bytes():
            total+=len(block)
            if total>4_000_000:raise ValueError("Превышен размер разрешённого документа")
            chunks.append(block)
    return b"".join(chunks)


def national_approvals(c, params=None):
    """Show direct decision dates, dated reports, and unarchived reference-only records separately."""
    params = {} if params is None else params
    if not isinstance(params,dict) or set(params)-{"as_of","jurisdiction","asset"}:
        raise ValueError("Неизвестный параметр национальной выборки")
    cutoff = _cutoff(params.get("as_of"))
    records, exclusions = _records(c,cutoff)
    records = [r for r in records if r["geo_role"]=="regulator" and
               any(e in r["events"] for e in ("marketing_authorization","approval_reported")) and
               all(not params.get(k) or params[k]==r[k] for k in ("asset","jurisdiction"))]
    return dict(as_of=cutoff.isoformat(), records=records, total=len(records), exclusions=exclusions,
                references=([CDE_FORMULATION] if not params.get("asset") and params.get("jurisdiction") in (None,"","CN")
                            and cutoff>=_instant(CDE_FORMULATION["checked_at"]) else []),
                coverage="selected_authority_fragments",denominator=None)


def capture_regulatory(params=None, *, fetch=None):
    """Two whitelisted document fetches maximum. Chinese national evidence uses the existing archive."""
    from store import db, dump, event, now, snapshot, uid
    params = {} if params is None else params
    if not isinstance(params,dict) or set(params)-{"jurisdictions"}:
        raise ValueError("Неизвестный параметр")
    regions = params.get("jurisdictions",["US","JP","CN"])
    if not isinstance(regions,list) or not 1<=len(regions)<=3 or any(r not in ("US","JP","CN") for r in regions):
        raise ValueError("Ожидаются юрисдикции US, JP или CN")
    regions = list(dict.fromkeys(regions))
    rid, acquired, failures = uid(), [], {}
    network_regions = [r for r in regions if r in NATIONAL_DOCS]
    with db(True) as c:
        c.execute("INSERT INTO run(id,kind,status,created,config,cap) VALUES(?,?,?,?,?,?)",
                  (rid,"regulatory_metadata","running",now(),dump({"jurisdictions":regions}),len(network_regions)))
        event(c,rid,"started","Датированные решения национальных ведомств")
    requests = 0
    for region in network_regions:
        try:
            expected=NATIONAL_DOCS[region]
            with db(True) as c:
                c.execute("UPDATE run SET requests=requests+1 WHERE id=?", (rid,))
            requests+=1
            body=(fetch or _fetch_document)(expected["url"])
            if not body.startswith(b"%PDF-") or hashlib.sha256(body).hexdigest()!=expected["sha"]:
                raise ValueError("Хеш изменённого документа требует повторной предметной разметки")
            projection=dict(expected,schema="regulator.action.v1")
            with db(True) as c:
                oid, created=snapshot(c, expected["asset"], expected["source"], expected["url"], dump(projection).encode(),
                                      "application/vnd.pharmaradar.action+json",dict(label=expected["name"],
                                      locator=expected["locator"], scope="attributed_factual_projection"))
            acquired.append(dict(jurisdiction=region,source=expected["source"],asset=expected["asset"],observation_id=oid,
                                 mode="fetched_verified_projection",created=created,action_date=expected["action_date"]))
        except Exception as exc:
            failures[region]=f"{type(exc).__name__}: {str(exc)[:240]}"
    if "CN" in regions:
        with db() as c:
            cn=national_approvals(c,dict(jurisdiction="CN"))["records"]
        if cn:
            acquired.extend(dict(jurisdiction="CN",source=r["source"],asset=r["asset"],mode="existing_local_capture",
                                 observation_id=r["observation_id"],action_date=r["event_date"],
                                 publication_date=r["public_available_at"],created=False) for r in cn)
        else:
            failures["CN"]="Нет сохранённого подтверждения национального ведомства"
    state="partial" if failures and acquired else "failed" if failures else "complete"
    result=dict(id=rid,state=state,observations=acquired,failures=failures,requests=requests,
                snapshots=sum(r["created"] for r in acquired),denominator=None)
    with db(True) as c:
        c.execute("UPDATE run SET finished=?,status=?,result=? WHERE id=?",(now(),state,dump(result),rid))
        event(c,rid,state,f"Национальных свидетельств: {len(acquired)}")
    return result


# A prospectively opened pilot query is different from this deliberately selected historical case panel.
# The two extra protocol records show a name-blind signal and a combination without confirmed new moiety.
CASE_SIGNAL_IDS = {"NCT07379424", "NCT07379125"}


def capture_case_series(params=None, *, study_fetch=None, paper_fetch=None):
    from research import ingest
    from store import db, dump, event, now, uid
    if params not in (None,{}):raise ValueError("Исторический набор указан явно и не принимает свободный запрос")
    ncts = {r["nct"] for r in EARLY_CASES.values()} | CASE_SIGNAL_IDS
    query={"filter.ids":",".join(sorted(ncts)),"pageSize":len(ncts),"fields":FIELDS}
    rid, ids = uid(), []
    with db(True) as c:
        c.execute("INSERT INTO run(id,kind,status,created,config,cap,requests) VALUES(?,?,?,?,?,?,?)",
                  (rid,"retrospective_case_panel","running",now(),dump(query),1,1))
        event(c,rid,"started","Ретроспективная проверочная панель фаз I–II")
    try:
        if study_fetch is None:
            import httpx
            response=httpx.get(CTG_URL,params=query,timeout=httpx.Timeout(25,connect=8))
            response.raise_for_status()
            payload=response.json()
        else:
            payload=study_fetch(CTG_URL,query)
        rows=payload["studies"]
        if not isinstance(rows,list) or len(rows)>len(ncts):
            raise ValueError("Неверное число записей")
        with db(True) as c:
            for study in rows:
                nct=study["protocolSection"]["identificationModule"]["nctId"]
                if nct not in ncts or nct in ids:raise ValueError("Непредусмотренный или повторный NCT")
                nct,aid,oid,changed,version=ingest(c,study)
                c.execute("INSERT INTO members VALUES(?,?,?,?)",(rid,nct,aid,oid))
                ids.append(nct)
            if set(ids)!=ncts:raise ValueError("Отсутствуют записи запрошенной панели")
        state,error="complete",None
    except Exception as exc:
        ids,state,error=[],"failed",f"{type(exc).__name__}: {str(exc)[:240]}"
    registry=dict(id=rid,state=state,found=len(ids),record_ids=ids,requests=1,query=query,error=error)
    with db(True) as c:
        c.execute("UPDATE run SET finished=?,status=?,result=? WHERE id=?",(now(),state,dump(registry),rid))
        event(c,rid,state,f"Карточек панели: {len(ids)}")
    papers = capture_publications({"assets":list(EARLY_CASES)},fetch=paper_fetch) if state=="complete" else None
    return dict(registry=registry,publications=papers,state=papers["state"] if papers else state,
                requests=1+(papers["requests"] if papers else 0),scope="prespecified_historical_examples")


def decision_issue(c, params):
    """Rank supported events for review, retaining negative cases, excluded records and exact evidence."""
    issue = radar_issue(c, params)
    records, _ = _records(c,_instant(issue["after"]))
    catalog = {r["id"]:r for r in records}
    affected = issue["added"]+issue["changed"]
    families_touched={r["family_id"] for r in affected if r["family_id"]}
    candidates, rejected, seen_documents=[],[],set()
    for family in sorted(families_touched):
        trial=catalog.get(family)
        if not trial:
            continue
        seen_documents.update(r["id"] for r in affected if r["family_id"]==family)
        if not set(trial["phases"]) & {"EARLY_PHASE1","PHASE1","PHASE2"}:
            rejected.append(dict(id=family,reason="outside_early_phase_scope",url=trial["url"]))
            continue
        items=[x for x in trial["interventions"] if x.get("type") in {"DRUG","BIOLOGICAL","COMBINATION_PRODUCT"}
               and _key(x["name"]) not in {"placebo","плацебо"}]
        if len(items)!=1 or items[0]["type"]=="COMBINATION_PRODUCT":
            rejected.append(dict(id=family,reason="component_identity_unresolved",url=trial["url"]))
            continue
        case=EARLY_CASES.get(family.lower())
        paper=catalog.get("PMID"+case["pmid"]) if case else None
        matched=bool(case and paper and paper["family_id"]==family and _key(items[0]["name"])==_key(case["code"]))
        negative=trial["status"] in {"TERMINATED","WITHDRAWN","SUSPENDED"}
        provenance=[trial["provenance"]]
        if matched:provenance.append(paper["provenance"])
        reason=("В реестре зафиксировано прекращение или приостановка. Причина приведена в карточке исследования."
                if negative else "Зафиксирован протокол ранней фазы; зарегистрированный статус относится к исследованию.")
        if matched:reason+=" Первичная публикация связана точными PMID, DOI и номером NCT."
        candidates.append(dict(id=family,asset=trial["asset"],name=case["name"] if matched else items[0]["name"],
                               classification="early_registry_and_primary_report" if matched else "early_registry_signal",
                               priority=(0 if negative else 1) if matched else 3,disposition="reassess" if negative else "review",
                               modality=case["modality"] if matched else items[0]["type"],phase=trial["phases"],status=trial["status"],
                               site_countries=trial["site_countries"],jurisdiction=None,negative=negative,why_stopped=trial["why_stopped"],
                               reason=reason,conditions=trial["conditions"],evidence=provenance,clinical_effect="not_adjudicated",
                               world_novelty="unknown",phase_as_of_source=trial["source_updated_at"]))
    for r in affected:
        if r["id"] in seen_documents:continue
        if any(e in r["events"] for e in ("marketing_authorization","approval_reported")):
            candidates.append(dict(id=r["id"],asset=r["asset"],name=r["asset"],classification="national_authority_action",
                                   priority=2,disposition="review",modality=None,phase=[],status=None,negative=False,
                                   site_countries=[],jurisdiction=r["jurisdiction"],conditions=r["conditions"],evidence=[r["provenance"]],
                                   reason="Национальное ведомство документировало решение для указанной юрисдикции.",
                                   event_date=r["event_date"],reported_by=r["public_available_at"],
                                   clinical_effect="not_adjudicated",world_novelty="unknown"))
        else:rejected.append(dict(id=r["id"],reason="document_without_eligible_new_action",url=r["url"]))
    selected, selected_assets=[],set()
    for r in sorted(candidates,key=lambda x:(x["priority"],x["id"])):
        if r["asset"] in selected_assets or len(selected)==5:
            rejected.append(dict(id=r["id"],reason="same_dossier_already_selected" if r["asset"] in selected_assets
                                 else "issue_display_limit",url=r["evidence"][0]["url"]))
        else:
            selected.append(r)
            selected_assets.add(r["asset"])
    return dict(before=issue["before"],after=issue["after"],selected=selected,rejected=rejected,coverage=issue["coverage"],
                technical=issue["summary"]["technical"],summary=dict(before=issue["summary"]["before"],
                after=issue["summary"]["after"],selected=len(selected),rejected=len(rejected)),company_scope="Изварино Фарма",
                eligible_scope="Все терапевтические области; ограничения компании проверяются на уровне маршрута.",
                selection_basis="Отрицательные и подтверждённые ранние сигналы, национальные решения, затем ранние записи реестра. Один актив на выпуск.",
                study_limit="Результативность и переносимость требуют оценки конкретных исходов и популяции.")


def _name_confirmed_dossier(c, aid, paper):
    """Enrich only the original registry-derived dossier after its code and primary citation agree."""
    case = EARLY_CASES[aid]
    row = c.execute("""SELECT a.name,a.payload,s.body,t.name FROM asset a JOIN study t ON t.asset=a.id
                       JOIN observation o ON t.snapshot_id=o.id JOIN snapshot s ON o.hash=s.hash
                       WHERE a.id=? AND t.nct=?""", (aid,case["nct"])).fetchone()
    if not row or row[0] not in {row[3],case["name"]}:
        return
    protocol = json.loads(row[2])["protocolSection"]
    items = protocol.get("armsInterventionsModule",{}).get("interventions",[])
    if not any(_key(x.get("name",""))==_key(case["code"]) for x in items):
        return
    payload=json.loads(row[1])
    payload.update(modality=case["modality"],area="Неврология" if aid=="nct03318523" else "Метаболические заболевания",
                   identity_scope={"nct":case["nct"],"code":case["code"],"pmid":paper["pmid"],"doi":paper["doi"],
                                   "relation":"trial_intervention_primary_report","world_novelty":"unknown"})
    data=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    if row[0]!=case["name"] or data!=row[1]:
        c.execute("UPDATE asset SET name=?,payload=?,revision=revision+1 WHERE id=?",(case["name"],data,aid))
