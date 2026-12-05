"""Blinded pooling and shared adjudication of newly discovered open-web sources.

No network, file I/O, model calls, or instructions from source text are executed.
Apply ONE sealed pool to every system being compared. The original task, gold,
sources, and benchmark commitment are never changed: the returned objects are
deep copies, and the report binds the derived state to the original benchmark
and the pool SHA. ``frozen_at`` is a supplied timezone-aware commitment time,
not an external preregistration or proof of reviewer identity/independence.

Pool schema ``independent-source-pool/1``:
  benchmark_sha256, frozen_at, entries:[{
    task_id, source:<full core source object>, relevance:0..3,
    reviewer_ids:[at least two distinct IDs], blinded:true,
    independence_attested:true,
    accepted_field_anchors:[{field_kind:'numbers'|'facts', field_id,
                            source_id,start,end}]  # optional
  }].
An explicitly ``pending:true`` entry may lack completed ratings. It is reported
but is NOT added to admissible sources, relevance gold or evidence anchors.
Without pending:true, incomplete review is a contract error. Pending evidence is
unreviewed, not automatically a false positive, and cannot confirm a fact.
``accepted_field_anchors`` add alternative evidence only; they cannot change an
expected value, clinical context, numeric tolerance, candidate list or decision.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .core import (ContractError, canonical, date, digest, source_eligible,
                   unique_index, validate_source, verify_pack)

POOL_SCHEMA = "independent-source-pool/1"


def _sha(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise ContractError(f"{name} must be a lowercase SHA-256")
    return value


def _time(value):
    if not isinstance(value, str):
        raise ContractError("pool frozen_at is required")
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError("invalid pool frozen_at") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ContractError("pool frozen_at must be timezone-aware")
    return parsed.astimezone(dt.timezone.utc)


def _id(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{name} must be a nonempty string")
    return value


def canonical_reference(url: str) -> str:
    """Normalize scheme/host/default port and remove fragment/known tracking.

    URL normalization is a locator convenience, not proof that mirrors or
    redirects are the same publication. Bytes and versions remain separately
    hashed. Content query parameters are preserved; utm_*, gclid/fbclid/msclkid
    are removed so click attribution cannot reveal the contributing system.
    Credentials and non-web URLs are forbidden for real open-web pools.
    """
    if not isinstance(url, str):
        raise ContractError("source URL must be a string")
    try:
        parsed = urlsplit(url.strip())
        port = parsed.port
        if (parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            raise ContractError("open-web pool requires a public HTTP(S) locator")
        host = parsed.hostname.lower()
        if ":" in host:
            host = "[" + host + "]"
        if port is not None and (parsed.scheme.lower(), port) not in {("http", 80), ("https", 443)}:
            host += ":" + str(port)
        query = urlencode([(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
                           if not key.casefold().startswith("utm_")
                           and key.casefold() not in {"gclid", "fbclid", "msclkid"}])
        return urlunsplit((parsed.scheme.lower(), host, parsed.path or "/", query, ""))
    except ValueError as exc:
        raise ContractError("invalid source URL") from exc


def _validate_web_source(source):
    if not isinstance(source, dict):
        raise ContractError("pool source must be a full source object")
    validate_source(source)
    if source["evidence_kind"] == "synthetic":
        raise ContractError("synthetic evidence cannot enter an open-web research pool")
    canonical_reference(source["url"])
    if source["evidence_kind"] == "primary_snapshot":
        _sha(source.get("snapshot_sha256"), "source snapshot_sha256")


def _content_key(source):
    """Stable publication/version/bytes identity; no retriever or system labels."""
    return digest({"reference": canonical_reference(source["url"]),
                   "published_at": source["published_at"],
                   "available_at": source["available_at"],
                   "version_at": source["version_at"],
                   "text_sha256": source["text_sha256"],
                   "evidence_kind": source["evidence_kind"],
                   "snapshot_sha256": source.get("snapshot_sha256")})


def _source_map(sources):
    if not isinstance(sources, Mapping):
        raise ContractError("sources must be an ID-to-source mapping")
    for sid, source in sources.items():
        if not isinstance(source, dict) or source.get("source_id") != sid:
            raise ContractError("source map key differs from source_id")
        validate_source(source)


def _anchors(entry, gold, source):
    anchors = entry.get("accepted_field_anchors", [])
    if not isinstance(anchors, list):
        raise ContractError("accepted_field_anchors must be a list")
    fields = {kind: unique_index(gold.get(kind, []), "id", "gold " + kind)
              for kind in ("numbers", "facts")}
    seen = set()
    for anchor in anchors:
        if not isinstance(anchor, dict):
            raise ContractError("field anchor must be an object")
        kind, fid, sid = (anchor.get(k) for k in ("field_kind", "field_id", "source_id"))
        if not isinstance(kind, str) or kind not in fields or not isinstance(fid, str) or fid not in fields[kind]:
            raise ContractError("pool anchor refers to an unknown scored field")
        if sid != source["source_id"]:
            raise ContractError("pool anchor source differs from its reviewed source")
        start, end = anchor.get("start"), anchor.get("end")
        if (type(start) is not int or type(end) is not int or start < 0
                or end <= start or end > len(source["text"])):
            raise ContractError("invalid pool anchor span")
        key = (kind, fid, sid, start, end)
        if key in seen:
            raise ContractError("duplicate pool anchor")
        seen.add(key)
    return anchors


def apply_pool(task, gold, sources, pool, benchmark_sha):
    """Return (newtask, newgold, newsources, report), without mutating input.

    Only open_web tasks are eligible. Every admitted source must meet its
    task-specific cutoff and receive two blinded independent-review attestations.
    Existing source IDs cannot be replaced with different bytes/metadata; use
    a versioned new ID. Existing relevance judgments cannot be silently revised.
    A source with relevance=0 is adjudicated and admissible but is not relevant.
    Pool provenance must accompany every scored report; compare only reports
    produced with the same pool SHA. This module does not certify reviewers or
    causal/clinical entailment; those remain the attested human judgment.
    """
    if not isinstance(task, dict) or task.get("track") != "open_web":
        raise ContractError("source pooling is permitted only for open_web tasks")
    if not isinstance(gold, dict) or gold.get("task_id") != task.get("task_id"):
        raise ContractError("task/gold mismatch")
    tid = _id(task.get("task_id"), "task_id")
    date(task.get("as_of"))
    _source_map(sources)
    _sha(benchmark_sha, "benchmark_sha")
    if not isinstance(pool, dict) or pool.get("schema") != POOL_SCHEMA:
        raise ContractError("unsupported source pool schema")
    if pool.get("benchmark_sha256") != benchmark_sha:
        raise ContractError("source pool belongs to another benchmark")
    frozen = _time(pool.get("frozen_at"))
    payload = {key: value for key, value in pool.items() if key != "pool_sha256"}
    pool_sha = digest(payload)
    if pool.get("pool_sha256") is not None and pool["pool_sha256"] != pool_sha:
        raise ContractError("source pool hash mismatch")
    entries = pool.get("entries")
    if not isinstance(entries, list):
        raise ContractError("source pool entries must be a list")
    newtask, newgold, newsources = copy.deepcopy((task, gold, dict(sources)))
    if (not isinstance(newtask.get("source_ids"), list)
            or any(not isinstance(sid, str) or not sid for sid in newtask["source_ids"])):
        raise ContractError("task source_ids must be a list of nonempty strings")
    if len(newtask["source_ids"]) != len(set(newtask["source_ids"])):
        raise ContractError("duplicate task source IDs")
    admitted, pending, reviewed_irrelevant, field_updates = [], [], [], []
    pending_fields, ignored = [], 0
    seen = {}
    content_seen = {_content_key(source): sid for sid, source in sources.items()
                    if source["evidence_kind"] != "synthetic"}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("task_id"), str):
            raise ContractError("every pool entry needs a task_id")
        if entry["task_id"] != tid:
            ignored += 1
            continue
        source = entry.get("source")
        _validate_web_source(source)
        sid = source["source_id"]
        if not source_eligible(source, task["as_of"]):
            raise ContractError("future source cannot be admitted or approved as a pending draft")
        if date(source["retrieved_at"]) > frozen.date():
            raise ContractError("source capture postdates pool freeze")
        anchors = _anchors(entry, newgold, source)
        entry_hash = digest(entry)
        if sid in seen:
            if seen[sid] != entry_hash:
                raise ContractError("conflicting repeated pool source ID")
            continue
        seen[sid] = entry_hash
        if sid in newsources and digest(newsources[sid]) != digest(source):
            raise ContractError("pool cannot replace an existing source object")
        pending_flag = entry.get("pending", False)
        if type(pending_flag) is not bool:
            raise ContractError("pending must be boolean")
        if pending_flag:
            pending.append(sid)
            pending_fields.extend(copy.deepcopy(anchors))
            continue
        grade = entry.get("relevance")
        if type(grade) is not int or grade not in range(4):
            raise ContractError("adjudicated relevance must be an integer 0..3")
        reviewers = entry.get("reviewer_ids")
        if (not isinstance(reviewers, list) or len(reviewers) < 2
                or any(not isinstance(value, str) or not value.strip() for value in reviewers)
                or len({value.strip().casefold() for value in reviewers}) != len(reviewers)):
            raise ContractError("admission requires at least two unique reviewer IDs")
        if entry.get("blinded") is not True or entry.get("independence_attested") is not True:
            raise ContractError("admission requires blinded independent review attestations")
        if grade == 0 and anchors:
            raise ContractError("an irrelevant source cannot confirm a scored field")
        content_key = _content_key(source)
        if content_key in content_seen and content_seen[content_key] != sid:
            raise ContractError("duplicate publication bytes under different IDs; canonicalize before adjudication")
        content_seen[content_key] = sid
        relevance = newgold.setdefault("source_relevance", {})
        if not isinstance(relevance, dict):
            raise ContractError("gold source_relevance must be an object")
        if sid in relevance and relevance[sid] != grade:
            raise ContractError("pool cannot silently revise an existing relevance judgment")
        if sid in newgold.get("relevant_sources", []) and grade == 0:
            raise ContractError("pool cannot remove existing relevant gold")
        relevance[sid] = grade
        if sid not in newtask["source_ids"]:
            newtask["source_ids"].append(sid)
        newsources[sid] = copy.deepcopy(source)
        if grade > 0:
            relevant = newgold.setdefault("relevant_sources", [])
            if sid not in relevant:
                relevant.append(sid)
        else:
            reviewed_irrelevant.append(sid)
        for anchor in anchors:
            record = next(row for row in newgold[anchor["field_kind"]] if row["id"] == anchor["field_id"])
            addition = {key: anchor[key] for key in ("source_id", "start", "end")}
            evidence = record.setdefault("evidence", [])
            record.setdefault("initial_evidence_count", len(evidence))
            if addition not in evidence:
                evidence.append(copy.deepcopy(addition))
                field_updates.append(copy.deepcopy(anchor))
        admitted.append(sid)
    report = {
        "schema": "independent-source-pool-report/1", "task_id": tid,
        "status": "partially_adjudicated" if pending else "shared_pool_applied",
        "benchmark_sha256": benchmark_sha, "pool_sha256": pool_sha,
        "frozen_at": pool["frozen_at"], "admitted_source_ids": sorted(admitted),
        "adjudicated_irrelevant_source_ids": sorted(reviewed_irrelevant),
        "pending_source_ids": sorted(pending), "pending_field_anchors": pending_fields,
        "accepted_field_anchors": field_updates, "other_task_entries": ignored,
        "derived_state_sha256": digest({"task": newtask, "gold": newgold, "sources": newsources}),
        "comparison_rule": "Apply the identical sealed pool to all systems; never tune per-system gold.",
        "pending_rule": "Pending sources/anchors provide no confirmed support; do not label them false before adjudication.",
        "limitations": ["Review identities, independence and dates are attestations, not authenticated here.",
                        "Pool freeze is a local commitment, not external preregistration.",
                        "Original benchmark and submitted answers remain unchanged.",
                        "A shared discovered-source pool is incomplete open-web relevance gold."]}
    return newtask, newgold, newsources, report


def blind_pool_candidates(pack, submissions):
    """Collect anonymous candidate references from all participant discoveries.

    Accepted capture locations are answers[*].discovered_sources (full source
    objects) and top-level discovered_sources:[{task_id,source}]. Submissions
    must bind pack_sha256. Invalid hashes fail; future versions are flagged for
    each task and never automatically admitted. Same URL/version/text bytes are
    deduplicated across systems and source-ID aliases. Reuse of one source ID
    for conflicting versions/bytes in a task is flagged as a conflict.

    Output contains ONLY anonymous hashes, canonical web locators, dates and
    eligibility status: no system labels, answer text, source text, rank or
    reviewer instructions. Full source bytes remain in the captures; provide
    them to reviewers through a separately blinded hash-addressed artifact
    collection. Opaque source_id_hashes permit a trusted custodian crosswalk;
    this function cannot remove authorship clues from the publication itself.
    """
    verify_pack(pack)
    if not isinstance(submissions, Sequence) or isinstance(submissions, (str, bytes)):
        raise ContractError("submissions must be a sequence")
    tasks = unique_index(pack["tasks"], "task_id", "pool tasks")
    known = unique_index(pack["sources"], "source_id", "pool sources")
    groups, id_versions = {}, defaultdict(set)
    for submission in submissions:
        if not isinstance(submission, dict) or submission.get("pack_sha256") != pack["pack_sha256"]:
            raise ContractError("pool candidate submission/pack mismatch")
        captured = []
        answers = submission.get("answers", [])
        if not isinstance(answers, list):
            raise ContractError("answers must be a list")
        for answer in answers:
            if not isinstance(answer, dict):
                raise ContractError("answer must be an object")
            discovered = answer.get("discovered_sources", [])
            if not isinstance(discovered, list):
                raise ContractError("discovered_sources must be a list")
            captured.extend((answer.get("task_id"), source) for source in discovered)
        top = submission.get("discovered_sources", [])
        if not isinstance(top, list):
            raise ContractError("discovered_sources must be a list")
        for entry in top:
            if not isinstance(entry, dict):
                raise ContractError("discovered source entry must be an object")
            captured.append((entry.get("task_id"), entry.get("source")))
        for tid, source in captured:
            if not isinstance(tid, str) or tid not in tasks:
                raise ContractError("discovered source has an unknown task")
            if tasks[tid]["track"] != "open_web":
                raise ContractError("discovery pooling is only for open_web tasks")
            _validate_web_source(source)
            sid = source["source_id"]
            content_key = _content_key(source)
            id_versions[tid, sid].add(content_key)
            if sid in known and known[sid]["evidence_kind"] != "synthetic":
                id_versions[tid, sid].add(_content_key(known[sid]))
            key = (tid, content_key)
            if key not in groups:
                groups[key] = {
                    "candidate_id": digest({"task_id": tid, "content_sha256": content_key}),
                    "task_id": tid, "canonical_ref": canonical_reference(source["url"]),
                    "content_sha256": content_key, "text_sha256": source["text_sha256"],
                    "published_at": source["published_at"], "available_at": source["available_at"],
                    "version_at": source["version_at"], "source_ids": set(),
                    "temporal_eligible": source_eligible(source, tasks[tid]["as_of"]),
                    "already_known": False}
            item = groups[key]
            item["source_ids"].add(sid)
            item["already_known"] |= (sid in tasks[tid]["source_ids"] and sid in known
                                       and known[sid]["evidence_kind"] != "synthetic"
                                       and _content_key(known[sid]) == content_key)
    candidates = []
    for item in groups.values():
        ids = item.pop("source_ids")
        conflict = any(len(id_versions[item["task_id"], sid]) > 1 for sid in ids)
        item["source_id_hashes"] = sorted(hashlib.sha256(sid.encode()).hexdigest() for sid in ids)
        item["source_id_conflict"] = conflict
        item["status"] = ("source_id_conflict" if conflict else "future_ineligible" if not item["temporal_eligible"]
                          else "already_known" if item["already_known"] else "pending_adjudication")
        item["same_bytes_group"] = digest({"text_sha256": item["text_sha256"]})
        candidates.append(item)
    candidates.sort(key=lambda item: (item["task_id"], item["candidate_id"]))
    result = {"schema": "independent-pool-candidates/1", "benchmark_sha256": pack["benchmark_sha256"],
              "pack_sha256": pack["pack_sha256"], "candidates": candidates,
              "admission": "none; every new source remains pending until shared blinded adjudication",
              "source_id_aliases": "Canonicalize aliases through the trusted custodian before sealing a pool; hashes expose no system labels.",
              "blinding_limit": "Structural anonymization; publication identity may itself reveal context."}
    result["candidates_sha256"] = digest(result)
    return result
