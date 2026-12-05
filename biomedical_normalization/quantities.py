"""Lossless, offline normalization of biomedical values.

This is an explicitly bounded UCUM/identifier subset, not a UCUM implementation
or a terminology distribution. Original values are always retained. Normalized
syntax is not evidence that an identifier exists or that two entities coincide.
No currency exchange, patient-specific dose calculation, molecular-weight
conversion, clinical inference, or external request is performed here.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
import calendar
import math
import re
import unicodedata
from urllib.parse import unquote, urlparse


VERSION = "biomedical-normalization/1.0.0"
_SEVERITY = {"normalized": 0, "unsupported": 1, "ambiguous": 2, "invalid": 3}
_MISSING = {"", "na", "n/a", "n.a.", "nr", "ne", "nan", "null", "none", "unknown",
            "not reported", "not available", "not reached", "not estimable", "missing",
            "не указано", "нет данных", "не достигнуто", "не оценено", "неизвестно"}


def _result(raw, status="normalized", value=None, issues=(), **extra):
    return dict(raw=deepcopy(raw), status=status, value=value,
                issues=list(dict.fromkeys(issues)), **extra)


def _status(*statuses):
    return max(statuses or ("normalized",), key=_SEVERITY.__getitem__)


def _decimal_text(value):
    if not value:
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _decimal(text):
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or abs(value.adjusted()) > 300:
        return None
    return value


def _locale_decimal(locale):
    if locale is None:
        return None
    language = str(locale).replace("_", "-").split("-", 1)[0].lower()
    if language in {"ru", "de", "fr", "es", "it", "pt", "pl", "uk", "be", "tr"}:
        return ","
    if language in {"en", "zh", "ja", "ko", "hi"}:
        return "."
    return "unsupported"


def _parse_number(raw, locale=None):
    """Parse one scalar; a three-digit decimal/grouping ambiguity abstains."""
    if raw is None:
        return _result(raw, "unsupported", issues=["missing_value"])
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float, Decimal)):
        return _result(raw, "invalid", issues=["not_numeric_scalar"])
    if isinstance(raw, (int, float, Decimal)):
        if isinstance(raw, float) and not math.isfinite(raw):
            return _result(raw, "invalid", issues=["non_finite_number"])
        value = _decimal(str(raw))
        return (_result(raw, value=_decimal_text(value)) if value is not None else
                _result(raw, "invalid", issues=["non_finite_or_out_of_range_number"]))
    text = raw.strip().replace("\u2212", "-").replace("\u00a0", " ").replace("\u202f", " ")
    if text.casefold() in _MISSING:
        return _result(raw, "unsupported", issues=["missing_or_unestimated_value"])
    if len(text) > 160:
        return _result(raw, "unsupported", issues=["number_length_limit"])
    multiplier = re.fullmatch(r"(.+?)\s*[x\u00d7*]\s*10\s*\^\s*([+-]?\d{1,3})", text)
    if multiplier:
        base = _parse_number(multiplier[1], locale)
        if base["status"] != "normalized":
            return dict(base, raw=raw)
        exponent = int(multiplier[2])
        with localcontext() as ctx:
            ctx.prec = 200
            number = Decimal(base["value"]) * (Decimal(10) ** exponent)
        if abs(number.adjusted()) > 300:
            return _result(raw, "invalid", issues=["number_out_of_range"])
        return _result(raw, value=_decimal_text(number), notation="scientific")
    match = re.fullmatch(r"([+-]?)([\d., ']+|\.\d+)([eE][+-]?\d{1,3})?", text)
    if not match:
        return _result(raw, "invalid", issues=["invalid_numeric_syntax"])
    sign, body, exponent = match[1], match[2], match[3] or ""
    dec = _locale_decimal(locale)
    if dec == "unsupported":
        return _result(raw, "unsupported", issues=["locale_not_in_subset"])
    # Spaces and apostrophes are grouping marks only in complete groups of 3.
    if " " in body or "'" in body:
        grouping = " " if " " in body else "'"
        if (" " in body and "'" in body) or not re.fullmatch(
                r"\d{1,3}(?:" + re.escape(grouping) + r"\d{3})+(?:[.,]\d+)?", body):
            return _result(raw, "invalid", issues=["invalid_grouping"])
        body = body.replace(grouping, "")
        if dec is None:
            dec = "," if "," in body else "."
    if "," in body and "." in body:
        if dec is None:
            dec = "," if body.rfind(",") > body.rfind(".") else "."
        group = "." if dec == "," else ","
        pattern = r"\d{1,3}(?:" + re.escape(group) + r"\d{3})+" + re.escape(dec) + r"\d+"
        if not re.fullmatch(pattern, body):
            return _result(raw, "invalid", issues=["conflicting_number_separators"])
        body = body.replace(group, "").replace(dec, ".")
    elif "," in body or "." in body:
        mark = "," if "," in body else "."
        parts = body.split(mark)
        if len(parts) > 2:
            if dec == mark or not re.fullmatch(r"\d{1,3}(?:" + re.escape(mark) + r"\d{3})+", body):
                return _result(raw, "invalid", issues=["invalid_grouping"])
            body = body.replace(mark, "")
        elif dec is not None:
            if mark == dec:
                body = body.replace(mark, ".")
            elif re.fullmatch(r"\d{1,3}" + re.escape(mark) + r"\d{3}", body):
                body = body.replace(mark, "")
            else:
                return _result(raw, "invalid", issues=["separator_conflicts_with_locale"])
        elif len(parts[1]) == 3 and 1 <= len(parts[0]) <= 3 and int(parts[0] or "0") != 0:
            alternatives = []
            for candidate, notation in ((body.replace(mark, "."), "decimal"),
                                        (body.replace(mark, ""), "grouped_integer")):
                number = _decimal(sign + candidate + exponent)
                if number is not None:
                    alternatives.append(dict(value=_decimal_text(number), notation=notation))
            return _result(raw, "ambiguous", issues=["decimal_or_grouping_separator"], alternatives=alternatives)
        else:
            body = body.replace(mark, ".")
    value = _decimal(sign + body + exponent)
    return (_result(raw, value=_decimal_text(value)) if value is not None else
            _result(raw, "invalid", issues=["non_finite_or_out_of_range_number"]))


@dataclass(frozen=True)
class _Unit:
    code: str
    dimension: str
    factor: Fraction = Fraction(1)
    semantics: str = "ucum_subset"


_ATOMS = {}
_WORDS = {}


def _add_unit(code, dimension, factor="1", symbols=(), words=(), semantics="ucum_subset"):
    unit = _Unit(code, dimension, Fraction(factor), semantics)
    for symbol in (code, *symbols):
        _ATOMS[symbol] = unit
    for word in words:
        _WORDS[word.casefold()] = unit


_add_unit("1", "proportion", words=("dimensionless", "безразмерная"))
_add_unit("%", "proportion", ".01", words=("percent", "percentage", "процент", "процентов", "проценты"))
_add_unit("{percentage_point}", "percentage_point", words=("percentage point", "percentage points", "п.п.", "процентный пункт", "процентных пунктов"), semantics="annotation_subset")
for _code, _factor, _symbols, _words in (
    ("g", "1", (), ("gram", "grams", "г", "грамм", "граммов")),
    ("kg", "1000", (), ("kilogram", "kilograms", "кг")),
    ("mg", ".001", (), ("milligram", "milligrams", "мг")),
    ("ug", ".000001", ("µg", "μg", "mcg"), ("microgram", "micrograms", "мкг")),
    ("ng", ".000000001", (), ("nanogram", "nanograms", "нг")),
    ("pg", ".000000000001", (), ("picogram", "picograms", "пг")),
):
    _add_unit(_code, "mass", _factor, _symbols, _words)
for _code, _factor, _symbols, _words in (
    ("L", "1", ("l",), ("liter", "litre", "liters", "litres", "л")),
    ("dL", ".1", ("dl",), ("deciliter", "decilitre", "дл")),
    ("mL", ".001", ("ml",), ("milliliter", "millilitre", "milliliters", "millilitres", "мл")),
    ("uL", ".000001", ("µL", "μL", "µl", "μl", "ul"), ("microliter", "microlitre", "мкл")),
):
    _add_unit(_code, "volume", _factor, _symbols, _words)
for _code, _factor, _words in (
    ("s", "1", ("second", "seconds", "сек", "секунда", "секунд")),
    ("min", "60", ("minute", "minutes", "мин", "минута", "минут")),
    ("h", "3600", ("hour", "hours", "hr", "hrs", "ч", "час", "часа", "часов")),
    ("d", "86400", ("day", "days", "день", "дня", "дней", "сут", "сутки", "суток")),
    ("wk", "604800", ("week", "weeks", "нед", "неделя", "недели", "недель")),
):
    _add_unit(_code, "time", _factor, words=_words)
_add_unit("mo", "time", "2629800", semantics="ucum_mean_month")
_add_unit("a", "time", "31557600", semantics="ucum_julian_year")
for _word in ("month", "months", "месяц", "месяца", "месяцев", "мес"):
    _WORDS[_word] = _Unit("mo", "calendar_month", semantics="calendar_unspecified")
for _word in ("year", "years", "yr", "yrs", "год", "года", "лет"):
    _WORDS[_word] = _Unit("a", "calendar_year", semantics="calendar_unspecified")
_add_unit("m2", "body_surface_area", symbols=("m²", "m^2"), words=("м2", "м²", "м^2"))
_add_unit("mol", "substance", words=("моль",))
_add_unit("mmol", "substance", ".001", words=("ммоль",))
_add_unit("umol", "substance", ".000001", symbols=("µmol", "μmol"), words=("мкмоль",))
_add_unit("nmol", "substance", ".000000001", words=("нмоль",))
_add_unit("[IU]", "international_activity", symbols=("IU", "i.u.", "iU"), words=("international unit", "international units", "ме"))
_add_unit("m[IU]", "international_activity", ".001", symbols=("mIU",))
_add_unit("{U}", "unspecified_activity", symbols=("U",), words=("unit", "units", "ед", "ед."), semantics="activity_definition_required")
_add_unit("{cells}", "cell_count", words=("cell", "cells", "клетка", "клетки", "клеток"), semantics="annotation_subset")
_add_unit("{participants}", "participant_count", words=("participant", "participants", "patient", "patients", "человек", "пациент", "пациента", "пациентов", "участник", "участников"), semantics="annotation_subset")
_add_unit("{events}", "event_count", words=("event", "events", "событие", "событий"), semantics="annotation_subset")
_add_unit("Cel", "temperature_celsius", symbols=("°C", "Celsius"), words=("celsius", "градусов цельсия"))
_add_unit("Pa", "pressure")
_add_unit("kPa", "pressure", "1000")
_add_unit("mm[Hg]", "pressure", "133.322", symbols=("mmHg",), words=("мм рт. ст.",))


def _resolve_unit(raw):
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 100:
        return None
    text = raw.strip().replace("⁻¹", "-1")
    if text in _ATOMS:
        return _ATOMS[text]
    if text.casefold() in _WORDS:
        return _WORDS[text.casefold()]
    text = re.sub(r"\s+(?:per|на|в)\s+", "/", text, flags=re.I)
    if "(" in text or ")" in text:
        parenthesized = re.fullmatch(r"([^()]+)/\(([^()]+)\)", text)
        if not parenthesized:
            return None
        text = parenthesized[1] + "/" + parenthesized[2]
    text = text.replace("·", "/")
    # Bounded denominator grammar; UCUM dot multiplication only inside a denominator.
    if "/" in text:
        numerator, rest = text.split("/", 1)
        denominators = re.split(r"[/\u00b7.]", rest)
        if not 1 <= len(denominators) <= 3:
            return None
        top = _resolve_unit(numerator.strip() or "1")
        bottom = [_resolve_unit(item.strip()) for item in denominators]
        if top is None or any(item is None for item in bottom):
            return None
        if any(item.dimension not in {"volume", "mass", "body_surface_area", "time", "calendar_month", "calendar_year"} for item in bottom):
            return None
        # A kg denominator in a clinical dose is an explicit body-mass axis,
        # not a cancellation that would turn mg/kg into an ordinary proportion.
        bottom.sort(key=lambda item: {"mass": 0, "body_surface_area": 1, "volume": 2, "time": 3,
                                      "calendar_month": 4, "calendar_year": 5}[item.dimension])
        kinds = ["body_mass" if item.dimension == "mass" else item.dimension for item in bottom]
        if len(set(kinds)) != len(kinds):
            return None
        factor = top.factor
        for item in bottom:
            factor /= item.factor
        return _Unit(top.code + "/" + "/".join(item.code for item in bottom),
                     top.dimension + "/" + "/".join(kinds), factor,
                     "calendar_unspecified" if any(item.semantics == "calendar_unspecified" for item in bottom) else top.semantics)
    return None


_NUMBER_PREFIX = re.compile(
    r"^[+-]?(?:\d+(?:[.,]\d+)*|[.,]\d+)(?:[ \u00a0\u202f']\d{3})*(?:[.,]\d+)?"
    r"(?:[eE][+-]?\d{1,3})?(?:\s*[x\u00d7*]\s*10\s*\^\s*[+-]?\d{1,3})?"
)


def normalize_quantity(value, unit=None, *, locale=None, target_unit=None):
    """Normalize a scalar/range and a bounded unit expression, retaining all input.

    Decimal strings are used in results. Missing quantities remain unknown.
    A target unit is converted only for identical declared clinical dimensions.
    Explicit UCUM ``mo``/``a`` mean durations; natural month/year words retain
    calendar semantics and cannot silently become a fixed number of days.
    """
    raw = deepcopy(value)
    comparator = "="
    inline_unit = None
    low = high = None
    if isinstance(value, str):
        text = value.strip().replace("\u2212", "-")
        if text.casefold() in _MISSING:
            return _result(raw, "unsupported", issues=["missing_or_unestimated_value"], unit=None, raw_unit=unit)
        match = re.match(r"^(<=|>=|<|>|=|~|≈|≤|≥)\s*", text)
        if match:
            comparator = {"≤": "<=", "≥": ">=", "≈": "~"}.get(match[1], match[1])
            text = text[match.end():]
        first = _NUMBER_PREFIX.match(text)
        if not first:
            parsed = _parse_number(text, locale)
            return dict(parsed, raw=raw, unit=None, raw_unit=unit, comparator=comparator)
        first_text = first[0]
        rest = text[first.end():].strip()
        separator = re.match(r"^(?:-|–|—|to\b|до\b)\s*", rest, re.I)
        if separator:
            second = _NUMBER_PREFIX.match(rest[separator.end():])
            if not second:
                return _result(raw, "invalid", issues=["invalid_range"], unit=None, raw_unit=unit)
            low, high = _parse_number(first_text, locale), _parse_number(second[0], locale)
            inline_unit = rest[separator.end() + second.end():].strip() or None
            parsed = _result(raw, _status(low["status"], high["status"]),
                             issues=low["issues"] + high["issues"])
            if low["status"] == high["status"] == "normalized" and Decimal(low["value"]) > Decimal(high["value"]):
                parsed.update(status="invalid", issues=parsed["issues"] + ["reversed_range"])
            if comparator != "=":
                parsed.update(status=_status(parsed["status"], "ambiguous"), issues=parsed["issues"] + ["comparator_on_range"])
        else:
            parsed = _parse_number(first_text, locale)
            inline_unit = rest or None
    else:
        parsed = _parse_number(value, locale)
    descriptor = _resolve_unit(unit if unit is not None else inline_unit)
    issues = list(parsed["issues"])
    status = parsed["status"]
    if unit is not None and inline_unit is not None:
        inline = _resolve_unit(inline_unit)
        if inline is None or descriptor is None or inline != descriptor:
            issues.append("inline_and_declared_unit_conflict")
            status = "invalid"
    supplied_unit = unit if unit is not None else inline_unit
    if supplied_unit is not None and descriptor is None:
        issues.append("unit_not_in_supported_subset")
        status = _status(status, "unsupported")
    if descriptor and descriptor.semantics == "calendar_unspecified":
        issues.append("calendar_unit_has_no_fixed_duration")
    multiplier = Fraction(1)
    target = _resolve_unit(target_unit) if target_unit is not None else descriptor
    if target_unit is not None:
        if target is None:
            issues.append("target_unit_not_in_supported_subset")
            status = _status(status, "unsupported")
        elif descriptor is None or target.dimension != descriptor.dimension:
            issues.append("unit_conversion_requires_context_or_is_incompatible")
            status = _status(status, "invalid")
        else:
            multiplier = descriptor.factor / target.factor
    effective = target if target is not None and status != "invalid" else descriptor

    rounding = {}

    def convert(item, key="value"):
        if item is None:
            return None
        exact = Fraction(Decimal(item)) * multiplier
        denominator = exact.denominator
        for prime in (2, 5):
            while denominator % prime == 0:
                denominator //= prime
        if denominator != 1:
            rounding[key] = dict(numerator=str(exact.numerator), denominator=str(exact.denominator), significant_digits=80)
        with localcontext() as ctx:
            ctx.prec = 80 if denominator != 1 else max(200, len(str(abs(exact.numerator))) + len(str(exact.denominator)) + 2)
            return _decimal_text(Decimal(exact.numerator) / Decimal(exact.denominator))

    out = _result(raw, status, convert(parsed.get("value")), issues,
                  unit=effective.code if effective else None, raw_unit=unit,
                  inline_unit=inline_unit, comparator=comparator,
                  dimension=effective.dimension if effective else None,
                  unit_semantics=effective.semantics if effective else None,
                  kind="range" if low is not None else "scalar")
    if "alternatives" in parsed:
        out["alternatives"] = deepcopy(parsed["alternatives"])
    if low is not None:
        out.update(lower=convert(low.get("value"), "lower"), upper=convert(high.get("value"), "upper"),
                   lower_inclusive=None, upper_inclusive=None)
        if "alternatives" in low or "alternatives" in high:
            out["alternatives"] = dict(lower=low.get("alternatives", []), upper=high.get("alternatives", []))
    if target_unit is not None:
        out.update(requested_target_unit=target_unit, conversion_factor=dict(numerator=str(multiplier.numerator), denominator=str(multiplier.denominator)) if status == "normalized" else None)
    if rounding:
        out["rounding"] = rounding
        out["issues"].append("nonterminating_decimal_rounded_with_exact_fraction")
    return out


_ROUTES = {
    "oral": ("oral", "orally", "po", "p.o.", "per os", "перорально", "внутрь"),
    "intravenous": ("intravenous", "intravenously", "iv", "i.v.", "внутривенно", "в/в"),
    "subcutaneous": ("subcutaneous", "subcutaneously", "sc", "s.c.", "подкожно", "п/к"),
    "intramuscular": ("intramuscular", "intramuscularly", "im", "i.m.", "внутримышечно", "в/м"),
    "inhalation": ("inhalation", "inhaled", "ингаляционно"),
}
_ROUTE_LOOKUP = {word: code for code, words in _ROUTES.items() for word in words}
_FREQUENCY = {
    "qd": ("per_period", "1", "d"), "once daily": ("per_period", "1", "d"),
    "daily": ("per_period", "1", "d"), "ежедневно": ("per_period", "1", "d"),
    "bid": ("per_period", "2", "d"), "twice daily": ("per_period", "2", "d"),
    "tid": ("per_period", "3", "d"), "three times daily": ("per_period", "3", "d"),
    "qid": ("per_period", "4", "d"), "four times daily": ("per_period", "4", "d"),
    "once weekly": ("per_period", "1", "wk"), "weekly": ("per_period", "1", "wk"),
    "single dose": ("single", "1", None), "однократно": ("single", "1", None),
}


def _frequency(raw):
    if raw is None:
        return None
    text = str(raw).strip().casefold()
    if text in _FREQUENCY:
        kind, count, period = _FREQUENCY[text]
        return dict(raw=raw, status="normalized", kind=kind, count=count, period_unit=period)
    match = re.fullmatch(r"q(\d{1,3})(h|d|w|wk)", text)
    if match:
        if int(match[1]) == 0:
            return dict(raw=raw, status="invalid", issues=["zero_dosing_interval"])
        return dict(raw=raw, status="normalized", kind="interval", value=str(int(match[1])), unit="wk" if match[2] == "w" else match[2])
    match = re.fullmatch(r"(?:every|каждые|каждые?\s+)\s*(\d{1,3})\s*(hours?|days?|weeks?|часа?|часов|дня|дней|недели|недель)", text)
    if match:
        unit = _resolve_unit(match[2])
        if not unit or int(match[1]) == 0:
            return dict(raw=raw, status="invalid", issues=["invalid_dosing_interval"])
        return dict(raw=raw, status="normalized", kind="interval", value=str(int(match[1])), unit=unit.code)
    match = re.fullmatch(r"(\d{1,2})\s+(?:times? (?:a |per )?day|раз[а]? в (?:сутки|день))", text)
    if match and int(match[1]) > 0:
        return dict(raw=raw, status="normalized", kind="per_period", count=str(int(match[1])), period_unit="d")
    return dict(raw=raw, status="unsupported", issues=["frequency_not_in_supported_grammar"])


def normalize_dose(text, unit=None, *, locale=None, route=None, frequency=None, target_unit=None):
    """Parse explicit amount/strength, route, and frequency without inventing a regimen."""
    raw = deepcopy(text)
    if isinstance(text, dict):
        locale = text.get("locale") if locale is None else locale
        unit = text.get("unit", unit)
        route = text.get("route", route)
        frequency = text.get("frequency", frequency)
        text = text.get("value", text.get("text"))
    if not isinstance(text, (str, int, float, Decimal)) or isinstance(text, bool):
        return _result(raw, "invalid", issues=["dose_requires_value_or_text"])
    amount = str(text).strip()
    if re.search(r"\s\+\s|\b(?:plus|and|with)\b|\sи\s", amount, re.I):
        return _result(raw, "ambiguous", issues=["multiple_doses_or_regimen_not_one_dose"])
    # Remove recognized suffixes only. Preserve unparsed syntax as unsupported.
    for _ in range(2):
        changed = False
        if frequency is None:
            candidates = sorted(_FREQUENCY, key=len, reverse=True)
            pattern = (r"(?:" + "|".join(re.escape(x) for x in candidates) +
                       r"|q\d{1,3}(?:h|d|wk|w)|every \d{1,3} (?:hours?|days?|weeks?)|\d{1,2} раза? в (?:сутки|день))")
            match = re.search(r"\s+(" + pattern + r")$", amount, re.I)
            if match:
                frequency = match[1]
                amount = amount[:match.start()].strip()
                changed = True
        if route is None:
            pattern = "|".join(re.escape(x) for x in sorted(_ROUTE_LOOKUP, key=len, reverse=True))
            match = re.search(r"\s+(" + pattern + r")$", amount, re.I)
            if match:
                route = match[1]
                amount = amount[:match.start()].strip()
                changed = True
        if not changed:
            break
    strength = None
    # An explicit mg/5 mL expression is a concentration, never an administered volume.
    parts = re.fullmatch(r"(.+?)\s*/\s*(\d[\d., ]*)\s*(mL|ml|L|l|uL|µL|μL|мл|л)\s*", amount)
    if parts and unit is None:
        numerator = normalize_quantity(parts[1], locale=locale)
        denominator = normalize_quantity(parts[2], parts[3], locale=locale)
        strength = dict(numerator=numerator, denominator=denominator)
        if numerator["status"] == denominator["status"] == "normalized" and numerator["value"] is not None and denominator["value"] is not None and Decimal(denominator["value"]) > 0 and numerator["unit"]:
            exact = Fraction(Decimal(numerator["value"])) / Fraction(Decimal(denominator["value"]))
            remaining_denominator = exact.denominator
            for prime in (2, 5):
                while remaining_denominator % prime == 0:
                    remaining_denominator //= prime
            with localcontext() as ctx:
                ctx.prec = 80 if remaining_denominator != 1 else max(200, len(str(abs(exact.numerator))) + len(str(exact.denominator)) + 2)
                value = _decimal_text(Decimal(exact.numerator) / Decimal(exact.denominator))
            quantity = normalize_quantity(value, numerator["unit"] + "/" + denominator["unit"], target_unit=target_unit)
            strength["exact_concentration_before_unit_conversion"] = dict(numerator=str(exact.numerator), denominator=str(exact.denominator))
            if Fraction(Decimal(value)) != exact:
                quantity["issues"].append("strength_nonterminating_decimal_rounded_with_exact_fraction")
        else:
            quantity = _result(amount, _status(numerator["status"], denominator["status"], "invalid"),
                               issues=numerator["issues"] + denominator["issues"] + ["invalid_strength_denominator"])
    else:
        quantity = normalize_quantity(amount if isinstance(text, str) else text, unit, locale=locale, target_unit=target_unit)
    route_code = _ROUTE_LOOKUP.get(str(route).strip().casefold()) if route is not None else None
    freq = _frequency(frequency)
    status = quantity["status"]
    issues = list(quantity["issues"])
    if route is not None and route_code is None:
        status = _status(status, "unsupported")
        issues.append("route_not_in_supported_subset")
    if freq is not None and freq["status"] != "normalized":
        status = _status(status, freq["status"])
        issues.extend(freq.get("issues", []))
    if quantity.get("value") is not None and Decimal(quantity["value"]) < 0:
        status = "invalid"
        issues.append("negative_dose")
    if any(quantity.get(k) is not None and Decimal(quantity[k]) < 0 for k in ("lower", "upper")):
        status = "invalid"
        issues.append("negative_dose_range")
    return _result(raw, status, quantity.get("value"), issues, unit=quantity.get("unit"),
                   quantity=quantity, dose_kind="strength" if strength else "amount",
                   strength=strength, route=route_code, raw_route=route, frequency=freq,
                   absolute_patient_dose=None)


_MEASURES = {
    "hr": "HR", "hazard ratio": "HR", "hazard ratio (hr)": "HR", "stratified hazard ratio": "HR",
    "rr": "RR", "risk ratio": "RR", "relative risk": "RR", "risk ratio (rr)": "RR",
    "or": "OR", "odds ratio": "OR", "odds ratio (or)": "OR",
    "irr": "IRR", "incidence rate ratio": "IRR", "rate ratio": "IRR",
    "md": "MD", "mean difference": "MD", "difference in means": "MD",
    "smd": "SMD", "standardized mean difference": "SMD", "standardised mean difference": "SMD",
    "rd": "RD", "risk difference": "RD", "absolute risk difference": "RD",
    "difference in proportions": "RD", "разность рисков": "RD",
    "отношение рисков": "RR", "отношение шансов": "OR",
}
_RATIOS = {"HR", "RR", "OR", "IRR"}


def normalize_effect(mapping, *, locale=None):
    """Normalize a reported estimate, keeping estimand and group direction explicit."""
    if not isinstance(mapping, dict):
        return _result(mapping, "invalid", issues=["effect_requires_object"], benefit=None)
    locale = mapping.get("locale") if locale is None else locale
    measure_raw = mapping.get("measure", mapping.get("paramType"))
    measure = _MEASURES.get(str(measure_raw or "").strip().casefold())
    estimate = mapping.get("estimate", mapping.get("value", mapping.get("paramValue")))
    unit = mapping.get("unit", "1" if measure in _RATIOS | {"SMD"} else None)
    point = normalize_quantity(estimate, unit, locale=locale)
    status = point["status"]
    issues = list(point["issues"])
    if mapping.get("measure") is not None and mapping.get("paramType") is not None:
        measure_definitions = {_MEASURES.get(str(mapping[k]).strip().casefold(), "unknown:" + str(mapping[k]).strip().casefold())
                               for k in ("measure", "paramType")}
        if len(measure_definitions) != 1:
            status = "invalid"
            issues.append("conflicting_measure_fields")
    for fields, description in ((("reference_group_id", "other_group_id"), "reference_group"),
                                (("candidate_group_id", "treatment_group_id"), "treatment_group")):
        values = [mapping[k] for k in fields if mapping.get(k) is not None]
        if len(values) > 1 and values[0] != values[1]:
            status = "invalid"
            issues.append("conflicting_" + description + "_ids")
    for fields, description in ((("estimate", "value", "paramValue"), "estimate"),
                                (("ci_low", "ciLowerLimit"), "ci_lower"),
                                (("ci_high", "ciUpperLimit"), "ci_upper"),
                                (("ci_pct", "ciPctValue"), "ci_percent")):
        supplied = [normalize_quantity(mapping[k], locale=locale) for k in fields if k in mapping]
        signatures = {(item["status"], item.get("value"), item.get("comparator"), item.get("unit")) for item in supplied}
        if len(signatures) > 1:
            status = "invalid"
            issues.append("conflicting_" + description + "_fields")
    if measure is None:
        status = _status(status, "unsupported")
        issues.append("effect_measure_not_in_supported_subset")
    if point.get("kind") == "range" or point.get("comparator") not in ("=", "~"):
        status = _status(status, "ambiguous")
        issues.append("point_estimate_is_not_exact_scalar")
    if measure in _RATIOS:
        if point.get("value") is not None and Decimal(point["value"]) <= 0:
            status = "invalid"
            issues.append("ratio_estimate_must_be_positive")
        if point.get("unit") != "1":
            status = "invalid"
            issues.append("ratio_requires_dimensionless_unit")
    ci = mapping.get("confidence_interval")
    ci = ci if isinstance(ci, dict) else {}
    lower = mapping.get("ci_low", mapping.get("ciLowerLimit", ci.get("lower")))
    upper = mapping.get("ci_high", mapping.get("ciUpperLimit", ci.get("upper")))
    pct = mapping.get("ci_pct", mapping.get("ciPctValue", ci.get("percent")))
    level = mapping.get("confidence_level", ci.get("level"))
    sides = mapping.get("ci_sides", mapping.get("ciNumSides", ci.get("sides")))
    if sides is not None and str(sides).upper().replace("-", "_").replace(" ", "_") not in {"TWO_SIDED", "ONE_SIDED"}:
        status = "invalid"
        issues.append("confidence_interval_sides_unrecognized")
    interval = None
    interval_valid = False
    if any(v is not None for v in (lower, upper, pct, level, sides)):
        lo = normalize_quantity(lower, unit, locale=locale)
        hi = normalize_quantity(upper, unit, locale=locale)
        confidence = normalize_quantity(pct if pct is not None else level, locale=locale)
        if pct is not None and confidence.get("unit") not in (None, "%"):
            confidence.update(status="invalid", issues=confidence["issues"] + ["confidence_percent_unit_invalid"])
        if pct is None and level is not None and confidence["value"] is not None:
            if confidence.get("unit") == "%":
                pass
            elif confidence.get("unit") in (None, "1") and Decimal(0) < Decimal(confidence["value"]) < Decimal(1):
                with localcontext() as ctx:
                    ctx.prec = 200
                    confidence["value"] = _decimal_text(Decimal(confidence["value"]) * 100)
            else:
                confidence.update(status="invalid", issues=confidence["issues"] + ["confidence_level_must_be_fraction"])
        if pct is not None and level is not None:
            alternative = normalize_quantity(level, locale=locale)
            alternative_percent = None
            if alternative["status"] == "normalized" and alternative.get("value") is not None and alternative.get("comparator") == "=":
                level_value = Decimal(alternative["value"])
                if alternative.get("unit") == "%" and 0 < level_value < 100:
                    alternative_percent = level_value
                elif alternative.get("unit") in (None, "1") and 0 < level_value < 1:
                    with localcontext() as ctx:
                        ctx.prec = 200
                        alternative_percent = level_value * 100
            if alternative_percent is None or confidence.get("value") is None or Decimal(confidence["value"]) != alternative_percent:
                status = "invalid"
                issues.append("conflicting_confidence_definitions")
        checks = [lo, hi, confidence]
        for item in checks:
            status = _status(status, item["status"])
            issues.extend(item["issues"])
        if all(item["status"] == "normalized" and item.get("value") is not None for item in checks):
            a, b, p = (Decimal(item["value"]) for item in checks)
            exact = lo.get("comparator") == hi.get("comparator") == confidence.get("comparator") == "="
            interval_valid = bool(a < b and 0 < p < 100 and exact and
                                  (measure not in _RATIOS or a > 0) and
                                  (point["value"] is None or a <= Decimal(point["value"]) <= b))
            if not interval_valid:
                status = "invalid"
                issues.append("invalid_confidence_interval")
        interval = dict(lower=lo.get("value"), upper=hi.get("value"), confidence_percent=confidence.get("value"),
                        unit=point.get("unit"), sides=sides, mathematically_valid=interval_valid)
        if sides is None:
            issues.append("confidence_interval_sides_unspecified")
    context_keys = ("endpoint", "outcome", "timeframe", "population", "cohort", "study", "nct", "protocol_id",
                    "arm_id", "candidate_group_id", "other_group_id", "reference_group_id", "treatment_group_id",
                    "group_ids_in_source_order", "direction", "analysis_population", "line_of_therapy", "effect_scope",
                    "candidate_arm", "other_arm", "source")
    context = {k: deepcopy(mapping[k]) for k in context_keys if k in mapping}
    p_value = None
    if "p_value" in mapping or "pValue" in mapping:
        p_value = normalize_quantity(mapping.get("p_value", mapping.get("pValue")), "1", locale=locale)
        if p_value.get("kind") == "range":
            p_value.update(status="ambiguous", issues=p_value["issues"] + ["p_value_range_not_scalar"])
        if p_value.get("value") is not None and not 0 <= Decimal(p_value["value"]) <= 1:
            p_value.update(status="invalid", issues=p_value["issues"] + ["p_value_out_of_range"])
        status = _status(status, p_value["status"])
        issues.extend(p_value["issues"])
    if not any(k in context for k in ("reference_group_id", "other_group_id", "other_arm")):
        issues.append("reference_group_unspecified")
    return _result(mapping, status, point.get("value"), issues, measure=measure, raw_measure=measure_raw,
                   unit=point.get("unit"), point=point, confidence_interval=interval,
                   interval_valid=interval_valid, p_value=p_value, context=context,
                   null_value="1" if measure in _RATIOS else "0" if measure else None, benefit=None)


_MONTHS = {}
for _n, _names in enumerate((
    ("january", "jan", "январь", "января"), ("february", "feb", "февраль", "февраля"),
    ("march", "mar", "март", "марта"), ("april", "apr", "апрель", "апреля"),
    ("may", "май", "мая"), ("june", "jun", "июнь", "июня"),
    ("july", "jul", "июль", "июля"), ("august", "aug", "август", "августа"),
    ("september", "sep", "sept", "сентябрь", "сентября"), ("october", "oct", "октябрь", "октября"),
    ("november", "nov", "ноябрь", "ноября"), ("december", "dec", "декабрь", "декабря")), 1):
    for _name in _names:
        _MONTHS[_name] = _n


def _date_result(raw, year, month=None, day=None):
    try:
        first = date(year, month or 1, day or 1)
        last = date(year, month or 12, day or calendar.monthrange(year, month or 12)[1])
    except (ValueError, OverflowError):
        return _result(raw, "invalid", issues=["invalid_calendar_date"], precision=None)
    precision = "day" if day is not None else "month" if month is not None else "year"
    value = f"{year:04d}" + (f"-{month:02d}" if month is not None else "") + (f"-{day:02d}" if day is not None else "")
    return _result(raw, value=value, precision=precision, lower_bound=first.isoformat(), upper_bound=last.isoformat())


def normalize_date(value, *, date_order=None):
    """Keep partial-date precision; no current date, century, or timezone is guessed."""
    raw = deepcopy(value)
    if date_order is not None and str(date_order).upper() not in {"DMY", "MDY", "YMD"}:
        return _result(raw, "invalid", issues=["invalid_date_order"])
    if isinstance(value, dict):
        if set(value) != {"start", "end"}:
            return _result(raw, "unsupported", issues=["date_interval_requires_start_and_end"])
        start = normalize_date(value["start"], date_order=date_order)
        end = normalize_date(value["end"], date_order=date_order)
        status = _status(start["status"], end["status"])
        issues = start["issues"] + end["issues"]
        if start.get("lower_bound") and end.get("upper_bound") and start["lower_bound"] > end["upper_bound"]:
            status = "invalid"
            issues.append("reversed_date_interval")
        return _result(raw, status, issues=issues, precision="interval", start=start, end=end,
                       lower_bound=start.get("lower_bound"), upper_bound=end.get("upper_bound"))
    if isinstance(value, datetime):
        value = value.isoformat()
    elif isinstance(value, date):
        value = value.isoformat()
    if value is None or isinstance(value, str) and value.strip().casefold() in _MISSING:
        return _result(raw, "unsupported", issues=["missing_date"], precision=None)
    if not isinstance(value, str) or len(value) > 160:
        return _result(raw, "invalid", issues=["date_requires_short_string"], precision=None)
    text = value.strip()
    match = re.fullmatch(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", text)
    if match:
        return _date_result(raw, *[int(v) if v is not None else None for v in match.groups()])
    timestamp = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[Tt ](\d{2}:\d{2}(?::\d{2})?)([.,]\d+)?([Zz]|[+-]\d{2}:?\d{2})?", text)
    if timestamp:
        suffix = timestamp[4]
        try:
            datetime.fromisoformat(timestamp[1] + "T" + timestamp[2])
        except (ValueError, OverflowError):
            return _result(raw, "invalid", issues=["invalid_timestamp"], precision="datetime")
        if suffix in (None, "-00:00", "-0000"):
            return _result(raw, "ambiguous", value=text, issues=["timestamp_timezone_unspecified"], precision="datetime", timezone=None)
        try:
            zoned = datetime.fromisoformat(timestamp[1] + "T" + timestamp[2] + ("+00:00" if suffix.lower() == "z" else suffix))
            utc = zoned.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            return _result(raw, "invalid", issues=["invalid_timestamp"], precision="datetime")
        fraction = (timestamp[3] or "").replace(",", ".")
        normalized = utc.isoformat(timespec="seconds")[:-6] + fraction + "Z"
        return _result(raw, value=normalized, precision="datetime", timezone="UTC", original_offset=suffix,
                       fractional_digits=max(0, len(fraction) - 1), lower_bound=normalized, upper_bound=normalized)
    numeric = re.fullmatch(r"(\d{1,4})[./-](\d{1,2})[./-](\d{1,4})", text)
    if numeric:
        a, b, c = numeric.groups()
        orders = [str(date_order).upper()] if date_order else ["YMD"] if len(a) == 4 else ["DMY", "MDY"]
        choices = {}
        for order in orders:
            vals = dict(zip(order, (a, b, c)))
            if len(vals["Y"]) != 4:
                continue
            row = _date_result(raw, int(vals["Y"]), int(vals["M"]), int(vals["D"]))
            if row["status"] == "normalized":
                choices[row["value"]] = row
        if len(choices) == 1:
            return next(iter(choices.values()))
        if len(choices) > 1:
            return _result(raw, "ambiguous", issues=["day_month_order_ambiguous"], precision="day", alternatives=sorted(choices))
        return _result(raw, "invalid" if len(a) == 4 or len(c) == 4 else "ambiguous",
                       issues=["invalid_calendar_date" if len(a) == 4 or len(c) == 4 else "two_digit_year_has_no_century"], precision=None)
    named = re.fullmatch(r"(?:(\d{1,2})\s+)?([A-Za-zА-Яа-яЁё]+)\.?\s+(\d{4})", text)
    if named and named[2].casefold() in _MONTHS:
        return _date_result(raw, int(named[3]), _MONTHS[named[2].casefold()], int(named[1]) if named[1] else None)
    named = re.fullmatch(r"([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", text)
    if named and named[1].casefold() in _MONTHS:
        return _date_result(raw, int(named[3]), _MONTHS[named[1].casefold()], int(named[2]))
    return _result(raw, "unsupported", issues=["date_syntax_not_in_supported_subset"], precision=None)


_CURRENCIES = set("RUB USD EUR GBP CNY JPY CHF CAD AUD INR KRW BRL TRY KZT HKD SGD NZD SEK NOK DKK PLN AED SAR ZAR UAH UZS BYN RUR SUR".split())
_MONEY_MARKS = {"₽": ("RUB",), "руб": ("RUB",), "руб.": ("RUB",), "рублей": ("RUB",),
                "rubles": ("RUB",), "roubles": ("RUB",), "€": ("EUR",), "US$": ("USD",),
                "C$": ("CAD",), "A$": ("AUD",), "$": ("USD", "CAD", "AUD", "NZD", "SGD", "HKD"),
                "¥": ("JPY", "CNY"), "￥": ("JPY", "CNY"), "£": ("GBP", "EGP", "LBP"), "GB£": ("GBP",)}
_MAGNITUDES = {"thousand": "1000", "thousands": "1000", "тыс": "1000", "тыс.": "1000", "тысяч": "1000",
               "million": "1000000", "millions": "1000000", "млн": "1000000", "млн.": "1000000",
               "billion": "1000000000", "billions": "1000000000", "млрд": "1000000000", "млрд.": "1000000000"}


def _currency(raw):
    if raw is None:
        return None
    text = str(raw).strip()
    if text.upper() in _CURRENCIES:
        return (text.upper(),)
    if text in _MONEY_MARKS:
        return _MONEY_MARKS[text]
    return next((v for k, v in _MONEY_MARKS.items() if k.casefold() == text.casefold()), None)


def normalize_money(value, currency=None, *, locale=None, as_of=None, price_basis=None):
    """Normalize amount/currency only; exchange rates and price bases are not inferred."""
    raw = deepcopy(value)
    if isinstance(value, dict):
        locale = value.get("locale") if locale is None else locale
        currency = value.get("currency", currency)
        as_of = value.get("as_of", value.get("date", as_of))
        price_basis = value.get("price_basis", price_basis)
        value = value.get("amount", value.get("value"))
    amount = str(value).strip() if value is not None else ""
    originally_numeric = isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)
    markers = []
    # Match long tokens first: US$ must not be reduced to ambiguous $.
    labels = sorted((*_MONEY_MARKS, *_CURRENCIES), key=len, reverse=True)
    alternatives = "|".join(re.escape(v) for v in labels)
    prefix = re.match(r"^(" + alternatives + r")\s*", amount, re.I)
    if prefix:
        markers.append(_currency(prefix[1]))
        amount = amount[prefix.end():].strip()
    suffix = re.search(r"\s*(" + alternatives + r")$", amount, re.I)
    if suffix:
        markers.append(_currency(suffix[1]))
        amount = amount[:suffix.start()].strip()
    scale = Decimal(1)
    magnitude = re.search(r"\s+(" + "|".join(re.escape(v) for v in sorted(_MAGNITUDES, key=len, reverse=True)) + r")$", amount, re.I)
    if magnitude:
        scale = Decimal(_MAGNITUDES[magnitude[1].casefold()])
        amount = amount[:magnitude.start()].strip()
    number = normalize_quantity(value if originally_numeric else amount, locale=locale)
    status = number["status"]
    issues = list(number["issues"])
    if number.get("unit") is not None or number.get("inline_unit"):
        status = "invalid"
        issues.append("unparsed_money_suffix")
    supplied = _currency(currency)
    if currency is not None and supplied is None:
        status = _status(status, "unsupported")
        issues.append("currency_not_in_supported_subset")
    candidates = set(supplied) if supplied else None
    for marker in markers:
        if marker is not None:
            candidates = candidates.intersection(marker) if candidates is not None else set(marker)
    candidates = candidates if candidates is not None else set()
    if (supplied or markers) and not candidates:
        status = "invalid"
        issues.append("conflicting_currency_markers")
    elif len(candidates) > 1:
        status = _status(status, "ambiguous")
        issues.append("currency_symbol_ambiguous")
    elif not candidates:
        status = _status(status, "ambiguous")
        issues.append("currency_unspecified")
    code = next(iter(candidates)) if len(candidates) == 1 else None
    if code in {"RUR", "SUR"}:
        issues.append("historical_currency_not_converted")
    with localcontext() as ctx:
        ctx.prec = 200
        result_value = _decimal_text(Decimal(number["value"]) * scale) if number.get("value") is not None else None
        lower = _decimal_text(Decimal(number["lower"]) * scale) if number.get("lower") is not None else None
        upper = _decimal_text(Decimal(number["upper"]) * scale) if number.get("upper") is not None else None
    normalized_date = normalize_date(as_of) if as_of is not None else None
    if normalized_date and normalized_date["status"] != "normalized":
        status = _status(status, normalized_date["status"])
        issues.extend("as_of:" + issue for issue in normalized_date["issues"])
    out = _result(raw, status, result_value, issues, currency=code, currency_alternatives=sorted(candidates) if len(candidates) > 1 else [],
                  comparator=number.get("comparator"), magnitude_multiplier=_decimal_text(scale),
                  price_basis=deepcopy(price_basis), as_of=normalized_date,
                  currency_conversion=None)
    if number.get("kind") == "range":
        out.update(lower=lower, upper=upper, kind="range")
    return out


def normalize_population(mapping, *, locale=None):
    """Keep count meanings and analysis populations separate, including zero vs unknown."""
    if not isinstance(mapping, dict):
        return _result(mapping, "invalid", issues=["population_requires_object"])
    locale = mapping.get("locale") if locale is None else locale
    fields = ("count", "n", "n_total", "enrollment", "affected", "at_risk", "denominator", "numerator",
              "participants", "events", "person_years", "value")
    counts = {}
    status = "normalized"
    issues = []
    for key in fields:
        if key not in mapping:
            continue
        item = normalize_quantity(mapping[key], locale=locale)
        if item["status"] == "normalized":
            if item.get("value") is None or item.get("comparator") != "=" or item.get("inline_unit"):
                item.update(status="ambiguous", issues=item["issues"] + ["population_count_not_exact_scalar"])
            elif Decimal(item["value"]) < 0 or key != "person_years" and Decimal(item["value"]) != Decimal(item["value"]).to_integral_value():
                item.update(status="invalid", issues=item["issues"] + ["population_count_must_be_nonnegative_integer"])
        counts[key] = item
        status = _status(status, item["status"])
        issues.extend(f"{key}:{issue}" for issue in item["issues"])
    if not counts:
        status = "unsupported"
        issues.append("population_counts_missing")
    if all(key in counts and counts[key].get("value") is not None for key in ("affected", "at_risk")):
        if Decimal(counts["affected"]["value"]) > Decimal(counts["at_risk"]["value"]):
            status = "invalid"
            issues.append("affected_exceeds_at_risk")
        if Decimal(counts["at_risk"]["value"]) == 0:
            issues.append("zero_denominator_no_rate")
    unit_raw = mapping.get("count_unit", mapping.get("unit"))
    unit = _resolve_unit(unit_raw) if unit_raw is not None else None
    if unit_raw is not None and (unit is None or unit.dimension not in {"participant_count", "event_count", "cell_count"}):
        status = _status(status, "unsupported")
        issues.append("population_count_unit_not_in_subset")
    if unit_raw is None and not any(k in mapping for k in ("participants", "events", "person_years")):
        issues.append("count_unit_unspecified")
    context = {k: deepcopy(v) for k, v in mapping.items() if k not in fields}
    if not any(k in mapping for k in ("population_id", "cohort_id", "frame_id", "analysis_population")):
        issues.append("population_identity_unspecified")
    return _result(mapping, status, issues=issues, counts={k: v.get("value") for k, v in counts.items()},
                   count_details=counts, count_unit=unit.code if unit else None, context=context,
                   unique_patients=None, pooled_population=None)


_NAMESPACES = {
    "chembl": "chembl", "pubchem.cid": "pubchem.cid", "pubchem compound": "pubchem.cid", "cid": "pubchem.cid",
    "pubchem.sid": "pubchem.sid", "pubchem substance": "pubchem.sid", "sid": "pubchem.sid",
    "rxnorm": "rxnorm", "rxcui": "rxnorm", "ncit": "ncit", "nci thesaurus": "ncit",
    "mesh": "mesh", "mondo": "mondo", "doid": "doid", "disease ontology": "doid",
    "hgnc": "hgnc", "uniprot": "uniprot", "uniprotkb": "uniprot", "atc": "atc",
    "meddra": "meddra", "umls": "umls", "umls.cui": "umls", "cui": "umls",
    "nct": "clinicaltrials.gov", "ctgov": "clinicaltrials.gov", "clinicaltrials.gov": "clinicaltrials.gov",
    "pmid": "pmid", "pubmed": "pmid", "doi": "doi", "chebi": "chebi", "ensembl": "ensembl",
}
_UNIPROT = r"(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})(?:-[1-9][0-9]*)?"
_ID_PATTERNS = {
    "chembl": r"CHEMBL[0-9]+", "pubchem.cid": r"[0-9]+", "pubchem.sid": r"[0-9]+", "rxnorm": r"[0-9]+",
    "ncit": r"C[0-9]+", "mesh": r"(?:[DCQT](?:[0-9]{6}|[0-9]{9})|M(?:[0-9]{7}|[0-9]{9}))",
    "mondo": r"[0-9]{7}", "doid": r"[0-9]{1,7}", "hgnc": r"[0-9]+", "uniprot": _UNIPROT,
    "atc": r"[ABCDGHJLMNPRSV](?:[0-9]{2}(?:[A-Z](?:[A-Z](?:[0-9]{2})?)?)?)?", "meddra": r"[0-9]{8}",
    "umls": r"C[0-9]{7}", "clinicaltrials.gov": r"NCT[0-9]{8}", "pmid": r"[0-9]+",
    "doi": r"10\.[0-9]{4,9}/[^\s]+", "chebi": r"[0-9]+", "ensembl": r"ENS[A-Z]*[GTP][0-9]{11}(?:\.[0-9]+)?",
}


def normalize_identifier(value, namespace=None):
    """Namespace-aware syntax normalization, explicitly without existence validation."""
    raw = deepcopy(value)
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return _result(raw, "invalid", issues=["identifier_requires_string_or_scoped_integer"], namespace=None, canonical=None)
    text = str(value).strip()
    if not text or len(text) > 300 or any(unicodedata.category(x).startswith("C") for x in text):
        return _result(raw, "invalid", issues=["invalid_identifier_text"], namespace=None, canonical=None)
    explicit = _NAMESPACES.get(str(namespace).strip().casefold()) if namespace is not None else None
    if namespace is not None and explicit is None:
        if re.fullmatch(r"research\.[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", str(namespace)) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. /+-]{0,159}", text):
            return _result(raw, value=text, namespace=str(namespace), canonical=str(namespace) + ":" + text,
                           validation="opaque_scoped_syntax", entity_kind=None, issues=["identity_requires_evidence"])
        return _result(raw, "unsupported", value=text, issues=["namespace_not_in_supported_subset"], namespace=namespace, canonical=None)
    inferred = None
    if text.lower().startswith(("https://", "http://")):
        parsed = urlparse(text)
        host = (parsed.hostname or "").casefold()
        path = unquote(parsed.path).strip("/")
        if parsed.query or parsed.fragment:
            return _result(raw, "unsupported", issues=["identifier_url_has_query_or_fragment"], namespace=explicit, canonical=None)
        if host in {"doi.org", "dx.doi.org"}:
            inferred, text = "doi", path
        elif host == "pubmed.ncbi.nlm.nih.gov":
            inferred, text = "pmid", path
        elif host == "clinicaltrials.gov" and path.startswith("study/"):
            inferred, text = "clinicaltrials.gov", path.removeprefix("study/")
        elif host == "pubchem.ncbi.nlm.nih.gov" and path.startswith(("compound/", "substance/")):
            kind, text = path.split("/", 1)
            inferred = "pubchem.cid" if kind == "compound" else "pubchem.sid"
        elif host == "identifiers.org" and "/" in path:
            first, rest = path.split("/", 1)
            inferred, text = _NAMESPACES.get(first.casefold()), rest
        else:
            return _result(raw, "unsupported", issues=["identifier_url_not_in_supported_subset"], namespace=explicit, canonical=None)
    prefix = re.fullmatch(r"([A-Za-z][A-Za-z0-9 ._-]*)\s*[:=]\s*(.+)", text)
    if prefix:
        prefix_ns = _NAMESPACES.get(prefix[1].casefold())
        if prefix_ns:
            inferred, text = prefix_ns, prefix[2].strip()
        elif prefix[1].casefold() == "pubchem":
            return _result(raw, "ambiguous", value=prefix[2], namespace=None, canonical=None,
                           issues=["pubchem_cid_or_sid_unspecified"], alternatives=["pubchem.cid", "pubchem.sid"])
    spaced = re.fullmatch(r"PubChem\s+(CID|SID)\s*:?\s*(\d+)", text, re.I)
    if spaced:
        inferred, text = "pubchem." + spaced[1].lower(), spaced[2]
    if explicit and inferred and explicit != inferred:
        return _result(raw, "invalid", value=text, namespace=explicit, canonical=None, issues=["namespace_conflict"])
    chosen = explicit or inferred
    if chosen is None:
        if re.fullmatch(r"NCT\d+", text, re.I):
            chosen = "clinicaltrials.gov"
        elif re.fullmatch(r"CHEMBL\d+", text, re.I):
            chosen = "chembl"
        elif re.fullmatch(r"10\.[0-9]{4,9}/[^\s]+", text, re.I):
            chosen = "doi"
        elif re.fullmatch(r"C\d{7}", text, re.I):
            return _result(raw, "ambiguous", value=text, namespace=None, canonical=None,
                           issues=["ncit_or_umls_namespace_unspecified"], alternatives=["ncit", "umls"])
        elif re.fullmatch(_UNIPROT, text, re.I):
            chosen = "uniprot"
        elif text.isdigit():
            return _result(raw, "ambiguous", value=text, namespace=None, canonical=None, issues=["numeric_identifier_namespace_unspecified"])
        else:
            return _result(raw, "unsupported", value=text, namespace=None, canonical=None, issues=["identifier_namespace_unspecified"])
    if chosen in {"mondo", "doid", "hgnc", "chebi"}:
        text = re.sub(r"^" + chosen + r"[:_]", "", text, flags=re.I)
    elif chosen in {"clinicaltrials.gov", "chembl", "ncit", "mesh", "umls", "uniprot", "atc", "ensembl"}:
        text = text.upper()
    elif chosen == "doi":
        text = text.casefold()
    if not re.fullmatch(_ID_PATTERNS[chosen], text):
        return _result(raw, "invalid", value=text, namespace=chosen, canonical=None, issues=["identifier_syntax_invalid"])
    out = _result(raw, value=text, namespace=chosen, canonical=chosen + ":" + text,
                  validation="syntax_only", entity_kind=None, issues=[])
    if chosen == "uniprot" and "-" in text:
        out.update(base_accession=text.rsplit("-", 1)[0], isoform=text.rsplit("-", 1)[1])
    if chosen == "atc":
        out["hierarchy_level"] = {1: 1, 3: 2, 4: 3, 5: 4, 7: 5}[len(text)]
    if chosen == "meddra":
        out["requires_licensed_terminology"] = True
    return out
