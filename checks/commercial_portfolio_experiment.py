#!/usr/bin/env python3
"""Replay the explicit synthetic portfolio intervention benchmark, without I/O elsewhere.

Run with the isolated project's interpreter and RADAR_DATA. No network, database,
service writes, timestamps, inferred budget requests or candidate data are used.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from commercial_intelligence import set_parameter
from commercial_portfolio import portfolio_from_cases

INPUT_KEYS = ("entries", "budget", "capacities", "objective", "allow_conditional")
CHANGES = {
    "price_A_20000": {"inputs.net_price_rub": 20000},
    "license_A_false": {"gates.license_ru": False},
    "unit_capacity_A_1": {"inputs.unit_capacity_monthly": 1},
}


def experiment(fixture, input_reference):
    """Baseline plus one-at-a-time changes to the fixture's entry A."""
    if not isinstance(fixture, dict) or fixture.get("synthetic") is not True:
        raise ValueError("This benchmark requires an explicitly synthetic fixture.")
    missing = [key for key in INPUT_KEYS if key not in fixture]
    if missing:
        raise ValueError("Missing portfolio input keys: " + ", ".join(missing))
    if (not isinstance(fixture["entries"], list)
            or sum(entry.get("id") == "A" for entry in fixture["entries"]) != 1):
        raise ValueError("The synthetic benchmark requires exactly one portfolio entry A.")

    def evaluate(payload):
        return portfolio_from_cases(**{key: payload[key] for key in INPUT_KEYS})

    variants = {"baseline": evaluate(fixture)}
    for label, changes in CHANGES.items():
        altered = deepcopy(fixture)
        candidate = next(entry for entry in altered["entries"] if entry["id"] == "A")
        for path, value in changes.items():
            candidate["case"] = set_parameter(candidate["case"], path, value)
        variants[label] = evaluate(altered)
    return {
        "synthetic": True,
        "input_fixture": input_reference,
        "variants": variants,
        "changes": deepcopy(CHANGES),
        "claim": "Integration arithmetic and admission checks only; no candidate sales validation",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Explicit synthetic portfolio JSON fixture")
    parser.add_argument("--output", required=True, help="Explicit report JSON destination")
    args = parser.parse_args()
    source = Path(args.input).resolve()
    destination = Path(args.output).resolve()
    if source == destination:
        raise ValueError("Input and output paths must differ.")
    try:
        reference = source.relative_to(ROOT).as_posix()
    except ValueError:
        reference = str(source)
    fixture = json.loads(source.read_text(encoding="utf-8"))
    report = experiment(fixture, reference)
    serialized = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(serialized, encoding="utf-8")
    print(json.dumps({
        "output": str(destination),
        "report_sha256": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
        "choices": {
            name: result["optimization"]["optimal"]["selected"]
            for name, result in report["variants"].items()
        },
        "status": "synthetic_integration_not_sales_validation",
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
