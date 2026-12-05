"""Offline JSON Schema conformance probe; jsonschema is a test-only dependency."""
from copy import deepcopy
import json
import os
from pathlib import Path

from jsonschema import Draft202012Validator
import test_result_dossier_typed_projection as controls


def main():
    path = Path(os.environ.get("RESULT_DOSSIER_SCHEMA", str(
        Path(__file__).parent / "schemas" / "result-dossier.schema.json")))
    schema = json.loads(path.read_text())
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    controls.TypedClinicalProjectionTests.setUpClass()
    case = controls.TypedClinicalProjectionTests()
    breast = case.case("breast_")
    partial_claim = case.published(breast, endpoint="OS", arm="tdxd", metric="median")
    positive = {
        "exact_same_arm_participant_counts": case.binary_claims(breast),
        "published_finite_interval": [case.published(breast, endpoint="ORR", arm="tdxd")],
        "published_non_estimable_upper": [partial_claim],
        "published_not_reached_upper": [case.published(case.case("cell_lifileucel_"), endpoint="DOR")],
        "unknown_upper_not_inferred": [case.published(case.case("melanoma_"), endpoint="DOR", arm="nivo_ipi")],
        "censored_event_accounting": case.survival_claims(),
    }
    outcomes = []
    for label, claims in positive.items():
        view = controls.project_component(case.card(claims))
        errors = list(validator.iter_errors(view))
        if errors:
            raise AssertionError(label + ": " + "; ".join(error.message for error in errors))
        outcomes.append(dict(case=label, expected="valid", observed="valid"))
    base = controls.project_component(case.card([partial_claim]))
    invalid = [dict(upper_status=None), dict(upper_status="unknown"), dict(upper_status=[]),
               dict(lower_status=None), dict(kind="prediction_interval"), dict(status="computed"),
               dict(level=None), dict(level=True), dict(upper=100)]
    for change in invalid:
        view = deepcopy(base)
        view["results"][0]["uncertainty"].update(change)
        if not list(validator.iter_errors(view)):
            raise AssertionError("Schema admitted inconsistent partial interval: " + repr(change))
        outcomes.append(dict(case=change, expected="invalid", observed="invalid"))
    print(json.dumps(dict(status="passed", positive_cases=len(positive), negative_cases=len(invalid),
                          scientific_admission_performed=False, outcomes=outcomes), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
