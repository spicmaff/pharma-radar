"""Polite HTTPS retrieval, immutable public snapshots and durable cache."""
from dataclasses import dataclass
from pathlib import Path
import contextlib
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .models import SourceError, canonical, digest, utcnow

TRANSPORT_VERSION = "public-http/1"
PUBLIC_HOSTS = frozenset({
    "clinicaltrials.gov", "www.clinicaltrials.gov", "eutils.ncbi.nlm.nih.gov",
    "www.ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov", "www.ebi.ac.uk", "europepmc.org",
    "www.europepmc.org", "www.ema.europa.eu", "www.pmda.go.jp", "api.fda.gov",
    "www.fda.gov", "fda.gov", "www.accessdata.fda.gov", "purplebooksearch.fda.gov",
    "api.openalex.org", "api.crossref.org", "www.umin.ac.jp",
    "center6.umin.ac.jp", "jrct.mhlw.go.jp", "jrct.niph.go.jp",
    "www.chictr.org.cn", "www.chictr.org", "www.cde.org.cn",
    "www.nmpa.gov.cn", "english.nmpa.gov.cn", "grls.minzdrav.gov.ru",
    "clinicaltrialsregister.eu", "www.clinicaltrialsregister.eu",
    "euclinicaltrials.eu", "euclinicaltrials.eu", "trialsearch.who.int",
})
_LOCKS = {}
_LOCKS_GUARD = threading.Lock()
_LAST_REQUEST = {}


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            f.write(canonical(value))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def safe_url(url):
    p = urllib.parse.urlsplit(url)
    pairs = [(k, "<redacted>" if k.lower() in {"api_key", "apikey", "key", "mailto", "email"} else v)
             for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)]
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(pairs), ""))


@dataclass
class Response:
    body: bytes
    headers: dict
    receipt: dict

    @property
    def text(self):
        match = re.search(r"charset=([A-Za-z0-9._-]+)", self.headers.get("content-type", ""))
        encoding = match.group(1) if match else "utf-8"
        try:
            return self.body.decode(encoding)
        except (UnicodeDecodeError, LookupError) as e:
            raise SourceError("Response is not valid declared text: " + str(e), category="invalid_response")

    def json(self):
        try:
            return json.loads(self.text)
        except (ValueError, TypeError) as e:
            raise SourceError("Response is not valid JSON: " + str(e), category="invalid_response")


