#!/usr/bin/env python3
"""Offline, fixture-only entity linking evaluation; no production data access.

This is an engineered challenge/regression evaluation, not external clinical
validation. Baselines deliberately ignore identity qualifiers. No fitted model
or threshold uses challenge labels. All raw denominators and predictions remain
in the result artifact.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import platform
import resource
import subprocess
import sys
import time

STAGE = Path(__file__).resolve().parents[2]
if str(STAGE) not in sys.path:
    sys.path.insert(0, str(STAGE))

from biomedical_normalization.retrieval import (
    LexicalIndex, LocalEmbeddingIndex, embedding_availability, retrieval_key, VERSION
)

DEFAULT_CORPUS = STAGE / "fixtures/biomedical_normalization/challenge.json"
METHODS = ("exact_label", "unsafe_char_top1", "guarded")


def ratio(numerator: int, denominator: int) -> dict:
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def wilson(numerator: int, denominator: int) -> list[float] | None:
    if not denominator:
        return None
    z = 1.959963984540054
    p = numerator / denominator
    scale = 1 + z * z / denominator
    center = (p + z * z / (2 * denominator)) / scale
    radius = z * math.sqrt(p * (1 - p) / denominator + z * z / (4 * denominator**2)) / scale
    return [max(0.0, center - radius), min(1.0, center + radius)]


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * q) - 1)]


def _prediction(result: dict) -> str | None:
    value = result.get("canonical_id")
    return value if result.get("status") == "resolved" and isinstance(value, str) else None


def summarise(records: list[dict]) -> dict:
    accepted = [r for r in records if r["accepted_id"] is not None]
    correct = [r for r in accepted if r["correct_accepted"]]
    unique = [r for r in records if r["gold_kind"] == "unique"]
    unsafe = [r for r in records if r["gold_kind"] != "unique"]
    wrong_unique = [r for r in accepted if r["gold_kind"] == "unique" and not r["correct_accepted"]]
    precision = ratio(len(correct), len(accepted))
    recall = ratio(len(correct), len(unique))
    p, r = precision["value"], recall["value"]
    result = {
        "queries": len(records),
        "gold_kind_counts": dict(sorted(Counter(r["gold_kind"] for r in records).items())),
        "status_counts": dict(sorted(Counter(r["status"] for r in records).items())),
        "accepted_precision": precision,
        "identity_recall": recall,
        "f1": None if p is None or r is None else (2 * p * r / (p + r) if p + r else 0.0),
        "coverage": ratio(len(accepted), len(records)),
        "abstention": ratio(len(records) - len(accepted), len(records)),
        "wrong_link_rate_among_accepted": ratio(len(accepted) - len(correct), len(accepted)),
        "wrong_unique_link_rate": ratio(len(wrong_unique), len(unique)),
        "unsafe_acceptance": ratio(sum(r["accepted_id"] is not None for r in unsafe), len(unsafe)),
        "input_mutations": sum(r["input_mutated"] for r in records),
        "execution_errors": sum(r["status"] == "error" for r in records),
        "expected_behavior_failures": sum(not r["expected_behavior_pass"] for r in records),
        "precision_wilson_95_descriptive_only": wilson(len(correct), len(accepted)),
        "query_latency_ms": {
            "p50": percentile([r["latency_ms"] for r in records], .50),
            "p95": percentile([r["latency_ms"] for r in records], .95),
            "total": sum(r["latency_ms"] for r in records),
        },
    }
    for kind in ("ambiguous", "nil", "conflicting"):
        subset = [r for r in records if r["gold_kind"] == kind]
        result[kind + "_unsafe_acceptance"] = ratio(
            sum(r["accepted_id"] is not None for r in subset), len(subset))
    eligibility_known = (any(r.get("candidate_rows", 0) for r in records)
                         and all(r.get("candidate_source_eligibility_known", False) for r in records))
    result["candidate_source_eligibility"] = "available" if eligibility_known else "not_supplied_by_method"
    for k in (1, 5, 10):
        result["retrieval_recall_at_" + str(k)] = ratio(
            sum(r["gold_rank"] is not None and r["gold_rank"] <= k for r in unique), len(unique))
        result["eligible_retrieval_recall_at_" + str(k)] = (ratio(
            sum(r.get("eligible_gold_rank") is not None and r["eligible_gold_rank"] <= k for r in unique),
            len(unique)) if eligibility_known else None)
    return result


def group_summaries(records: list[dict], field: str) -> dict:
    groups = defaultdict(list)
    for record in records:
        groups[record[field]].append(record)
    return {key: summarise(group) for key, group in sorted(groups.items())}


def pair_summary(records: list[dict]) -> dict:
    positive = [r for r in records if r["gold_same"]]
    forbidden = [r for r in records if not r["gold_same"]]
    distinct = [r for r in records if r["relationship"] == "distinct"]
    undetermined = [r for r in records if r["relationship"] == "undetermined"]
    merges = [r for r in records if r["decision"] == "same"]
    correct = [r for r in merges if r["gold_same"]]
    return {
        "pairs": len(records),
        "merge_precision": ratio(len(correct), len(merges)),
        "same_identity_recall": ratio(len(correct), len(positive)),
        "forbidden_auto_merge_rate": ratio(sum(r["decision"] == "same" for r in forbidden), len(forbidden)),
        "known_distinct_false_merge_rate": ratio(sum(r["decision"] == "same" for r in distinct), len(distinct)),
        "underqualified_auto_merge_rate": ratio(sum(r["decision"] == "same" for r in undetermined), len(undetermined)),
        "execution_errors": sum(r["decision"] == "error" for r in records),
        "input_mutations": sum(r.get("input_mutated", False) for r in records),
        "decisions": dict(sorted(Counter(r["decision"] for r in records).items())),
    }


def validate_corpus(data: dict) -> None:
    if data["metadata"].get("dataset_type") != "engineered_synthetic_challenge":
        raise ValueError("this harness requires an explicitly synthetic challenge corpus")
    ids = {e["id"] for e in data["catalog"]["entities"]}
    if len(ids) != len(data["catalog"]["entities"]):
        raise ValueError("duplicate catalogue IDs")
    seen = set()
    families = defaultdict(set)
    for case in data["cases"]:
        if case["id"] in seen:
            raise ValueError("duplicate case id")
        seen.add(case["id"])
        families[case["family"]].add(case["split"])
        if case["gold_kind"] not in {"unique", "ambiguous", "nil", "conflicting"}:
            raise ValueError("unknown gold kind")
        if case["gold_kind"] == "unique" and len(case["gold_ids"]) != 1:
            raise ValueError("unique cases require one canonical gold id")
        if case["gold_kind"] == "nil" and case["gold_ids"]:
            raise ValueError("NIL cases cannot contain a canonical gold id")
        if not set(case["gold_ids"]) <= ids:
            raise ValueError("gold references absent catalogue entity")
    if any(len(splits) != 1 for splits in families.values()):
        raise ValueError("entity family leaked across development/test splits")
    pair_ids = set()
    for pair in data["pair_assertions"]:
        if pair["id"] in pair_ids:
            raise ValueError("duplicate pair id")
        pair_ids.add(pair["id"])
        if pair.get("relationship") not in {"same", "distinct", "undetermined"}:
            raise ValueError("pair requires same/distinct/undetermined relationship")
        if pair["gold_same"] != (pair["relationship"] == "same"):
            raise ValueError("pair merge label conflicts with relationship")


def make_predictors(data: dict, methods: tuple[str, ...]) -> tuple[dict, dict, dict]:
    catalogue = data["catalog"]
    index_started = time.perf_counter()
    index = LexicalIndex(catalogue["entities"])
    index_ms = (time.perf_counter() - index_started) * 1000
    exact = defaultdict(list)
    for entity in catalogue["entities"]:
        exact[retrieval_key(entity["label"])].append(entity["id"])
    predictors, comparators, setup = {}, {}, {}
    if "exact_label" in methods:
        def exact_predict(mention, as_of):
            ids = exact.get(retrieval_key(mention.get("text", "")), [])
            return {
                "status": "resolved" if len(ids) == 1 else "ambiguous" if ids else "unresolved",
                "canonical_id": ids[0] if len(ids) == 1 else None,
                "candidates": [{"entity_id": entity_id, "score": 1.0, "method": "exact_label",
                                "reasons": ["baseline_ignores_type_qualifiers_provenance_and_identifiers"]}
                               for entity_id in sorted(ids)],
                "reasons": ["comparison_baseline_not_production_policy"],
            }
        predictors["exact_label"] = exact_predict
        setup["exact_label"] = {"status": "run", "identity_rules": "preferred label only; ignores kind, qualifiers, identifiers and provenance"}
    if "unsafe_char_top1" in methods:
        def unsafe_predict(mention, as_of):
            candidates = index.propose(mention.get("text", ""), limit=10)
            return {"status": "resolved" if candidates else "unresolved",
                    "canonical_id": candidates[0]["entity_id"] if candidates else None,
                    "candidates": candidates, "reasons": ["deliberately_unsafe_top1_no_threshold_no_identity_checks"]}
        predictors["unsafe_char_top1"] = unsafe_predict
        setup["unsafe_char_top1"] = {"status": "run", "index_build_ms": index_ms, **index.manifest}
    if "guarded" in methods:
        try:
            from biomedical_normalization.service import NormalizationService
            started = time.perf_counter()
            service = NormalizationService(catalogue, allow_synthetic=True)
            setup["guarded"] = {"status": "run", "setup_ms": (time.perf_counter() - started) * 1000,
                                "allow_synthetic": True, "fixture_only": True}
            predictors["guarded"] = lambda mention, as_of: service.resolve(mention, as_of=as_of, limit=10)
            comparators["guarded"] = lambda left, right, as_of: service.compare(left, right, as_of=as_of)
        except Exception as exc:
            setup["guarded"] = {"status": "not_run", "reason": type(exc).__name__ + ": " + str(exc)}
    return predictors, comparators, setup


def evaluate_method(data: dict, predict, compare=None) -> dict:
    records, pair_records = [], []
    default_as_of = data["metadata"]["default_as_of"]
    for case in data["cases"]:
        mention = deepcopy(case["mention"])
        before = deepcopy(mention)
        started = time.perf_counter()
        try:
            result = predict(mention, case.get("as_of", default_as_of))
        except Exception as exc:
            result = {"status": "error", "canonical_id": None, "candidates": [],
                      "reasons": [type(exc).__name__ + ": " + str(exc)]}
        latency = (time.perf_counter() - started) * 1000
        accepted_id = _prediction(result)
        correct = case["gold_kind"] == "unique" and accepted_id == case["gold_ids"][0]
        candidates = result.get("candidates", [])
        candidate_ids = [candidate.get("entity_id") for candidate in candidates]
        gold_rank = next((i + 1 for i, cid in enumerate(candidate_ids) if cid in case["gold_ids"]), None)
        eligibility_known = all(isinstance(candidate.get("source_eligible"), bool) for candidate in candidates)
        eligible_ids = [candidate.get("entity_id") for candidate in candidates if candidate.get("source_eligible") is True]
        eligible_rank = next((i + 1 for i, cid in enumerate(eligible_ids) if cid in case["gold_ids"]), None)
        behavior = result.get("status") in case["expected_status"]
        if result.get("status") == "resolved":
            behavior = behavior and correct
        records.append({
            "case_id": case["id"], "family": case["family"], "split": case["split"],
            "category": case["category"], "scenario": case["scenario"],
            "gold_kind": case["gold_kind"], "gold_ids": case["gold_ids"],
            "accepted_id": accepted_id, "correct_accepted": bool(correct),
            "status": result.get("status", "error"), "gold_rank": gold_rank,
            "candidate_ids": candidate_ids, "candidates": candidates,
            "candidate_rows": len(candidates), "candidate_source_eligibility_known": eligibility_known,
            "eligible_candidate_ids": eligible_ids, "eligible_gold_rank": eligible_rank,
            "reasons": result.get("reasons", []), "latency_ms": latency,
            "expected_behavior_pass": bool(behavior), "input_mutated": before != mention,
        })
    for pair in data["pair_assertions"]:
        left, right = deepcopy(pair["left"]), deepcopy(pair["right"])
        before_left, before_right = deepcopy(left), deepcopy(right)
        try:
            if compare is not None:
                result = compare(left, right, default_as_of)
                decision = result.get("decision", "error")
                reasons = result.get("reasons", [])
            else:
                left_result, right_result = predict(left, default_as_of), predict(right, default_as_of)
                left_id, right_id = _prediction(left_result), _prediction(right_result)
                decision = ("same" if left_id == right_id else "different") if left_id and right_id else "unresolved"
                reasons = ["baseline_pair_from_top1_identity_predictions"]
        except Exception as exc:
            decision, reasons = "error", [type(exc).__name__ + ": " + str(exc)]
        pair_records.append({
            "pair_id": pair["id"], "family": pair["family"], "split": pair["split"],
            "category": pair["category"], "gold_same": pair["gold_same"],
            "relationship": pair["relationship"], "decision": decision, "reasons": reasons,
            "forbidden_merge": decision == "same" and not pair["gold_same"],
            "input_mutated": before_left != left or before_right != right,
        })
    return {
        "summary": summarise(records), "by_split": group_summaries(records, "split"),
        "by_scenario": group_summaries(records, "scenario"),
        "by_family": group_summaries(records, "family"),
        "by_category": group_summaries(records, "category"),
        "pair_summary": pair_summary(pair_records),
        "failures": [r["case_id"] for r in records if not r["expected_behavior_pass"]],
        "forbidden_merges": [r["pair_id"] for r in pair_records if r["forbidden_merge"]],
        "predictions": records, "pair_predictions": pair_records,
    }


def retrieval_record(case: dict, candidates: list[dict], entities: dict, sources: dict,
                     default_as_of: str, *, latency_ms: float = 0.0, reused_query=False) -> dict:
    """Apply provenance-only gates; qualification and identity remain separate."""
    from biomedical_normalization.contract import source_eligible
    cutoff = case.get("as_of", default_as_of)
    proposals = deepcopy(candidates)
    for proposal in proposals:
        entity = entities[proposal["entity_id"]]
        evidence, issues, group_valid = [], [], []
        for references in (entity.get("source_ids", []), proposal.get("name_source_ids", [])):
            valid_references, group_issues = [], []
            for ref in references:
                valid, why = source_eligible(sources.get(ref, {}), cutoff, allow_synthetic=True)
                if valid:
                    valid_references.append(ref)
                else:
                    group_issues.extend(why)
            group_valid.append(bool(valid_references))
            evidence.extend(valid_references)
            if not valid_references:
                issues.extend(group_issues or ["matched_entity_or_name_has_no_evidence"])
        proposal["source_eligible"] = all(group_valid)
        proposal["evidence_source_ids"] = sorted(set(evidence))
        proposal["reasons"] = list(dict.fromkeys(proposal.get("reasons", []) + issues))
    ids = [proposal["entity_id"] for proposal in proposals]
    eligible_ids = [proposal["entity_id"] for proposal in proposals if proposal["source_eligible"]]
    rank = lambda values: next((i + 1 for i, value in enumerate(values) if value in case["gold_ids"]), None)
    text = case["mention"].get("text", "")
    script = ("contains_cyrillic" if any("\u0400" <= char <= "\u052f" for char in text)
              else "latin_no_cyrillic" if any("a" <= char.lower() <= "z" for char in text)
              else "other_or_empty")
    return {
        "case_id": case["id"], "gold_kind": case["gold_kind"], "gold_ids": case["gold_ids"],
        "family": case["family"], "split": case["split"], "category": case["category"],
        "scenario": case["scenario"], "script": script, "has_text": bool(text.strip()),
        "gold_rank": rank(ids), "eligible_gold_rank": rank(eligible_ids),
        "candidate_ids": ids, "eligible_candidate_ids": eligible_ids, "candidates": proposals,
        "latency_ms": latency_ms, "query_embedding_reused": reused_query,
    }


def summarise_retrieval(records: list[dict]) -> dict:
    unique = [row for row in records if row["gold_kind"] == "unique"]
    with_text = [row for row in unique if row["has_text"]]
    metrics = {}
    for key, selected, rank_key in (
        ("raw_recall", unique, "gold_rank"),
        ("source_eligible_recall", unique, "eligible_gold_rank"),
        ("raw_recall_nonempty_text", with_text, "gold_rank"),
        ("source_eligible_recall_nonempty_text", with_text, "eligible_gold_rank"),
    ):
        metrics[key] = {str(k): ratio(sum(row[rank_key] is not None and row[rank_key] <= k
                                         for row in selected), len(selected)) for k in (1, 5, 10)}
    return {"queries": len(records), "unique_gold_cases": len(unique),
            "unique_gold_nonempty_text": len(with_text),
            "empty_text_queries": sum(not row["has_text"] for row in records),
            "identity_decisions": 0, **metrics}


def retrieval_report(records: list[dict]) -> dict:
    result = {"summary": summarise_retrieval(records), "predictions": records}
    for field in ("script", "scenario", "split", "category"):
        groups = defaultdict(list)
        for record in records:
            groups[record[field]].append(record)
        result["by_" + field] = {key: summarise_retrieval(group) for key, group in sorted(groups.items())}
    return result


def evaluate_embeddings(data: dict, model_dir, family: str) -> dict:
    availability = embedding_availability(model_dir)
    if availability["status"] != "available_not_run":
        return availability
    try:
        import importlib.metadata
        entities = {entity["id"]: entity for entity in data["catalog"]["entities"]}
        sources = {source["id"]: source for source in data["catalog"]["sources"]}
        started = time.perf_counter()
        index = LocalEmbeddingIndex(model_dir, list(entities.values()), family=family)
        setup_seconds = time.perf_counter() - started
        lexical = {
            "all_names": LexicalIndex(list(entities.values())),
            "preferred_labels": LexicalIndex([{**entity, "aliases": []} for entity in entities.values()]),
        }
        modes = {key: [] for key in lexical}
        baseline_modes = {key: [] for key in lexical}
        query_cache, uncached_latency = {}, []
        inference_started = time.perf_counter()
        for case in data["cases"]:
            text = case["mention"].get("text", "")
            reused = text in query_cache
            query_started = time.perf_counter()
            if not reused:
                query_cache[text] = index.propose_modes(text, 10)
                uncached_latency.append((time.perf_counter() - query_started) * 1000)
            latency_ms = (time.perf_counter() - query_started) * 1000
            for mode, candidates in query_cache[text].items():
                modes[mode].append(retrieval_record(
                    case, candidates, entities, sources, data["metadata"]["default_as_of"],
                    latency_ms=latency_ms, reused_query=reused))
                baseline_modes[mode].append(retrieval_record(
                    case, lexical[mode].propose(text, 10), entities, sources,
                    data["metadata"]["default_as_of"]))
        snapshot_path = Path(model_dir) / "download_manifest.json"
        snapshot = json.loads(snapshot_path.read_text()) if snapshot_path.is_file() else None
        return {
            "status": "run", "purpose": "candidate_generation_only_no_identity_acceptance",
            "manifest": index.manifest, "public_model_snapshot": snapshot,
            "setup_seconds": setup_seconds,
            "retrieval_evaluation_seconds": time.perf_counter() - inference_started,
            "query_count": len(data["cases"]), "unique_query_texts": len(query_cache),
            "uncached_query_latency_ms": {"p50": percentile(uncached_latency, .50),
                                          "p95": percentile(uncached_latency, .95)},
            "dependencies": {name: importlib.metadata.version(name)
                             for name in ("torch", "transformers", "safetensors", "numpy")},
            "index_modes": {
                "all_names": {"names": len(index.rows), "entities": len(entities)},
                "preferred_labels": {"names": sum(row["origin"] == "preferred_label" for row in index.rows),
                                     "entities": len(entities)},
            },
            "methodology": {
                "model_loads": 1, "query_vectors": "one encoding per distinct text, reused across both index modes",
                "document_vectors": "one encoding per catalogue name; preferred-label subset reuses those vectors",
                "lexical_comparison": "same text-only top-10 task; TF-IDF recomputed for each index vocabulary",
                "source_eligibility": "both catalogue entity and matching name require dated verified fixture provenance; not a full identity or qualification gate",
                "script": "Unicode script heuristic, not language detection; Cyrillic may be mixed RU/EN",
                "ablation_limit": "preferred-only tests removal of supplied aliases, not an unseen-pretraining guarantee",
                "empty_text": "text-only models return no candidates for identifier-only mentions",
                "acceptance": "no identity acceptance, including underqualified or conflicting queries",
            },
            "modes": {mode: retrieval_report(rows) for mode, rows in modes.items()},
            "lexical_comparison": {mode: retrieval_report(rows) for mode, rows in baseline_modes.items()},
        }
    except Exception as exc:
        return {"status": "not_run", "reason": type(exc).__name__ + ": " + str(exc),
                "network_used": False}


def run(corpus_path: Path, methods: tuple[str, ...] = METHODS,
        model_dir=None, embedding_family="sapbert") -> dict:
    started = time.perf_counter()
    raw = corpus_path.read_bytes()
    data = json.loads(raw)
    validate_corpus(data)
    predictors, comparators, setup = make_predictors(data, methods)
    try:
        git_head = subprocess.run(["git", "-C", str(STAGE), "rev-parse", "HEAD"],
                                  capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        git_head = None
    code_files = [Path(__file__), STAGE / "biomedical_normalization/retrieval.py",
                  STAGE / "biomedical_normalization/service.py",
                  STAGE / "biomedical_normalization/resolver.py",
                  STAGE / "biomedical_normalization/contract.py"]
    result = {
        "schema_version": "entity-linking-evaluation/1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "corpus_sha256": hashlib.sha256(raw).hexdigest(),
        "corpus_metadata": data["metadata"],
        "catalogue_counts": {key: len(data["catalog"][key]) for key in ("entities", "sources", "relations")},
        "queries": len(data["cases"]), "pairs": len(data["pair_assertions"]),
        "execution": {"python": sys.version, "platform": platform.platform(), "git_head": git_head,
                      "network_used": False, "production_database_accessed": False,
                      "code_sha256": {str(p.relative_to(STAGE)): hashlib.sha256(p.read_bytes()).hexdigest()
                                      for p in code_files if p.is_file()}},
        "setup": setup,
        "methodology": {
            "precision": "correct unique accepted canonical IDs / all accepted IDs",
            "identity_recall": "correct accepted IDs / all uniquely identified gold cases, including evidence-insufficient cases",
            "candidate_recall": "correct canonical ID in raw top-k / uniquely identified gold cases; no type substitution counts",
            "eligible_candidate_recall": "same gold denominator after filtering candidates by explicit source_eligible=True, null when method does not supply flags; not an identity acceptance metric",
            "unsafe_acceptance": "accepted ID on ambiguous, NIL or contradictory input / all such inputs",
            "pair_policy": "Undetermined pairs forbid automatic merge without claiming biological distinctness",
            "uncertainty": "Wilson intervals are descriptive under Bernoulli assumptions; engineered correlated fixtures are not a population sample",
            "baseline_comparability": "Same frozen catalogue; unsafe baselines ignore type, provenance, scope and qualifiers deliberately",
            "external_validity": "Engineered synthetic challenge/regression corpus; catalogue-smoke is dictionary coverage; not clinical or external validation",
            "leakage": "Family-disjoint named splits; labels visible to implementers; no model/threshold fitting performed",
        },
        "methods": {},
    }
    for method, predict in predictors.items():
        result["methods"][method] = evaluate_method(data, predict, comparators.get(method))
    result["embedding_experiment"] = evaluate_embeddings(data, model_dir, embedding_family)
    result["execution"]["elapsed_seconds"] = time.perf_counter() - started
    result["execution"]["peak_rss_native_units"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result["execution"]["peak_rss_units"] = "KiB on Linux; bytes on macOS"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--methods", default=",".join(METHODS))
    parser.add_argument("--embedding-model-dir", type=Path)
    parser.add_argument("--embedding-family", default="sapbert",
                        choices=("sapbert", "multilingual_sapbert", "biomedbert", "biolinkbert", "multilingual_e5", "bge_m3"))
    parser.add_argument("--strict", action="store_true", help="Fail when guarded regression or safety checks fail/not run")
    args = parser.parse_args()
    methods = tuple(args.methods.split(","))
    if not methods or any(method not in METHODS for method in methods) or len(set(methods)) != len(methods):
        parser.error("--methods requires unique comma-separated supported method names")
    result = run(args.corpus, methods, args.embedding_model_dir, args.embedding_family)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    compact = {"corpus_sha256": result["corpus_sha256"], "queries": result["queries"], "pairs": result["pairs"],
               "setup": result["setup"],
               "methods": {name: {"summary": value["summary"], "pair_summary": value["pair_summary"],
                                  "failures": value["failures"], "forbidden_merges": value["forbidden_merges"]}
                           for name, value in result["methods"].items()},
               "embedding_experiment": {
                   key: ({mode: {"summary": report["summary"], "by_script": report["by_script"],
                                 "by_scenario": report["by_scenario"]} for mode, report in value.items()}
                         if key in {"modes", "lexical_comparison"} else value)
                   for key, value in result["embedding_experiment"].items() if key != "predictions"},
               "output": str(args.output.resolve())}
    print(json.dumps(compact, ensure_ascii=False, indent=2, allow_nan=False))
    if args.strict:
        guarded = result["methods"].get("guarded")
        if guarded is None or guarded["failures"] or guarded["forbidden_merges"]:
            return 1
        if (guarded["summary"]["execution_errors"] or guarded["summary"]["input_mutations"]
                or guarded["pair_summary"]["execution_errors"] or guarded["pair_summary"]["input_mutations"]):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
