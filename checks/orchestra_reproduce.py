"""Offline audit of an exported research run; no model or network is invoked.

Verifies hash lineage, exact quotes and independently recomputes point estimates
from original registry counts. It does NOT certify semantic/clinical correctness.
"""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def reproduce(directory):
    root = Path(directory)
    state = json.loads((root / "state.json").read_text())
    events = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines() if line]
    errors = []
    previous = ""
    for seq, stored in enumerate(events, 1):
        event = dict(stored)
        sha = event.pop("hash")
        if event["seq"] != seq or event["previous_hash"] != previous or digest(event) != sha:
            errors.append("journal integrity at " + str(seq))
        previous = sha
    if not events or len(events) != state["version"]:
        errors.append("journal/state version mismatch")
    artifacts = {}
    for path in (root / "artifacts").glob("*.json"):
        value = json.loads(path.read_text())
        if digest(value) != path.stem:
            errors.append("artifact hash mismatch " + path.stem)
        artifacts[path.stem] = value
    expected = set(state["artifact_ids"]) | {s["raw_hash"] for s in state["sources"].values()}
    errors.extend("missing artifact " + key for key in expected-set(artifacts))
    source_checks = 0
    for source in state["sources"].values():
        source_checks += 1
        if digest(source["content"]) != source["content_hash"]:
            errors.append("source content mismatch " + source["id"])
    quote_checks = 0
    for gap in state["gaps"].values():
        for evidence in gap["evidence"]:
            quote_checks += 1
            source = state["sources"].get(evidence["source_id"])
            if not source or evidence["quote"] not in source["content"] or evidence["source_hash"] != source["raw_hash"]:
                errors.append("unverifiable quotation " + gap["domain"])
    arithmetic = []
    for action in state["actions"]:
        result = artifacts.get(action["result_hash"], {})
        raw_hash = result.get("data", {}).get("raw_hash")
        if raw_hash and raw_hash not in artifacts:
            errors.append("missing full search/inspection source response " + raw_hash)
        if action["tool"] != "calculation.registry_safety" or action["status"] != "ok":
            continue
        args, data = action["arguments"], result["data"]
        source = state["sources"][args["source_id"]]
        raw = artifacts[source["raw_hash"]]
        groups = {g["id"]: g for g in raw["resultsSection"]["adverseEventsModule"]["eventGroups"]}
        # Independently resolve original references from raw registry data;
        # do not trust a model title or the production calculator's resolver.
        def exact_group(reference):
            if reference in groups:
                return reference
            matches = [key for key, value in groups.items() if value.get("title") == reference]
            if len(matches) != 1:
                raise ValueError("ambiguous original group reference")
            return matches[0]
        try:
            treatment_id, control_id = exact_group(args["treatment_group"]), exact_group(args["comparator_group"])
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if treatment_id == control_id:
            errors.append("same group compared with itself")
        treatment, control = groups[treatment_id], groups[control_id]
        expected_paths = [f"resultsSection.adverseEventsModule.eventGroups[id={key}]" for key in (treatment_id, control_id)]
        if data.get("input_paths") != expected_paths:
            errors.append("resolved registry path mismatch")
        prefix = args["category"]
        a, n = treatment[prefix+"NumAffected"], treatment[prefix+"NumAtRisk"]
        c, m = control[prefix+"NumAffected"], control[prefix+"NumAtRisk"]
        first, second = Decimal(a)/Decimal(n), Decimal(c)/Decimal(m)
        checks = {"risk_treatment": first, "risk_comparator": second, "risk_difference": first-second,
                  "risk_ratio": first/second if second else None}
        for key, value in checks.items():
            if value is None:
                if data[key] is not None:
                    errors.append("undefined ratio replaced by value")
            elif abs(Decimal(str(data[key]))-value) > Decimal("1e-12"):
                errors.append("arithmetic mismatch " + key)
        for key, expected_value in [("events_treatment", a), ("n_treatment", n), ("events_comparator", c), ("n_comparator", m),
                                    ("treatment", treatment["title"]), ("comparator", control["title"])]:
            if data[key] != expected_value:
                errors.append("input/arm binding mismatch " + key)
        arithmetic.append({"source_id": source["id"], "category": prefix, "n_treatment": n, "n_comparator": m,
                           "risk_difference": str(first-second), "risk_ratio": str(first/second) if second else None})
    responses = [a for a in artifacts.values() if isinstance(a, dict) and "request_hash" in a and "backend" in a and "content" in a]
    measured = [a for a in responses if a.get("metered")]
    outcome = {"run_id": state["run_id"], "passed": not errors, "errors": errors, "events": len(events),
               "artifacts": len(artifacts), "source_hash_checks": source_checks, "exact_quote_checks": quote_checks,
               "model_receipts": len(responses), "metered_model_receipts": len(measured),
               "metered_input_tokens": sum(a["input_tokens"] for a in measured),
               "metered_output_tokens": sum(a["output_tokens"] for a in measured),
               "independent_decimal_point_estimates": arithmetic, "network_calls": 0, "model_calls": 0,
               "scope": "offline artifact/journal/quote audit and independent point arithmetic; not clinical validation or LLM rerun"}
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory")
    parser.add_argument("--out")
    args = parser.parse_args()
    result = reproduce(args.directory)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text)
    print(text)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
