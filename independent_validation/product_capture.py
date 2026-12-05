"""Capture the real PHARMA RADAR FULL pipeline in a fresh, restricted process.

This is a raw, UNSCORED developer capture, not a benchmark answer adapter. It
does not infer normalized facts, manufacture citations, or load benchmark gold.
Only public FDA/NIH/Europe PMC HTTPS origins are permitted. Empty local model
and planning directories are deliberate and are recorded as a restricted
execution profile, not advertised as the ordinary production configuration.

``capture_product(root, question, output_dir, timeout=180, max_network_calls=100,
expected_as_of=None, task_id=None)`` returns a manifest and preserves raw query,
report, relay, HTTP-attempt log, stdout/stderr and source-code hashes. The command
line accepts ``--question-file`` (UTF-8 public question) and optional
``--expected-as-of``/``--task-id``. No paid API or network request is made by the
parent. Product imports occur only inside the fresh child, after environment
isolation and network/write guards have been installed.

Python audit hooks and HTTP wrappers are guardrails for trusted code, NOT an OS
sandbox or a proof that a malicious same-user process cannot escape. A current
registry query is NOT a historically verified source snapshot. Matching the
parsed cutoff alone does not establish temporal leakage freedom.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import importlib
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

# The worker is launched by absolute filename with Python's isolated mode.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from independent_validation.core import ContractError, canonical, digest, finite, load_json, write_json
    from independent_validation import execute
else:
    from .core import ContractError, canonical, digest, finite, load_json, write_json
    from . import execute


SCHEMA = "independent-product-raw-capture/1"
PUBLIC_HOSTS = frozenset({
    "clinicaltrials.gov", "www.clinicaltrials.gov",
    "www.fda.gov", "www.accessdata.fda.gov", "api.fda.gov",
    "eutils.ncbi.nlm.nih.gov", "pubmed.ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov", "www.ncbi.nlm.nih.gov",
    "europepmc.org", "www.ebi.ac.uk",
})
PROFILE = "actual_FULL_public_US_sources_empty_local_model_unscored"


class ProductRestrictionError(PermissionError):
    """The trusted product attempted to leave this capture's declared scope."""


