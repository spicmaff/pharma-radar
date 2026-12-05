"""Transparent lower-complexity comparators. No gold access or paid APIs."""
from __future__ import annotations

import collections
import math
import re
import time

from .core import SCHEMA, date, digest, verify_pack, unique_index


def tokenize(text):
    return re.findall(r"[\w-]+", text.casefold(), flags=re.UNICODE)


def bm25(query, documents, k1=1.5, b=.75):
    tokens = {sid: tokenize(text) for sid, text in documents.items()}
    if not tokens:
        return []
    terms = set(tokenize(query))
    dfs = collections.Counter(t for ts in tokens.values() for t in set(ts))
    avg = sum(map(len, tokens.values())) / len(tokens) or 1
    result = []
    for sid, ts in tokens.items():
        freq = collections.Counter(ts)
        score = 0.
        for t in terms:
            idf = math.log(1 + (len(tokens)-dfs[t]+.5)/(dfs[t]+.5))
            f = freq[t]
            if f:
                score += idf * f * (k1+1)/(f+k1*(1-b+b*len(ts)/avg))
        if score > 0:
            result.append((sid, score))
    return sorted(result, key=lambda x: (-x[1], x[0]))


def run_baseline(pack: dict, method="bm25", k=10) -> dict:
    verify_pack(pack)
    if any(t["track"] == "open_web" for t in pack["tasks"]):
        raise ValueError("corpus baseline cannot access hidden open-web reference documents")
    if method not in {"bm25", "all_eligible", "phase_recency", "abstain"}:
        raise ValueError("unknown baseline")
    if type(k) is not int or k < 1:
        raise ValueError("k must be a positive integer")
    sources = {s["source_id"]: s for s in pack["sources"]}
    answers = []
    for task in pack["tasks"]:
        wall, cpu = time.perf_counter(), time.process_time()
        available = {sid: sources[sid] for sid in task["source_ids"]}
        if method == "bm25":
            rank = bm25(task["question"], {sid: s["title"] + " " + s["text"] for sid, s in available.items()})
            selected = [sid for sid, score in rank[:k]]
        elif method == "all_eligible":
            selected = sorted(available)
        elif method == "phase_recency":
            selected = sorted(available, key=lambda sid: (-available[sid].get("phase", 0), -date(available[sid]["available_at"]).toordinal(), sid))[:k]
        else:
            selected = []
        # IDs are indexed source metadata, not gold answers. No clinical claims.
        candidates = sorted({v for sid in selected for v in available[sid].get("candidate_ids", [])})
        studies = sorted({v for sid in selected for v in available[sid].get("study_ids", [])})
        answers.append({"task_id": task["task_id"], "abstained": method == "abstain",
                        "retrieved_sources": selected, "candidate_ids": candidates,
                        "study_ids": studies, "numbers": [], "facts": [], "claims": [], "dossier": {},
                        "decision": {"action": "needs_review", "reason": "Retrieval-only baseline has no clinical or commercial decision model."},
                        "resources": {"wall_seconds": time.perf_counter()-wall,
                                      "cpu_seconds": time.process_time()-cpu, "tool_calls": 0,
                                      "tokens_input": None, "tokens_output": None, "cost": None},
                        "limitations": ["BM25/metadata baseline is not ordinary ChatGPT or PHARMA RADAR.",
                                        "The use of curated metadata must be matched in comparator access."]})
    return {"schema": SCHEMA, "pack_sha256": pack["pack_sha256"], "strict_snapshot": pack["strict_snapshot"],
            "status": "completed", "system": {"name": method, "version": "1.0.0", "kind": "retrieval_baseline"},
            "config": {"k": k, "k1": 1.5, "b": .75}, "answers": answers}


def temporal_prevalence(training: list[dict], cutoff: str, target: str, *, horizon_days=None) -> dict:
    """Use only completed, publicly known development outcomes of same endpoint.

    No smoothing or phase probabilities are secretly fitted on held-out outcomes.
    No available observations => explicit abstention, not an arbitrary 50%.
    """
    unique_index(training, "case_id", "prevalence training")
    if horizon_days is not None and (type(horizon_days) is not int or horizon_days < 1):
        raise ContractError("positive integer horizon_days required")
    allowed = [r for r in training if r.get("split") == "development"
               and r.get("target") == target and r.get("outcome") in (0, 1)
               and (horizon_days is None or r.get("horizon_days") == horizon_days)
               and r.get("outcome_available_at") and date(r["outcome_available_at"]) <= date(cutoff)]
    return {"probability": sum(r["outcome"] for r in allowed)/len(allowed) if allowed else None,
            "n": len(allowed), "training_ids": [r["case_id"] for r in allowed],
            "horizon_days": horizon_days,
            "scope": "same_endpoint_and_horizon" if horizon_days is not None else "event_type_prevalence_without_horizon_not_a_forecast",
            "status": "estimated" if allowed else "abstained_no_temporally_eligible_training"}


def stable_answer_hash(submission: dict) -> str:
    """Semantic replay hash excludes only actual resource observations."""
    return digest([{k: v for k, v in a.items() if k != "resources"} for a in submission["answers"]])
