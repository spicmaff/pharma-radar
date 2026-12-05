"""Local commercial evidence contracts. No network, database, or automatic approval.

Imported amounts remain exact decimal strings; course outputs use exact rational
strings for nonterminating quotients. Importing an operator's source projection
verifies structure and optional source bytes, not the truth or legal applicability
of the source. Price ceilings and procurement stages retain their own semantics.
"""
from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import hashlib
import io
import json
import re
import unicodedata
from urllib.parse import urlsplit

SCHEMA = "commercial-observations/1"
COURSE_SCHEMA = "commercial-course/1"
PRICE_KINDS = frozenset({
    "zhnvlp_ceiling", "tender_ceiling", "contract_award",
    "manufacturer_gross", "manufacturer_net",
})
KINDS = PRICE_KINDS | {
    "registry_authorization", "epidemiology", "patent", "site_license",
}
IDENTITY = ("product", "form", "strength", "pack", "cohort", "territory")
REQUIRED = {
    "record_id", "kind", *IDENTITY, "fact_date", "available_by",
    "source_ref", "source_sha256", "locator", "unit",
}
OPTIONAL = {
    "value", "low", "high", "currency", "quantity", "quantity_unit",
    "period_start", "period_end", "population_basis", "vat_basis",
    "vat_rate", "status", "notes",
}
FIELDS = REQUIRED | OPTIONAL
PRICE_UNITS = {
    "RUB/pack", "RUB/tablet", "RUB/vial", "RUB/mg",
    "RUB/course", "RUB/episode", "RUB/lot",
}
EPIDEMIOLOGY_UNITS = {
    "persons", "cases", "thousand_persons", "thousand_cases",
    "persons_per_100000", "cases_per_100000", "fraction", "percent",
}
POPULATION_BASES = {
    "incidence", "prevalence", "registered_cases", "treated_patients",
    "eligible_population", "other", "unknown",
}
STAGE_MEANING = {
    "registry_authorization": "Regulatory record; indication, route and current scope require review.",
    "zhnvlp_ceiling": "Registered ceiling; neither a transaction nor manufacturer net revenue.",
    "tender_ceiling": "Procurement ceiling; neither an award, delivery nor payment.",
    "contract_award": "Awarded contractual price or amount; delivery, payment and manufacturer net are separate.",
    "manufacturer_gross": "Declared manufacturer's gross price; taxes, discounts and rebates may be unknown.",
    "manufacturer_net": "Declared manufacturer's net price; source and scope still require review.",
    "epidemiology": "Population observation in its stated count/rate and period; not product demand.",
    "patent": "Patent observation; neither freedom to operate nor a licence grant.",
    "site_license": "Site authorisation observation; not product technology, spare capacity or transfer readiness.",
}


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _label(value, name, optional=False, limit=1000):
    if optional and value in (None, ""):
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name}: required nonempty text")
    if any(ord(c) < 32 for c in value):
        raise ValueError(f"{name}: control characters are not permitted")
    return unicodedata.normalize("NFC", " ".join(value.split()))


def _day(value, name, optional=False):
    if optional and value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name}: ISO YYYY-MM-DD required")
    try:
        result = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{name}: ISO YYYY-MM-DD required") from exc
    if result.isoformat() != value:
        raise ValueError(f"{name}: canonical ISO date required")
    return value


def _decimal(value, name, optional=False, maximum=Decimal("1e18")):
    if optional and value in (None, ""):
        return None
    if type(value) not in (int, float, str, Decimal) or isinstance(value, bool):
        raise ValueError(f"{name}: nonnegative finite decimal required")
    raw = str(value).strip().replace("\u00a0", "").replace("\u202f", "").replace(" ", "")
    if len(raw) > 80 or ("," in raw and "." in raw):
        raise ValueError(f"{name}: ambiguous decimal representation")
    raw = raw.replace(",", ".")
    try:
        result = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"{name}: invalid decimal") from exc
    if (not result.is_finite() or result < 0 or result > maximum
            or len(result.as_tuple().digits) > 40 or result.as_tuple().exponent < -12):
        raise ValueError(f"{name}: number outside supported bounds")
    return result


