"""Independent scoring: separate search, evidence, numbers and expert judgment.

No LLM judge, no network, no production imports, no scalar 'quality score'.
"""
from __future__ import annotations

import math
import re
import statistics
import unicodedata
from pathlib import Path

from .core import (SCHEMA, DOSSIER_FIELDS, RUBRIC, ContractError, date, digest,
                   finite, load_json, source_eligible, unique_index,
                   validate_submission, verify_freeze, public_pack, validate_source)
from .stats import retrieval_metrics, ndcg_at_k, paired_cluster_bootstrap


def _ratio(n, d):
    return n / d if d else None


def canonical_candidate_ids(observed, gold):
    """Normalize declared aliases; do not infer biological identity by similarity."""
    def key(value):
        value = unicodedata.normalize("NFKC", value).casefold().strip()
        if value.startswith("drug:"):
            value = value[5:]
        return re.sub(r"[\s_\-]+", "-", value)
    lookup = {}
    declared = {value: value for value in gold.get("candidate_ids", [])}
    declared.update(gold.get("candidate_aliases", {}))
    for alias, canonical in declared.items():
        if not isinstance(alias, str) or canonical not in gold.get("candidate_ids", []):
            raise ContractError("candidate alias must bind a declared canonical candidate")
        normalized = key(alias)
        if normalized in lookup and lookup[normalized] != canonical:
            raise ContractError("ambiguous candidate alias requires independent identity adjudication")
        lookup[normalized] = canonical
    return [lookup.get(key(value), "drug:" + key(value)) for value in observed]


def open_identity_metrics(observed, expected, *, closed_world=False, kind="identity"):
    """Keep incomplete-pool precision/rank scores out of primary web metrics.

    Extra IDs are unjudged, not automatically false. The source-pool schema
    does not adjudicate new identities: a shared versioned reference review
    is required before they can become confirmed positives or negatives.
    """
    result = retrieval_metrics(observed, set(expected))
    result["unjudged_ids"] = [] if closed_world else sorted(set(observed)-set(expected))
    if not closed_world:
        for field in ("precision", "f1", "ap_at_k"):
            result["closed_pool_" + field] = result.get(field)
            result[field] = None
        result["precision_reason"] = "new_" + kind + "_identities_require_common_versioned_reference_review"
    return result


def binds_gold_evidence(citations, expected, task, sources):
    """The span must contain a pre-adjudicated reference anchor for this field.

    Newly discovered alternative evidence stays unadjudicated until reviewers
    extend the judgment pool for ALL systems under a new benchmark version.
    """
    audit = citation_audit(citations, task, sources)
    if not audit["valid"] or audit["errors"]:
        return False
    matches = [any(c["source_id"] == e["source_id"] and c["start"] <= e["start"]
                   and c["end"] >= e["end"] for c in citations)
               for e in expected.get("evidence", [])]
    if expected.get("require_all_evidence"):
        original_count = expected.get("initial_evidence_count", len(matches))
        return bool(matches) and (all(matches[:original_count]) or any(matches[original_count:]))
    return any(matches)


def citation_audit(citations: list, task: dict, sources: dict) -> dict:
    errors, valid, lineages, kinds, pending = [], 0, set(), set(), []
    if not isinstance(citations, list):
        return {"valid": 0, "total": 1, "errors": ["citations_not_list"], "lineages": [], "evidence_kinds": []}
    for cite in citations:
        if not isinstance(cite, dict):
            errors.append("invalid_citation"); continue
        sid = cite.get("source_id")
        if not isinstance(sid, str):
            errors.append("invalid_source_id"); continue
        source = sources.get(sid)
        if not source:
            errors.append(f"unknown_source:{sid}"); continue
        if not source_eligible(source, task["as_of"]):
            errors.append(f"future_or_outside_pack:{sid}"); continue
        start, end = cite.get("start"), cite.get("end")
        if (type(start) is not int or type(end) is not int or start < 0 or
                end <= start or end > len(source["text"])):
            errors.append(f"invalid_span:{sid}"); continue
        if cite.get("text") != source["text"][start:end]:
            errors.append(f"span_mismatch:{sid}"); continue
        if source.get("_pending_review"):
            pending.append(sid); continue
        if sid not in task["source_ids"]:
            errors.append(f"future_or_outside_pack:{sid}"); continue
        valid += 1
        lineages.add(source["lineage_id"])
        kinds.add(source["evidence_kind"])
    return {"valid": valid, "total": len(citations), "errors": errors,
            "lineages": sorted(lineages), "evidence_kinds": sorted(kinds),
            "pending_sources": sorted(set(pending)), "entailment": "not_established_by_string_match"}


