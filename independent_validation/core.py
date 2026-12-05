"""Strict data contracts, dated evidence and immutable benchmark commitments.

Only stdlib. A manifest is a tamper-evident commitment, not an external timestamp
or an operating-system sandbox. Held-out gold must be kept by a separate owner.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any

from . import VERSION

SCHEMA = "pharma-independent-validation/1"
SPLITS = {"development", "control", "conformance"}
DOSSIER_FIELDS = (
    "identity", "indication_cohort", "regimen_comparator", "efficacy",
    "safety", "evidence_conflicts", "russian_alternatives", "need_access",
    "price_funding", "rights_territory", "manufacturing", "economics",
    "decision", "uncertainty", "review_trigger", "provenance",
)
RUBRIC = {
    "clinical": ["population_estimand", "arm_attribution", "benefit_harm",
                 "bias_multiplicity", "comparability", "uncertainty"],
    "commercial": ["territorial_rights", "capability_cmc", "patient_flow",
                   "economics_assumptions", "alternatives", "reversal_trigger"],
}


class ContractError(ValueError):
    pass


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def load_json(path: str | Path) -> Any:
    def reject(s):
        raise ContractError(f"non-finite JSON constant: {s}")
    def unique(pairs):
        d = {}
        for key, value in pairs:
            if key in d:
                raise ContractError(f"duplicate JSON key: {key}")
            d[key] = value
        return d
    return json.loads(Path(path).read_text(encoding="utf-8"),
                      parse_constant=reject, object_pairs_hook=unique)


def write_json(path: str | Path, value: Any, *, exclusive: bool = False) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                      allow_nan=False) + "\n"
    if exclusive:
        with p.open("x", encoding="utf-8") as f:
            f.write(text)
        return
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)


def date(value: str) -> dt.date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ContractError(f"expected ISO calendar date, got {value!r}")
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ContractError(str(exc)) from exc


def finite(value: Any, field: str, *, minimum=None, maximum=None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ContractError(f"{field}: finite number required")
    if minimum is not None and value < minimum or maximum is not None and value > maximum:
        raise ContractError(f"{field}: outside permitted range")
    return float(value)


def unique_index(rows: list[dict], field: str, name: str) -> dict:
    if not isinstance(rows, list):
        raise ContractError(f"{name} must be a list")
    found = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get(field), str) or not row[field]:
            raise ContractError(f"{name}: missing {field}")
        if field == "task_id" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", row[field]):
            raise ContractError("unsafe task_id")
        if row[field] in found:
            raise ContractError(f"{name}: duplicate {row[field]}")
        found[row[field]] = row
    return found


def validate_source(source: dict) -> None:
    for key in ("source_id", "title", "url", "text", "evidence_kind", "lineage_id"):
        if not isinstance(source.get(key), str) or not source[key].strip():
            raise ContractError(f"source {source.get('source_id')}: {key} required")
    if not source["url"].startswith(("https://", "http://", "synthetic://")):
        raise ContractError("invalid source URL")
    for key in ("published_at", "available_at", "version_at", "retrieved_at"):
        date(source.get(key))
    if date(source["published_at"]) > date(source["available_at"]):
        raise ContractError("public availability precedes publication")
    if date(source["version_at"]) < date(source["published_at"]):
        raise ContractError("version precedes publication")
    if date(source["retrieved_at"]) < max(date(source["available_at"]), date(source["version_at"])):
        raise ContractError("retrieval precedes available source version")
    if source["evidence_kind"] not in {"primary_snapshot", "curated_fact_card", "synthetic"}:
        raise ContractError("unknown evidence kind")
    if source.get("text_sha256") != hashlib.sha256(source["text"].encode()).hexdigest():
        raise ContractError(f"source text hash mismatch: {source['source_id']}")
    if source["evidence_kind"] == "primary_snapshot" and not source.get("snapshot_sha256"):
        raise ContractError("primary snapshot needs a hash of the captured original")


def source_eligible(source: dict, as_of: str, *, strict_snapshot: bool = False) -> bool:
    cutoff = date(as_of)
    dated = all(date(source[k]) <= cutoff for k in ("published_at", "available_at", "version_at"))
    if strict_snapshot:
        return dated and source["evidence_kind"] == "primary_snapshot" and bool(source.get("historical_version_verified"))
    return dated


def validate_bundle(bundle: dict) -> dict:
    if bundle.get("schema") != SCHEMA:
        raise ContractError("unsupported benchmark schema")
    tasks = unique_index(bundle.get("tasks"), "task_id", "tasks")
    sources = unique_index(bundle.get("sources"), "source_id", "sources")
    gold = unique_index(bundle.get("gold"), "task_id", "gold")
    if set(gold) != set(tasks):
        raise ContractError("every task requires exactly one gold record")
    families = {}
    for task in tasks.values():
        family, split = task.get("family_id"), task.get("split")
        if family in families and families[family] != split:
            raise ContractError(f"family leaks between splits: {family}")
        families[family] = split
    for source in sources.values():
        validate_source(source)
        split = families.get(source.get("family_id"))
        if not split or source.get("split", split) != split:
            raise ContractError("source family/split mismatch")
    warnings = []
    for task_id, task in tasks.items():
        date(task.get("as_of"))
        split = task.get("split")
        if split not in SPLITS:
            raise ContractError("invalid split")
        family = task.get("family_id")
        if not family or not task.get("question"):
            raise ContractError("family_id and question required")
        if family in families and families[family] != split:
            raise ContractError(f"family leaks between splits: {family}")
        families[family] = split
        if task.get("track") not in {"frozen_research", "open_web", "historical_prediction", "synthetic_conformance"}:
            raise ContractError("unknown track")
        if task.get("track") == "synthetic_conformance" and split != "conformance":
            raise ContractError("synthetic tasks cannot masquerade as real research")
        finite(task.get("budget", {}).get("wall_seconds"), "wall budget", minimum=1)
        finite(task["budget"].get("max_tool_calls"), "tool-call budget", minimum=0)
        g = gold[task_id]
        if g.get("gold_status") not in {"researcher_draft", "double_reviewed", "synthetic_exact"}:
            raise ContractError("gold annotation status required")
        for key in ("relevant_sources", "required_sources"):
            ids = g.get(key, [])
            if len(ids) != len(set(ids)):
                raise ContractError(f"duplicate gold {key}")
            for sid in ids:
                if sid not in sources:
                    raise ContractError(f"unknown gold source: {sid}")
                if families[sources[sid]["family_id"]] != split:
                    raise ContractError(f"gold evidence crosses split: {task_id}/{sid}")
                if not source_eligible(sources[sid], task["as_of"]):
                    raise ContractError(f"future gold source: {task_id}/{sid}")
        for n in g.get("numbers", []):
            finite(n.get("value"), "gold numeric value")
            finite(n.get("absolute_tolerance", 0), "absolute tolerance", minimum=0)
            finite(n.get("relative_tolerance", 0), "relative tolerance", minimum=0)
            if not n.get("unit") or not isinstance(n.get("context"), dict) or not n["context"]:
                raise ContractError("gold numeric unit/context required")
        for field in g.get("numbers", []) + g.get("facts", []):
            if not field.get("evidence"):
                raise ContractError("scored field needs pre-annotated evidence anchors")
            for anchor in field["evidence"]:
                source = sources.get(anchor.get("source_id"))
                if not source or families[source["family_id"]] != split or not source_eligible(source, task["as_of"]):
                    raise ContractError("ineligible gold evidence anchor")
                start, end = anchor.get("start"), anchor.get("end")
                if type(start) is not int or type(end) is not int or start < 0 or end <= start or end > len(source["text"]):
                    raise ContractError("invalid gold evidence anchor span")
        fields = task.get("answer_fields", {})
        for key in ("numbers", "facts", "identity_pairs"):
            unique_index(g.get(key, []), "id", "gold " + key)
            unique_index(fields.get(key, []), "id", "public " + key)
            for entry in fields.get(key, []):
                if set(entry) - {"id", "question", "unit", "context"}:
                    raise ContractError("public question fields cannot contain answers or evidence anchors")
            expected_ids = {row["id"] for row in g.get(key, [])}
            public_ids = {row["id"] for row in fields.get(key, [])}
            if expected_ids != public_ids:
                raise ContractError(f"publish {key} question field IDs without values")
        if g.get("gold_status") == "researcher_draft":
            warnings.append(f"{task_id}: independent double annotation pending")
    return {"tasks": len(tasks), "sources": len(sources), "families": len(families), "warnings": warnings}


def freeze(bundle: dict, directory: str | Path) -> dict:
    """Commit all input and answer bytes before evaluation; refuse overwrite."""
    counts = validate_bundle(bundle)
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=False)
    manifest = {
        "schema": SCHEMA, "evaluator_version": VERSION,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "bundle_sha256": digest(bundle), "counts": counts,
        "registration": "local_hash_commitment_not_external_preregistration",
        "files": {}, "splits": {},
        "evaluator_files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in sorted(Path(__file__).parent.glob("*.py"))},
        "protocol_document_sha256": hashlib.sha256((Path(__file__).parent / "PROTOCOL_RU.md").read_bytes()).hexdigest()
             if (Path(__file__).parent / "PROTOCOL_RU.md").exists() else None,
    }
    write_json(target / "protocol.json", bundle.get("protocol", {}), exclusive=True)
    manifest["files"]["protocol.json"] = digest(bundle.get("protocol", {}))
    for split in sorted(SPLITS):
        tasks = [t for t in bundle["tasks"] if t["split"] == split]
        ids = {t["task_id"] for t in tasks}
        gold = [g for g in bundle["gold"] if g["task_id"] in ids]
        # All dated corpus documents are searchable, not just relevant gold spans.
        # Source family separation prevents control evidence entering dev packs.
        families = {t["family_id"] for t in tasks}
        sources = [s for s in bundle["sources"] if s.get("family_id") in families]
        for name, value in (("tasks", tasks), ("gold", gold), ("corpus", sources)):
            rel = f"{split}/{name}.json"
            write_json(target / rel, value, exclusive=True)
            manifest["files"][rel] = digest(value)
        manifest["splits"][split] = {"tasks": len(tasks), "families": len(families), "sources": len(sources)}
    write_json(target / "manifest.json", manifest, exclusive=True)
    return manifest


def verify_freeze(directory: str | Path) -> dict:
    root = Path(directory).resolve()
    manifest = load_json(root / "manifest.json")
    expected_files = {"protocol.json"} | {f"{s}/{n}.json" for s in SPLITS for n in ("tasks", "gold", "corpus")}
    if set(manifest.get("files", {})) != expected_files:
        raise ContractError("incomplete frozen-file manifest")
    code = Path(__file__).parent
    if not manifest.get("evaluator_files"):
        raise ContractError("frozen evaluator code commitment required")
    for name, sha in manifest["evaluator_files"].items():
        path = (code / name).resolve()
        if path.parent != code.resolve() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ContractError(f"frozen evaluator changed: {name}")
    if manifest.get("protocol_document_sha256"):
        if hashlib.sha256((code / "PROTOCOL_RU.md").read_bytes()).hexdigest() != manifest["protocol_document_sha256"]:
            raise ContractError("frozen scientific protocol changed")
    for rel, expected in manifest["files"].items():
        path = (root / rel).resolve()
        if not path.is_relative_to(root):
            raise ContractError("manifest path escape")
        if digest(load_json(path)) != expected:
            raise ContractError(f"frozen file changed: {rel}")
    return manifest


def public_pack(directory: str | Path, split: str, *, strict_snapshot: bool = False) -> dict:
    if split not in SPLITS:
        raise ContractError("invalid split")
    root = Path(directory)
    manifest = verify_freeze(root)
    tasks = load_json(root / split / "tasks.json")
    corpus = load_json(root / split / "corpus.json")
    released = []
    for task in tasks:
        # No outcome labels, expected answer lists or relevance judgments here.
        public = {k: task[k] for k in ("task_id", "family_id", "question", "as_of", "track", "budget", "input", "answer_fields") if k in task}
        public["source_ids"] = [s["source_id"] for s in corpus if source_eligible(s, task["as_of"], strict_snapshot=strict_snapshot)]
        released.append(public)
    ids = {sid for t in released for sid in t["source_ids"]}
    sources = [{k: v for k, v in s.items() if k not in {"split", "family_id"}} for s in corpus if s["source_id"] in ids]
    pack = {"schema": SCHEMA, "benchmark_sha256": manifest["bundle_sha256"], "frozen_at": manifest["created_at"], "split": split,
            "strict_snapshot": strict_snapshot, "tasks": released, "sources": sources,
            "rubric": RUBRIC, "dossier_fields": DOSSIER_FIELDS,
            "instructions": "Search the entire eligible corpus for each question. Only each task's source_ids are admissible. Cite exact spans in the supplied text; curated_fact_card spans are curator paraphrases, not quotations from the original publication. Unknown evidence must remain unknown. Do not access gold or outcomes."}
    pack["pack_sha256"] = digest(pack)
    return pack


def participant_task_pack(pack: dict, task_id: str) -> dict:
    """Export only one cutoff at a time; the multi-date index is evaluator-only."""
    verify_pack(pack)
    matches = [t for t in pack["tasks"] if t["task_id"] == task_id]
    if len(matches) != 1:
        raise ContractError("unknown task")
    task = dict(matches[0])
    web = task["track"] == "open_web"
    if web:
        # The evaluator index can contain reference sources; researchers must
        # discover them independently, without a supplied list or snippets.
        task["source_ids"] = []
    return {"schema": SCHEMA, "parent_pack_sha256": pack["pack_sha256"], "task": task,
            "sources": [] if web else [s for s in pack["sources"] if s["source_id"] in task["source_ids"]],
            "instructions": ("Conduct an independent search of public primary sources. No reference source list or corpus is supplied. Respect as_of for publication, first public access and document version. Record every query, tool use, captured source text and SHA-256, including failures. Return discovered_sources for blinded common-pool adjudication. Never send private company data or use paid APIs. Evidence dates alone do not eliminate pretrained knowledge of later outcomes." if web else pack["instructions"]),
            "rubric": pack["rubric"],
            "identity_output_rules": "Use drug:<lowercase-INN-with-hyphens> when the INN is available as_of, otherwise the dated development name. Evaluator-declared aliases are normalized without fuzzy biological merging. Studies use NCT identifiers when available. If no trial identifier is known, use unregistered-study:PMID:<id> as an explicit provisional report-linked study identity; do not count a publication and its NCT as two studies.",
            "dossier_fields": pack["dossier_fields"]}


def verify_pack(pack: dict) -> None:
    value = dict(pack)
    expected = value.pop("pack_sha256", None)
    if expected != digest(value):
        raise ContractError("public pack hash mismatch")
    unique_index(pack["tasks"], "task_id", "pack tasks")
    sources = unique_index(pack["sources"], "source_id", "pack sources")
    for s in sources.values():
        validate_source(s)
    for t in pack["tasks"]:
        for sid in t["source_ids"]:
            if sid not in sources or not source_eligible(sources[sid], t["as_of"], strict_snapshot=pack["strict_snapshot"]):
                raise ContractError("ineligible evidence in task pack")


def validate_submission(submission: dict, pack: dict) -> None:
    verify_pack(pack)
    if submission.get("schema") != SCHEMA or submission.get("pack_sha256") != pack["pack_sha256"]:
        raise ContractError("submission schema/pack mismatch")
    if submission.get("status") not in {"completed", "partial", "not_run", "failed"}:
        raise ContractError("submission execution status required")
    system = submission.get("system", {})
    if not system.get("name") or not system.get("version") or not system.get("kind"):
        raise ContractError("system name/version/kind required (use 'unknown' explicitly)")
    answers = unique_index(submission.get("answers", []), "task_id", "answers")
    valid = {t["task_id"] for t in pack["tasks"]}
    if set(answers) - valid:
        raise ContractError("submission contains unknown tasks")
    if submission["status"] == "not_run" and answers:
        raise ContractError("not_run cannot contain model answers")
    for answer in answers.values():
        if not isinstance(answer.get("abstained", False), bool):
            raise ContractError("abstained must be boolean")
        for key in ("retrieved_sources", "candidate_ids", "study_ids"):
            seq = answer.get(key, [])
            if not isinstance(seq, list) or not all(isinstance(s, str) for s in seq):
                raise ContractError(f"{key} must be string IDs")
        for row in answer.get("numbers", []):
            finite(row.get("value"), "submitted number")
        for key in ("numbers", "facts"):
            unique_index(answer.get(key, []), "id", "submitted " + key)
            for row in answer.get(key, []):
                if not isinstance(row.get("context", {}), dict):
                    raise ContractError("submitted context must be an object")
        for key in ("wall_seconds", "cpu_seconds", "max_rss_kib", "tool_calls", "tokens_input", "tokens_output", "cost"):
            val = answer.get("resources", {}).get(key)
            if val is not None:
                finite(val, key, minimum=0)


def blank_submission(pack: dict, name="ordinary-chatgpt") -> dict:
    verify_pack(pack)
    return {"schema": SCHEMA, "pack_sha256": pack["pack_sha256"], "status": "not_run",
            "system": {"name": name, "version": "unknown", "kind": "external_manual"},
            "answers": [], "capture": {"prompt_sha256": None, "transcript_sha256": None,
                                       "started_at": None, "finished_at": None,
                                       "model_visible": None, "tools": None},
            "limitations": ["No actual session captured. This file is not a ChatGPT result."]}