class _PublicRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, check):
        super().__init__()
        self.check = check

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HttpTransport:
    def __init__(self, cache_dir, *, offline=False, timeout=30, retries=2,
                 max_bytes=32 * 1024 * 1024, allowed_hosts=None, opener=None,
                 sleeper=time.sleep, clock=time.monotonic, cancelled=None, deadline=None, max_requests=None, defer_rate_limited_hosts=False):
        self.root = Path(cache_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "responses").mkdir(exist_ok=True)
        (self.root / "blobs").mkdir(exist_ok=True)
        self.offline = offline
        self.timeout = timeout
        self.retries = retries
        self.max_bytes = max_bytes
        self.allowed_hosts = frozenset(allowed_hosts or PUBLIC_HOSTS)
        self.opener = opener or urllib.request.build_opener(_PublicRedirect(self._check_url)).open
        self.sleep = sleeper
        self.clock = clock
        self.receipts = []
        self._receipt_lock = threading.Lock()
        self.last_receipt = None
        self.cancelled = cancelled
        self.deadline = deadline
        self.max_requests = max_requests
        self.deferred_hosts = set()
        self.defer_rate_limited_hosts = defer_rate_limited_hosts
        self.network_attempts = 0
        if max_requests is not None and (type(max_requests) is not int or max_requests < 1):
            raise ValueError("max_requests must be a positive integer")

    def _check_control(self):
        if self.cancelled and self.cancelled():
            raise SourceError("Cancelled before the next network operation", category="cancelled")
        if self.deadline is not None and self.clock() >= self.deadline:
            raise SourceError("Retrieval deadline exhausted", category="time_budget")

    def _wait(self, seconds):
        remaining = max(0.0, seconds)
        while remaining:
            self._check_control()
            step = min(remaining, 0.1) if self.cancelled or self.deadline is not None else remaining
            self.sleep(step)
            remaining -= step
        self._check_control()

    def _check_url(self, url):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname not in self.allowed_hosts or parsed.username or parsed.password:
            raise SourceError("URL is outside the configured public HTTPS sources", category="access_policy")
        if parsed.port not in (None, 443):
            raise SourceError("Nonstandard public port rejected", category="access_policy")

    def _record(self, receipt):
        with self._receipt_lock:
            self.receipts.append(receipt)
            self.last_receipt = receipt
            with (self.root / "requests.jsonl").open("a", encoding="utf-8") as f:
                f.write(canonical(receipt) + "\n")

    def _cached(self, path, ttl, source):
        if not path.exists():
            return None
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
            if not self.offline and ttl is not None and time.time() - meta["stored_unix"] > ttl:
                return None
            body = (self.root / "blobs" / (meta["sha256"] + ".bin")).read_bytes()
            if hashlib.sha256(body).hexdigest() != meta["sha256"]:
                raise SourceError("Cached snapshot checksum mismatch", category="cache_corrupt")
            receipt = dict(meta["receipt"], source=source, cache_hit=True,
                           served_at=utcnow(), offline=self.offline, network_attempts=0)
            self._record(receipt)
            return Response(body, meta["headers"], receipt)
        except (OSError, KeyError, ValueError) as e:
            raise SourceError("Cached snapshot cannot be read: " + str(e), category="cache_corrupt")

    def get(self, url, params=None, *, source, min_interval=1.0, headers=None, ttl=86400):
        self._check_control()
        if params:
            query = urllib.parse.urlencode(params, doseq=True)
            url += ("&" if "?" in url else "?") + query
        self._check_url(url)
        key = digest([TRANSPORT_VERSION, url, headers or {}])
        path = self.root / "responses" / (key + ".json")
        cached = self._cached(path, ttl, source)
        if cached is not None:
            return cached
        if self.offline:
            raise SourceError("No frozen response for this request", category="offline_cache_miss")
        host = urllib.parse.urlsplit(url).hostname
        with _LOCKS_GUARD:
            lock = _LOCKS.setdefault(host, threading.Lock())
        request_headers = {"User-Agent": "PharmaRadar-PublicResearch/1.0 (bounded retrieval; no paid API)",
                           "Accept": "application/json, application/xml;q=0.9, text/html;q=0.8"}
        request_headers.update(headers or {})
        started = self.clock()
        for attempt in range(self.retries + 1):
            try:
                # The per-origin lock covers the response body and all concurrent sources.
                with lock:
                    if host in self.deferred_hosts:
                        raise SourceError("Rate-limited host deferred for this retrieval", category="rate_limited", status=429)
                    wait = max(0, _LAST_REQUEST.get(host, 0) + max(0, min_interval) - self.clock())
                    if wait:
                        self._wait(wait)
                    self._check_control()
                    if self.max_requests is not None and self.network_attempts >= self.max_requests:
                        raise SourceError("Network request budget exhausted", category="request_budget")
                    self.network_attempts += 1
                    _LAST_REQUEST[host] = self.clock()
                    req = urllib.request.Request(url, headers=request_headers)
                    timeout = self.timeout
                    if self.deadline is not None:
                        timeout = min(timeout, max(0.1, self.deadline - self.clock()))
                    with self.opener(req, timeout=timeout) as response:
                        code = getattr(response, "status", 200)
                        response_headers = {k.lower(): v for k, v in response.headers.items()}
                        body = response.read(self.max_bytes + 1)
                        if len(body) > self.max_bytes:
                            raise SourceError("Source response exceeds the configured byte budget", category="response_budget")
                sha = hashlib.sha256(body).hexdigest()
                blob = self.root / "blobs" / (sha + ".bin")
                if not blob.exists():
                    tmp = blob.with_suffix("." + uuid.uuid4().hex + ".tmp")
                    tmp.write_bytes(body)
                    os.replace(tmp, blob)
                # Retain version headers, never authorization or Set-Cookie values.
                keep = {k: v for k, v in response_headers.items()
                        if k in {"content-type", "last-modified", "etag", "date", "link", "retry-after"}
                        or k.startswith("x-ratelimit") or k.startswith("x-rate-limit")}
                receipt = dict(schema=TRANSPORT_VERSION, source=source, url=safe_url(url),
                               sha256=sha, fetched_at=utcnow(), status=code, bytes=len(body),
                               cache_hit=False, network_attempts=attempt + 1,
                               elapsed_s=round(self.clock() - started, 6), headers=keep)
                atomic_json(path, dict(sha256=sha, stored_unix=time.time(), headers=keep, receipt=receipt))
                self._record(receipt)
                return Response(body, keep, receipt)
            except urllib.error.HTTPError as e:
                status = e.code
                category = "access_denied" if status in {401, 403} else "not_found" if status == 404 else "rate_limited" if status == 429 else "http_error"
                retryable = status in {408, 425, 429, 500, 502, 503, 504}
                error = SourceError("Public source HTTP " + str(status), category=category, status=status, retryable=retryable)
                error.response_body = e.read(65536)
                error.response_headers = dict(e.headers or {})
                e.close()
                delay = min(2 ** attempt, 8)
                retry_after = e.headers.get("Retry-After") if e.headers else None
                if retry_after:
                    try:
                        delay = max(delay, float(retry_after))
                    except ValueError:
                        import email.utils
                        try:
                            delay = max(delay, email.utils.parsedate_to_datetime(retry_after).timestamp() - time.time())
                        except (TypeError, ValueError):
                            pass
                self._record(dict(source=source, url=safe_url(url), fetched_at=utcnow(),
                                  status=status, error=error.to_dict(), network_attempts=1,
                                  cache_hit=False, retry_after_s=max(delay, 0)))
                if status == 429 and self.defer_rate_limited_hosts:
                    self.deferred_hosts.add(host)
                    raise error
                if not retryable or attempt == self.retries or delay > 60:
                    raise error
                self._wait(max(delay, 0))
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                error = SourceError(type(e).__name__ + ": " + str(e), category="network_error", retryable=True)
                self._record(dict(source=source, url=safe_url(url), fetched_at=utcnow(), error=error.to_dict(),
                                  network_attempts=1, cache_hit=False))
                if attempt == self.retries:
                    raise error
                self._wait(min(2 ** attempt, 8))
        raise SourceError("Retry budget exhausted", category="retry_budget", retryable=True)

    def get_json(self, url, params=None, **kwargs):
        return self.get(url, params, **kwargs).json()

    def get_text(self, url, params=None, **kwargs):
        return self.get(url, params, **kwargs).text

    def get_bytes(self, url, params=None, **kwargs):
        return self.get(url, params, **kwargs).body

    def metrics(self):
        with self._receipt_lock:
            rows = list(self.receipts)
        # One failed receipt per failed attempt; the successful receipt reports its
        # cumulative attempt number, so count actual successful network calls once.
        return dict(requests=len(rows), network_calls=sum(not r.get("cache_hit") for r in rows),
                    cache_hits=sum(bool(r.get("cache_hit")) for r in rows),
                    failed_requests=sum("error" in r for r in rows),
                    downloaded_bytes=sum(r.get("bytes", 0) for r in rows if not r.get("cache_hit")))