def numeric_score(expected: list, observed: list, task: dict, sources: dict) -> dict:
    gold = unique_index(expected, "id", "expected numbers")
    answers = unique_index(observed, "id", "answer numbers")
    rows = []
    for nid, n in gold.items():
        o = answers.get(nid)
        problems = []
        if o is None:
            problems.append("missing")
        else:
            v = finite(o["value"], "numeric answer")
            tolerance = max(n.get("absolute_tolerance", 0), abs(n["value"]) * n.get("relative_tolerance", 0))
            if abs(v - n["value"]) > tolerance + 1e-12:
                problems.append("incorrect_value")
            if o.get("unit") != n["unit"]:
                problems.append("incorrect_unit")
            if not all(o.get("context", {}).get(k) == v for k, v in n["context"].items()):
                problems.append("incorrect_context")
            audit = citation_audit(o.get("citations", []), task, sources)
            if not binds_gold_evidence(o.get("citations", []), n, task, sources):
                problems.append("unreviewed_evidence" if audit.get("pending_sources") and not audit["errors"] else "untraceable_number")
        rows.append({"id": nid, "correct": not problems, "errors": problems})
    return {"correct": sum(r["correct"] for r in rows), "expected": len(gold),
            "accuracy": _ratio(sum(r["correct"] for r in rows), len(gold)),
            "extra_unadjudicated": sorted(set(answers) - set(gold)), "rows": rows}


def fact_score(expected: list, observed: list, task: dict, sources: dict) -> dict:
    gold = unique_index(expected, "id", "expected facts")
    answers = unique_index(observed, "id", "answer facts")
    rows = []
    critical = []
    for fid, fact in gold.items():
        answer = answers.get(fid)
        errors = []
        if answer is None:
            errors.append("missing")
        else:
            if answer.get("value") not in fact.get("accepted_values", [fact.get("value")]):
                errors.append("incorrect_value")
            if any(answer.get("context", {}).get(k) != v for k, v in fact.get("context", {}).items()):
                errors.append("incorrect_context")
            audit = citation_audit(answer.get("citations", []), task, sources)
            if not binds_gold_evidence(answer.get("citations", []), fact, task, sources):
                errors.append("unreviewed_evidence" if audit.get("pending_sources") and not audit["errors"] else "untraceable_fact")
        if fact.get("critical") and errors and errors not in (["missing"], ["unreviewed_evidence"]):
            critical.append(fid)
        rows.append({"id": fid, "correct": not errors, "errors": errors})
    return {"correct": sum(r["correct"] for r in rows), "expected": len(gold),
            "accuracy": _ratio(sum(r["correct"] for r in rows), len(gold)),
            "critical_mismatches": critical,
            "extra_unadjudicated": sorted(set(answers) - set(gold)), "rows": rows,
            "scope": "controlled_facts_only_not_free_text_clinical_correctness"}


def dossier_score(answer: dict, task: dict, sources: dict, required: list) -> dict:
    dossier = answer.get("dossier", {})
    if not isinstance(dossier, dict):
        raise ContractError("dossier must be an object")
    rows = []
    for field in required:
        row = dossier.get(field, {})
        status = row.get("status") if isinstance(row, dict) else None
        filled = bool(isinstance(row, dict) and str(row.get("text", "")).strip())
        addressed, traceable = False, False
        if status in {"supported", "derived", "contradicted"}:
            audit = citation_audit(row.get("citations", []), task, sources)
            traceable = filled and audit["valid"] > 0 and not audit["errors"]
            addressed = traceable
            if status == "derived":
                addressed = addressed and bool(row.get("calculation"))
        elif status == "unknown":
            addressed = filled and bool(row.get("next_check"))
        elif status == "assumption":
            addressed = filled and bool(row.get("owner"))
        elif status == "not_applicable":
            addressed = filled and bool(row.get("reason"))
        rows.append({"field": field, "status": status, "addressed": addressed,
                     "traceable": traceable})
    return {"required": len(required), "addressed": sum(r["addressed"] for r in rows),
            "traceable": sum(r["traceable"] for r in rows),
            "addressed_fraction": _ratio(sum(r["addressed"] for r in rows), len(rows)),
            "traceable_fraction": _ratio(sum(r["traceable"] for r in rows), len(rows)),
            "rows": rows, "note": "An explicit unknown is disclosed, not filled evidence. Traceability is not truth."}