def _text_number(value):
    if value is None:
        return None
    if isinstance(value, Fraction):
        from price_bridge import scalar
        return scalar(value)
    result = format(value, "f")
    if "." in result:
        result = result.rstrip("0").rstrip(".")
    return result if result not in ("-0", "") else "0"


def _fraction(value, name, optional=False):
    return _decimal(value, name, optional=optional, maximum=Decimal(1))


def _reference(value):
    result = _label(value, "source_ref", limit=2000)
    parsed = urlsplit(result)
    if (parsed.scheme != "https" or not parsed.hostname
            or parsed.username is not None or parsed.password is not None):
        raise ValueError("source_ref: HTTPS reference without credentials required; it is never fetched")
    return result


def normalize_observation(raw):
    """Validate a typed projection; unknown scope fields must be explicit null.

    record_id identifies the exact external observation/revision. Revisions must
    have distinct IDs or will be held as conflicts. Dates describe the fact and
    first known availability separately; neither is inferred from retrieval time.
    """
    if not isinstance(raw, dict) or set(raw) - FIELDS or REQUIRED - set(raw):
        raise ValueError("observation: unknown fields or missing required fields")
    kind = raw["kind"]
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError("kind: unsupported observation type")
    row = {k: _label(raw[k], k, optional=k != "territory") for k in IDENTITY}
    row.update(
        record_id=_label(raw["record_id"], "record_id", limit=240),
        kind=kind,
        fact_date=_day(raw["fact_date"], "fact_date"),
        available_by=_day(raw["available_by"], "available_by"),
        source_ref=_reference(raw["source_ref"]),
        locator=_label(raw["locator"], "locator", limit=2000),
        unit=_label(raw["unit"], "unit", limit=80),
    )
    digest = raw["source_sha256"]
    if not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
        raise ValueError("source_sha256: original source SHA-256 required")
    row["source_sha256"] = digest.lower()
    value = _decimal(raw.get("value"), "value", optional=True)
    low = _decimal(raw.get("low"), "low", optional=True)
    high = _decimal(raw.get("high"), "high", optional=True)
    if value is not None and (low is not None or high is not None):
        raise ValueError("supply a value or bounds, not both")
    if (low is None) != (high is None) or (low is not None and low > high):
        raise ValueError("both ordered bounds are required")
    row.update(value=_text_number(value), low=_text_number(low), high=_text_number(high))
    currency = _label(raw.get("currency"), "currency", optional=True, limit=3)
    if kind in PRICE_KINDS:
        if row["unit"] not in PRICE_UNITS or currency != "RUB":
            raise ValueError("Russian price observation requires explicit RUB and supported price unit")
    elif kind == "epidemiology":
        if row["unit"] not in EPIDEMIOLOGY_UNITS or currency is not None:
            raise ValueError("epidemiology requires a count/rate unit and no currency")
        bound = Decimal(1) if row["unit"] == "fraction" else Decimal(100) if row["unit"] == "percent" else None
        if bound is not None and any(v is not None and v > bound for v in (value, low, high)):
            raise ValueError("epidemiology proportion exceeds its unit range")
    else:
        expected = {"patent": "patent", "site_license": "site_license",
                    "registry_authorization": "registration"}[kind]
        if row["unit"] != expected or currency is not None or any(v is not None for v in (value, low, high)):
            raise ValueError("registry, patent and site observations use status, not numerical prices")
    row["currency"] = currency
    quantity = _decimal(raw.get("quantity"), "quantity", optional=True)
    quantity_unit = _label(raw.get("quantity_unit"), "quantity_unit", optional=True, limit=40)
    if (quantity is None) != (quantity_unit is None):
        raise ValueError("quantity and quantity_unit must be supplied together")
    if quantity_unit is not None and quantity_unit not in {"pack", "tablet", "vial", "mg", "course", "episode", "lot"}:
        raise ValueError("quantity_unit: unsupported physical unit")
    if quantity is not None and kind not in PRICE_KINDS:
        raise ValueError("only procurement/price records have physical purchase quantities")
    row.update(quantity=_text_number(quantity), quantity_unit=quantity_unit)
    start, end = (_day(raw.get(k), k, optional=True) for k in ("period_start", "period_end"))
    if (start is None) != (end is None) or (start is not None and start > end):
        raise ValueError("both ordered period dates are required")
    row.update(period_start=start, period_end=end)
    population_basis = raw.get("population_basis") or "unknown"
    if not isinstance(population_basis, str) or population_basis not in POPULATION_BASES:
        raise ValueError("population_basis: unsupported count interpretation")
    if kind != "epidemiology" and population_basis != "unknown":
        raise ValueError("population_basis applies only to epidemiology")
    row["population_basis"] = population_basis
    vat_basis = raw.get("vat_basis") or "unknown"
    if not isinstance(vat_basis, str) or vat_basis not in {"inclusive", "exclusive", "unknown"}:
        raise ValueError("vat_basis: inclusive, exclusive or unknown required")
    vat_rate = _fraction(raw.get("vat_rate"), "vat_rate", optional=True)
    if (vat_rate is not None and vat_basis == "unknown") or (kind not in PRICE_KINDS and (vat_basis != "unknown" or vat_rate is not None)):
        raise ValueError("VAT basis and observation type disagree")
    row.update(vat_basis=vat_basis, vat_rate=_text_number(vat_rate),
               status=_label(raw.get("status"), "status", optional=True),
               notes=_label(raw.get("notes"), "notes", optional=True, limit=4000))
    return row


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON duplicate object key")
        result[key] = value
    return result


