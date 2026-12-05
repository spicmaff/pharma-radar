"""Read-only result dossier transport over already saved, integrity-checked cards.

No model inference, discovery, enqueue, database initialization or file writes
occur here. Clinical admission may deterministically replay saved calculations.
The caller supplies only a saved question ID and its candidate key. Exact
CT.gov bytes can be included in an offline ZIP after the existing snapshot
loader and current export-denial journal have both accepted them.
"""
from __future__ import annotations

import base64
from copy import deepcopy
from contextlib import contextmanager
from datetime import date
import hashlib
from importlib import import_module
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

VERSION = "result-dossier-service/1.2"
MAX_RECORD_BYTES = 32 * 1024 * 1024
MAX_ARCHIVE_SOURCE_BYTES = 24 * 1024 * 1024
MAX_ARCHIVE_SOURCES = 32
MAX_SOURCE_CONTAINERS = 250_000
MAX_REFERENCE_FILES = 2048
MAX_REFERENCE_BYTES = 64 * 1024 * 1024
MAX_REFERENCE_DIRECTORY_ENTRIES = 8192
QUESTION_ID = re.compile(r"[a-f0-9]{32}")
CARD_KEY = re.compile(r"[a-f0-9]{18}")
SHA = re.compile(r"[a-f0-9]{64}")
NCT = re.compile(r"NCT[0-9]{8}")
SNAPSHOT_SCHEMA = "ctgov-source-snapshot/1"


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _binding_key(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _request(body):
    if not isinstance(body, dict) or set(body) != {"id", "key"}:
        raise ValueError("Для досье нужны только id сохранённого запроса и key карточки.")
    ident, key = body["id"], body["key"]
    if not isinstance(ident, str) or not QUESTION_ID.fullmatch(ident):
        raise ValueError("Некорректный номер сохранённого запроса.")
    if not isinstance(key, str) or not CARD_KEY.fullmatch(key):
        raise ValueError("Некорректный ключ карточки.")
    return ident, key


@contextmanager
def _directory(root, parts):
    root = Path(root)
    if not root.is_absolute() or ".." in root.parts:
        raise ValueError("RADAR_DATA должен быть абсолютным настроенным каталогом.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for component in (*root.parts[1:], *parts):
            if not component or component in (".", "..") or "/" in component:
                raise ValueError("Некорректный компонент архивного пути.")
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read_record(root, parts):
    """Bounded read beneath trusted RADAR_DATA; reject symlinks at every level."""
    try:
        with _directory(root, parts[:-1]) as directory:
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_RECORD_BYTES:
                    raise ValueError("Сохранённая запись имеет недопустимый тип или размер.")
                chunks, total = [], 0
                while total <= MAX_RECORD_BYTES:
                    chunk = os.read(fd, min(65536, MAX_RECORD_BYTES + 1 - total))
                    if not chunk:
                        break
                    total += len(chunk)
                    chunks.append(chunk)
                raw = b"".join(chunks)
                if len(raw) != info.st_size or len(raw) > MAX_RECORD_BYTES:
                    raise ValueError("Сохранённая запись изменилась во время чтения.")
            finally:
                os.close(fd)
    except FileNotFoundError as exc:
        raise KeyError("Сохранённая запись не найдена.") from exc
    except OSError as exc:
        raise ValueError("Сохранённая запись недоступна для безопасного чтения.") from exc
    try:
        value = json.loads(raw, parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Нечисловая константа JSON")))
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("Сохранённая запись не является допустимым JSON.") from exc
    if not isinstance(value, dict):
        raise ValueError("Сохранённая запись должна быть объектом JSON.")
    return value, _digest(raw)


def _bound_records(body):
    import store

    ident, key = _request(body)
    paths = {
        "question": ("questions", ident + ".json"),
        "status": ("decisions-v5", ident, "status.json"),
        "card": ("decisions-v5", ident, key + ".json"),
    }
    records, hashes = {}, {}
    for kind, parts in paths.items():
        records[kind], hashes[kind] = _read_record(store.DATA, parts)
    question, status, raw_card = (records[k] for k in ("question", "status", "card"))
    if question.get("id") != ident:
        raise ValueError("Запрос не соответствует сохранённому идентификатору.")
    if status.get("state") not in ("done", "partial"):
        raise ValueError("Выпуск досье ещё не сохранён. Открытие отчёта не запускает исследование.")
    rows = status.get("rows")
    if not isinstance(rows, list) or not any(isinstance(row, dict) and row.get("key") == key for row in rows):
        raise ValueError("Карточка не входит в выбранный сохранённый выпуск.")
    if raw_card.get("key") != key:
        raise ValueError("Ключ карточки не совпадает с сохранённой записью.")
    cutoff = _verify_input_binding(question, status, raw_card, ident)
    return dict(id=ident, key=key, raw_card=raw_card, question=question, cutoff=cutoff,
                paths=paths, record_sha256=hashes, data_root=store.DATA)


def _load_saved(body):
    from decision_audit import replay
    saved = _bound_records(body)
    raw_card = saved["raw_card"]
    card = replay(deepcopy(raw_card))
    if not isinstance(card, dict):
        raise ValueError("Проверка целостности не вернула карточку.")
    # Trace replay is not scientific admission. Verify the exact saved source
    # before recommendations or any neighboring numerical sections are built.
    from result_dossier_admission import verify_saved_clinical, verification_receipt
    admission = verify_saved_clinical(raw_card)
    from scientific_source_export import clinical_status
    receipt = verification_receipt(admission)
    if receipt["present"]:
        clinical = dict(present=True, valid=receipt["saved_calculation_verification"], errors=[], reason=None)
    else:
        clinical = clinical_status(raw_card)
    if clinical["present"] and not clinical["valid"]:
        raise ValueError(clinical["reason"])
    # These are deterministic read-only projections already used by the site.
    from decision_export import action_guide
    guide = action_guide(card)
    return dict(saved, card=deepcopy(raw_card), admission=admission, clinical_status=clinical, action_guide=guide)


def _same_subject(old, new):
    first, second = old["raw_card"], new["raw_card"]
    ncts = first.get("ncts")
    semantic = (old["question"].get("semantic_query") or {}).get("interpretation_hash")
    return (first["key"] == second["key"] and first.get("name") == second.get("name")
            and bool(ncts) and sorted(ncts) == sorted(second.get("ncts") or [])
            and old["question"]["question"] == new["question"]["question"]
            and old["cutoff"] == new["cutoff"] and bool(semantic)
            and semantic == (new["question"].get("semantic_query") or {}).get("interpretation_hash"))


def archived_publication(body, card):
    """Return identity metadata only when current publication replay rejects this saved card."""
    from publication_evidence_runtime import verify_attached
    verdict = verify_attached(card)
    if verdict["valid"]:
        return None
    if verdict["errors"] != ["publication_admission_changed"]:
        raise ValueError("Не удалось подтвердить сохранённую привязку публикации.")
    from query_history import recent
    from export_rights import check_delivery, DeliveryWithdrawn
    from decision_audit import replay
    old = _bound_records(body)
    replay(deepcopy(old["raw_card"]))
    if verify_attached(old["raw_card"])["errors"] != ["publication_admission_changed"]:
        raise ValueError("Сохранённая карточка изменилась во время проверки.")
    check_delivery(old["raw_card"])
    q = old["question"]
    notice = dict(schema="archived-publication-card/1", id=old["id"], key=old["key"],
                  name=old["raw_card"].get("name"), question=q["question"], cutoff=old["cutoff"],
                  speed=q.get("speed"), created=q.get("created"), card_sha256=old["record_sha256"]["card"],
                  reason="publication_admission_changed", replacement=None)
    rows = recent(old["data_root"], limit=50)["items"]
    candidates = [row for row in rows if row.get("question") == q["question"] and row["id"] != old["id"]
                  and row.get("state") == "done" and row.get("created") and row["created"] > (q.get("created") or "")]
    for row in sorted(candidates, key=lambda x: x["created"], reverse=True)[:3]:
        try:
            target = _load_saved({"id": row["id"], "key": old["key"]})
            if not _same_subject(old, target):
                continue
            check_delivery(target["raw_card"])
            _assert_unchanged(target)
        except (OSError, KeyError, ValueError, DeliveryWithdrawn):
            continue
        notice["replacement"] = dict(id=target["id"], key=target["key"], speed=target["question"].get("speed"))
        break
    _assert_unchanged(old)
    return notice


def _verify_input_binding(question, status, card, ident):
    """Verify the saved question/status/card chain without recompiling its scope."""
    from quality_check import digest
    from decision_hub import dossier_query_hash

    error = "Карточка, область исследования и сохранённый запрос не имеют согласованной привязки."
    scope = status.get("query_scope")
    if not isinstance(scope, dict) or status.get("id") != ident:
        raise ValueError(error)
    if (card.get("research_scope") or {}).get("query") != scope:
        raise ValueError(error)
    if scope.get("question") != question.get("question") or scope.get("semantic_query") != question.get("semantic_query"):
        raise ValueError(error)
    semantic = question.get("semantic_query") or {}
    semantic_hash = semantic.get("interpretation_hash")
    if semantic_hash and (card.get("semantic_scope") or {}).get("interpretation_hash") != semantic_hash:
        raise ValueError(error)
    params = question.get("params") or {}
    spec = question.get("query_spec") or {}
    cutoff = spec.get("end") or params.get("end")
    if not isinstance(cutoff, str) or scope.get("end") != cutoff:
        raise ValueError(error)
    try:
        if date.fromisoformat(cutoff).isoformat() != cutoff:
            raise ValueError(error)
    except (TypeError, ValueError) as exc:
        raise ValueError(error) from exc
    items = question.get("items") or []
    input_hash = digest(items)
    if status.get("hash") != input_hash or card.get("input_hash") != input_hash:
        raise ValueError(error)
    if status.get("query_hash") != dossier_query_hash(question, scope):
        raise ValueError(error)
    run_hash = digest([scope, items, status.get("normalization_manifest"),
                       status.get("candidate_scope"), question.get("publication_evidence")])
    if status.get("run_hash") != run_hash or card.get("run_hash") != run_hash:
        raise ValueError(error)
    return cutoff


def _assert_unchanged(saved):
    for kind, parts in saved["paths"].items():
        _, current = _read_record(saved["data_root"], parts)
        if current != saved["record_sha256"][kind]:
            raise ValueError("Сохранённый выпуск изменился. Повторите выгрузку досье.")


def _clinical_binding_status(raw_card):
    # Kept as a compatibility boundary for existing callers/tests; this check
    # alone is never candidate admission.
    from result_dossier_admission import clinical_binding_status
    return clinical_binding_status(raw_card, module_loader=import_module)


def _walk(value, *, max_containers=MAX_SOURCE_CONTAINERS):
    pending = [(value, 0)]
    visited = 0
    while pending:
        node, depth = pending.pop()
        visited += 1
        if visited > max_containers or depth > 64:
            raise ValueError("Структура источников превышает безопасную глубину или размер.")
        yield node
        if isinstance(node, dict):
            pending.extend((child, depth + 1) for child in node.values() if isinstance(child, (dict, list)))
        elif isinstance(node, list):
            pending.extend((child, depth + 1) for child in node if isinstance(child, (dict, list)))


def _references(saved, view):
    references = {}
    for record in (saved["raw_card"], saved["question"]):
        for node in _walk(record):
            if isinstance(node, dict) and node.get("schema") == SNAPSHOT_SCHEMA:
                references[_binding_key(node)] = node
    # Older saved cards retain source byte hashes but put the typed reference
    # in the trial cache. Look up only exact (NCT, byte hash) identities in this
    # fixed local namespace; never call the cache's acquisition function.
    wanted = {(s.get("record_id"), s.get("sha256")) for s in view.get("source_inventory", [])
              if isinstance(s, dict) and isinstance(s.get("record_id"), str)
              and NCT.fullmatch(s["record_id"]) and isinstance(s.get("sha256"), str)
              and SHA.fullmatch(s["sha256"])}
    covered = {(r.get("nct"), r.get("sha256")) for r in references.values()}
    wanted -= covered
    lookup = dict(namespace="decisions-v5/cache/trial", files_read=0, bytes_read=0,
                  matched=0, bound=0, complete=True, max_files=MAX_REFERENCE_FILES, max_bytes=MAX_REFERENCE_BYTES,
                  max_directory_entries=MAX_REFERENCE_DIRECTORY_ENTRIES)
    view.setdefault("delivery", {})["reference_lookup"] = lookup
    if not wanted:
        return references
    directory_parts = ("decisions-v5", "cache", "trial")
    cache_matches, cache_records = {}, {}
    try:
        with _directory(saved["data_root"], directory_parts) as directory:
            names = []
            with os.scandir(directory) as entries:
                for count, entry in enumerate(entries, 1):
                    if count > MAX_REFERENCE_DIRECTORY_ENTRIES:
                        lookup["complete"] = False
                        break
                    if re.fullmatch(r"[a-f0-9]{64}\.json", entry.name):
                        names.append(entry.name)
            if not lookup["complete"]:
                return references
            for name in sorted(names):
                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_RECORD_BYTES:
                    lookup["complete"] = False
                    continue
                if lookup["files_read"] >= MAX_REFERENCE_FILES or lookup["bytes_read"] + info.st_size > MAX_REFERENCE_BYTES:
                    lookup["complete"] = False
                    break
                lookup["files_read"] += 1
                lookup["bytes_read"] += info.st_size
                try:
                    cached, record_hash = _read_record(saved["data_root"], (*directory_parts, name))
                except (KeyError, ValueError):
                    lookup["complete"] = False
                    continue
                reference = cached.get("source_snapshot")
                if not isinstance(reference, dict) or reference.get("schema") != SNAPSHOT_SCHEMA:
                    continue
                pair = (reference.get("nct"), reference.get("sha256"))
                if pair not in wanted or cached.get("nct") != pair[0] or cached.get("source_sha256") != pair[1]:
                    continue
                cache_matches[_binding_key(reference)] = reference
                lookup["matched"] += 1
                record_key = "source_reference:" + name[:-5]
                cache_records[record_key] = ((*directory_parts, name), record_hash)
    except (OSError, ValueError):
        lookup["complete"] = False
        lookup["reason"] = "Локальный каталог типизированных ссылок недоступен."
    if lookup["complete"]:
        references.update(cache_matches)
        lookup["bound"] = len(cache_matches)
        for key, (parts, record_hash) in cache_records.items():
            saved.setdefault("paths", {})[key] = parts
            saved.setdefault("record_sha256", {})[key] = record_hash
    return references


def _source_hashes(saved, view):
    hashes = set()
    # Keep pre-existing denial identifiers, plus every displayed or attached
    # digest. Unrelated source denials do not suppress a disjoint dossier.
    from result_dossier_contract import MAX_VIEW_NODES
    # This projection was validated against the full result-view contract.
    # Scan every digest, including the last row, before authorizing delivery.
    for record, limit in ((saved["raw_card"], MAX_SOURCE_CONTAINERS), (view, MAX_VIEW_NODES)):
        for node in _walk(record, max_containers=limit):
            if not isinstance(node, dict):
                continue
            for name in ("sha256", "source_sha256", "source_hash", "snapshot_sha256", "source_snapshot_sha256", "hash"):
                value = node.get(name)
                if isinstance(value, str) and SHA.fullmatch(value):
                    hashes.add(value)
            for value in node.get("export_source_hashes_v1", []) if isinstance(node.get("export_source_hashes_v1"), list) else []:
                if isinstance(value, str) and SHA.fullmatch(value):
                    hashes.add(value)
    return sorted(hashes)


def _check_delivery(saved, view):
    import export_rights
    # Preserve the existing fail-closed rule for pre-overlay cards whose source
    # manifest is unknown. A display projection must not manufacture a grant.
    export_rights.check_delivery(saved["raw_card"])
    export_rights.check_delivery({export_rights.PRIVATE_KEY: _source_hashes(saved, view)})


def _choose_reference(source, references, cutoff):
    archive = source.get("archive") or {}
    claimed = archive.get("reference")
    nct = source.get("record_id")
    if not isinstance(nct, str) or not NCT.fullmatch(nct):
        return None
    expected_sha = source.get("sha256")
    if not isinstance(expected_sha, str) or not SHA.fullmatch(expected_sha):
        return None
    def matches(reference):
        if (reference.get("nct") != nct or reference.get("sha256") != expected_sha
                or reference.get("requested_as_of") != cutoff):
            return False
        version = source.get("version")
        return version is None or version == reference.get("registry_version")
    if isinstance(claimed, dict) and claimed.get("schema") == SNAPSHOT_SCHEMA:
        key = _binding_key(claimed)
        if key in references and matches(claimed):
            return references[key]
        return None
    # No join on name/title or URL. Without an explicit bound reference, an
    # exact byte hash and the same NCT must identify a unique stored record.
    found = [ref for ref in references.values() if matches(ref)]
    return found[0] if len(found) == 1 else None


def _bind_archives(saved, view, *, include_files):
    references = _references(saved, view)
    files, total, verified = {}, 0, {}
    for source in view.get("source_inventory", []):
        if not isinstance(source, dict):
            raise ValueError("Некорректный паспорт источника.")
        reference = _choose_reference(source, references, saved.get("cutoff"))
        source["archive"] = {
            "availability": "unavailable",
            "reference": None,
            "reason": "Точный локальный снимок этого источника не связан с сохранённой карточкой.",
        }
        if reference is None:
            if not view["delivery"]["reference_lookup"]["complete"]:
                source["archive"]["reason_code"] = "reference_lookup_incomplete"
            continue
        binding = _binding_key(reference)
        if binding not in verified:
            try:
                from source_snapshot_store import load_ctgov_snapshot
                loaded = load_ctgov_snapshot(reference, expected_nct=source["record_id"],
                                             as_of=saved["cutoff"], data_root=saved["data_root"])
                verified[binding] = (loaded, None)
            except ImportError:
                verified[binding] = (None, "В этой версии приложения отсутствует проверяемое хранилище CT.gov.")
            except (ValueError, KeyError, TypeError, OSError):
                verified[binding] = (None, "Байты, идентификатор, версия или дата локального снимка не прошли проверку.")
        loaded, error = verified[binding]
        if error:
            source["archive"].update(reason_code="verification_failed", reason=error)
            continue
        raw = loaded["raw_bytes"]
        name = "sources/" + reference["sha256"] + ".json"
        if name not in files and (len(files) >= MAX_ARCHIVE_SOURCES or total + len(raw) > MAX_ARCHIVE_SOURCE_BYTES):
            source["archive"]["reason_code"] = "budget_limited"
            source["archive"]["reason"] = "Снимок не включён: достигнут явный лимит объёма этого комплекта."
            continue
        if name not in files:
            files[name] = raw
            total += len(raw)
        source["archive"] = {
            "availability": "verified", "reference": None,
            "sha256": reference["sha256"], "byte_length": len(raw),
            "nct": reference["nct"], "registry_version": reference["registry_version"],
            "requested_as_of": reference["requested_as_of"], "captured_at": reference["captured_at"],
            "hash_basis": reference["hash_basis"], "capture_kind": reference["capture_kind"],
            "historical_availability_established": False,
            "reason": "Проверены точные сохранённые байты, NCT и версия. Историческая доступность не установлена.",
        }
        if include_files:
            source["archive"]["relative_url"] = name
    return files if include_files else {}


def _task_status(saved, binding):
    from science_runtime import digest
    card = saved["raw_card"]
    result = {"question": saved["question"].get("question"), "status": "unavailable"}
    ledger = card.get("agent_research") or {}
    unified = card.get("unified_decision") or {}
    if not isinstance(ledger, dict) or not isinstance(unified, dict):
        return result
    completion = ledger.get("completion")
    if not isinstance(completion, dict) or ledger.get("binding") != binding:
        return result
    fingerprint = ledger.get("ledger_sha256")
    if (ledger.get("schema") != "agent-research-ledger/1" or not fingerprint
            or unified.get("agent_research_sha256") != fingerprint
            or unified.get("agent_completion") != completion
            or digest({k: v for k, v in ledger.items() if k != "ledger_sha256"}) != fingerprint):
        return result
    required, pending = completion.get("required_count"), completion.get("open_required")
    complete = completion.get("scientifically_complete")
    if (type(required) is not int or type(pending) is not int or not 0 <= pending <= required
            or type(complete) is not bool or complete and (pending or not required)):
        return result
    result.update(status="recorded", scientifically_complete=complete, required=required,
                  open=pending, ledger_sha256=fingerprint)
    return result


def _reading_view(view):
    """Bound a large display while the ZIP keeps every validated typed result."""
    rows = view["results"]
    if len(rows) <= 2000:
        return view
    from collections import Counter
    by_id = {row["id"]: row for row in rows}
    sections = {name: ids[:48] for name, ids in view["sections"].items()}
    chosen = {key for ids in sections.values() for key in ids}
    visible = [row for row in rows if row["id"] in chosen]
    linked = {ref["source_id"] for row in visible for ref in row["provenance"]}
    sources = []
    for source in view["source_inventory"]:
        if source["id"] in linked:
            paths = source.get("input_paths") or []
            sources.append(dict(source, input_paths=paths[:24], input_path_count=len(paths)))
    summaries = {}
    for name, ids in sections.items():
        group = [by_id[key] for key in ids]
        summaries[name] = dict(result_count=len(group), by_kind=dict(Counter(row["kind"] for row in group)),
                               null_values=sum(row["value"] is None for row in group),
                               context_only_count=sum(row["eligibility"]["status"] == "context_only" for row in group))
    return dict(view, results=visible, sections=sections, section_summary=summaries, source_inventory=sources,
                display_window=dict(shown=len(visible), total=len(rows), per_section=48,
                                    sources_shown=len(sources), sources_total=len(view["source_inventory"]),
                                    full_results="results.json"))


def _prepare(saved, *, include_files):
    from result_dossier_contract import build_result_dossier, validate_result_dossier
    view = build_result_dossier(saved["card"], run_id=saved["id"],
                                admission=saved.get("admission"), action_guide=saved.get("action_guide"))
    admission_report = view["metadata"]["clinical_admission"]
    view["metadata"]["clinical_dossier_binding"] = admission_report["binding_policy"]
    validate_result_dossier(view)
    try:
        from execution_summary import build_execution_summary
    except ImportError:
        view.setdefault("execution", {})["saved_summary"] = {
            "state": "unavailable", "reason": "Эта версия приложения не предоставляет проверяемую проекцию журнала исполнения."
        }
    else:
        view.setdefault("execution", {})["saved_summary"] = build_execution_summary(saved["card"])
    # The query has already passed membership/scope/hash checks. Preserve its
    # search receipt separately: it describes the whole question, not this drug.
    from dossier_search_coverage import build_search_coverage
    from dossier_next_steps import build_next_steps
    from science_runtime import request_binding
    view["search_coverage"] = build_search_coverage(
        saved["question"], question_sha256=saved["record_sha256"]["question"])
    binding = request_binding(saved["card"])
    view["research_task_status"] = _task_status(saved, binding)
    view["next_steps"] = build_next_steps(
        saved["card"], binding=binding,
        clinical_status=saved["clinical_status"], max_items=128)
    view["delivery"] = {
        "schema": "result-dossier-delivery/1", "service_version": VERSION,
        "mode": "saved_records_only", "scientific_execution": False,
        "scientific_execution_basis": "new_research_only", "new_research_executed": False,
        "saved_calculation_verification": deepcopy(admission_report),
        "record_sha256": saved["record_sha256"],
    }
    _check_delivery(saved, view)
    files = _bind_archives(saved, view, include_files=include_files)
    _check_delivery(saved, view)
    validate_result_dossier(view)
    return view, files


def _zip(files):
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for name, raw in sorted(files.items()):
            if name.startswith("/") or ".." in name.split("/"):
                raise ValueError("Некорректное имя файла комплекта.")
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            archive.writestr(info, raw)
    return stream.getvalue()


def dispatch(operation, body):
    if operation not in ("view", "archive", "summary"):
        raise ValueError("Неизвестная операция досье результатов.")
    saved = _load_saved(body)
    view, sources = _prepare(saved, include_files=operation == "archive")
    from result_dossier_admission import verification_receipt
    request_verification = verification_receipt(saved["admission"])
    if operation in ("view", "summary"):
        _assert_unchanged(saved)
        _check_delivery(saved, view)
        if operation == "view":
            view["request_verification"] = request_verification
            return _reading_view(view)
        # A compact read model for the ordinary dossier page. No full result
        # rows, source bodies or scientific execution are sent to this widget.
        from dossier_information import build_information
        from dossier_information_render import render_information
        information = build_information(view)
        return {"schema": "result-dossier-information/1",
                "question_id": saved["id"], "candidate_key": saved["key"],
                "information": information, "search_coverage": view["search_coverage"],
                "next_steps": view["next_steps"],
                "record_sha256": saved["record_sha256"],
                "scientific_execution": False, "read_only": True,
                "html": render_information(information,
                    search_coverage=view["search_coverage"], next_steps=view["next_steps"])}
    from result_dossier_render import render_result_dossier
    files = dict(sources)
    files["results.json"] = _json_bytes(view)
    files["index.html"] = render_result_dossier(_reading_view(view)).encode("utf-8")
    files["README_RU.md"] = (
        "# PHARMA RADAR — сохранённое досье результатов\n\n"
        "Распакуйте комплект и откройте index.html. results.json содержит типизированные результаты.\n"
        "Точные доступные снимки CT.gov находятся в sources/ и связаны с HTML.\n"
        "manifest.json содержит контрольные суммы всех файлов. У отсутствующих снимков указана причина.\n\n"
        "Комплект построен из ранее сохранённой карточки. Общий verifier детерминированно проверяет сохранённые расчёты; подтверждённый результат может повторно использоваться для того же контракта. Основание проверки записано в results.json; активность этого запроса находится во внешнем transport receipt. Новые исследования, модели и прогнозы не запускались.\n"
        "Наличие файла или успешная инженерная проверка не заменяют научную или экспертную приёмку.\n"
    ).encode("utf-8")
    manifest = {
        "schema": "result-dossier-package/1", "service_version": VERSION,
        "question_id": saved["id"], "candidate_key": saved["key"],
        "view_schema": view["schema_version"], "record_sha256": saved["record_sha256"],
        "scientific_execution": False, "scientific_execution_basis": "new_research_only",
        "new_research_executed": False,
        "saved_calculation_verification": deepcopy(view["metadata"]["clinical_admission"]),
        "files": {name: {"sha256": _digest(raw), "bytes": len(raw)} for name, raw in sorted(files.items())},
        "source_limits": {"max_files": MAX_ARCHIVE_SOURCES, "max_bytes": MAX_ARCHIVE_SOURCE_BYTES},
    }
    files["manifest.json"] = _json_bytes(manifest)
    raw = _zip(files)
    _assert_unchanged(saved)
    _check_delivery(saved, view)
    return {"schema": "result-dossier-archive-delivery/1", "filename": "PharmaRadar-results-" + saved["key"] + ".zip",
            "mime": "application/zip", "sha256": _digest(raw), "bytes": len(raw),
            "encoding": "base64", "content": base64.b64encode(raw).decode("ascii"),
            "source_files": len(sources), "view_schema": view["schema_version"], "scientific_execution": False,
            "scientific_execution_basis": "new_research_only", "new_research_executed": False,
            "saved_calculation_verification": deepcopy(view["metadata"]["clinical_admission"]),
            "request_verification": request_verification}