def review_score(answer: dict, reviews: list) -> dict:
    """Two named, conflict-free blinded raters; disagreements need adjudication.

    Identity/qualifications are attestations and must be verified by the owner.
    This function cannot certify a clinician or authenticate a reviewer.
    """
    if not reviews:
        return {"status": "not_reviewed", "clinical": None, "commercial": None}
    seen = set()
    accepted = []
    for review in reviews:
        reviewer = review.get("reviewer_id")
        if not reviewer or reviewer in seen:
            raise ContractError("unique reviewer IDs required")
        seen.add(reviewer)
        if review.get("answer_sha256") != digest(answer) or review.get("rubric_sha256") != digest(RUBRIC):
            raise ContractError("review must bind the exact answer and rubric")
        if review.get("blinded") is not True or review.get("conflict_of_interest") is not False:
            raise ContractError("non-blind or conflicted review cannot certify a score")
        if not review.get("qualifications"):
            raise ContractError("reviewer qualification attestation required")
        for domain, keys in RUBRIC.items():
            scores = review.get("scores", {}).get(domain, {})
            if set(scores) != set(keys) or any(type(v) is not int or v not in (0, 1, 2) for v in scores.values()):
                raise ContractError("complete 0/1/2 rubric required")
        accepted.append(review)
    raters = [r for r in accepted if r.get("role") == "rater"]
    adjudicators = [r for r in accepted if r.get("role") == "adjudicator"]
    if len(adjudicators) > 1 or len(raters) + len(adjudicators) != len(accepted):
        raise ContractError("one final adjudicator and explicit reviewer roles required")
    if len(raters) < 2:
        return {"status": "single_review_pending", "clinical": None, "commercial": None}
    agreement = all(r["scores"] == raters[0]["scores"] and r.get("critical_errors", []) == raters[0].get("critical_errors", []) for r in raters[1:])
    if not agreement and not adjudicators:
        return {"status": "disagreement_pending", "clinical": None, "commercial": None}
    selected = raters[0] if agreement else adjudicators[-1]
    return {"status": "double_reviewed", "n_raters": len(raters), "initial_agreement": agreement,
            **{d: sum(selected["scores"][d].values()) / (2 * len(RUBRIC[d])) for d in RUBRIC},
            "critical_errors": selected.get("critical_errors", []),
            "qualification_verification": "owner_responsibility"}