def _parse(payload, format):
    if not isinstance(format, str) or format not in {"json", "csv"}:
        raise ValueError("format: json or csv required")
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8-sig")
    if isinstance(payload, str):
        if len(payload.encode("utf-8")) > 5_000_000:
            raise ValueError("input exceeds 5 MB")
        if format == "json":
            payload = json.loads(payload, object_pairs_hook=_json_object,
                                 parse_constant=lambda value: (_ for _ in ()).throw(ValueError("nonfinite JSON value")))
        else:
            header = payload.lstrip("\ufeff").splitlines()[0] if payload.strip() else ""
            delimiter = ";" if ";" in header else "\t" if "\t" in header else ","
            reader = csv.DictReader(io.StringIO(payload.lstrip("\ufeff")), delimiter=delimiter, strict=True)
            if (not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames))
                    or set(reader.fieldnames) - FIELDS or REQUIRED - set(reader.fieldnames)):
                raise ValueError("CSV header: duplicate, unknown or missing fields")
            rows = []
            for row in reader:
                if None in row or any(v is None for v in row.values()):
                    raise ValueError("CSV row width differs from header")
                rows.append({k: None if v.strip() == "" else v for k, v in row.items()})
                if len(rows) > 10000:
                    raise ValueError("at most 10000 observations")
            payload = rows
    elif format == "csv":
        raise ValueError("CSV input must be text or bytes")
    if not isinstance(payload, list) or len(payload) > 10000:
        raise ValueError("JSON input must be a list of at most 10000 observations")
    return payload


