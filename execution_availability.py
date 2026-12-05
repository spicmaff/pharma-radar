"""Advisory, read-only readiness snapshots for research launch.

No inference, source request, model download, directory creation, or run is
performed. Readiness is distinct from successful execution and clinical truth.
The model component matches integration_research._local_review, not every
semantic-compiler/embedding component in the application.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import fcntl
import importlib
import os
from pathlib import Path
import shutil
import stat
import threading
import time

SCHEMA = "execution-availability/1"
CACHE_SECONDS = 8.0
PROBE_SECONDS = 2.0
_CACHE = {}
_CACHE_LOCK = threading.Lock()
_PROBE_LOCK = threading.Lock()


def normalize_mode(mode):
    if not isinstance(mode, str) or mode.upper() not in {"FAST", "FULL", "DEEP"}:
        raise ValueError("Unknown research mode")
    return mode.upper()


def clear_cache():
    """Clear only in-memory snapshots, primarily for isolated tests."""
    with _CACHE_LOCK:
        _CACHE.clear()


def _component(key, status, label, detail, **extra):
    return dict(id=key, status=status, label=label, detail=detail, **extra)


def _model_unneeded():
    return _component("research_model", "not_required", "Проверка досье моделью",
                      "В FAST модельная проверка досье не запрашивается.",
                      required=False, inference_tested=False)


def _lock_probe(path):
    """Probe only an existing configured lease; never create or change a file."""
    if not path:
        return "not_configured"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    except FileNotFoundError:
        return "not_present"
    except OSError:
        return "unverified"
    acquired = False
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return "unverified"
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
            return "free"
        except BlockingIOError:
            return "busy"
        except OSError:
            return "unverified"
    finally:
        if acquired:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _model_status(mode, runtime, lock):
    if mode == "FAST":
        return _model_unneeded()
    label = "Проверка досье моделью"
    common = dict(required=False, inference_tested=False)
    if not runtime:
        return _component("research_model", "unavailable", label,
                          "Локальная модель для проверки досье не настроена.",
                          reason="backend_unavailable", **common)
    try:
        from pharma_orchestra.backends import ModelError, NodeLlamaBackend
        backend = NodeLlamaBackend(runtime, lock or Path(runtime) / "unused-readiness.lock",
                                   context_limit=4096)
        files = [Path(runtime) / "model.gguf",
                 Path(runtime) / "node_modules/node-llama-cpp/dist/index.js", backend.runner]
        if not shutil.which("node") or any(not p.is_file() or not os.access(p, os.R_OK) for p in files):
            return _component("research_model", "unavailable", label,
                              "Файлы локальной модели или её среды недоступны.",
                              reason="model_unavailable", **common)
        lease = _lock_probe(lock)
        if lease == "busy":
            return _component("research_model", "busy", label,
                              "Локальная модель занята другим запуском. Поиск можно запустить; модельная проверка может не состояться.",
                              reason="model_busy", lease_check=lease, **common)
        if not shutil.which("nvidia-smi"):
            return _component("research_model", "unknown", label,
                              "Среда модели обнаружена, но доступность вычислительного ресурса проверить не удалось.",
                              reason="gpu_probe_unavailable", lease_check=lease, **common)
        try:
            backend._gpu_available(time.monotonic() + PROBE_SECONDS)
        except ModelError as error:
            if error.code == "model_busy":
                return _component("research_model", "busy", label,
                                  "Вычислительный ресурс занят. Поиск и независимые расчёты могут продолжаться; модельная проверка сейчас недоступна.",
                                  reason="model_busy", lease_check=lease, **common)
            return _component("research_model", "unknown", label,
                              "Состояние локальной модели не удалось подтвердить.",
                              reason="model_probe_failed", lease_check=lease, **common)
        if lease == "unverified":
            return _component("research_model", "unknown", label,
                              "Вычислительный ресурс свободен, но состояние общей очереди модели проверить не удалось.",
                              reason="lease_probe_failed", lease_check=lease, **common)
        return _component("research_model", "ready", label,
                          "Модель доступна на момент проверки. Пробный ответ не запрашивался; окончательное состояние проверяется при выполнении.",
                          lease_check=lease, **common)
    except (ImportError, OSError, RuntimeError, ValueError, TypeError):
        return _component("research_model", "unknown", label,
                          "Проверка установленной среды модели не завершена.",
                          reason="model_probe_failed", **common)


def _load_registry():
    return importlib.import_module("pharma_orchestra.tools").default_registry()


def _load_lab_executor():
    return getattr(importlib.import_module("lab_capabilities"), "execute_request", None)


def _calculation_status():
    label = "Расчётные инструменты"
    try:
        registry = _load_registry()
        handlers = [s for name, s in registry.tools.items()
                    if name.startswith("calculation.") and callable(s.handler)
                    and s.read_only and not s.network]
        lab = callable(_load_lab_executor())
        if not handlers and not lab:
            return _component("calculations", "unavailable", label,
                              "Расчётные обработчики не зарегистрированы.",
                              reason="no_calculation_handlers", execution_tested=False)
        if not handlers or not lab:
            return _component("calculations", "limited", label,
                              "Доступна часть расчётных обработчиков. Применимость и входные данные проверяются для каждого досье.",
                              reason="partial_calculation_handlers", execution_tested=False)
        return _component("calculations", "ready", label,
                          "Расчётные модули загружены. Применимость и наличие входных данных проверяются для каждого досье.",
                          execution_tested=False, bound_inputs_checked=False)
    except (ImportError, OSError, RuntimeError, ValueError, TypeError, AttributeError):
        return _component("calculations", "unknown", label,
                          "Доступность расчётных обработчиков не удалось подтвердить.",
                          reason="calculation_probe_failed", execution_tested=False)


def _source_status(network):
    if network:
        return _component("public_sources", "unverified", "Дополнительный исследовательский поиск",
                          "Дополнительный поиск разрешён. Доступность его источников проверится при обращении.",
                          network_enabled=True, connectivity_tested=False)
    return _component("public_sources", "disabled", "Дополнительный исследовательский поиск",
                      "Дополнительный поиск отключён. Наличие пригодных сохранённых данных проверяется при запуске; основной поиск по реестрам здесь не проверяется.",
                      network_enabled=False, connectivity_tested=False)


def _snapshot(mode, components, *, pending=False):
    now = datetime.now(timezone.utc)
    limited = any(c["status"] in {"busy", "unavailable", "disabled", "limited"} for c in components)
    return dict(schema=SCHEMA, mode=mode, checked_at=now.isoformat(),
                expires_at=(now + timedelta(seconds=CACHE_SECONDS)).isoformat(),
                status="checking" if pending else ("limited" if limited else "unverified"),
                snapshot_only=True, blocks_launch=False, cached=False,
                probe_pending=pending,
                scope="research_review_calculations_and_additional_search_permission",
                components=components,
                caveats=["Предварительная проверка не гарантирует выполнение. Итог берётся из фактического запуска.",
                         "Основной поиск по реестрам этой проверкой не охвачен; разрешение дополнительного поиска не определяет доступность реестров.",
                         "Разбор самого вопроса этой проверкой не охвачен."])


def preflight(mode="FULL"):
    """Return a bounded advisory snapshot; invalid mode raises ValueError.

    Suitable for asyncio.to_thread. Concurrent requests never launch duplicate
    GPU probes; a pending probe is reported honestly. Cache key includes runtime
    configuration, so changing environment does not reuse a mismatched status.
    """
    mode = normalize_mode(mode)
    runtime = os.environ.get("RADAR_LOCAL_RUNTIME", "")
    lock = os.environ.get("RADAR_MODEL_LOCK", "")
    network = os.environ.get("RADAR_RESEARCH_NETWORK", "1") == "1"
    key = (mode, runtime, lock, network)
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry and now < entry[0]:
            result = deepcopy(entry[1])
            result["cached"] = True
            return result
    if not _PROBE_LOCK.acquire(blocking=False):
        model = (_model_unneeded() if mode == "FAST" else
                 _component("research_model", "checking", "Проверка досье моделью",
                            "Проверка доступности уже выполняется.", required=False, inference_tested=False))
        return _snapshot(mode, [model, _component("calculations", "checking", "Расчётные инструменты",
                                                "Проверка доступности уже выполняется.", execution_tested=False),
                                _source_status(network)], pending=True)
    try:
        # Another request may have completed between the lookup and acquisition.
        with _CACHE_LOCK:
            entry = _CACHE.get(key)
            if entry and time.monotonic() < entry[0]:
                result = deepcopy(entry[1])
                result["cached"] = True
                return result
        result = _snapshot(mode, [_model_status(mode, runtime, lock),
                                  _calculation_status(), _source_status(network)])
        with _CACHE_LOCK:
            if len(_CACHE) >= 12:
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[key] = (time.monotonic() + CACHE_SECONDS, deepcopy(result))
        return result
    finally:
        _PROBE_LOCK.release()