def _utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _date(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ContractError("expected_as_of must be an ISO date")
    try:
        if dt.date.fromisoformat(value).isoformat() != value:
            raise ValueError()
    except ValueError as exc:
        raise ContractError("expected_as_of must be YYYY-MM-DD") from exc
    return value


def _source_proof(root):
    files = {path.name: execute._file_sha256(path) for path in sorted(root.glob("*.py"))}
    return {"files": files, "sha256": digest(files),
            "scope": "top-level product Python sources; dependency packages and fixture bytes are not a full environment lock"}


class _Guard:
    def __init__(self, directory: Path, limit: int):
        self.directory = directory.resolve()
        self.limit, self.requests, self.blocked = limit, 0, 0
        self.lock = threading.RLock()
        self.resolved_ips = set()
        self.log = (directory / "network-attempts.jsonl").open("x", encoding="utf-8")

    def event(self, row):
        with self.lock:
            self.log.write(json.dumps({"at": _utc(), **row}, ensure_ascii=False, allow_nan=False) + "\n")
            self.log.flush()

    def block(self, reason, **detail):
        with self.lock:
            self.blocked += 1
        self.event({"status": "blocked", "reason": reason, **detail})
        raise ProductRestrictionError(reason)

    def request(self, method, url, headers=None):
        try:
            parsed = urllib.parse.urlsplit(str(url))
            port = parsed.port or 443
        except ValueError:
            self.block("malformed URL")
        if (parsed.scheme != "https" or parsed.hostname not in PUBLIC_HOSTS
                or port != 443 or parsed.username or parsed.password):
            self.block("only the declared public HTTPS origins are allowed",
                       origin=parsed.hostname, scheme=parsed.scheme)
        query_keys = {k.casefold() for k, _ in urllib.parse.parse_qsl(parsed.query)}
        if query_keys & {"api_key", "apikey", "access_token", "token", "authorization"}:
            self.block("credential-bearing URL is forbidden", origin=parsed.hostname)
        if headers and {str(k).casefold() for k in headers} & {
                "authorization", "proxy-authorization", "x-api-key", "api-key"}:
            self.block("authentication headers are forbidden", origin=parsed.hostname)
        if str(method).upper() not in {"GET", "HEAD", "POST"}:
            self.block("only public retrieval methods are allowed", origin=parsed.hostname)
        # POST is needed for NCBI E-utilities batching. No other write-like
        # endpoint is allowed, even on a public origin.
        if str(method).upper() == "POST" and not (
                parsed.hostname == "eutils.ncbi.nlm.nih.gov" and parsed.path.startswith("/entrez/eutils/")):
            self.block("POST is restricted to public NCBI retrieval", origin=parsed.hostname)
        with self.lock:
            if self.requests >= self.limit:
                self.block("HTTP attempt budget exhausted", origin=parsed.hostname)
            self.requests += 1
            number = self.requests
        self.event({"status": "attempt_allowed", "number": number,
                    "method": str(method).upper(), "url": str(url)})

    def writable(self, name):
        if isinstance(name, int):
            return  # stdout/stderr and already-open trusted descriptors
        try:
            candidate = Path(os.fsdecode(name)).resolve()
        except (TypeError, ValueError):
            raise ProductRestrictionError("unresolvable write path")
        if not candidate.is_relative_to(self.directory):
            raise ProductRestrictionError("product write outside its isolated capture directory")

    def audit(self, event, args):
        if event == "open":
            path, mode, flags = args
            if (isinstance(mode, str) and any(x in mode for x in "wax+")) or (
                    isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
                self.writable(path)
        elif event == "sqlite3.connect":
            if args[0] != ":memory:":
                self.writable(args[0])
        elif event in {"os.mkdir", "os.remove", "os.rmdir", "os.chmod", "os.truncate"}:
            self.writable(args[0])
        elif event in {"os.rename", "os.link", "os.symlink"}:
            self.writable(args[0]); self.writable(args[1])
        elif event in {"subprocess.Popen", "os.system", "os.posix_spawn", "os.fork", "os.forkpty", "socket.bind", "socket.sendto"}:
            raise ProductRestrictionError("child subprocesses, listeners and datagrams are disabled")
        elif event == "socket.connect":
            address = args[1]
            if not isinstance(address, tuple) or len(address) < 2 or address[1] != 443 or address[0] not in self.resolved_ips:
                self.block("connection not resolved from an approved HTTPS origin")
        elif event in {"socket.gethostbyname", "socket.gethostbyaddr"}:
            self.block("untracked hostname resolution is disabled")

    def install(self):
        original_dns = socket.getaddrinfo

        def guarded_dns(host, port, *args, **kwargs):
            name = host.decode("ascii") if isinstance(host, bytes) else host
            if name not in PUBLIC_HOSTS or port not in (443, "443", "https"):
                self.block("DNS outside approved HTTPS origins", origin=str(name))
            result = original_dns(host, port, *args, **kwargs)
            with self.lock:
                for row in result:
                    value = row[4][0]
                    if not ipaddress.ip_address(value).is_global:
                        self.block("public origin resolved to a non-public address", origin=str(name))
                    self.resolved_ips.add(value)
            return result

        socket.getaddrinfo = guarded_dns
        original_open = urllib.request.AbstractHTTPHandler.do_open

        def guarded_open(handler, http_class, request, **kwargs):
            self.request(request.get_method(), request.full_url, dict(request.header_items()))
            return original_open(handler, http_class, request, **kwargs)

        urllib.request.AbstractHTTPHandler.do_open = guarded_open
        # Product af926cf uses httpx and urllib. Wrap the per-HTTP-request method
        # so each redirect is checked and counted, not just the first URL.
        try:
            import httpx
        except ImportError:
            httpx = None
        if httpx is not None:
            if not hasattr(httpx.Client, "_send_single_request"):
                raise ProductRestrictionError("unsupported httpx version; refusing an unguarded transport")
            original_send = httpx.Client._send_single_request

            def guarded_send(client, request):
                self.request(request.method, str(request.url), request.headers)
                return original_send(client, request)

            httpx.Client._send_single_request = guarded_send
            original_async = httpx.AsyncClient._send_single_request

            async def guarded_async(client, request):
                self.request(request.method, str(request.url), request.headers)
                return await original_async(client, request)

            httpx.AsyncClient._send_single_request = guarded_async
        # requests is not used by the inspected main path. If installed and
        # imported by an optional dependency, apply the same redirect policy.
        try:
            import requests
        except ImportError:
            requests = None
        if requests is not None:
            original_requests = requests.Session.send

            def guarded_requests(session, request, **kwargs):
                self.request(request.method, request.url, request.headers)
                return original_requests(session, request, **kwargs)

            requests.Session.send = guarded_requests
        sys.addaudithook(self.audit)


def _temporal_scope(query, report, expected):
    query_cutoff = (query.get("query_spec") or {}).get("end") or (query.get("params") or {}).get("end")
    # decision_hub.dispatch('report') returns {status: ledger, cards: [...]},
    # retaining the original product shape instead of flattening its contents.
    status = report.get("status", {}) if isinstance(report, dict) else {}
    report_cutoff = (status.get("query_scope") or {}).get("end")
    observed = [v for v in (query_cutoff, report_cutoff) if v is not None]
    status = ("not_requested" if expected is None else "not_observed" if not observed
              else "query_cutoff_matches" if all(v == expected for v in observed) else "query_cutoff_mismatch")
    return {"expected_as_of": expected, "query_cutoff": query_cutoff,
            "report_cutoff": report_cutoff, "status": status,
            "historical_source_versions_verified": False}


def _worker(input_file):
    request = load_json(input_file)
    directory = Path.cwd().resolve()
    root = Path(request["product_root"]).resolve()
    # Validate that the caller did not point a worker at a production data path.
    for key in ("RADAR_DATA", "RADAR_PLAN", "RADAR_LOCAL_DIR"):
        expected = directory / {"RADAR_DATA": "data", "RADAR_PLAN": "planning-empty", "RADAR_LOCAL_DIR": "model-empty"}[key]
        if Path(os.environ.get(key, "/invalid")).resolve() != expected:
            raise ProductRestrictionError("isolated product environment mismatch")
    if any((directory / "model-empty").iterdir()) or any((directory / "planning-empty").iterdir()):
        raise ProductRestrictionError("local model and planning must be initially empty")
    sys.dont_write_bytecode = True
    guard = _Guard(directory, request["max_network_calls"])
    guard.install()
    result = {"schema": SCHEMA, "status": "unscored", "profile": PROFILE,
              "product_state": "not_started", "started_at": _utc(), "query_id": None,
              "query_artifact": None, "report_artifact": None}
    query, report = {}, None
    try:
        with contextlib.redirect_stdout(sys.stderr):
            sys.path.insert(0, str(root))
            store = importlib.import_module("store")
            if Path(store.__file__).resolve().parent != root or Path(store.DATA).resolve() != directory / "data":
                raise ProductRestrictionError("wrong product module or RADAR_DATA was imported")
            store.init()
            engine = importlib.import_module("query_engine")
            hub = importlib.import_module("decision_hub")
            response = engine.dispatch("submit", {"question": request["question"], "speed": "full", "pages_full": True})
            qid = response["id"]
            result["query_id"] = qid
            while True:
                query = engine.dispatch("read", {"id": qid})
                write_json(directory / "product_query.json", query)
                result["query_artifact"] = "product_query.json"
                state = query.get("state")
                if state == "error":
                    result["product_state"] = "query_error"
                    break
                if state == "done":
                    if not query.get("items"):
                        result["product_state"] = "query_done_without_dossier_items"
                        break
                    ledger = hub.dispatch("status", {"id": qid})
                    write_json(directory / "product_status.json", ledger)
                    if ledger.get("state") in {"done", "partial"}:
                        report = hub.dispatch("report", {"id": qid})
                        write_json(directory / "product_report.json", report)
                        result.update(product_state="dossier_" + ledger["state"], report_artifact="product_report.json")
                        break
                    if ledger.get("state") == "error":
                        result["product_state"] = "dossier_error"
                        break
                time.sleep(.2)
            try:
                write_json(directory / "product_relay.json", engine.dispatch("relay", {"id": qid}))
            except Exception as exc:
                result["relay_capture_error"] = type(exc).__name__
    except Exception as exc:
        result.update(product_state="capture_error", error={"type": type(exc).__name__, "message": str(exc)[:500]})
    result.update(finished_at=_utc(), http_attempts_allowed=guard.requests,
                  restriction_blocks=guard.blocked,
                  temporal_scope=_temporal_scope(query, report, request.get("expected_as_of")))
    write_json(directory / "worker_result.json", result)
    print(json.dumps({"status": "unscored", "product_state": result["product_state"]}, ensure_ascii=False))
    # Avoid waiting indefinitely for product ThreadPoolExecutor shutdown; the
    # parent owns the process group and timeout. Normally product jobs are done.
    return 0


def capture_product(product_root, question, output_dir, *, timeout=180,
                    max_network_calls=100, expected_as_of=None, task_id=None):
    """Execute unchanged product code and preserve its raw output, unscored.

    ``question`` must contain only public research information. Credentials and
    production RADAR_DATA are never inherited. The requested FULL pipeline uses
    no local model and can reach only the fixed public-origin allowlist. Failures
    and timeouts are retained as actual attempts, never converted into answers.
    """
    if os.name != "posix":
        raise ContractError("product raw capture currently requires POSIX")
    root = Path(product_root).resolve()
    for name in ("store.py", "query_engine.py", "decision_hub.py"):
        if not (root / name).is_file():
            raise ContractError("product root is missing " + name)
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 3000:
        raise ContractError("public question must contain 1..3000 characters")
    timeout = finite(timeout, "timeout", minimum=0)
    if timeout <= 0 or type(max_network_calls) is not int or max_network_calls < 1:
        raise ContractError("positive timeout and positive integer network budget required")
    expected_as_of = _date(expected_as_of)
    if task_id is not None and (not isinstance(task_id, str) or not task_id.strip()):
        raise ContractError("task_id must be a nonempty string when supplied")
    parent = Path(output_dir).resolve()
    if parent.is_relative_to(root):
        raise ContractError("capture output must be outside the product source directory")
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="product-capture-", dir=parent))
    env = execute._clean_environment(directory)
    for name, variable in (("planning-empty", "RADAR_PLAN"), ("model-empty", "RADAR_LOCAL_DIR"),
                           ("home-empty", "HOME"), ("state", "XDG_STATE_HOME")):
        path = directory / name
        path.mkdir()
        env[variable] = str(path)
    env["PYTHONHASHSEED"] = "0"
    request = {"schema": SCHEMA, "question": question.strip(), "product_root": str(root),
               "expected_as_of": expected_as_of, "task_id": task_id, "max_network_calls": max_network_calls}
    write_json(directory / "input.json", request, exclusive=True)
    command = [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--_worker", str(directory / "input.json")]
    command, proof = execute._command_proof(command, env)
    manifest = {"schema": SCHEMA, "status": "unscored", "profile": PROFILE,
                "execution_status": "starting", "output_directory": str(directory),
                "task_id": task_id, "question_sha256": hashlib.sha256(question.strip().encode()).hexdigest(),
                "input_sha256": execute._file_sha256(directory / "input.json"),
                "product_root": str(root), "product_sources_before": _source_proof(root),
                "command": proof, "environment_keys": sorted(env), "started_at": _utc(),
                "restrictions": {"public_https_hosts": sorted(PUBLIC_HOSTS), "max_network_attempts": max_network_calls,
                                 "local_model": "empty_directory_no_model", "planning": "empty_directory",
                                 "inherited_credentials": False, "product_writes": "fresh capture directory only",
                                 "child_subprocesses": "blocked", "os_sandbox": False},
                "limitations": ["Raw actual product attempt; no benchmark answer normalization or quality score.",
                                "Restricted FULL execution profile with an empty local model, empty planning and FDA/NIH/Europe PMC origins only.",
                                "Current public registries may contain post-cutoff versions; matching query end does not prove historical availability.",
                                "Trusted-code audit/HTTP guards are not an OS sandbox or a holdout read-access boundary.",
                                "HTTP attempts are measured; model tokens, GPU time, cost and per-task peak RSS are unknown."]}
    before, start = execute._usage(), time.monotonic()
    process, captured, error = None, None, None
    with (directory / "raw_stdout.txt").open("xb") as stdout, (directory / "stderr.txt").open("xb") as stderr:
        try:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, cwd=directory, env=env, shell=False,
                                       start_new_session=True, close_fds=True, bufsize=0)
            manifest["pid"] = process.pid
            captured = execute._capture(process, stdout, stderr, start + timeout, execute.DEFAULT_MAX_OUTPUT_BYTES)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            if process is not None:
                execute._terminate_group(process)
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
    manifest.update(finished_at=_utc(), returncode=process.returncode if process else None,
                    effective_timeout_seconds=timeout,
                    resources=execute._resource_report(before, execute._usage(), time.monotonic() - start,
                                                       reaped=process is not None and process.returncode is not None))
    if captured:
        manifest["capture"] = captured
    if error:
        manifest.update(execution_status="launch_or_capture_error", error=error)
    elif captured["stop_reason"]:
        manifest["execution_status"] = captured["stop_reason"]
    elif process.returncode:
        manifest["execution_status"] = "nonzero_exit"
    else:
        manifest["execution_status"] = "completed"
    worker = directory / "worker_result.json"
    if worker.is_file():
        manifest["worker_result"] = load_json(worker)
    network_log = directory / "network-attempts.jsonl"
    if network_log.is_file():
        # A killed attempt may have no worker result. Count the already-flushed
        # audit rows so its successful/failed HTTP attempts are still included.
        rows, partial_lines = [], 0
        for line in network_log.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                partial_lines += 1
        manifest["network_accounting"] = {
            "allowed_http_attempts": sum(r.get("status") == "attempt_allowed" for r in rows),
            "restriction_blocks": sum(r.get("status") == "blocked" for r in rows),
            "incomplete_log_lines": partial_lines,
            "complete": partial_lines == 0 and manifest["execution_status"] == "completed",
        }
        manifest["resources"]["tool_calls"] = manifest["network_accounting"]["allowed_http_attempts"]
        manifest["resources"]["tool_calls_scope"] = "guarded HTTP attempts allowed; includes unsuccessful network responses; excludes local orchestration operations"
    manifest["product_sources_after"] = _source_proof(root)
    manifest["product_sources_unchanged"] = manifest["product_sources_before"] == manifest["product_sources_after"]
    manifest["artifacts"] = {p.name: {"sha256": execute._file_sha256(p), "bytes": p.stat().st_size}
                             for p in sorted(directory.iterdir()) if p.is_file()}
    write_json(directory / "capture.json", manifest, exclusive=True)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--_worker", help=argparse.SUPPRESS)
    parser.add_argument("--product-root")
    parser.add_argument("--question-file")
    parser.add_argument("--output-dir")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--max-network-calls", type=int, default=100)
    parser.add_argument("--expected-as-of")
    parser.add_argument("--task-id")
    args = parser.parse_args(argv)
    if args._worker:
        return _worker(args._worker)
    if not args.product_root or not args.question_file or not args.output_dir:
        parser.error("--product-root, --question-file and --output-dir are required")
    result = capture_product(args.product_root, Path(args.question_file).read_text(encoding="utf-8"),
                             args.output_dir, timeout=args.timeout, max_network_calls=args.max_network_calls,
                             expected_as_of=args.expected_as_of, task_id=args.task_id)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
