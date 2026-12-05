"""Clinical admission for saved candidate presentation, without new research.

Module import and require_admission are pure. verify_saved_clinical delegates
to the application's authoritative deterministic verifier; that verifier may
replay saved calculations. It does not retrieve sources, invoke models, start
jobs, reseal dossiers or write saved records. Successful contexts are opaque,
process-local and bound to the exact input; persisted valid=True is not a grant.
"""
from copy import deepcopy
from dataclasses import dataclass
import hashlib
from importlib import import_module
import json
import sys

VERSION = "result-dossier-admission/1"
_SEAL = object()


class ClinicalAdmissionError(ValueError):
    def __init__(self, *errors):
        self.reason_codes = tuple(str(error) for error in errors)
        super().__init__("Клинический блок не прошёл проверку контекста и сохранённых расчётов; досье не сформировано. "
                         "Требуется проверка причин и явная пересборка при изменении исходных данных. "
                         "(clinical_admission_rejected: " + "; ".join(self.reason_codes) + ")")


def _digest(card):
    return hashlib.sha256(json.dumps(card, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def clinical_expected(card):
    if "clinical_intelligence" in card:
        return True
    evidence = card.get("evidence")
    traces = [card.get("research_trace"), card.get("trace")]
    if type(evidence) is dict:
        traces.append(evidence.get("research_trace_binding"))
    return any(type(trace) is dict and type(trace.get("nodes")) is list
               and any(type(node) is dict and node.get("id") == "clinical_intelligence"
                       for node in trace["nodes"]) for trace in traces)


@dataclass(frozen=True)
class _VerifiedContext:
    input_sha256: str
    report_json: str
    seal: object


def _no_clinical_report():
    return dict(schema=VERSION, status="not_applicable", present=False,
                policy="no_clinical_contract_or_trace_legacy_context_only",
                saved_calculation_verification=False, recomputed=False, cache_hit=False,
                replay_executed_this_request=False, new_research_executed=False,
                independent_scientific_validation=False,
                binding_policy=dict(status="not_applicable", binding_checked=False,
                                    scientific_recalculation=False))


def require_admission(card, context=None):
    """Pure pre-projection gate. Never accepts serialized or self-claimed grants."""
    if context is None and not clinical_expected(card):
        report = _no_clinical_report()
        report["input_sha256"] = _digest(card)
        context = _VerifiedContext(report["input_sha256"], json.dumps(report, sort_keys=True), _SEAL)
    if type(context) is not _VerifiedContext or context.seal is not _SEAL:
        raise ClinicalAdmissionError("verified_clinical_context_required")
    if context.input_sha256 != _digest(card):
        raise ClinicalAdmissionError("verified_clinical_context_input_changed")
    report = json.loads(context.report_json)
    # A stable dossier records the verified result; per-request activity belongs
    # to the transport receipt and must not make identical ZIPs cache-dependent.
    report.pop("cache_hit", None)
    report.pop("replay_executed_this_request", None)
    report["verification_basis"] = ("saved_replay_result_may_be_reused_for_identical_contract"
                                    if report["present"] else "no_clinical_contract_or_trace")
    return report


def verification_receipt(context):
    """Per-request verifier activity, kept outside the reproducible ZIP."""
    if type(context) is not _VerifiedContext or context.seal is not _SEAL:
        raise ClinicalAdmissionError("verified_clinical_context_required")
    return json.loads(context.report_json)


def clinical_binding_status(raw_card, *, module_loader=None):
    """Compatibility guard for typed bindings, preceding common verification."""
    if "clinical_intelligence" not in raw_card:
        return dict(status="not_applicable", binding_checked=False,
                    scientific_recalculation=False)
    contract = raw_card["clinical_intelligence"]
    if type(contract) is not dict or not contract:
        raise ClinicalAdmissionError("clinical_dossier_contract_malformed")
    loader = module_loader or import_module
    try:
        owner = loader("clinical_intelligence")
    except ModuleNotFoundError as exc:
        if exc.name != "clinical_intelligence":
            raise ClinicalAdmissionError("clinical_dossier_binding_validator_unavailable") from exc
        owner = None
    except ImportError as exc:
        raise ClinicalAdmissionError("clinical_dossier_binding_validator_unavailable") from exc
    unavailable = object()
    validator = getattr(owner, "validate_dossier_binding", unavailable)
    if validator is unavailable:
        if "dossier_binding" in contract:
            raise ClinicalAdmissionError("clinical_dossier_binding_unsupported")
        return dict(status="legacy_saved_trace_only", binding_checked=False,
                    reason_code="binding_validator_unavailable_for_legacy_contract",
                    scientific_recalculation=False)
    if not callable(validator):
        raise ClinicalAdmissionError("clinical_dossier_binding_validator_invalid")
    try:
        verdict = validator(contract, raw_card, allow_append=False)
    except Exception as exc:
        raise ClinicalAdmissionError("clinical_dossier_binding_validation_failed") from exc
    if (type(verdict) is not dict or verdict.get("valid") is not True
            or type(verdict.get("errors")) is not list or verdict["errors"]
            or verdict.get("requires_rebuild") is not False
            or verdict.get("append_only_extension") is not False):
        if (type(verdict) is dict and verdict.get("valid") is False
                and verdict.get("requires_rebuild") is True
                and type(verdict.get("errors")) is list and verdict["errors"]
                and all(type(error) is str and error for error in verdict["errors"])):
            raise ClinicalAdmissionError("clinical_dossier_binding_rejected", *verdict["errors"])
        raise ClinicalAdmissionError("clinical_dossier_binding_rejected")
    return dict(status="validated_saved_context", binding_checked=True,
                validator="clinical_intelligence.validate_dossier_binding",
                checked_input="saved_raw_card", allow_append=False,
                scientific_recalculation=False)


def verify_saved_clinical(card):
    """Verify exact saved context and calculations; never run new research.

    The private context is deliberately not serializable as an admission grant.
    An absent clinical contract is a separate legacy policy only when no trace
    expects that contract. A runtime without verification support fails closed.
    """
    if type(card) is not dict:
        raise ClinicalAdmissionError("saved_card_malformed")
    input_sha = _digest(card)
    if not clinical_expected(card):
        report = _no_clinical_report()
    else:
        contract = card.get("clinical_intelligence")
        if type(contract) is not dict or not contract:
            raise ClinicalAdmissionError("clinical_contract_missing_or_malformed")
        # Older runtime versions did not distinguish standalone teaching cases.
        # Such a case is never a candidate dossier merely because asset matches.
        assessments = contract.get("assessments")
        if type(assessments) is dict and assessments.get("extraction_mode") == "frozen_publication_benchmark":
            raise ClinicalAdmissionError("standalone_benchmark_not_dossier")
        binding_policy = clinical_binding_status(card)
        try:
            runtime = import_module("science_runtime")
            verifier = getattr(runtime, "verify_clinical")
            if not callable(verifier):
                raise TypeError("Clinical verifier is not callable")
            answer = verifier(deepcopy(card))
        except Exception as exc:
            raise ClinicalAdmissionError("clinical_verifier_unavailable_or_failed") from exc
        if type(answer) is not tuple or len(answer) != 2 or type(answer[1]) is not bool:
            raise ClinicalAdmissionError("clinical_verifier_result_malformed")
        verdict, cached = answer
        if (type(verdict) is not dict or type(verdict.get("valid")) is not bool
                or type(verdict.get("errors")) is not list
                or any(type(error) is not str for error in verdict["errors"])
                or type(verdict.get("recomputed")) is not bool):
            raise ClinicalAdmissionError("clinical_verifier_result_malformed")
        if verdict["valid"] is not True or verdict["errors"]:
            raise ClinicalAdmissionError(*(verdict["errors"] or ["clinical_verification_failed"]))
        # Both currently supported common verifiers return recomputed=True on
        # success, including cached verified results. An unsupported verdict
        # cannot silently downgrade the gate to structure-only validation.
        if verdict["recomputed"] is not True:
            raise ClinicalAdmissionError("saved_calculation_replay_not_confirmed")
        try:
            manifest = runtime.method_manifest()
            if (type(manifest) is not dict or not manifest
                    or any(type(name) is not str or type(value) is not str or len(value) != 64
                           or any(ch not in "0123456789abcdef" for ch in value)
                           for name, value in manifest.items())):
                raise ValueError("Invalid method manifest")
            manifest = deepcopy(manifest)
            dependencies = {name: getattr(sys.modules.get(name), "__version__", None)
                            for name in ("numpy", "scipy")}
            dependencies = {name: value if type(value) is str else None
                            for name, value in dependencies.items()}
        except Exception as exc:
            raise ClinicalAdmissionError("clinical_verifier_identity_unavailable") from exc
        report = dict(schema=VERSION, status="verified_saved_calculations", present=True,
                      verifier="science_runtime.verify_clinical",
                      verifier_method_manifest=manifest,
                      verifier_method_manifest_sha256=_digest(manifest),
                      loaded_dependency_versions=dependencies, python_version=sys.version.split()[0],
                      saved_calculation_verification=True, recomputed=True, cache_hit=cached,
                      replay_executed_this_request=not cached,
                      new_research_executed=False, independent_scientific_validation=False,
                      binding_policy=binding_policy)
    if _digest(card) != input_sha:
        raise ClinicalAdmissionError("saved_input_changed_during_verification")
    report["input_sha256"] = input_sha
    return _VerifiedContext(input_sha, json.dumps(report, ensure_ascii=False, sort_keys=True), _SEAL)
