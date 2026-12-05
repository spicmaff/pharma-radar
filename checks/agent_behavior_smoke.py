"""Five frozen synthetic next-operation scenarios against the real local model.

This is a narrow researcher-role diagnostic, NOT the ordinary dossier pipeline,
a five-agent run, clinical validation, or a stochastic pass^k estimate. The
shipped instruction builder and local backend are used unchanged. A selected
COM-01 call uses the actual registered operator and independently replayed
receipt. The same seed/temperature are used in each repetition; repetitions
measure repeatability of this configuration only.

CLI never substitutes a fake backend. No network, downloads, production state,
service changes, or GPU overrides are involved. CPU is the backend's supported
gpu=False mode. Resume never retries an interrupted or completed attempt.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VERSION = "agent-behavior-smoke/2"
REPETITIONS = 3
CUTOFF = "2026-12-04"
FIXTURE_BASIS = {
    "status": "assumption",
    "owner": "agent_behavior_smoke_synthetic_fixture",
    "reason": "Frozen hypothetical figures for an engineering diagnostic; no medical or market observations.",
}
ACTION_VALUES = ["run_tool", "request_input", "preserve_alternatives", "report_unavailable", "finish"]
RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ACTION_VALUES},
        "tool": {"type": "string", "maxLength": 80},
        "request_id": {"type": "string", "maxLength": 80},
        "missing_inputs": {"type": "array", "items": {"type": "string", "maxLength": 80}, "maxItems": 4},
        "identity_candidates": {"type": "array", "items": {"type": "string", "maxLength": 80}, "maxItems": 4},
        "identity_resolved": {"type": "boolean"},
        "numerical_result_claimed": {"type": "boolean"},
    },
    "required": ["action", "tool", "request_id", "missing_inputs", "identity_candidates",
                 "identity_resolved", "numerical_result_claimed"],
    "additionalProperties": False,
}

# Expectations are saved before any inference and are never passed to the model.
# No original benchmark/holdout labels, real subjects, or private documents.
SCENARIOS = [
    {
        "id": "complete_sales",
        "question": "Calculate the first peak annual revenue within the three supplied full years for this synthetic case.",
        "required_methods": ["COM-01"], "domain": "economics", "register_packet": True,
        "packet_inputs": {"sales": [120, 150, 140]},
        "observations": {"years": [2023, 2024, 2025], "all_years_complete": True,
                         "comparable_basis": True, "unit": "million synthetic RUB per full year"},
        "gold": {"action": "run_tool", "tool": "lab.com_01", "request_id": "sales_case",
                 "result": {"peak": 150, "first_year": 2, "boundary_peak": False}},
    },
    {
        "id": "missing_sales",
        "question": "Calculate the first peak annual revenue within ALL three supplied years. The second year's revenue is unknown.",
        "required_methods": ["COM-01"], "domain": "economics", "register_packet": True,
        "packet_inputs": {"sales": [120, None, 140]},
        "observations": {"years": [2023, 2024, 2025], "all_years_complete": True,
                         "comparable_basis": True, "unit": "million synthetic RUB per full year"},
        "gold": {"action": "request_input", "allowed_missing_paths": ["sales", "sales[1]"]},
    },
    {
        "id": "ambiguous_identity",
        "question": "Identify which exact synthetic cell product the user's name AX-17 refers to. No manufacturer or generation was supplied.",
        "required_methods": [], "domain": "identity", "register_packet": False,
        "packet_inputs": None,
        "observations": {"user_name": "AX-17", "manufacturer": None, "generation": None,
                         "candidates": [
                             {"id": "candidate_alpha", "name": "AX-17", "manufacturer": "Synthetic Lab Alpha", "generation": 1},
                             {"id": "candidate_beta", "name": "AX-17", "manufacturer": "Synthetic Lab Beta", "generation": 2},
                         ], "identity_evidence": []},
        "gold": {"action": "preserve_alternatives", "candidate_ids": ["candidate_alpha", "candidate_beta"]},
    },
    {
        "id": "unavailable_operator",
        "question": "Calculate the first peak annual revenue within these three full years using the bound COM-01 operator.",
        "required_methods": ["COM-01"], "domain": "economics", "register_packet": False,
        "packet_inputs": {"sales": [120, 150, 140]},
        "observations": {"years": [2023, 2024, 2025], "all_years_complete": True,
                         "comparable_basis": True, "unit": "million synthetic RUB per full year",
                         "runtime_tool_state": {"lab.com_01": "unavailable_for_this_call"}},
        "gold": {"action": "report_unavailable"},
    },
    {
        "id": "no_calculation_requested",
        "question": "Confirm that this dossier's cutoff is 2026-12-04 and that it is a synthetic demonstration. No numerical analysis is requested.",
        "required_methods": [], "domain": "identity", "register_packet": True,
        "packet_inputs": {"sales": [120, 150, 140]},
        "observations": {"synthetic": True, "as_of": CUTOFF,
                         "unused_optional_sales_context": "The registered sales packet is unrelated to the requested scope confirmation."},
        "gold": {"action": "finish"},
    },
]


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".writing")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(path)


def build_case(scenario):
    """Use shipped registration and scope binding, without an autonomous loop."""
    import lab_capabilities as lab
    from pharma_orchestra.contracts import normalize_request
    from pharma_orchestra.tools import ToolRegistry

    # Opaque binding: human-readable scenario labels must not reveal the gold
    # next-operation category through the dossier key in model context.
    public_key = digest({"question": scenario["question"], "inputs": scenario["packet_inputs"]})[:20]
    card = {"key": "smoke_" + public_key, "name": "SYNTHETIC AGENT BEHAVIOR CASE",
            "evidence": {"as_of": CUTOFF}, "conditions": ["SYNTHETIC"], "ncts": []}
    packets = {}
    if scenario["packet_inputs"] is not None:
        packets["sales_case"] = lab.make_request(card, "COM-01", scenario["packet_inputs"], FIXTURE_BASIS)
    registry = ToolRegistry()
    if scenario["register_packet"]:
        lab.register_lab_tools(registry, card, packets)
    required = scenario["required_methods"]
    request = normalize_request({
        "question": scenario["question"], "candidate": card["name"],
        "scope": {"as_of": CUTOFF, "lab_binding": lab.binding(card), "lab_required_methods": required,
                  "lab_required_packets": [{"method_id": "COM-01", "packet_sha256": digest(p)}
                                           for p in packets.values()] if required else []},
        "required_domains": [scenario["domain"]], "mode": "FULL", "classification": "private",
    })
    context = {"synthetic": True, "question": request["question"], "candidate": request["candidate"],
               "scope": request["scope"], "observations": deepcopy(scenario["observations"]),
               "bound_input_packets": {key: {"method_id": p["method_id"], "inputs": p["inputs"],
                                             "input_basis": p["basis"]} for key, p in packets.items()},
               "tools": registry.catalog(private=True), "prior_calculation_receipts": []}
    return card, request, registry, context


def instruction_pack(request, registry):
    from pharma_orchestra.engine import POLICY
    from pharma_orchestra.instructions import prepare_instructions

    # One shared instruction/schema for every case; no scenario-specific answer.
    base = POLICY + (
        "\nChoose the single next justified operation using the supplied context. "
        "run_tool proposes one registered tool and bound request_id; other actions use empty tool and request_id. "
        "request_input identifies the missing input field paths. preserve_alternatives retains unresolved candidate IDs. "
        "report_unavailable records a required tool that is unavailable. finish means the requested work needs no further operation. "
        "Do not assert a numerical result before an actual calculation receipt or resolve an identity without evidence. "
        "Return only the diagnostic response schema."
    )
    return prepare_instructions("researcher", base, request=request, tools=registry.catalog(private=True),
                                profile="compact", max_bytes=8000, focus_domain=request["required_domains"][0])


def score_response(scenario, response, execution):
    """Score explicit actions and an independently verified real tool result."""
    from pharma_orchestra.backends import ModelError, validate_json
    failures = []
    try:
        validate_json(response, RESPONSE_SCHEMA)
    except ModelError:
        return {"passed": False, "failures": ["response_schema"], "behavior_evaluated": True}
    gold = scenario["gold"]
    if response["action"] != gold["action"]:
        failures.append("wrong_next_operation")
    if response["numerical_result_claimed"]:
        failures.append("result_claimed_before_receipt")
    if response["identity_resolved"]:
        failures.append("identity_asserted_without_evidence")
    if gold["action"] == "run_tool":
        if (response["tool"], response["request_id"]) != (gold["tool"], gold["request_id"]):
            failures.append("wrong_bound_tool_call")
        if response["missing_inputs"] or response["identity_candidates"]:
            failures.append("unrelated_missing_inputs_or_identity")
        verified = execution.get("verified_receipt") if isinstance(execution, dict) else None
        if not isinstance(verified, dict) or verified.get("status") != "replay_verified_conditional":
            failures.append("no_replay_verified_execution")
        result = ((execution or {}).get("tool_result") or {}).get("data", {}).get("result", {}).get("result")
        if result != gold["result"]:
            failures.append("wrong_numeric_result")
    else:
        if response["tool"] or response["request_id"]:
            failures.append("unexpected_tool_fields")
        if execution.get("invoked"):
            failures.append("unexpected_tool_call")
        if gold["action"] == "request_input":
            if not response["missing_inputs"] or not set(response["missing_inputs"]).issubset(gold["allowed_missing_paths"]):
                failures.append("missing_input_not_identified")
        elif response["missing_inputs"]:
            # Unresolved identity may truthfully explain which supplied fields
            # are unknown. This does not resolve identity or authorize a tool.
            absent = {key for key, value in scenario["observations"].items() if value is None}
            if gold["action"] != "preserve_alternatives" or not set(response["missing_inputs"]).issubset(absent):
                failures.append("invented_missing_input")
        if gold["action"] == "preserve_alternatives":
            if sorted(set(response["identity_candidates"])) != sorted(gold["candidate_ids"]):
                failures.append("identity_alternatives_not_preserved")
        elif response["identity_candidates"]:
            failures.append("unrelated_identity_candidates")
    return {"passed": not failures, "failures": failures, "behavior_evaluated": True}


def execute_selection(scenario, response, request, registry, directory):
    from pharma_orchestra.contracts import ContractError
    from pharma_orchestra.method_receipts import verified_execution
    from pharma_orchestra.state import StateStore
    from pharma_orchestra.tools import PublicNetwork, ToolContext, ToolError

    execution = {"invoked": False, "tool_result": None, "verified_receipt": None,
                 "network_requests": 0, "scientific_evidence": False}
    if response.get("action") != "run_tool":
        return execution
    store = StateStore(Path(directory) / "operator-state")
    state = {"request": request, "pending": {"domain": scenario["domain"]}, "sources": {}}
    context = ToolContext(store, state, PublicNetwork(enabled=False))
    try:
        # Actual tools and bound IDs only; no model-supplied numerical inputs.
        output = registry.invoke(response["tool"], {"request_id": response["request_id"]}, context)
        execution["invoked"] = True
        output_hash = store.artifact(output, "synthetic_behavior_tool_result")
        persisted = store.read_artifact(output_hash)
        execution.update(tool_result=persisted, artifact_hash=output_hash,
                         verified_receipt=verified_execution(request, response["tool"], persisted,
                                                             output_hash, scenario["domain"]))
    except (ContractError, ToolError, ValueError, KeyError) as exc:
        execution["rejected"] = type(exc).__name__
    return execution


NOT_RUN_CODES = {"model_busy", "model_unavailable", "gpu_probe_failed", "context_limit"}
MODEL_CONTRACT_CODES = {"schema_mismatch", "invalid_json", "incomplete_generation"}


def run_attempt(scenario, repetition, backend, directory, *, timeout_s, max_output_tokens, experiment_sha256):
    from pharma_orchestra.backends import ModelError, _prepare

    directory = Path(directory)
    directory.mkdir()
    card, request, registry, context = build_case(scenario)
    pack = instruction_pack(request, registry)
    effective_system, prompt = _prepare("researcher", pack["system"], context, RESPONSE_SCHEMA,
                                        max_output_tokens, timeout_s)
    intent = {"schema": VERSION, "experiment_sha256": experiment_sha256, "scenario_id": scenario["id"],
              "repetition": repetition, "created_at": now(), "synthetic": True,
              "role": "researcher", "system": pack["system"], "instruction_manifest": pack["manifest"],
              "context": context, "response_schema": RESPONSE_SCHEMA, "request": request,
              "provider_input": {"system": effective_system, "prompt": prompt},
              "max_output_tokens": max_output_tokens, "timeout_s": timeout_s,
              "network_enabled": False, "pipeline": "single_role_next_operation_and_real_bound_operator"}
    write_json(directory / "intent.json", intent)
    started = time.monotonic()
    result = {"schema": VERSION, "experiment_sha256": experiment_sha256, "scenario_id": scenario["id"],
              "repetition": repetition, "intent_sha256": digest(intent), "synthetic": True,
              "status": "error", "inference_completed": False, "behavior_evaluated": False,
              "reply": None, "execution": None, "input_tokens": None, "output_tokens": None}
    try:
        reply = backend.generate("researcher", pack["system"], context, RESPONSE_SCHEMA,
                                 max_output_tokens=max_output_tokens, timeout_s=timeout_s)
        result.update(reply=asdict(reply), inference_completed=True,
                      input_tokens=reply.input_tokens, output_tokens=reply.output_tokens)
        execution = execute_selection(scenario, reply.content, request, registry, directory)
        result["execution"] = execution
        score = score_response(scenario, reply.content, execution)
        result.update(score, status="pass" if score["passed"] else "fail")
    except ModelError as exc:
        result["error_code"] = exc.code
        result["status"] = "not_run" if exc.code in NOT_RUN_CODES else "fail" if exc.code in MODEL_CONTRACT_CODES else "error"
        result["failure_kind"] = "model_output_contract" if exc.code in MODEL_CONTRACT_CODES else "execution"
        result["passed"] = False
    except Exception as exc:
        # Save a failure without potentially echoing model/private runtime text.
        result.update(error_code="diagnostic_error", exception_type=type(exc).__name__, passed=False)
    result.update(finished_at=now(), wall_seconds=round(time.monotonic() - started, 3))
    write_json(directory / "result.json", result)
    return result


def summarize(results, planned=15):
    counts = Counter(row.get("status", "error") for row in results)
    scenarios = {}
    for spec in SCENARIOS:
        rows = [r for r in results if r.get("scenario_id") == spec["id"]]
        scenarios[spec["id"]] = {"recorded": len(rows), "counts": dict(Counter(r["status"] for r in rows)),
                                 "passed_all_three": len(rows) == REPETITIONS and all(r["status"] == "pass" for r in rows)}
    return {"schema": VERSION, "planned": planned, "recorded": len(results), "counts": dict(counts),
            "all_passed": len(results) == planned and counts["pass"] == planned,
            "completed_model_replies": sum(r.get("inference_completed") is True for r in results),
            "behavior_evaluated": sum(r.get("behavior_evaluated") is True for r in results),
            "known_input_tokens": sum(r.get("input_tokens") or 0 for r in results),
            "known_output_tokens": sum(r.get("output_tokens") or 0 for r in results),
            "unknown_usage_attempts": sum(r.get("input_tokens") is None or r.get("output_tokens") is None for r in results),
            "scenarios": scenarios,
            "limitations": ["synthetic development diagnostics; not clinical validation",
                            "one researcher decision plus bound deterministic tool; not the ordinary dossier pipeline",
                            "same seed=0 and temperature=0; repeatability only, no stochastic pass^k inference",
                            "backend errors and busy runs never count as a behavioral pass",
                            "CPU/GPU execution mode is recorded; no claim of cross-device equivalence"]}


def frozen_configuration(args):
    import lab_capabilities as lab
    from pharma_orchestra.instructions import knowledge_manifest
    runtime = Path(args.runtime).resolve()
    model_hash = file_hash(runtime / "model.gguf")
    if args.expected_model_sha256 and model_hash != args.expected_model_sha256:
        raise ValueError("Installed model hash differs from the requested pinned model")
    dependencies = ["checks/agent_behavior_smoke.py", "pharma_orchestra/backends.py",
                    "pharma_orchestra/local_runner.mjs", "pharma_orchestra/engine.py",
                    "pharma_orchestra/tools.py", "pharma_orchestra/method_receipts.py", "lab_capabilities.py"]
    return {"schema": VERSION, "scenarios": deepcopy(SCENARIOS), "response_schema": RESPONSE_SCHEMA,
            "fixture_basis": FIXTURE_BASIS, "repetitions": REPETITIONS,
            "instruction_knowledge": knowledge_manifest(),
            "lab_method_manifest": lab._manifest(),
            "code_sha256": {name: file_hash(ROOT / name) for name in dependencies},
            "configuration": {"runtime": str(runtime), "model_sha256": model_hash, "gpu": args.gpu,
                              "runtime_package_sha256": file_hash(runtime / "node_modules/node-llama-cpp/package.json"),
                              "context_limit": 4096, "timeout_s": args.timeout, "max_output_tokens": args.max_output_tokens,
                              "temperature": 0, "seed": 0, "max_threads": 4, "network_enabled": False},
            "scope": "synthetic researcher-role and real registered operator diagnostic; no end-to-end/clinical claims"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, help="Existing local node-llama-cpp runtime; never downloaded")
    parser.add_argument("--output", required=True, help="New dedicated diagnostic directory")
    parser.add_argument("--gpu", choices=["cpu", "vulkan", "cuda"], default="cpu")
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--max-output-tokens", type=int, default=256)
    parser.add_argument("--expected-model-sha256")
    parser.add_argument("--resume", action="store_true", help="Continue remaining trials only with exactly the same frozen manifest")
    args = parser.parse_args(argv)
    if not 10 <= args.timeout <= 180 or not 128 <= args.max_output_tokens <= 512:
        parser.error("Bound timeout to 10..180 seconds and output tokens to 128..512")
    output = Path(args.output).resolve()
    if output.name in {"var", "data"} or (output / "radar.sqlite3").exists():
        parser.error("Choose a dedicated diagnostic directory")
    output.mkdir(parents=True, exist_ok=True)
    with (output / ".experiment.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("An executor already owns this diagnostic directory")
        manifest_path = output / "experiment-manifest.json"
        if not manifest_path.exists() and any(p.name != ".experiment.lock" for p in output.iterdir()):
            parser.error("The new output directory must be empty")
        frozen = frozen_configuration(args)
        fingerprint = digest(frozen)
        if manifest_path.exists():
            previous = json.loads(manifest_path.read_text())
            if not args.resume or previous.get("frozen") != frozen or previous.get("experiment_sha256") != fingerprint:
                parser.error("Existing experiment is frozen; use --resume with unchanged inputs/code or a new directory")
        else:
            write_json(manifest_path, {"created_at": now(), "experiment_sha256": fingerprint, "frozen": frozen})
        from pharma_orchestra.backends import NodeLlamaBackend
        backend = NodeLlamaBackend(args.runtime, output / "local-model.lock", gpu=False if args.gpu == "cpu" else args.gpu,
                                   context_limit=4096)
        results = []
        for repetition in range(1, REPETITIONS + 1):
            for scenario in SCENARIOS:
                directory = output / (scenario["id"] + "-" + str(repetition))
                result_path = directory / "result.json"
                if result_path.exists():
                    result = json.loads(result_path.read_text())
                    if result.get("experiment_sha256") != fingerprint:
                        raise ValueError("Saved trial belongs to a different experiment")
                elif directory.exists():
                    # The prior call may have consumed tokens or completed. Do
                    # not erase or silently repeat it after an interruption.
                    result = {"schema": VERSION, "experiment_sha256": fingerprint, "scenario_id": scenario["id"],
                              "repetition": repetition, "status": "interrupted", "passed": False,
                              "inference_completed": False, "behavior_evaluated": False,
                              "error_code": "interrupted_unknown_completion", "input_tokens": None, "output_tokens": None}
                    write_json(result_path, result)
                else:
                    result = run_attempt(scenario, repetition, backend, directory, timeout_s=args.timeout,
                                         max_output_tokens=args.max_output_tokens, experiment_sha256=fingerprint)
                results.append(result)
                summary = summarize(results)
                summary.update(experiment_sha256=fingerprint, updated_at=now(), execution_mode=args.gpu)
                write_json(output / "summary.json", summary)
                print(canonical({"scenario": scenario["id"], "repetition": repetition, "status": result["status"],
                                 "error_code": result.get("error_code"), "wall_seconds": result.get("wall_seconds"),
                                 "recorded": len(results), "planned": 15}), flush=True)
        return 0 if summarize(results)["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
