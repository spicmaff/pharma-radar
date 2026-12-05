"""Run a frozen repaired PHARMA RADAR on unchanged historical regression inputs.

No company outcome labels, network, real model, production DB, fake registry
record or fabricated source XML is permitted. This is a retrospective source
replay, not an archived forecast and not a complete ordinary online search.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone, date
import hashlib
import json
import os
from pathlib import Path
import resource
import re
import sys
import threading
import time
import traceback
import xml.etree.ElementTree as ET


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def validate_packet(packet):
    allowed = {"schema", "id", "historical_name", "indication", "cutoff", "question", "source_probe_question",
               "xml_sources", "endpoint_flags", "endpoint_flag_sources", "announced_plan", "source_context", "requirements"}
    if not isinstance(packet, dict) or set(packet) - allowed:
        raise ValueError("Unknown packet fields: future outcome or display metadata may have leaked")
    if packet.get("schema") != "historical-company-input/1":
        raise ValueError("Wrong input schema")
    if not isinstance(packet.get("id"), str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", packet["id"]):
        raise ValueError("Invalid case identifier")
    date.fromisoformat(packet["cutoff"])
    for key in ("question", "source_probe_question", "historical_name", "indication"):
        if not isinstance(packet.get(key), str) or not packet[key].strip():
            raise ValueError("Required text is missing: " + key)
    context_ids = set()
    for row in packet.get("source_context", []):
        if set(row) != {"id", "url", "title", "available_by", "role", "pmid"} or row["role"] != "input":
            raise ValueError("Only explicit pre-cutoff input references are allowed")
        if date.fromisoformat(row["available_by"]) > date.fromisoformat(packet["cutoff"]):
            raise ValueError("External document context is dated after cutoff")
        if row["id"] in context_ids:
            raise ValueError("Duplicate input source identifier")
        context_ids.add(row["id"])
    flags = packet.get("endpoint_flags")
    if flags is not None:
        if not flags or any(type(x) is not int or x not in (0, 1) for x in flags):
            raise ValueError("Endpoint flags require explicit binary criteria")
        if not packet.get("endpoint_flag_sources") or not set(packet["endpoint_flag_sources"]).issubset(context_ids):
            raise ValueError("Endpoint flags require pre-cutoff source references")
    plan = packet.get("announced_plan") or {}
    if set(plan) != {"action", "source_id", "comparison_eligible", "reason"}:
        raise ValueError("An explicit announced-plan eligibility assessment is required")
    if type(plan["comparison_eligible"]) is not bool or plan["action"] not in (None, "advance", "stop"):
        raise ValueError("Invalid plan comparator")
    if plan["comparison_eligible"] and (plan["action"] is None or plan["source_id"] not in context_ids):
        raise ValueError("Eligible plan needs a dated source and action")
    all_pmids = set()
    for source in packet.get("xml_sources", []):
        if set(source) != {"path", "sha256", "pmids", "captured_at", "publication_dates", "historical_snapshot_verified"}:
            raise ValueError("Unexpected source fields")
        if Path(source["path"]).is_absolute() or ".." in Path(source["path"]).parts:
            raise ValueError("Source must be local and cycle-relative")
        if not source["pmids"] or any(not str(x).isdigit() for x in source["pmids"]):
            raise ValueError("Explicit real PMID identifiers are required")
        if len(set(source["pmids"])) != len(source["pmids"]) or all_pmids.intersection(source["pmids"]):
            raise ValueError("Duplicate PMID inflates the source denominator")
        all_pmids.update(source["pmids"])
        if set(source["pmids"]) != set(source["publication_dates"]):
            raise ValueError("Every PMID requires a conservative publication date")
        if datetime.fromisoformat(source["captured_at"].replace("Z", "+00:00")).tzinfo is None:
            raise ValueError("Capture timestamps require a timezone")
        if source["historical_snapshot_verified"] is not False:
            raise ValueError("This adapter has no independently verified historical XML edition")
        for value in source["publication_dates"].values():
            if date.fromisoformat(value) > date.fromisoformat(packet["cutoff"]):
                raise ValueError("A paper was published after the cutoff")
    return packet


class Isolation:
    """Python-level guardrails, explicitly not an OS security boundary."""
    def __init__(self, cycle, run_dir):
        self.cycle, self.run_dir = cycle.resolve(), run_dir.resolve()
        self.write_roots = [self.run_dir, (cycle / "runtime").resolve(), (cycle / "qa").resolve()]
        self.blocked = []
        self.reads = Counter()
        self.external_reads = Counter()
        self.user_root = cycle.parents[2].resolve()
        self.read_roots = [self.cycle / name for name in ("stage", "runtime", "sources", "packets", "qa")]
        self.read_roots.append(self.run_dir)
        self.read_roots.append((cycle.parent / "integration-qualified-20261204/runtime/venv/lib/python3.14/site-packages").resolve())
        self.open_context = threading.local()

    def target(self, value, dir_fd=None):
        if isinstance(value, int):
            return None
        value = os.fsdecode(os.fspath(value))
        if value == ":memory:":
            return None
        if value.startswith("file:"):
            value = value[5:].split("?", 1)[0]
        target = Path(value)
        if not target.is_absolute() and isinstance(dir_fd, int) and dir_fd >= 0:
            target = Path(os.readlink("/proc/self/fd/" + str(dir_fd))) / target
        return target.resolve()

    def permit_write(self, value, dir_fd=None):
        target = self.target(value, dir_fd)
        if target is not None and not any(target.is_relative_to(r) for r in self.write_roots):
            self.blocked.append({"kind": "external_write", "path": str(target)})
            raise PermissionError("Write outside this experiment's owned runtime")

    def audit(self, event, args):
        if event == "open":
            path, mode, flags = args
            fd = getattr(self.open_context, "dir_fd", None)
            target = self.target(path, fd)
            if target is not None:
                is_label = (target.is_relative_to(self.cycle / "labels") or target.is_relative_to(self.cycle / "evaluator")
                            or target.name == "historical_labels.json")
                if target.is_relative_to(self.cycle / "stage"):
                    is_label = is_label or any(x in ("labels", "evaluator") for x in target.relative_to(self.cycle / "stage").parts)
                if is_label:
                    self.blocked.append({"kind": "label_read", "path": str(target)})
                    raise PermissionError("Outcome labels cannot be read by the product worker")
                if target.is_relative_to(self.user_root) and not any(target.is_relative_to(r) for r in self.read_roots):
                    self.blocked.append({"kind": "external_project_read", "path": str(target)})
                    raise PermissionError("Reading another project, worktree or production data is disabled")
                if target.is_relative_to(self.cycle):
                    self.reads[str(target.relative_to(self.cycle))] += 1
                else:
                    self.external_reads[str(target)] += 1
            if ((isinstance(mode, str) and any(x in mode for x in "wax+")) or
                    (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))):
                self.permit_write(path, fd)
        elif event == "sqlite3.connect":
            self.permit_write(args[0])
        elif event in {"os.remove", "os.rmdir"}:
            self.permit_write(args[0], args[1] if len(args) > 1 else None)
        elif event == "os.mkdir":
            fd = args[2] if len(args) > 2 else None
            target = self.target(args[0], fd)
            if (target is not None and target.is_dir() and
                    any(r.is_relative_to(target) for r in self.write_roots) and
                    not any(target.is_relative_to(r) for r in self.write_roots)):
                raise FileExistsError(17, "Existing read-only ancestor", str(target))
            self.permit_write(args[0], fd)
        elif event == "os.chmod":
            self.permit_write(args[0], args[2] if len(args) > 2 else None)
        elif event == "os.truncate":
            self.permit_write(args[0])
        elif event in {"os.rename", "os.link"}:
            self.permit_write(args[0], args[2] if len(args) > 2 else None)
            self.permit_write(args[1], args[3] if len(args) > 3 else None)
        elif event == "os.symlink":
            self.permit_write(args[1], args[2] if len(args) > 2 else None)
        elif event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "socket.sendto",
                       "subprocess.Popen", "os.system", "os.posix_spawn", "os.fork", "os.forkpty"}:
            self.blocked.append({"kind": event})
            raise PermissionError("Network, real backend processes and services are disabled")

    def install(self):
        original_open = os.open
        def tracked_open(path, flags, mode=0o777, *, dir_fd=None):
            previous = getattr(self.open_context, "dir_fd", None)
            self.open_context.dir_fd = dir_fd
            try:
                return original_open(path, flags, mode, dir_fd=dir_fd)
            finally:
                self.open_context.dir_fd = previous
        os.open = tracked_open
        sys.addaudithook(self.audit)


TRACKED = {
    "semantic_query.compile_query", "semantic_query.validate",
    "publication_evidence_runtime.extract_publications", "publication_evidence_runtime.attach_publications",
    "publication_evidence_runtime.verify_attached", "normalization_runtime.normalize_query_items",
    "semantic_candidate_scope.scope_groups", "decision_context.project", "decision_hub.make",
    "clinical_intelligence.attach", "clinical_statistics.published_ratio", "clinical_statistics.binary_single",
    "commercial_intelligence.evaluate_case", "unified_decision.finalize_card",
    "integration_research.research_card", "science_runtime.execute",
    "ask_runtime.infer", "pharma_orchestra.backends.generate", "semantic_models.propose",
    "publication_observations.extract_counts", "publication_context.build",
    "historical_forecast.predict", "historical_forecast.validate",
    "historical_forecast_runtime.enrich_query", "historical_forecast_runtime.attach_card",
}
MODEL_BOUNDARIES = {"ask_runtime.infer", "pharma_orchestra.backends.generate", "semantic_models.propose"}


def run_track(packet, question, name, cycle, output, forecast_input=None):
    import semantic_query
    import publication_evidence_runtime as publication
    import decision_context
    import normalization_runtime
    import semantic_candidate_scope
    import decision_hub as hub
    import integration_research
    import historical_forecast_runtime
    start = time.perf_counter()
    calls = Counter()
    def observe(frame, event, arg):
        if event == "call":
            key = frame.f_globals.get("__name__", "") + "." + frame.f_code.co_name
            if key in TRACKED:
                calls[key] += 1
    sys.setprofile(observe)
    result = {"track": name, "question": question, "status": "started", "card_count": 0,
              "claim_count": 0, "calculation_count": 0, "corporate_forecast": None,
              "forecast_reason": "Forecast has not been evaluated because the query has not yet passed admission",
              "probability": None, "triage": [], "blocked_reasons": [], "source_count": 0,
              "accepted_sources": 0, "held_sources": [], "cards": [], "record_count": None,
              "models_disabled": True, "network_disabled": True, "historical_snapshot_verified": False,
              "pipeline_input_profile": "Original PubMed XML only; external document references are not parsed by this adapter"}
    output.mkdir(parents=True, exist_ok=False)
    try:
        compiled = semantic_query.compile_query(question, today=packet["cutoff"], use_model=False, as_of_explicit=True)
        validation = semantic_query.validate(compiled)
        save(output / "compiled.json", compiled)
        result["compile"] = {"status": compiled.get("status"), "valid": validation["valid"],
                             "errors": validation["errors"], "unresolved": compiled.get("unresolved", []),
                             "constraints": compiled.get("constraints", []), "retrieval": compiled.get("retrieval", {}),
                             "analysis": compiled.get("analysis", {}), "interpretation_hash": compiled.get("interpretation_hash")}
        # Use the ordinary query bridge before any clinical admission return.
        # A rejected medical interpretation yields a bound structured abstention,
        # not a missing forecast record and not an implicit successful forecast.
        query_input = {"id": "historical-" + packet["id"] + "-" + name, "question": question,
                       "speed": "full", "semantic_query": compiled}
        if forecast_input is not None:
            query_input["forecast_request"] = deepcopy(forecast_input)
        forecast_record = historical_forecast_runtime.enrich_query(query_input)
        result["decision_forecast"] = forecast_record.get("decision_forecast")
        result["forecast_replay"] = historical_forecast_runtime.verify_query(forecast_record)
        save(output / "forecast-query.json", forecast_record)
        prediction = (result["decision_forecast"] or {}).get("corporate_prediction") or {}
        result["corporate_forecast"] = prediction.get("action")
        result["probability"] = prediction.get("probability")
        result["forecast_reason"] = prediction.get("reason_codes") or prediction.get("basis")
        if not validation["valid"]:
            result.update(status="invalid_compiler_contract", blocked_reasons=validation["errors"])
            return result
        if compiled.get("status") != "admitted":
            result.update(status="question_requires_clarification", blocked_reasons=[x.get("reason", str(x)) for x in compiled.get("unresolved", [])])
            return result
        if compiled["retrieval"]["end"] > packet["cutoff"]:
            result.update(status="blocked_future_cutoff", blocked_reasons=["Compiler retrieval end exceeds frozen cutoff"])
            return result
        forecast_record["params"] = semantic_query.legacy_params(compiled)
        snapshots = []
        for source in packet.get("xml_sources", []):
            path = cycle / source["path"]
            body = path.read_bytes()
            if hashlib.sha256(body).hexdigest() != source["sha256"]:
                raise ValueError("Original source byte hash changed")
            tree = ET.fromstring(body)
            observed_pmids = [x.text for x in tree.findall("PubmedArticle/MedlineCitation/PMID")]
            if len(observed_pmids) != len(set(observed_pmids)) or set(observed_pmids) != set(source["pmids"]):
                raise ValueError("Actual XML PMID set differs from the frozen source manifest")
            snapshots.append(publication.snapshot(body, source["pmids"], captured_at=source["captured_at"]))
        result["source_count"] = len({x for s in packet.get("xml_sources", []) for x in s["pmids"]})
        if not snapshots:
            result.update(status="no_supported_publication_packet", blocked_reasons=["Only non-PubMed historical documents are available in this frozen packet"])
            return result
        pe = publication.extract_publications(snapshots, compiled)
        pe["snapshots"] = snapshots
        result["record_count"] = len(pe.get("events", []))
        save(output / "publication.json", pe)
        result["accepted_sources"] = len(pe.get("accepted", []))
        result["held_sources"] = deepcopy(pe.get("held", []))
        import publication_context
        reading_context=publication_context.build(snapshots,compiled,pe.get('accepted',[]))
        result['reading_context']=reading_context
        record = dict(forecast_record, items=pe.get("events", []), publication_evidence=pe)
        record['publication_reading_context']=reading_context
        save(output / "query-record.json", record)
        if not record["items"]:
            result.update(status="no_admitted_source_events", blocked_reasons=[x.get("reason", "source held") for x in pe.get("held", [])])
            return result
        query = decision_context.query(record, compiled["retrieval"]["end"])
        norm = normalization_runtime.normalize_query_items(record["items"], query["end"], query=query)
        save(output / "normalization-audit.json", norm)
        scoped = semantic_candidate_scope.scope_groups(norm["groups"], record["items"], compiled)
        save(output / "scoped-groups.json", scoped)
        result["normalized_groups"] = len(norm.get("groups", []))
        result["scoped_groups"] = len(scoped.get("groups", []))
        if not scoped.get("groups"):
            result.update(status="no_scoped_candidates", blocked_reasons=["No candidate passed the installed source-scope checks"])
            return result
        unknown = hub.failed("No admissible frozen market, rights or manufacturing packet was supplied for this historical replay.")
        papers = dict(unknown, status="unavailable", papers=[])
        budget = integration_research.ResearchBudget(output / "budget", "FULL")
        for group in scoped["groups"]:
            scope = decision_context.project(query, group, record["items"], {})
            compact_norm = dict(manifest=norm.get("manifest"), canonical_id=group.get("canonical_id"),
                                identity_status=group.get("identity_status"), identity_context=group.get("identity_context"),
                                effect_transfer_allowed=group.get("effect_transfer_allowed", False),
                                mention_ids=group.get("normalization_mention_ids", []),
                                resolution_ids=group.get("normalization_resolution_ids", []),
                                bundle_sha256=hashlib.sha256((output / "normalization-audit.json").read_bytes()).hexdigest(),
                                bundle_ref={"run_id": record["id"], "filename": "normalization-audit.json"})
            card = hub.make(group, record["items"], {}, query["end"], scope=scope, adaptive=False,
                            batch_papers=deepcopy(papers), source_sections={"industry": {k: deepcopy(unknown) for k in
                            ("regulatory", "rights", "production", "competition")}, "economics": deepcopy(unknown)},
                            normalization=compact_norm, publication_evidence=pe)
            card = integration_research.research_card(card, query_record=record, directory=output / "research",
                                                     allow_model=False, budget=budget, studies={})
            card["semantic_scope"] = {"interpretation_hash": compiled.get("interpretation_hash"),
                                      "constraints": compiled.get("constraints", [])}
            card = hub.seal_research_trace(card)
            verified = publication.verify_attached(card)
            save(output / ("card-" + str(len(result["cards"])) + ".json"), card)
            clinical = card.get("clinical_intelligence") or {}
            commercial = card.get("commercial") or {}
            unified = card.get("unified_decision") or {}
            summary = {"name": card.get("name"), "key": card.get("key"), "triage": card.get("triage"),
                       "claim_count": len(clinical.get("claims", [])), "calculation_count": len(clinical.get("calculations", [])),
                       "calculations": clinical.get("calculations", []), "publication_replay": verified,
                       "unified_decision": unified, "commercial_status": commercial.get("status"),
                       "commercial_unknowns": commercial.get("uncertainty"), "normalization": compact_norm,
                       "integration_research": card.get("integration_research"),
                       "decision_forecast": card.get("decision_forecast"),
                       "reading_context": card.get("publication_reading_context"),
                       "research_trace_binding": card.get("research_trace_binding")}
            result["cards"].append(summary)
        result["card_count"] = len(result["cards"])
        result["claim_count"] = sum(x["claim_count"] for x in result["cards"])
        result["calculation_count"] = sum(x["calculation_count"] for x in result["cards"])
        result["triage"] = [x["triage"] for x in result["cards"]]
        result["status"] = "dossiers_computed" if result["corporate_forecast"] is not None else "dossiers_computed_no_corporate_forecast"
        return result
    except Exception as exc:
        result.update(status="execution_error", error={"type": type(exc).__name__, "message": str(exc),
                                                        "traceback": traceback.format_exc()})
        return result
    finally:
        sys.setprofile(None)
        result["card_count"] = len(result["cards"])
        result["claim_count"] = sum(x["claim_count"] for x in result["cards"])
        result["calculation_count"] = sum(x["calculation_count"] for x in result["cards"])
        result["calculation_count_meaning"] = "Saved calculation records, including holds/refusals; not independent scientific results"
        result["triage"] = [x["triage"] for x in result["cards"]]
        result["model_boundary_calls"] = sum(calls[k] for k in MODEL_BOUNDARIES)
        result["wall_seconds"] = time.perf_counter() - start
        result["actual_calls"] = dict(calls)
        result["stages"] = [{"name": k, "calls": v} for k, v in calls.items()]
        save(output / "receipt.json", result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cycle", type=Path, required=True)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--forecast-input", type=Path)
    args = parser.parse_args()
    cycle = args.cycle.resolve()
    packet_path = args.packet.resolve()
    if not packet_path.is_relative_to(cycle / "packets"):
        raise ValueError("Only frozen packets from this cycle are accepted")
    packet = validate_packet(json.loads(packet_path.read_text()))
    if any(x in args.run_id for x in ("/", "..")):
        raise ValueError("Invalid run identifier")
    output = cycle / "results" / args.run_id / packet["id"]
    output.mkdir(parents=True, exist_ok=False)
    own_runtime = cycle / "runtime" / args.run_id / packet["id"]
    for name in ("data", "tmp", "empty-model", "cache"):
        (own_runtime / name).mkdir(parents=True, exist_ok=True)
    os.environ.update(RADAR_DATA=str(own_runtime / "data"), RADAR_PLAN=str(cycle / "runtime/planning"),
                      RADAR_AUTO_RUN="0", RADAR_RESEARCH_NETWORK="0", RADAR_SEMANTIC_MODELS="0",
                      RADAR_LOCAL_DIR=str(own_runtime / "empty-model"), RADAR_LOCAL_RUNTIME=str(own_runtime / "empty-model"),
                      RADAR_LOCAL_MODEL="", RADAR_E5_MODEL=str(own_runtime / "empty-model"),
                      TMPDIR=str(own_runtime / "tmp"), XDG_CACHE_HOME=str(own_runtime / "cache"),
                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
                      PYTHONDONTWRITEBYTECODE="1")
    os.environ.pop("RADAR_E5_PYTHON", None)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(cycle / "stage"))
    guard = Isolation(cycle, output)
    guard.install()
    forecast_input = None
    if args.forecast_input:
        if not args.forecast_input.resolve().is_relative_to(cycle / "packets"):
            raise ValueError("Forecast input must be an owned pre-cutoff participant packet")
        forecast_input = json.loads(args.forecast_input.read_text())
    started = datetime.now(timezone.utc).isoformat()
    t0, cpu0 = time.perf_counter(), time.process_time()
    # All comparators execute before outcome labels can be opened.
    import historical_screen
    flags = packet.get("endpoint_flags")
    predictions = historical_screen.predict(flags)
    label = lambda x: "advance" if x == 1 else "stop" if x == -1 else None
    plan = packet.get("announced_plan") or {}
    baseline = {"always_advance": {"prediction": "advance"},
                "announced_plan": {"prediction": plan.get("action") if plan.get("comparison_eligible") is True else None,
                                   "comparison_eligible": plan.get("comparison_eligible"), "reason": plan.get("reason")},
                "endpoint_strict": {"prediction": label(predictions["strict"]), "endpoint_flags": flags,
                                    "engine": "historical_screen.predict"}}
    result = {"schema": "historical-product-replay/1", "case_id": packet["id"], "run_id": args.run_id,
              "started_at": started, "forecast_created_at": started, "input_sha256": digest(packet),
              "declared_product_base": "b1c48f6080d4ab053ed545072b7d8e1476258b21",
              "models_disabled": True, "network_disabled": True, "baselines": baseline,
              "prospective_forecast": False, "archived_forecast": False, "os_sandbox_claimed": False}
    for name, question in (("original_question", packet["question"]), ("source_probe", packet["source_probe_question"])):
        result[name] = run_track(packet, question, name, cycle, output / name, forecast_input)
    module_paths = {}
    for key in TRACKED:
        module = sys.modules.get(key.rsplit(".", 1)[0])
        filename = getattr(module, "__file__", None)
        if filename:
            source = Path(filename).resolve()
            if not source.is_relative_to(cycle / "stage"):
                raise ValueError("An instrumented product module was imported outside the frozen worktree")
            module_paths[str(source.relative_to(cycle / "stage"))] = hashlib.sha256(source.read_bytes()).hexdigest()
    result.update(finished_at=datetime.now(timezone.utc).isoformat(), wall_seconds=time.perf_counter() - t0,
                  cpu_seconds=time.process_time() - cpu0, peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                  blocked_attempts=guard.blocked, file_read_manifest=dict(guard.reads), external_read_manifest=dict(guard.external_reads),
                  imported_product_module_hashes=module_paths, forecast_input_sha256=digest(forecast_input) if forecast_input is not None else None,
                  model_boundary_calls=sum(result[t]["model_boundary_calls"] for t in ("original_question", "source_probe")),
                  network_attempts=sum(x["kind"].startswith("socket.") for x in guard.blocked),
                  outcome_label_read_attempts=sum(x["kind"] == "label_read" for x in guard.blocked),
                  outcome_labels_read=False)
    save(output / "product-result.json", result)
    print(canonical({"case_id": packet["id"], "original": result["original_question"]["status"],
                     "source_probe": result["source_probe"]["status"], "source_probe_card_count": result["source_probe"]["card_count"],
                     "wall_seconds": result["wall_seconds"], "blocked_attempts": guard.blocked}), flush=True)


if __name__ == "__main__":
    main()