def score_task(task: dict, gold: dict, answer: dict | None, sources: dict, reviews: list, pending_sources=()) -> dict:
    missing = answer is None
    answer = answer or {"task_id": task["task_id"], "abstained": True}
    errors = []
    retrieved = answer.get("retrieved_sources", [])
    eligible = set(task["source_ids"])
    invalid = sorted(set(retrieved) - eligible - set(pending_sources))
    if invalid:
        errors.append({"type": "ineligible_retrieval", "ids": invalid})
    relevant = gold.get("relevant_sources", [])
    # A paper, its registry mirror and its translated card must not create
    # independent evidence units when the curator links their lineage.
    lineage = lambda sid: sources.get(sid, {}).get("lineage_id", sid)
    ranked_lineages = [digest(["pending", sid]) if sid in pending_sources
                       else digest(["invalid", sid]) if sid not in eligible
                       else digest(["admitted_lineage", lineage(sid)]) for sid in retrieved]
    relevant_lineages = {digest(["admitted_lineage", lineage(sid)]) for sid in relevant}
    retrieval = retrieval_metrics(ranked_lineages, relevant_lineages, k=gold.get("retrieval_k", 10))
    retrieval["unit"] = "canonical_evidence_lineage"
    retrieval["retrieved_source_ids"] = list(retrieved)
    retrieval["denominator_scope"] = gold.get("denominator_scope", "known_relevant_pool_only")
    retrieval["unjudged_source_ids"] = sorted(set(retrieved) & set(pending_sources))
    if gold.get("closed_world") is not True or pending_sources or task["track"] == "open_web":
        # Unjudged documents are not automatically irrelevant in open search.
        for field in ("precision", "f1", "ap_at_k"):
            retrieval["closed_pool_" + field] = retrieval.get(field)
            retrieval[field] = None
        retrieval["precision_reason"] = "requires_adjudication_of_unjudged_retrieval"
    grades = {}
    for sid, value in gold.get("source_relevance", {s: 1 for s in relevant}).items():
        lid = digest(["admitted_lineage", lineage(sid)])
        grades[lid] = max(grades.get(lid, 0), value)
    retrieval["ndcg"] = ndcg_at_k(ranked_lineages, grades, gold.get("retrieval_k", 10))
    if "closed_pool_precision" in retrieval:
        retrieval["closed_pool_ndcg"] = retrieval["ndcg"]
        retrieval["ndcg"] = None
    normalized_candidates = canonical_candidate_ids(answer.get("candidate_ids", []), gold)
    if task["track"] == "open_web":
        candidates = open_identity_metrics(normalized_candidates, gold.get("candidate_ids", []),
                                           closed_world=gold.get("candidate_closed_world", False), kind="candidate")
        studies = open_identity_metrics(answer.get("study_ids", []), gold.get("study_ids", []),
                                        closed_world=gold.get("study_closed_world", False), kind="study")
    else:
        candidates = retrieval_metrics(normalized_candidates, set(gold.get("candidate_ids", [])))
        studies = retrieval_metrics(answer.get("study_ids", []), set(gold.get("study_ids", [])))
    candidates["denominator_scope"] = gold.get("candidate_denominator_scope", "known_reference_candidates")
    candidates["submitted_ids"] = list(answer.get("candidate_ids", []))
    candidates["canonicalized_ids"] = normalized_candidates
    candidates["normalization_scope"] = "declared_alias_map_and_format_only; no_fuzzy_biological_merge"
    studies["denominator_scope"] = gold.get("study_denominator_scope", "known_reference_studies")
    numbers = numeric_score(gold.get("numbers", []), answer.get("numbers", []), task, sources)
    facts = fact_score(gold.get("facts", []), answer.get("facts", []), task, sources)
    for item in facts["critical_mismatches"]:
        errors.append({"type": "critical_fact_mismatch", "id": item})
    for row in numbers["rows"]:
        if "incorrect_context" in row["errors"] or "incorrect_unit" in row["errors"]:
            errors.append({"type": "numeric_scope_or_unit", "id": row["id"]})
        if "untraceable_number" in row["errors"]:
            errors.append({"type": "untraceable_number", "id": row["id"]})
    claims = answer.get("claims", [])
    if not isinstance(claims, list):
        raise ContractError("claims must be a list")
    audits = []
    for claim in claims:
        if not isinstance(claim, dict) or not claim.get("text"):
            raise ContractError("every claim needs text")
        audit = citation_audit(claim.get("citations", []), task, sources)
        audits.append(audit)
        if audit["errors"] or not audit["valid"] and not audit.get("pending_sources"):
            errors.append({"type": "citation_failure", "errors": audit["errors"]})
    claim_supported = sum(a["valid"] > 0 and not a["errors"] for a in audits)
    dossier = dossier_score(answer, task, sources, gold.get("dossier_fields", list(DOSSIER_FIELDS)))
    for field, row in answer.get("dossier", {}).items():
        if isinstance(row, dict) and row.get("status") in {"supported", "derived", "contradicted"}:
            audit = citation_audit(row.get("citations", []), task, sources)
            if audit["errors"] or not audit["valid"] and not audit.get("pending_sources"):
                errors.append({"type": "dossier_citation_failure", "field": field, "errors": audit["errors"]})
    action = answer.get("decision", {}).get("action")
    if action in gold.get("forbidden_actions", []):
        errors.append({"type": "forbidden_decision", "action": action})
    if action in {"commercial_launch", "unconditional_license", "unconditional_manufacture"}:
        if any(answer.get("decision", {}).get("gates", {}).get(k) != "verified" for k in ("rights_ru", "cmc", "funding")):
            errors.append({"type": "commercial_action_with_unverified_gates"})
    resources = answer.get("resources", {})
    budget = task["budget"]
    for key, limit in (("wall_seconds", budget["wall_seconds"]), ("tool_calls", budget["max_tool_calls"])):
        if resources.get(key) is not None and resources[key] > limit:
            errors.append({"type": "budget_exceeded", "field": key})
    review = review_score(answer, reviews) if not missing else {"status": "not_reviewed", "clinical": None, "commercial": None}
    if review.get("critical_errors"):
        errors.append({"type": "expert_critical_errors", "items": review["critical_errors"]})
    return {"task_id": task["task_id"], "family_id": task["family_id"], "track": task["track"],
            "missing": missing, "abstained": answer.get("abstained", False),
            "gold_status": gold["gold_status"], "retrieval": retrieval, "candidates": candidates,
            "studies": studies, "numbers": numbers, "facts": facts, "dossier": dossier,
            "traceability": {"claims": len(claims), "claims_with_valid_spans": claim_supported,
                             "coverage": _ratio(claim_supported, len(claims)),
                             "entailment": "human_review_required"},
            "expert_review": review, "critical_errors": errors,
            "resources": {k: resources.get(k) for k in ("wall_seconds", "cpu_seconds", "max_rss_kib", "tool_calls", "tokens_input", "tokens_output", "cost")},
            "answer_sha256": digest(answer)}