def import_observations(payload, format="json", as_of=None, source_bytes=None):
    """Import an authorised local export or projection without any external I/O.

    Conflicting versions are held out, not averaged or resolved by row order.
    If source_bytes is supplied, all rows must refer to those exact bytes.
    A verified hash checks provenance only; forecast/commercial approval is false.
    """
    cutoff = _day(as_of, "as_of", optional=True)
    if source_bytes is not None and not isinstance(source_bytes, bytes):
        raise ValueError("source_bytes: bytes of the original source required")
    original_hash = _sha(source_bytes) if source_bytes is not None else None
    accepted, excluded = [], []
    for raw in _parse(payload, format):
        row = normalize_observation(raw)
        if original_hash is not None and row["source_sha256"] != original_hash:
            raise ValueError("source_sha256 does not match supplied original source bytes")
        reasons = []
        if cutoff and row["available_by"] > cutoff:
            reasons.append("available_after_cutoff")
        if cutoff and row["fact_date"] > cutoff:
            reasons.append("fact_after_cutoff")
        row["observation_sha256"] = _sha(_dump(row).encode("utf-8"))
        if reasons:
            excluded.append(dict(row, exclusion_reasons=reasons))
        else:
            accepted.append(row)
    by_id, by_locator = {}, {}
    for row in accepted:
        by_id.setdefault(row["record_id"], []).append(row)
        key = (row["kind"], row["source_sha256"], row["locator"],
               *(row[k] for k in IDENTITY))
        by_locator.setdefault(key, []).append(row)
    blocked, conflicts = set(), []
    for reason, groups in (("record_id_conflict", by_id), ("source_locator_conflict", by_locator)):
        for rows in groups.values():
            # A second ID for the same source observation is a duplicate, not a second event.
            versions = {_dump({k: v for k, v in row.items() if k not in {"record_id", "observation_sha256"}}) for row in rows}
            if len(versions) > 1:
                hashes = sorted({row["observation_sha256"] for row in rows})
                blocked.update(hashes)
                conflicts.append(dict(reason=reason, record_ids=sorted({r["record_id"] for r in rows}),
                                      observation_sha256=hashes))
    unique, duplicates = {}, []
    for row in sorted(accepted, key=lambda r: (r["record_id"], r["observation_sha256"])):
        if row["observation_sha256"] in blocked:
            excluded.append(dict(row, exclusion_reasons=["conflicting_observation"]))
            continue
        key = _dump({k: v for k, v in row.items() if k not in {"record_id", "observation_sha256"}})
        if key in unique:
            duplicates.append(dict(record_id=row["record_id"], retained_id=unique[key]["record_id"],
                                   observation_sha256=row["observation_sha256"]))
            continue
        required_scope = ("territory", "cohort", "period_start", "period_end") if row["kind"] == "epidemiology" else IDENTITY
        missing = [k for k in required_scope if row.get(k) is None]
        if row["kind"] == "epidemiology" and row["population_basis"] == "unknown":
            missing.append("population_basis")
        unique[key] = dict(row, scope_missing=missing,
                           source_integrity="verified_bytes" if original_hash else "declared_hash_only",
                           semantic_scope=STAGE_MEANING[row["kind"]])
    result = dict(schema=SCHEMA, as_of=cutoff, status="conflicted" if conflicts else "imported",
                  records=sorted(unique.values(), key=lambda r: r["record_id"]),
                  excluded=sorted(excluded, key=lambda r: (r["record_id"], r["observation_sha256"])),
                  conflicts=sorted(conflicts, key=_dump), duplicates=duplicates,
                  original_source_sha256=original_hash,
                  evidence_basis="operator_source_projection",
                  forecast_approved=False, commercial_release=False,
                  patient_conversion_performed=False, manufacturer_net_inferred=False)
    result["receipt_sha256"] = _sha(_dump(result).encode("utf-8"))
    return result


