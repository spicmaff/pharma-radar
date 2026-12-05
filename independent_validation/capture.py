"""Comparable prompts and auditable manual import for ordinary ChatGPT sessions.

This module never calls ChatGPT, a paid API or a private-data network endpoint.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

from .core import (SCHEMA, ContractError, blank_submission, canonical, digest,
                   verify_pack, write_json, validate_submission, participant_task_pack)


def prompts(pack: dict) -> list[dict]:
    verify_pack(pack)
    result = []
    for t in pack["tasks"]:
        single = participant_task_pack(pack, t["task_id"])
        payload = {"task": single["task"],
                   "corpus": single["sources"],
                   "instructions": single["instructions"], "rubric": pack["rubric"],
                   "identity_output_rules": single["identity_output_rules"],
                   "dossier_fields": pack["dossier_fields"],
                   "output_contract": {
                       "task_id": t["task_id"], "abstained": False,
                       "retrieved_sources": ["ranked source_id"], "candidate_ids": [], "study_ids": [],
                       "claims": [{"text": "assertion", "citations": [{"source_id": "id", "start": 0, "end": 10, "text": "exact span"}]}],
                       "numbers": [{"id": "stable descriptive identifier", "value": 0, "unit": "unit", "context": {"endpoint": "endpoint", "population": "population", "intervention": "intervention", "comparator": "comparator", "timepoint": "timepoint"}, "citations": []}],
                       "facts": [{"id": "stable descriptive identifier", "value": "value", "context": {}, "citations": []}],
                       "dossier": {"field_name": {"status": "supported|derived|assumption|unknown|contradicted|not_applicable", "text": "finding", "citations": [], "next_check": "for unknown"}},
                       "decision": {"action": "needs_review", "gates": {}},
                       "resources": {"tool_calls": None, "tokens_input": None, "tokens_output": None, "cost": None}}}
        if t["track"] == "open_web":
            payload["output_contract"]["discovered_sources"] = [{
                "source_id": "stable ID", "title": "primary document title", "url": "https://public-primary-source",
                "text": "exact captured source text", "text_sha256": "sha256 of UTF-8 text",
                "published_at": "YYYY-MM-DD", "available_at": "YYYY-MM-DD", "version_at": "YYYY-MM-DD", "retrieved_at": "YYYY-MM-DD",
                "evidence_kind": "primary_snapshot", "snapshot_sha256": "sha256 of original bytes",
                "lineage_id": "DOI/PMID/regulatory-document canonical identity", "historical_version_verified": False}]
        text = ("Выполните независимое исследование по заданию. Ищите во всём доступном корпусе; "
                "не используйте сведения, появившиеся после as_of. Дайте проверяемое досье на русском "
                "и JSON по контракту. Не считайте неизвестные значения нулём. "
                "Указанные карточки являются исследовательским пилотом; клиническое заключение требует проверки.\n\n" + canonical(payload).decode())
        result.append({"task_id": t["task_id"], "prompt": text, "prompt_sha256": hashlib.sha256(text.encode()).hexdigest()})
    return result


def prepare_manual(pack: dict, directory: str | Path) -> dict:
    p = Path(directory)
    p.mkdir(parents=True, exist_ok=False)
    rows = prompts(pack)
    for row in rows:
        with (p / (row["task_id"] + ".txt")).open("x", encoding="utf-8") as handle:
            handle.write(row["prompt"])
    write_json(p / "prompts.json", rows, exclusive=True)
    write_json(p / "submission-not-run.json", blank_submission(pack), exclusive=True)
    return {"prompts": len(rows), "status": "prepared_not_executed", "pack_sha256": pack["pack_sha256"]}


def _time(value):
    if not isinstance(value, str):
        raise ContractError("timestamp required")
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError("invalid timestamp") from exc
    if parsed.tzinfo is None:
        raise ContractError("timezone-aware timestamp required")
    return parsed


def import_manual(pack: dict, capture: dict) -> dict:
    verify_pack(pack)
    expected = {p["task_id"]: p for p in prompts(pack)}
    if capture.get("pack_sha256") != pack["pack_sha256"]:
        raise ContractError("capture/pack mismatch")
    if capture.get("operator_attestation") != "actual_unedited_session":
        raise ContractError("capture must attest an actual, unedited independent session")
    if not capture.get("operator_id") or not capture.get("interface"):
        raise ContractError("operator and interface required")
    if "model_visible" not in capture or not capture.get("model_version", ""):
        raise ContractError("model version required; use unknown when UI does not disclose it")
    answers, records = [], []
    for row in capture.get("records", []):
        tid = row.get("task_id")
        if tid not in expected or row.get("prompt") != expected[tid]["prompt"]:
            raise ContractError("captured prompt differs from frozen comparable prompt")
        transcript = row.get("raw_response", "")
        if not isinstance(transcript, str) or not transcript.strip():
            raise ContractError("raw response missing")
        if row.get("transcript_sha256") != hashlib.sha256(transcript.encode()).hexdigest():
            raise ContractError("transcript hash mismatch")
        start, end = _time(row.get("started_at")), _time(row.get("finished_at"))
        if start < _time(pack["frozen_at"]):
            raise ContractError("session predates the frozen benchmark")
        if end < start:
            raise ContractError("negative duration")
        if row.get("fresh_session") is not True or row.get("gold_access") is not False:
            raise ContractError("fresh, gold-free session attestation required")
        if not isinstance(row.get("tools_used"), list):
            raise ContractError("tools_used must be explicitly reported")
        answer = row.get("answer")
        if not isinstance(answer, dict) or answer.get("task_id") != tid:
            raise ContractError("normalized answer/task mismatch")
        if row.get("normalization") != "verbatim_json" and not row.get("normalization_log"):
            raise ContractError("manual conversion requires a preserved normalization log")
        if row.get("normalization") == "verbatim_json":
            raw = transcript.strip()
            if raw.startswith("```json\n") and raw.endswith("\n```"):
                raw = raw[len("```json\n"):-len("\n```")]
            try:
                parsed = json.loads(raw)
            except ValueError as exc:
                raise ContractError("verbatim_json response is not a JSON answer") from exc
            if digest(parsed) != digest(answer):
                raise ContractError("normalized answer differs from actual raw response")
        # A hash cannot prove faithful manual normalization: audit it independently.
        answer = dict(answer)
        answer["resources"] = dict(answer.get("resources", {}), wall_seconds=(end-start).total_seconds())
        answers.append(answer)
        records.append({k: v for k, v in row.items() if k != "answer"})
    if not answers:
        raise ContractError("empty capture is not an executed ChatGPT comparison")
    result = {"schema": SCHEMA, "pack_sha256": pack["pack_sha256"], "strict_snapshot": pack["strict_snapshot"],
              "status": "completed" if len(answers) == len(expected) else "partial",
              "system": {"name": "ordinary-chatgpt", "version": capture["model_version"], "kind": "external_manual"},
              "answers": answers, "capture": {**capture, "records": records},
              "limitations": ["Operator attestations and manual normalization require independent audit.",
                              "Model-internal compute and undisclosed token counts remain unknown."]}
    validate_submission(result, pack)
    return result