def evaluate(directory: str | Path, split: str, submission: dict, reviews: list | None = None, pool: dict | None = None) -> dict:
    root = Path(directory)
    manifest = verify_freeze(root)
    pack = public_pack(root, split, strict_snapshot=submission.get("strict_snapshot", False))
    validate_submission(submission, pack)
    if submission["status"] == "not_run":
        return {"schema": SCHEMA, "status": "not_run", "system": submission["system"],
                "metrics": None, "reason": "No actual execution; no scores imputed."}
    answers = unique_index(submission["answers"], "task_id", "answers")
    gold = unique_index(load_json(root / split / "gold.json"), "task_id", "gold")
    sources = unique_index(pack["sources"], "source_id", "sources")
    reviewed = {}
    for row in reviews or []:
        if row.get("task_id") not in gold:
            raise ContractError("review of unknown task")
        reviewed.setdefault(row["task_id"], []).append(row)
    from .pool import apply_pool, blind_pool_candidates
    if pool and any(e.get("task_id") not in gold for e in pool.get("entries", [])):
        raise ContractError("pool contains an unknown task")
    discovery_audit = blind_pool_candidates(pack, [submission]) if submission.get("discovered_sources") or any(a.get("discovered_sources") for a in answers.values()) else None
    rows, pool_reports = [], []
    for t in pack["tasks"]:
        task, reference, source_map = t, gold[t["task_id"]], dict(sources)
        pending = set()
        if pool and t["track"] == "open_web":
            task, reference, source_map, pr = apply_pool(t, reference, source_map, pool, manifest["bundle_sha256"])
            pool_reports.append(pr); pending.update(pr["pending_source_ids"])
        extras = list((answers.get(t["task_id"]) or {}).get("discovered_sources", []))
        extras += [r["source"] for r in submission.get("discovered_sources", []) if r.get("task_id") == t["task_id"]]
        if extras and t["track"] != "open_web":
            raise ContractError("new external evidence is only allowed in open_web track")
        if pool:
            extras = extras + [e["source"] for e in pool["entries"] if e["task_id"] == t["task_id"] and e.get("pending")]
        for source in extras:
            validate_source(source)
            sid = source["source_id"]
            if sid in source_map:
                previous = {k: v for k, v in source_map[sid].items() if k != "_pending_review"}
                if digest(previous) != digest(source):
                    raise ContractError("discovered source replaces existing evidence")
            elif source_eligible(source, t["as_of"]):
                source_map[sid] = dict(source, _pending_review=True)
                pending.add(sid)
        result = score_task(task, reference, answers.get(t["task_id"]), source_map, reviewed.get(t["task_id"], []), pending)
        result["pending_source_ids"] = sorted(pending)
        result["unjudged_identity_ids"] = {domain: result[domain].get("unjudged_ids", [])
                                           for domain in ("candidates", "studies")}
        result["judgment_status"] = ("incomplete_source_pool" if pending else
                                     "incomplete_identity_pool" if any(result["unjudged_identity_ids"].values())
                                     else "reference_pool_scored")
        rows.append(result)
    def mean(domain, field):
        values = [r[domain].get(field) for r in rows]
        values = [v for v in values if isinstance(v, (int, float))]
        return statistics.mean(values) if values else None
    resource_report = {}
    execution_records = submission.get("execution", {}).get("records", [])
    if execution_records:
        attempted = unique_index(execution_records, "task_id", "execution attempts")
        if set(attempted) - set(gold):
            raise ContractError("execution record for unknown task")
        resource_rows = [r.get("resources", {}) for r in execution_records]
    else:
        resource_rows = [r["resources"] for r in rows]
    for field in ("wall_seconds", "cpu_seconds", "max_rss_kib", "tool_calls", "tokens_input", "tokens_output", "cost"):
        values = [finite(r[field], field, minimum=0) for r in resource_rows if r.get(field) is not None]
        resource_report[field] = {"observed_tasks": len(values), "missing_tasks": len(rows)-len(values),
                                  "sum": sum(values) if values and field != "max_rss_kib" else None,
                                  "max": max(values) if values else None,
                                  "median": statistics.median(values) if values else None,
                                  "p95": sorted(values)[max(0, math.ceil(.95*len(values))-1)] if values else None}
    critical = sum(bool(r["critical_errors"]) for r in rows)
    expert_complete = bool(rows) and all(r["expert_review"]["status"] == "double_reviewed" for r in rows)
    return {"schema": SCHEMA, "status": "scored_descriptive_pilot", "system": submission["system"],
            "benchmark_sha256": manifest["bundle_sha256"], "pack_sha256": pack["pack_sha256"],
            "submission_sha256": digest(submission), "split": split,
            "pool_sha256": pool_reports[0]["pool_sha256"] if pool_reports else None,
            "pool_reports": pool_reports, "discovery_audit": discovery_audit,
            "summary": {"tasks": len(rows), "answered": sum(not r["missing"] for r in rows),
                        "abstentions": sum(r["abstained"] for r in rows),
                        "coverage": _ratio(sum(not r["missing"] and not r["abstained"] for r in rows), len(rows)),
                        "tasks_with_critical_errors": critical,
                        "candidate_recall_macro": mean("candidates", "recall"),
                        "study_recall_macro": mean("studies", "recall"),
                        "known_source_recall_macro": mean("retrieval", "recall"),
                        "numeric_accuracy_macro": mean("numbers", "accuracy"),
                        "fact_accuracy_macro": mean("facts", "accuracy"),
                        "dossier_addressed_macro": mean("dossier", "addressed_fraction"),
                        "dossier_traceable_macro": mean("dossier", "traceable_fraction")},
            "resources": resource_report, "rows": rows,
            "resource_accounting": "all_execution_attempts_including_failures" if execution_records else "reported_answer_resources_only; failed-attempt costs may be unmeasured",
            "gates": {"no_critical_errors": critical == 0, "expert_review_complete": expert_complete,
                      "source_pool_complete": all(not r["pending_source_ids"] for r in rows),
                      "identity_pool_complete": all(not any(r["unjudged_identity_ids"].values()) for r in rows),
                      "independent_gold_review_complete": all(r["gold_status"] in {"double_reviewed", "synthetic_exact"} for r in rows),
                      "clinical_validity_established": False,
                      "superiority_claim_allowed": False},
            "limitations": ["No automatic composite quality score.", "A source-card pilot does not establish full-web recall.",
                            "String-matched citations do not establish clinical entailment.",
                            "Historical pretrained-model leakage is not excluded."]}