def manufacturer_price_terms(payload, sku, year):
    """Pure adapter for explicitly entered gross-price assumptions; never reads DB.

    Existing price_bridge semantics are preserved: a missing discount, rebate,
    other tax, gross value or VAT basis leaves net price unknown. Scenario inputs
    do not become observed manufacturer prices.
    """
    if not isinstance(payload, dict) or set(payload) - {"price", "discount", "rebate", "other_tax"}:
        raise ValueError("price adapter: expected price and separately specified deductions")
    if not isinstance(payload.get("price"), dict) or payload["price"].get("basis") != "scenario_manufacturer_gross":
        raise ValueError("only explicit scenario_manufacturer_gross is accepted; no observations are fetched")
    if type(year) is not int or not 1900 <= year <= 2200:
        raise ValueError("year: integer 1900..2200 required")
    _label(sku, "sku")
    from price_bridge import price_terms, span
    currency, effective, net, trace = price_terms(payload, sku, year)
    result = dict(schema="commercial-price-adapter/1", sku=sku, currency=currency,
                  effective_date=effective.isoformat(), net_per_pack=span(net), trace=trace,
                  status="unknown" if net is None else "conditional_point" if net[0] == net[1] else "conditional_bounds",
                  basis="operator_scenario", forecast_approved=False,
                  commercial_release=False)
    result["receipt_sha256"] = _sha(_dump(result).encode("utf-8"))
    return result


COURSE_FIELDS = {
    "route", "product_route", "schedule", "dose", "dose_unit",
    "administrations_per_day", "administration_dates",
    "duration_days", "duration_basis", "calendar_assumption",
    "start_date", "end_date", "adherence_fraction", "units_per_pack",
    "pack_unit", "strength_mg_per_unit", "body_weight_kg", "body_surface_area_m2",
    "dose_rounding", "pack_rounding", "price_rub_per_pack", "price_basis",
    "source_ref",
}
ROUTES = {"oral", "intravenous", "subcutaneous", "intramuscular", "intrathecal", "cellular", "other"}
DURATION_BASES = {"specified_course", "calendar_period", "observed_treatment_duration"}
PRICE_BASES = {"manufacturer_net", "payer_acquisition", "retail_listing", "zhnvlp_ceiling", "operator_scenario"}
DOSE_UNITS = {"mg", "mg/kg", "mg/m2", "tablet", "vial", "episode"}
PACK_UNITS = {"mg", "tablet", "vial", "episode"}


