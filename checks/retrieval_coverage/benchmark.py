"""Reproducible coverage experiments. Network runs are explicit; no production DB.

The controls are public sentinel records, not an exhaustive relevance set.
Frozen legacy source is imported only by an isolated subprocess. An audit hook
blocks writes outside that subprocess's output directory, SQLite outside its
RADAR_DATA, process execution, and non-allowlisted HTTP endpoints.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import time
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
CONTROLS = ROOT / "fixtures" / "retrieval_controls.json"
ALLOWED_HOSTS = frozenset({"eutils.ncbi.nlm.nih.gov", "www.ebi.ac.uk", "www.ncbi.nlm.nih.gov",
                           "europepmc.org", "www.europepmc.org"})
STUDY_ID = "3fbea5708ae8479d9380c1bef1e36cc3"


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(body):
    return hashlib.sha256(body).hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def controls(path=CONTROLS, selected=None):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = value["cases"]
    if selected:
        wanted = set(selected.split(",") if isinstance(selected, str) else selected)
        rows = [c for c in rows if c["id"] in wanted]
        missing = wanted - {c["id"] for c in rows}
        if missing:
            raise ValueError(f"Unknown control cases: {sorted(missing)}")
    return rows


def identifier_keys(record):
    """Publication identifiers only; trial links do not collapse publications."""
    out = set()
    for name in ("pmid", "pmcid", "doi"):
        value = record.get(name)
        if value:
            out.add(name + ":" + str(value).strip().lower())
    ids = record.get("identifiers") or {}
    if isinstance(ids, dict):
        for name, value in ids.items():
            if name.lower() in ("pmid", "pmcid", "doi"):
                values = value if isinstance(value, list) else [value]
                for v in values:
                    if v:
                        out.add(name.lower() + ":" + str(v).strip().lower())
    rid = str(record.get("id") or "")
    if rid.startswith("pubmed-"):
        out.add("pmid:" + rid[7:].lower())
    return out


def known_item_metrics(case, records):
    records = list(records)
    found = set().union(*(identifier_keys(r) for r in records)) if records else set()
    expected = case.get("publications", [])
    hits = [p for p in expected if identifier_keys(p) & found]
    missed = [p for p in expected if not identifier_keys(p) & found]
    label = lambda p: str(p.get("pmid") or p.get("doi") or p.get("pmcid"))
    return {
        "metric": "known_publication_recall",
        "scope": "hand_selected_sentinel_set_not_world_recall",
        "denominator": len(expected), "found": len(hits),
        "recall": len(hits) / len(expected) if expected else None,
        "matched": [label(p) for p in hits], "missing": [label(p) for p in missed],
        "records_observed": len(records),
        "precision": None,
        "precision_reason": "No exhaustive relevance judgments are available.",
    }


def legacy_entry(case, mode):
    national = [x for x in case["registry_ids"] if not re.fullmatch(r"NCT[0-9]{8}", x)]
    ncts = [x for x in case["registry_ids"] if re.fullmatch(r"NCT[0-9]{8}", x)]
    if mode == "identifiers" and not ncts:
        return None, {"status": "unsupported_identifier_namespace", "ids": national}
    names = mode != "identifiers"
    selected = ncts if mode in ("identifiers", "seeded") else []
    entry = {
        "key": case["id"], "name": case["name"] if names else "",
        "ncts": selected, "conditions": [case["condition"]],
        "scope": {
            "query": {"mode": "full", "indication": case["condition"]},
            "candidate": {"aliases": case["aliases"] if names else [],
                          "kind": "cell" if "cell_therapy" in case["strata"] else "molecule"},
            "study_conditions": {case["id"]: [case["condition"]]},
        },
    }
    return entry, None


def freeze_source(source, target):
    """Copy only source/config fixtures; never copy a live DB, var, cache or service."""
    source = Path(source).resolve()
    target = Path(target).resolve()
    if target == source or target in source.parents or source in target.parents:
        raise ValueError("Frozen snapshot must be separate from the source checkout")
    target.mkdir(parents=True, exist_ok=False)
    candidates = [p for p in source.iterdir() if p.is_file() and p.suffix in (".py", ".json")]
    fixtures = source / "fixtures"
    if fixtures.is_dir():
        candidates += list(fixtures.rglob("*.json"))
    package = source / "retrieval_coverage"
    if package.is_dir():
        candidates += list(package.rglob("*.py"))
    manifest = {}
    for item in sorted(candidates):
        if item.is_symlink() or not item.is_file():
            continue
        rel = item.relative_to(source)
        if ".." in rel.parts:
            raise ValueError("unsafe source path")
        body = item.read_bytes()
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        manifest[str(rel)] = {"sha256": sha(body), "bytes": len(body)}
    meta = {"source": str(source), "frozen_at": now(), "files": manifest,
            "source_files_changed_during_copy": []}
    for rel, item in manifest.items():
        path = source / rel
        if not path.is_file() or sha(path.read_bytes()) != item["sha256"]:
            meta["source_files_changed_during_copy"].append(rel)
    write_json(target / "SOURCE_MANIFEST.json", meta)
    if meta["source_files_changed_during_copy"]:
        raise RuntimeError("Source changed during freeze; snapshot is not accepted")
    return {"files": len(manifest), "manifest_sha256": sha((target / "SOURCE_MANIFEST.json").read_bytes()),
            "path": str(target)}


def install_guard(output, network, public_hosts=ALLOWED_HOSTS):
    allowed = Path(output).resolve()
    write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

    def inside(value):
        if not isinstance(value, (str, bytes, os.PathLike)):
            return True
        p = Path(os.fsdecode(value)).resolve()
        return p == allowed or allowed in p.parents

    def audit(event, args):
        if event == "open":
            path, mode, flags = args
            writing = bool(flags & write_flags) if isinstance(flags, int) else False
            writing |= isinstance(mode, str) and any(x in mode for x in ("w", "a", "+", "x"))
            if writing and not inside(path):
                raise PermissionError("benchmark blocked write outside isolated output")
        if event in {"os.mkdir", "os.remove", "os.rmdir", "os.chmod", "os.truncate", "os.utime"}:
            if args and not inside(args[0]):
                raise PermissionError("benchmark blocked filesystem mutation")
        if event in {"os.rename", "os.link", "os.symlink"}:
            if not all(inside(x) for x in args[:2]):
                raise PermissionError("benchmark blocked filesystem mutation")
        if event == "sqlite3.connect" and args and not inside(args[0]):
            raise PermissionError("benchmark blocked external SQLite")
        if event in {"subprocess.Popen", "os.system", "os.posix_spawn"}:
            raise PermissionError("benchmark worker cannot start processes")
        if event == "urllib.Request":
            host = urlparse(args[0]).hostname
            if not network or host not in public_hosts or urlparse(args[0]).scheme != "https":
                raise PermissionError(f"benchmark blocked HTTP endpoint {host}")
        if event == "socket.connect" and not network:
            raise PermissionError("benchmark offline worker cannot connect")

    sys.addaudithook(audit)


def capture_http(output):
    """Store actual public response bytes; never cache error bodies as successful data."""
    import urllib.request
    import urllib.error
    raw = Path(output) / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    ledger = []
    original = urllib.request.OpenerDirector.open

    class Response:
        def __init__(self, value, meta):
            self._value, self._meta = value, meta
            self._chunks = []
        def read(self, *args, **kwargs):
            body = self._value.read(*args, **kwargs)
            self._chunks.append(body)
            data = b"".join(self._chunks)
            digest = sha(data)
            (raw / (digest + ".bin")).write_bytes(data)
            self._meta.update(sha256=digest, bytes=len(data))
            return body
        def __getattr__(self, name):
            return getattr(self._value, name)
        def __enter__(self):
            self._value.__enter__()
            return self
        def __exit__(self, *args):
            return self._value.__exit__(*args)

    def opened(opener, request, *args, **kwargs):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        meta = {"url": url, "retrieved_at": now()}
        ledger.append(meta)
        start = time.monotonic()
        try:
            response = original(opener, request, *args, **kwargs)
        except Exception as exc:
            meta.update(error=type(exc).__name__, elapsed_s=round(time.monotonic() - start, 3))
            if isinstance(exc, urllib.error.HTTPError):
                meta["http_status"] = exc.code
            raise
        meta.update(http_status=response.getcode(),
                    content_type=response.headers.get("Content-Type"),
                    last_modified=response.headers.get("Last-Modified"),
                    etag=response.headers.get("ETag"),
                    elapsed_s=round(time.monotonic() - start, 3))
        return Response(response, meta)

    urllib.request.OpenerDirector.open = opened
    return ledger


def replay_http(source):
    """Replace urllib with byte-for-byte captured public responses; no fallback."""
    import io
    import urllib.request
    import urllib.error
    from email.message import Message
    source = Path(source).resolve()
    saved = {}
    for path in sorted(source.glob("*.json")):
        data = json.loads(path.read_text())
        for receipt in data.get("http_requests", []):
            if receipt.get("sha256") and not receipt.get("error"):
                saved.setdefault(receipt["url"], []).append(receipt)
    positions = Counter()

    class Frozen:
        def __init__(self, receipt):
            data = (source / "raw" / (receipt["sha256"] + ".bin")).read_bytes()
            if sha(data) != receipt["sha256"]:
                raise ValueError("Corrupt legacy snapshot")
            self._stream = io.BytesIO(data)
            self.status = receipt.get("http_status", 200)
            self.headers = Message()
            self.headers["Content-Type"] = receipt.get("content_type") or "application/octet-stream"
            self.url = receipt["url"]
        def read(self, size=-1):
            return self._stream.read(size)
        def getcode(self):
            return self.status
        def geturl(self):
            return self.url
        def __enter__(self):
            return self
        def __exit__(self, *args):
            self._stream.close()

    def opened(opener, request, *args, **kwargs):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        if url not in saved:
            raise urllib.error.URLError("No captured response for legacy offline request")
        sequence = saved[url]
        offset = min(positions[url], len(sequence) - 1)
        positions[url] += 1
        return Frozen(sequence[offset])
    urllib.request.OpenerDirector.open = opened
    return saved


def legacy_worker(args):
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    os.environ["RADAR_DATA"] = str(output / "radar-data")
    os.environ["RADAR_PLAN"] = str(output / "unused-plan")
    sys.dont_write_bytecode = True
    install_guard(output, args.network)
    if args.replay:
        replay_http(args.replay)
    ledger = capture_http(output)
    sys.path.insert(0, str(Path(args.source).resolve()))
    import decision_lit_search as lit

    original = lit._read
    read_log = []

    def traced(*values, **kwargs):
        budget, provider, stage, plan, cutoff, limit = values[:6]
        trace = {"provider": provider, "stage": stage, "query": lit._query(provider, stage, plan, cutoff),
                 "limit": limit, "offset": plan.get("_offset", 0), "started_at": now()}
        read_log.append(trace)
        try:
            rows, hits, asked = original(*values, **kwargs)
            trace.update(rows=rows, total_hits=hits, asked=asked, processed=len(rows),
                         projected_records_sha256=sha(json.dumps(rows, sort_keys=True).encode()))
            return rows, hits, asked
        except Exception as exc:
            trace.update(error=type(exc).__name__, detail=str(exc)[:300])
            raise
    lit._read = traced

    summaries = []
    for case in controls(args.controls, args.cases):
        entry, skip = legacy_entry(case, args.mode)
        if skip:
            summary = dict(case_id=case["id"], mode=args.mode, **skip)
            write_json(output / (case["id"] + ".json"), summary)
            summaries.append(summary)
            continue
        begin, http_begin = len(read_log), len(ledger)
        started = time.monotonic()
        try:
            result = lit.batch([entry], cutoff=args.cutoff, grouped=False)[case["id"]]
            error = None
        except Exception as exc:
            result = {}
            error = {"type": type(exc).__name__, "detail": str(exc)[:500]}
        calls = read_log[begin:]
        unique = {}
        for call in calls:
            for row in call.get("rows", []):
                unique[row.get("pmid") or json.dumps(row, sort_keys=True)] = row
        search = result.get("search", {})
        detail = {
            "case_id": case["id"], "mode": args.mode, "public_input": entry,
            "started_at": calls[0]["started_at"] if calls else now(),
            "elapsed_s": round(time.monotonic() - started, 3),
            "status": "error" if error else result.get("status", "unknown"),
            "error": error, "result": result,
            "source_pages": calls, "http_requests": ledger[http_begin:],
            "metrics": known_item_metrics(case, unique.values()),
            "display_metrics": known_item_metrics(case, result.get("papers", []) + result.get("protocol_papers", [])),
            "counts": {"retrieved_unique_publications": len(unique),
                       "source_records_processed": sum(c.get("processed", 0) for c in calls),
                       "retained": search.get("matched"), "excluded": search.get("rejected"),
                       "displayed": search.get("displayed"),
                       "remaining": (search.get("depth") or {}).get("remaining"),
                       "remaining_unknown": (search.get("depth") or {}).get("remaining_unknown", True)},
        }
        write_json(output / (case["id"] + ".json"), detail)
        summaries.append({k: detail[k] for k in ("case_id", "mode", "status", "elapsed_s",
                                                 "metrics", "display_metrics", "counts")})
        print(json.dumps(summaries[-1], ensure_ascii=False), flush=True)
    report = {
        "schema": "retrieval-legacy-benchmark/1", "created_at": now(),
        "source": str(Path(args.source).resolve()),
        "source_manifest_sha256": sha((Path(args.source) / "SOURCE_MANIFEST.json").read_bytes())
                                  if (Path(args.source) / "SOURCE_MANIFEST.json").is_file() else None,
        "mode": args.mode, "cutoff": args.cutoff, "network": args.network,
        "replay_from": str(Path(args.replay).resolve()) if args.replay else None,
        "benchmark_code_sha256": sha(Path(__file__).read_bytes()),
        "controls_sha256": sha(Path(args.controls).read_bytes()),
        "cases": summaries,
        "limitations": ["Known-item recall is limited to the public sentinel set.",
                        "Main/v5.6 native strategy and query grammar are preserved.",
                        "Parsed source records and original public response bytes are retained.",
                        "No production database was opened; no service/orchestrator was run."],
    }
    write_json(output / "summary.json", report)
    return report


def legacy_parent(args):
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-B", str(Path(__file__).resolve()), "_legacy-worker",
               "--source", str(Path(args.source).resolve()), "--output", str(output),
               "--controls", str(Path(args.controls).resolve()), "--mode", args.mode,
               "--cutoff", args.cutoff]
    if args.cases:
        command += ["--cases", args.cases]
    if args.network:
        command += ["--network"]
    if args.replay:
        command += ["--replay", str(Path(args.replay).resolve())]
    env = {k: v for k, v in os.environ.items()
           if k in {"PATH", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR",
                    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy"}}
    env.update(PYTHONDONTWRITEBYTECODE="1", RADAR_DATA=str(output / "radar-data"),
               RADAR_PLAN=str(output / "unused-plan"))
    with (output / "worker.log").open("w") as log:
        proc = subprocess.run(command, cwd=output, env=env, stdout=log,
                              stderr=subprocess.STDOUT, timeout=args.timeout)
    if proc.returncode:
        raise RuntimeError(f"Legacy worker exit {proc.returncode}; inspect {output / 'worker.log'}")
    return json.loads((output / "summary.json").read_text())


def ranking_ablation(case, report):
    records = {r["retrieval_id"]: r for r in report["records"]}
    ranks = report["ranking"]
    channels = {
        "bm25": sorted(ranks, key=lambda x: (-x["channels"]["bm25"]["score"], x["retrieval_id"])),
        "character_similarity": sorted(ranks, key=lambda x: (-x["channels"]["character_similarity"]["score"], x["retrieval_id"])),
        "hybrid_rrf": sorted(ranks, key=lambda x: x["rank"]),
    }
    output = {}
    for name, ordering in channels.items():
        sequence = [records[r["retrieval_id"]] for r in ordering]
        gold_positions = {}
        for publication in case.get("publications", []):
            key = str(publication.get("pmid") or publication.get("doi") or publication.get("pmcid"))
            wanted = identifier_keys(publication)
            gold_positions[key] = next((i for i, record in enumerate(sequence, 1)
                                         if identifier_keys(record) & wanted), None)
        positions = [x for x in gold_positions.values() if x is not None]
        output[name] = {
            "known_item_positions": gold_positions,
            "first_known_item_reciprocal_rank": 1 / min(positions) if positions else 0,
            "known_item_hit_at_k": {str(k): sum(x <= k for x in positions)
                                    for k in (10, 50, 100)},
            "denominator": len(case.get("publications", [])),
            "scope": "Small sentinel ranking check, no complete relevance judgments",
        }
    return output


def current_worker(args):
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(args.source).resolve()))
    from retrieval_coverage.models import Query
    from retrieval_coverage.transport import HttpTransport, PUBLIC_HOSTS
    from retrieval_coverage.engine import Retriever
    from retrieval_coverage.literature import (PubMedAdapter, EuropePMCAdapter,
                                             CrossrefAdapter, OpenAlexAdapter)
    from retrieval_coverage.registries import (ClinicalTrialsGovAdapter, OpenFDAAdapter,
                                             EMAAdapter, PMDAAdapter)
    classes = {"pubmed": PubMedAdapter, "europe_pmc": EuropePMCAdapter,
               "crossref": CrossrefAdapter, "openalex": OpenAlexAdapter,
               "ctgov": ClinicalTrialsGovAdapter, "openfda": OpenFDAAdapter,
               "ema": EMAAdapter, "pmda": PMDAAdapter}
    chosen = args.providers.split(",")
    if set(chosen) - set(classes):
        raise ValueError("Unknown provider")
    if args.mode == "matched" and chosen != ["pubmed"]:
        raise ValueError("Matched native PubMed query comparison requires only pubmed")
    os.environ["RADAR_DATA"] = str(output / "radar-data")
    install_guard(output, args.network, PUBLIC_HOSTS)
    cases = controls(args.controls, args.cases)
    summaries, finished = [], []
    for case in cases:
        query_text = case["query"]
        identifiers = []
        relation = "same_public_concept_but_native_query_builders_differ"
        if args.mode == "matched":
            baseline = json.loads((Path(args.baseline) / (case["id"] + ".json")).read_text())
            pages = [p for p in baseline["source_pages"]
                     if p["provider"] == "PubMed" and p["stage"] == "product_condition"
                     and "error" not in p]
            if not pages:
                raise ValueError("No successful native baseline query for " + case["id"])
            query_text = pages[0]["query"]
            relation = "same_boolean_query_pdat_1900_cutoff_relevance_order"
        elif args.mode == "identifiers":
            query_text = ""
            identifiers = case["registry_ids"]
        query = Query(query_text, identifiers=identifiers, since="1900-01-01",
                      until=args.cutoff, date_field="published", page_size=args.page_size)
        cache = output / "http-cache"
        transport = HttpTransport(cache, offline=not args.network, timeout=20, retries=1)
        adapters = {name: classes[name](transport) for name in chosen}
        directory = output / "runs" / case["id"]
        started = time.monotonic()
        retriever = Retriever(adapters, directory, transport=transport)
        initial = retriever.run(query, max_pages_per_lane=1 if args.check_resume else args.pages,
                                expand=False, followup_limit=0, citation_limit=0,
                                fulltext_limit=0, seconds=args.seconds)
        write_json(directory / "initial-report.json", initial)
        original_pages = {str(p): sha(p.read_bytes()) for p in (directory / "pages").glob("*.json")}
        report = initial
        if args.check_resume and args.pages > 1:
            retriever = Retriever(adapters, directory, transport=transport)
            report = retriever.run(query, max_pages_per_lane=args.pages - 1, expand=False,
                                   followup_limit=0, citation_limit=0,
                                   fulltext_limit=0, seconds=args.seconds)
        preserved = all(Path(p).is_file() and sha(Path(p).read_bytes()) == digest
                        for p, digest in original_pages.items())
        summary = {
            "case_id": case["id"], "mode": args.mode, "comparison": relation,
            "status": report["status"], "elapsed_s": round(time.monotonic() - started, 3),
            "query": query.to_dict(), "counts": report["counts"], "sources": report["sources"],
            "metrics": known_item_metrics(case, report["records"]),
            "ranking_ablation": ranking_ablation(case, report),
            "resume": {"tested": args.check_resume, "initial_records": initial["counts"]["unique_records"],
                       "final_records": report["counts"]["unique_records"],
                       "prior_page_files_preserved": preserved},
            "transport": report["transport"], "report": str(directory / "report.json"),
        }
        summaries.append(summary)
        finished.append((case, query, report))
        write_json(output / "case-metrics" / (case["id"] + ".json"), summary)
        print(json.dumps({k: summary[k] for k in ("case_id", "mode", "status", "elapsed_s", "metrics", "resume")},
                         ensure_ascii=False), flush=True)
    if args.check_cache:
        # A second audit hook permanently denies all sockets for this phase.
        install_guard(output, False, PUBLIC_HOSTS)
        for case, query, reference in finished:
            transport = HttpTransport(output / "http-cache", offline=True)
            adapters = {name: classes[name](transport) for name in chosen}
            replay = Retriever(adapters, output / "offline-replay" / case["id"], transport=transport).run(
                query, max_pages_per_lane=args.pages, expand=False, followup_limit=0,
                citation_limit=0, fulltext_limit=0, seconds=args.seconds)
            ids = lambda r: sorted(x["retrieval_id"] for x in r["records"])
            check = {
                "zero_network_calls": replay["transport"]["network_calls"] == 0,
                "same_record_ids": ids(replay) == ids(reference),
                "same_known_item_coverage": known_item_metrics(case, replay["records"]) == known_item_metrics(case, reference["records"]),
                "cache_hits": replay["transport"]["cache_hits"], "status": replay["status"],
                "socket_connections_blocked": True,
            }
            next(s for s in summaries if s["case_id"] == case["id"])["offline_cache_replay"] = check
            write_json(output / "case-metrics" / (case["id"] + ".json"),
                       next(s for s in summaries if s["case_id"] == case["id"]))
    result = {
        "schema": "retrieval-current-benchmark/1", "checked_at": now(),
        "source": str(Path(args.source).resolve()), "mode": args.mode,
        "providers": chosen, "cases": summaries,
        "benchmark_code_sha256": sha(Path(__file__).read_bytes()),
        "controls_sha256": sha(Path(args.controls).read_bytes()),
        "source_manifest_sha256": sha((Path(args.source) / "SOURCE_MANIFEST.json").read_bytes()),
        "aggregate": {
            "case_publication_instances": sum(s["metrics"]["denominator"] for s in summaries),
            "found_publication_instances": sum(s["metrics"]["found"] for s in summaries),
            "sum_records_per_case": sum(s["counts"]["unique_records"] for s in summaries),
            "meaning": "Case-level sums; overlapping cases must not be interpreted as independent global studies",
        },
    }
    write_json(output / "summary.json", result)
    return result


def current_parent(args):
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-B", str(Path(__file__).resolve()), "_current-worker",
               "--source", str(Path(args.source).resolve()), "--output", str(output),
               "--controls", str(Path(args.controls).resolve()), "--mode", args.mode,
               "--cutoff", args.cutoff, "--providers", args.providers,
               "--pages", str(args.pages), "--page-size", str(args.page_size),
               "--seconds", str(args.seconds)]
    for name in ("cases", "baseline"):
        if getattr(args, name):
            value = str(Path(args.baseline).resolve()) if name == "baseline" else args.cases
            command += ["--" + name, value]
    for name in ("network", "check_resume", "check_cache"):
        if getattr(args, name):
            command += ["--" + name.replace("_", "-")]
    env = {k: v for k, v in os.environ.items()
           if k in {"PATH", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR",
                    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy"}}
    env.update(PYTHONDONTWRITEBYTECODE="1", RADAR_DATA=str(output / "radar-data"))
    with (output / "worker.log").open("w") as log:
        proc = subprocess.run(command, cwd=output, env=env, stdout=log,
                              stderr=subprocess.STDOUT, timeout=args.timeout)
    if proc.returncode:
        raise RuntimeError(f"Current worker exit {proc.returncode}; inspect {output / 'worker.log'}")
    return json.loads((output / "summary.json").read_text())


def p0_probe(args):
    """Run the supplied synthetic historical regression probe with network disabled."""
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    source = str(Path(args.source).resolve())
    original_probe = Path(args.handoff).resolve() / "reproduce_p0.py"
    worker = output / "p0_worker.py"
    script = (
        "import importlib.util,runpy,sys,os\n"
        f"s=importlib.util.spec_from_file_location('b',{str(Path(__file__).resolve())!r})\n"
        "b=importlib.util.module_from_spec(s);s.loader.exec_module(b)\n"
        f"os.environ['RADAR_DATA']={str(output / 'radar-data')!r}\n"
        f"b.install_guard({str(output)!r},False)\n"
        f"sys.argv=[{str(original_probe)!r},{source!r}]\n"
        f"runpy.run_path({str(original_probe)!r},run_name='__main__')\n"
    )
    worker.write_text(script)
    proc = subprocess.run([sys.executable, "-B", str(worker)], cwd=output,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)
    (output / "stderr.log").write_text(proc.stderr)
    (output / "stdout.json").write_text(proc.stdout)
    if proc.returncode:
        return {"status": "error", "exit_code": proc.returncode, "stderr": proc.stderr[-1000:]}
    observed = json.loads(proc.stdout)
    result = {"checked_at": now(), "synthetic": True, "source": source, "observed": observed,
              "p0_source_sha256": sha(original_probe.read_bytes()), "network": False,
              "scope": "Historical supplied regression probes, no service or production DB."}
    write_json(output / "summary.json", result)
    return result


def archive_audit(handoff):
    handoff = Path(handoff)
    archive = handoff / "31_RUNS" / "runs0.tar.xz"
    prefix = "var/decisions-v5/" + STUDY_ID + "/"
    with tarfile.open(archive, "r:xz") as tar:
        def read(name):
            item = tar.getmember(name)
            if not item.isfile() or item.size > 10_000_000:
                raise ValueError("unexpected archive member")
            return json.loads(tar.extractfile(item).read())
        status = read(prefix + "status.json")
        question = read("var/questions/" + STUDY_ID + ".json")
        cards = []
        for row in status["rows"]:
            key = row["key"]
            if not re.fullmatch("[a-f0-9]{18}", key):
                raise ValueError("invalid card key")
            card = read(prefix + key + ".json")
            if card["key"] != key or card["input_hash"] != status["hash"]:
                raise ValueError("stale saved card")
            cards.append(card)
    if len({c["key"] for c in cards}) != len(cards) or len(cards) != status["done"]:
        raise ValueError("inconsistent saved card ledger")
    result = {
        "run": STUDY_ID, "started": status["started"], "updated": status["updated"],
        "speed": status["speed"], "state": status["state"], "inputs": status["hash"],
        "records": status["records"], "nct": status["ncts"], "expected": status["total"],
        "saved": len(cards), "failed": len(status["failures"]),
        "buckets": dict(Counter(c["triage"]["bucket"] for c in cards)),
        "phase": dict(Counter(c["context"]["phase"] for c in cards)),
        "criteria": {k: sum(c["metrics"].get(k) is not None for c in cards)
                     for k in sorted(set().union(*(c["metrics"] for c in cards)))},
        "literature": dict(Counter(c["papers"]["status"] for c in cards)),
        "paired": sum(bool(c["cross14"]["metrics"]["supported"]) for c in cards),
        "linked": sum(bool(c["cross14"]["metrics"]["linked"]) for c in cards),
        "robust": sum(bool(c["policy"]["disagreement"]["robust"]) for c in cards),
        "economy": dict(Counter(c["economics"]["status"] for c in cards)),
        "feeds": [[v["country"], v["status"], len(v["records"])] for v in question.get("national14", [])],
        "coverage": [[v.get("country"), v.get("status"), v.get("updates_loaded"), v.get("total")]
                     for v in question.get("coverage", [])],
    }
    expected = json.loads((handoff / "10_PLAN" / "baseline.json").read_text())
    return {
        "schema": "saved-archive-audit/1", "checked_at": now(),
        "archive_sha256": sha(archive.read_bytes()),
        "observed": result, "matches_saved_baseline": result == expected,
        "zero_criteria": [k for k, v in result["criteria"].items() if v == 0],
        "scope": "Saved historical records replay only, not a new live clinical run.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("freeze")
    p.add_argument("--source", required=True)
    p.add_argument("--output", required=True)
    p = sub.add_parser("archive")
    p.add_argument("--handoff", required=True)
    p.add_argument("--output", required=True)
    p = sub.add_parser("p0")
    p.add_argument("--source", required=True)
    p.add_argument("--handoff", required=True)
    p.add_argument("--output", required=True)
    for name in ("legacy", "_legacy-worker"):
        p = sub.add_parser(name)
        p.add_argument("--source", required=True)
        p.add_argument("--output", required=True)
        p.add_argument("--controls", default=str(CONTROLS))
        p.add_argument("--cases")
        p.add_argument("--mode", choices=("concept", "identifiers", "seeded"), default="concept")
        p.add_argument("--replay", help="Replay captured legacy HTTP bytes; no network fallback")
        p.add_argument("--cutoff", default="2026-12-04")
        p.add_argument("--network", action="store_true")
        p.add_argument("--timeout", type=int, default=900)
    for name in ("current", "_current-worker"):
        p = sub.add_parser(name)
        p.add_argument("--source", required=True)
        p.add_argument("--output", required=True)
        p.add_argument("--controls", default=str(CONTROLS))
        p.add_argument("--cases")
        p.add_argument("--mode", choices=("concept", "identifiers", "matched"), default="concept")
        p.add_argument("--baseline")
        p.add_argument("--providers", default="pubmed,europe_pmc")
        p.add_argument("--cutoff", default="2026-12-04")
        p.add_argument("--network", action="store_true")
        p.add_argument("--check-resume", action="store_true")
        p.add_argument("--check-cache", action="store_true")
        p.add_argument("--pages", type=int, default=3)
        p.add_argument("--page-size", type=int, default=100)
        p.add_argument("--seconds", type=int, default=180)
        p.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    if args.command == "freeze":
        result = freeze_source(args.source, args.output)
    elif args.command == "archive":
        result = archive_audit(args.handoff)
        write_json(args.output, result)
    elif args.command == "p0":
        result = p0_probe(args)
    elif args.command == "legacy":
        result = legacy_parent(args)
    elif args.command == "current":
        result = current_parent(args)
    elif args.command == "_current-worker":
        result = current_worker(args)
    else:
        result = legacy_worker(args)
    if args.command not in ("_legacy-worker", "_current-worker"):
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