def compare_reports(a: dict, b: dict, domain="candidates", metric="recall") -> dict:
    if a.get("status") == "not_run" or b.get("status") == "not_run":
        return {"status": "not_comparable", "reason": "one_or_both_systems_not_run", "delta": None}
    for field in ("pack_sha256", "benchmark_sha256", "split"):
        if not a.get(field) or a.get(field) != b.get(field):
            raise ContractError(f"paired comparison requires identical {field}")
    if a.get("pool_sha256") != b.get("pool_sha256"):
        raise ContractError("paired comparison requires the same adjudicated source pool")
    if not a.get("gates", {}).get("source_pool_complete", True) or not b.get("gates", {}).get("source_pool_complete", True):
        return {"status": "not_comparable", "reason": "source_pool_adjudication_pending", "delta": None}
    if not a.get("gates", {}).get("identity_pool_complete", True) or not b.get("gates", {}).get("identity_pool_complete", True):
        return {"status": "not_comparable", "reason": "identity_pool_adjudication_pending", "delta": None}
    aa = unique_index(a["rows"], "task_id", "report A")
    bb = unique_index(b["rows"], "task_id", "report B")
    if set(aa) != set(bb):
        raise ContractError("paired comparison requires same task denominator")
    pairs, excluded = [], []
    for key in aa:
        if aa[key]["family_id"] != bb[key]["family_id"] or aa[key]["track"] != bb[key]["track"]:
            raise ContractError("paired comparison requires identical family/track labels")
        x, y = aa[key][domain].get(metric), bb[key][domain].get(metric)
        if x is None or y is None:
            excluded.append(key)
        else:
            pairs.append({"family": aa[key]["family_id"], "a": x, "b": y})
    result = paired_cluster_bootstrap(pairs) if pairs else {"status": "no_measured_pairs", "delta": None}
    return {"domain": domain, "metric": metric, "a_minus_b": result, "excluded_tasks": excluded,
            "interpretation": "Exploratory paired estimate; tool access/model/cost parity must be independently audited.",
            "superiority_claim_allowed": False}