def course_consumption(spec):
    """Convert one explicitly scoped course to physical units and pack equivalents.

    No survival endpoint is accepted as treatment duration. Daily schedules use
    full inclusive days and an explicit adherence assumption; intermittent dosing
    requires explicit administration dates (one entry per administration).
    """
    if not isinstance(spec, dict) or set(spec) - COURSE_FIELDS:
        raise ValueError("course: unknown fields")
    x = dict(spec)
    missing = []
    def label(key, allowed):
        value = x.get(key)
        if value is None:
            missing.append(key)
        elif not isinstance(value, str) or value not in allowed:
            raise ValueError(f"{key}: unsupported value")
        return value
    route = label("route", ROUTES)
    product_route = label("product_route", ROUTES)
    if route and product_route and route != product_route:
        raise ValueError("route differs from product label; no cross-route dose transfer")
    schedule = label("schedule", {"daily", "explicit_dates"})
    basis = label("duration_basis", DURATION_BASES)
    calendar = label("calendar_assumption", {"fixed_days", "inclusive_dates"})
    dose_unit = label("dose_unit", DOSE_UNITS)
    pack_unit = label("pack_unit", PACK_UNITS)
    dose_rounding = label("dose_rounding", {"fractional_unit", "whole_unit_per_administration"})
    pack_rounding = label("pack_rounding", {"fractional_equivalent", "whole_pack_per_patient"})
    dose = _decimal(x.get("dose"), "dose", optional=True)
    pack_size = _decimal(x.get("units_per_pack"), "units_per_pack", optional=True)
    adherence = _fraction(x.get("adherence_fraction"), "adherence_fraction", optional=True)
    for key, value in (("dose", dose), ("units_per_pack", pack_size), ("adherence_fraction", adherence)):
        if value is None:
            missing.append(key)
    if dose is not None and dose <= 0 or pack_size is not None and pack_size <= 0:
        raise ValueError("positive dose and pack size required")
    if pack_size is not None and pack_size != pack_size.to_integral_value():
        raise ValueError("units_per_pack must be an integer")
    start = _day(x.get("start_date"), "start_date", optional=True)
    end = _day(x.get("end_date"), "end_date", optional=True)
    days = x.get("duration_days")
    if days is not None and (type(days) is not int or not 1 <= days <= 36525):
        raise ValueError("duration_days: positive integer up to 100 years required")
    if end and not start:
        missing.append("start_date")
    if start and end:
        derived = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
        if not 1 <= derived <= 36525:
            raise ValueError("dated duration outside supported 1..36525 days")
        if days is not None and days != derived:
            raise ValueError("duration_days disagrees with inclusive dates")
        if calendar != "inclusive_dates":
            raise ValueError("dated window requires inclusive_dates assumption")
        days = derived
    elif calendar == "inclusive_dates":
        missing.extend(k for k, value in (("start_date", start), ("end_date", end)) if value is None)
    if days is None:
        missing.append("duration_days")
    if start and days and end is None and calendar == "fixed_days":
        try:
            end = (date.fromisoformat(start) + timedelta(days=days - 1)).isoformat()
        except OverflowError as exc:
            raise ValueError("course end exceeds supported ISO dates") from exc
    administrations = None
    if schedule == "daily":
        if x.get("administration_dates") is not None:
            raise ValueError("daily schedule cannot also supply administration_dates")
        frequency = _decimal(x.get("administrations_per_day"), "administrations_per_day", optional=True, maximum=Decimal(1000))
        if frequency is None:
            missing.append("administrations_per_day")
        elif frequency <= 0 or frequency != frequency.to_integral_value():
            raise ValueError("daily administrations_per_day must be a positive integer; use explicit_dates for intermittent dosing")
        if frequency is not None and days is not None:
            administrations = Fraction(days) * Fraction(frequency)
    elif schedule == "explicit_dates":
        if x.get("administrations_per_day") is not None:
            raise ValueError("explicit schedule cannot also supply administrations_per_day")
        dates = x.get("administration_dates")
        if dates is None:
            missing.append("administration_dates")
        elif not isinstance(dates, list) or len(dates) > 10000:
            raise ValueError("administration_dates: list up to 10000 dates required")
        elif not start or not end:
            missing.extend(k for k, value in (("start_date", start), ("end_date", end)) if value is None)
        else:
            parsed = [_day(d, "administration_date") for d in dates]
            if parsed != sorted(parsed) or any(d < start or d > end for d in parsed):
                raise ValueError("administrations must be ordered and inside the declared course")
            administrations = Fraction(len(parsed))
    delivered_dose = Fraction(dose) if dose is not None else None
    if dose_unit in {"mg/kg", "mg/m2"}:
        body_key = "body_weight_kg" if dose_unit == "mg/kg" else "body_surface_area_m2"
        body = _decimal(x.get(body_key), body_key, optional=True, maximum=Decimal(1000))
        if body is None:
            missing.append(body_key)
            delivered_dose = None
        elif body <= 0:
            raise ValueError("positive body size required")
        elif dose is not None:
            delivered_dose = Fraction(dose) * Fraction(body)
    effective_unit = "mg" if dose_unit in {"mg/kg", "mg/m2"} else dose_unit
    units_per_admin = delivered_dose
    if effective_unit and pack_unit and effective_unit != pack_unit:
        if effective_unit == "mg" and pack_unit in {"tablet", "vial"}:
            strength = _decimal(x.get("strength_mg_per_unit"), "strength_mg_per_unit", optional=True)
            if strength is None:
                missing.append("strength_mg_per_unit")
                units_per_admin = None
            elif strength <= 0:
                raise ValueError("positive unit strength required")
            elif delivered_dose is not None:
                units_per_admin = delivered_dose / Fraction(strength)
        else:
            raise ValueError("dose unit and pack unit lack an explicit supported conversion")
    if units_per_admin is not None and dose_rounding == "whole_unit_per_administration":
        if pack_unit not in {"tablet", "vial"}:
            raise ValueError("whole-unit rounding applies to tablets or vials")
        units_per_admin = Fraction(-(-units_per_admin.numerator // units_per_admin.denominator))
    price = _decimal(x.get("price_rub_per_pack"), "price_rub_per_pack", optional=True)
    price_basis = x.get("price_basis")
    if price is not None and (not isinstance(price_basis, str) or price_basis not in PRICE_BASES):
        raise ValueError("explicit price_basis is required for monetary course cost")
    if price_basis is not None and (not isinstance(price_basis, str) or price_basis not in PRICE_BASES):
        raise ValueError("price_basis: unsupported value")
    ref = _label(x.get("source_ref"), "source_ref", optional=True, limit=2000)
    missing = sorted(set(missing))
    units = packs = cost = None
    if not missing and units_per_admin is not None and administrations is not None:
        units = units_per_admin * administrations * Fraction(adherence)
        packs = units / Fraction(pack_size)
        if pack_rounding == "whole_pack_per_patient":
            packs = Fraction(-(-packs.numerator // packs.denominator))
        cost = packs * Fraction(price) if price is not None else None
    administered_mg = supplied_mg = discarded_mg = None
    if units is not None and effective_unit == "mg" and delivered_dose is not None:
        administrations_taken = administrations * Fraction(adherence)
        administered_mg = delivered_dose * administrations_taken
        if pack_unit in {"vial", "tablet"}:
            strength_mg = Fraction(strength)
            supplied_mg = packs * Fraction(pack_size) * strength_mg
            # Additional unopened units in whole packs remain inventory. Discard only
            # the unadministered contents of vials opened under the rounding rule.
            if pack_unit == "vial" and dose_rounding == "whole_unit_per_administration":
                discarded_mg = units * strength_mg - administered_mg
        elif pack_unit == "mg":
            supplied_mg = packs * Fraction(pack_size)
    def json_input(value):
        if isinstance(value, Decimal):
            return _text_number(value)
        if isinstance(value, dict):
            return {k: json_input(v) for k, v in value.items()}
        if isinstance(value, list):
            return [json_input(v) for v in value]
        return value
    result = dict(schema=COURSE_SCHEMA, inputs=json_input(x), status="unknown" if missing else "conditional",
                  scope="one specified course; no population, demand or clinical benefit inference",
                  route=route, dose_unit=dose_unit, pack_unit=pack_unit,
                  duration_days=days, duration_basis=basis,
                  start_date=start, end_date=end, calendar_assumption=calendar,
                  administrations=_text_number(administrations),
                  units_per_administration=_text_number(units_per_admin),
                  dose_mg_per_administration=_text_number(delivered_dose if effective_unit == "mg" else None),
                  administered_mg=_text_number(administered_mg),
                  supplied_mg=_text_number(supplied_mg),
                  discarded_mg=_text_number(discarded_mg),
                  physical_units=_text_number(units), packs=_text_number(packs),
                  cost_rub=_text_number(cost), price_basis=price_basis, source_ref=ref,
                  missing=missing, dose_rounding=dose_rounding, pack_rounding=pack_rounding,
                  assumptions=["A full dose is assigned to each declared administration.",
                               "Adherence scales expected administrations; fractional counts are expectations.",
                               "Per-administration rounding explicitly includes unused vial/tablet contents.",
                               "Pack rounding is per course for one patient, not pooled across patients."],
                  arithmetic="exact rational; finite decimals or numerator/denominator strings",
                  evidence_basis="operator_course_assumptions",
                  forecast_approved=False, commercial_release=False)
    result["receipt_sha256"] = _sha(_dump(result).encode("utf-8"))
    return result
