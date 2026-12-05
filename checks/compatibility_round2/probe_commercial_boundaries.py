"""Synthetic offline cross-module sign/unknown boundary probe.

No candidate evidence, model inference, network, database or production write.
The unified projection seam receives explicit synthetic upstream-valid flags;
this isolates economic projection and does not qualify clinical validation.
Run test_commercial_round2 through checks/compatibility_round2/run_offline.py.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path

import commercial_intelligence as ci
from commercial_examples import synthetic_case
from commercial_portfolio import portfolio_from_cases
import unified_decision as ud

BASE_PIN = "b1c48f6080d4ab053ed545072b7d8e1476258b21"


def case_for_margin(margin=0, *, metric="npv", missing=None, gate_unknown=False, gate_blocked=False):
    case = synthetic_case()
    case["scope"].update(candidate_id="synthetic-commercial-round2",
                         name="Synthetic commercial round 2",
                         cohort_id="synthetic-fixed-course")
    case["model"].update(horizon_months=12, decision_metric=metric)
    for name, value in {
        "net_price_rub": 100 + margin,
        "variable_cost_rub": 100,
        "fixed_cost_monthly_rub": 0,
        "development_cost_monthly_rub": 0,
        "upfront_rub": 0,
        "annual_discount_rate": 0,
    }.items():
        case = ci.set_parameter(case, "inputs." + name, value,
                                "Synthetic exact arithmetic boundary; not pharmaceutical data")
    if metric == "rnpv":
        case["risk_paths"] = {
            "mutually_exclusive_exhaustive": True,
            "paths": [{
                "id": "synthetic-only-path",
                "probability": ci.assumption(1, "fraction", "Synthetic exhaustive unit-test path"),
                "uses_operating_ledger": True,
                "stage_flows": [],
            }],
        }
    if missing == "risk_paths":
        case.pop("risk_paths", None)
    elif missing:
        case["inputs"][missing] = ci.unknown(ci.INPUT_UNITS[missing])
    if gate_unknown:
        case["gates"]["license_ru"] = ci.unknown("boolean")
    if gate_blocked:
        case["gates"]["license_ru"] = ci.assumption(False, "boolean", "Synthetic blocked right")
    return case


def project(case, *, clinical_hold=False):
    original = deepcopy(case)
    report = ci.evaluate_case(case)
    card = {
        "key": case["scope"]["candidate_id"],
        "name": case["scope"]["name"],
        "conditions": ["Synthetic fixed cohort"],
        "evidence": {"as_of": case["scope"]["as_of"]},
        "research_scope": {"query": {
            "end": case["scope"]["as_of"],
            "semantic_query": {"retrieval": {"market_countries": ["RU"]}},
        }},
        "normalization": {
            "identity_status": "resolved",
            "canonical_id": "synthetic-only",
            "manifest": {"basis": "synthetic projection-boundary fixture"},
            "bundle_sha256": hashlib.sha256(b"synthetic-normalization-placeholder").hexdigest(),
            "resolution_ids": ["synthetic-only"],
        },
        "clinical_intelligence": {
            "contract_hash": "synthetic-no-clinical-claim",
            "calculations": [],
            "criterion_research": {"tasks": []},
        },
        "commercial": report,
        "triage": {"bucket": "hold"} if clinical_hold else {},
        "policy": {
            "leader": case["model"]["route"],
            "eligible_routes": [case["model"]["route"]],
            "text": "Synthetic prior conditional route text",
            "scenarios": [{"id": case["model"]["route"], "robust": True,
                           "admission": {"ready_for_review": True}}],
        },
    }
    # Upstream validation is a synthetic seam input, not a medical assertion.
    unified = ud._project(card, {"valid": True, "errors": []}, True, [],
                          {"provenance_conflicts": []})
    route = next(r for r in unified["routes"]
                 if r["route"] == case["model"]["route"])
    ud._apply_policy(card, unified)
    portfolio = portfolio_from_cases(
        [{"id": "synthetic", "case": case, "budget_cost_rub": 1, "resources": {}}],
        budget=1, capacities={}, objective=case["model"]["decision_metric"],
        allow_conditional=True)
    return {
        "metric": case["model"]["decision_metric"],
        "npv_rub": report["finance"]["npv_rub"],
        "rnpv_rub": report["finance"]["rnpv"].get("rnpv_rub"),
        "decision_value_rub": report["finance"]["decision_value_rub"],
        "delivered_units": report["finance"]["delivered_units"],
        "cashflow_rub": report["finance"]["cashflow_rub"],
        "core_action": report["recommendation"]["action_code"],
        "unified_route_status": route["status"],
        "unified_constraints": route["scenario_constraints"],
        "unified_unresolved": route["unresolved"],
        "unified_action": unified["recommendation"]["action_code"],
        "policy_leader": card["policy"]["leader"],
        "policy_eligible_routes": card["policy"]["eligible_routes"],
        "policy_route_robust": card["policy"]["scenarios"][0]["robust"],
        "policy_ready_for_review": card["policy"]["scenarios"][0]["admission"]["ready_for_review"],
        "portfolio_selected": portfolio["optimization"]["optimal"]["selected"],
        "portfolio_optimal_value": portfolio["optimization"]["optimal"]["value"],
        "case_unchanged": case == original,
        "implementation_allowed": [
            report["recommendation"]["implementation_allowed"],
            unified["recommendation"]["implementation_allowed"],
            portfolio["implementation_allowed"],
        ],
        "admission_limit": "Synthetic upstream-valid flags isolate projection; no full-dossier or biomedical qualification.",
    }


def observations():
    return {
        "zero_npv": project(case_for_margin(0)),
        "zero_rnpv": project(case_for_margin(0, metric="rnpv")),
        "negative_npv": project(case_for_margin(-1)),
        "negative_rnpv": project(case_for_margin(-1, metric="rnpv")),
        "positive_npv": project(case_for_margin(1)),
        "positive_rnpv": project(case_for_margin(1, metric="rnpv")),
        "unknown_cost": project(case_for_margin(1, missing="variable_cost_rub")),
        "unknown_rnpv": project(case_for_margin(1, metric="rnpv", missing="risk_paths")),
        "unknown_rights": project(case_for_margin(1, gate_unknown=True)),
        "zero_unknown_rights": project(case_for_margin(0, gate_unknown=True)),
        "zero_blocked_rights": project(case_for_margin(0, gate_blocked=True)),
        "zero_clinical_hold": project(case_for_margin(0), clinical_hold=True),
    }


def receipt(rows):
    stage = Path(__file__).resolve().parents[2]
    paths = [
        "commercial_intelligence.py", "commercial_portfolio.py",
        "commercial_methods.py", "unified_decision.py",
        "science_runtime.py",
        "checks/compatibility_round2/probe_commercial_boundaries.py",
        "test_commercial_round2.py",
    ]
    return {
        "schema": "commercial-round2-projection-probe/1",
        "base_pin": BASE_PIN,
        "input_basis": "synthetic_fixture_only",
        "model_calls": 0, "network_calls": 0, "databases_opened": 0,
        "scientific_quality_validated": False,
        "tested_boundary": "commercial evaluator -> unified economic projection -> portfolio selection",
        "untested": ["full pipeline clinical admission", "production service", "live sources"],
        "source_sha256": {p: hashlib.sha256((stage / p).read_bytes()).hexdigest() for p in paths},
        "observations": rows,
    }


if __name__ == "__main__":
    rows = observations()
    print(json.dumps(receipt(rows), ensure_ascii=False, indent=2))
    failed = any(rows[k]["unified_route_status"] != "redesign_scenario"
                 for k in ("zero_npv", "zero_rnpv"))
    raise SystemExit(1 if failed else 0)
