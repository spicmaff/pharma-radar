"""Immutable, bounded original public CT.gov response snapshots.

This is a local byte store, not a network client or historical archive service.
A current response with an old registry version remains a current capture.
Only the caller-configured RADAR_DATA root is used; references contain fixed,
relative content-addressed paths and never request an arbitrary file or URL.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import uuid

SCHEMA = "ctgov-source-snapshot/1"
LOADED_SCHEMA = "ctgov-source-snapshot-loaded/1"
MAX_BYTES = 8 * 1024 * 1024
PREFIX = "source-index/clinical-registry"
NCT_RE = re.compile(r"NCT[0-9]{8}")
SHA_RE = re.compile(r"[0-9a-f]{64}")
FIELDS = {
    "schema", "relative_path", "sha256", "byte_length", "source_url", "nct",
    "registry_version", "requested_as_of", "captured_at", "capture_kind",
    "historical_snapshot", "hash_basis",
}


def data_root_key(data_root=None):
    """Trusted configuration only; include this value in any fetch LRU key."""
    if data_root is None:
        import store
        data_root = store.DATA
    root = Path(data_root)
    if not root.is_absolute() or ".." in root.parts:
        raise ValueError("Snapshot DATA root must be an absolute configured path")
    return str(root)


def _day(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError(label + " must be an ISO calendar date")
    return date.fromisoformat(value)


def _nct(value):
    if not isinstance(value, str) or not NCT_RE.fullmatch(value):
        raise ValueError("Snapshot requires an exact NCT identifier")
    return value


def _url(nct):
    return "https://clinicaltrials.gov/api/v2/studies/" + _nct(nct)


def _record(raw, *, nct, registry_version, as_of):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("Snapshot bytes exceed the declared size bound")
    try:
        record = json.loads(raw)
        protocol = record["protocolSection"]
        actual_nct = protocol["identificationModule"]["nctId"]
        actual_version = protocol["statusModule"]["lastUpdatePostDateStruct"]["date"]
    except (ValueError, KeyError, TypeError, UnicodeError) as exc:
        raise ValueError("Snapshot is not a complete CT.gov protocol response") from exc
    if actual_nct != _nct(nct):
        raise ValueError("Snapshot NCT does not match the bound identifier")
    if actual_version != registry_version:
        raise ValueError("Snapshot registry version mismatch")
    if _day(registry_version, "registry_version") > _day(as_of, "requested_as_of"):
        raise ValueError("Registry version is after the requested cutoff")
    return record


@contextmanager
def _directory(data_root, *, create):
    # Open every directory component with O_NOFOLLOW. All subsequent operations
    # are relative to the final directory fd, so symlink races cannot redirect
    # a content-addressed reference to another pathname.
    root = Path(data_root_key(data_root))
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open("/", flags)
    try:
        for component in (*root.parts[1:], *PREFIX.split("/")):
            if create:
                try:
                    os.mkdir(component, 0o700, dir_fd=descriptor)
                except FileExistsError:
                    pass
            next_descriptor = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        yield descriptor
    finally:
        os.close(descriptor)


def _read_file(directory, name, byte_length, expected_sha):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    descriptor = os.open(name, flags, dir_fd=directory)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size != byte_length or not 0 < info.st_size <= MAX_BYTES:
            raise ValueError("Stored snapshot type or size mismatch")
        chunks = []
        total = 0
        while total <= MAX_BYTES:
            chunk = os.read(descriptor, min(65536, MAX_BYTES + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        raw = b"".join(chunks)
        if len(raw) != byte_length or hashlib.sha256(raw).hexdigest() != expected_sha:
            raise ValueError("Stored snapshot byte hash mismatch")
        return raw
    finally:
        os.close(descriptor)


def _reference(reference, expected_nct=None, as_of=None):
    if not isinstance(reference, dict) or set(reference) != FIELDS:
        raise ValueError("Invalid typed CT.gov snapshot reference")
    if reference["schema"] != SCHEMA or reference["capture_kind"] != "current_http_response":
        raise ValueError("Unsupported snapshot schema or capture kind")
    if reference["historical_snapshot"] is not False or reference["hash_basis"] != "original_http_response_bytes":
        raise ValueError("A current response cannot be declared historical")
    sha = reference["sha256"]
    if not isinstance(sha, str) or not SHA_RE.fullmatch(sha):
        raise ValueError("Invalid snapshot byte hash")
    if reference["relative_path"] != PREFIX + "/" + sha + ".json":
        raise ValueError("Snapshot path is outside the fixed content-addressed namespace")
    size = reference["byte_length"]
    if type(size) is not int or not 0 < size <= MAX_BYTES:
        raise ValueError("Invalid snapshot byte length")
    nct = _nct(reference["nct"])
    if expected_nct is not None and nct != _nct(expected_nct):
        raise ValueError("Snapshot reference belongs to a different requested NCT")
    if reference["source_url"] != _url(nct):
        raise ValueError("Snapshot source URL is not the fixed public CT.gov endpoint")
    _day(reference["registry_version"], "registry_version")
    _day(reference["requested_as_of"], "requested_as_of")
    if as_of is not None and _day(as_of, "as_of") != _day(reference["requested_as_of"], "requested_as_of"):
        raise ValueError("Snapshot cutoff binding mismatch")
    captured = reference["captured_at"]
    try:
        stamp = datetime.fromisoformat(captured)
    except (TypeError, ValueError) as exc:
        raise ValueError("Snapshot capture time must be timezone-aware ISO format") from exc
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Snapshot capture time requires an explicit timezone")
    return sha, size, nct


def save_ctgov_snapshot(body, *, nct, registry_version, as_of, source_url=None, data_root=None):
    """Save exact successful HTTP bytes, atomically, without overwriting a hash.

    Capture time records this read. Registry date and requested cutoff are
    distinct metadata. No source headers, operator credentials, future fetches
    or historical reconstruction are performed.
    """
    if not isinstance(body, (bytes, bytearray)):
        raise ValueError("Snapshot body must be original bytes")
    raw = bytes(body)
    _record(raw, nct=nct, registry_version=registry_version, as_of=as_of)
    if source_url is not None and source_url != _url(nct):
        raise ValueError("Only the fixed public CT.gov source URL is accepted")
    sha = hashlib.sha256(raw).hexdigest()
    filename = sha + ".json"
    reference = {
        "schema": SCHEMA, "relative_path": PREFIX + "/" + filename,
        "sha256": sha, "byte_length": len(raw), "source_url": _url(nct), "nct": nct,
        "registry_version": registry_version, "requested_as_of": as_of,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "capture_kind": "current_http_response", "historical_snapshot": False,
        "hash_basis": "original_http_response_bytes",
    }
    _reference(reference)
    try:
        with _directory(data_root, create=True) as directory:
            try:
                _read_file(directory, filename, len(raw), sha)
                return reference
            except FileNotFoundError:
                pass
            temporary = ".pending-" + uuid.uuid4().hex
            descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                                 0o600, dir_fd=directory)
            try:
                try:
                    view = memoryview(raw)
                    while view:
                        written = os.write(descriptor, view)
                        if written <= 0:
                            raise OSError("Snapshot write did not progress")
                        view = view[written:]
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
                try:
                    # Hard-link publication is atomic and refuses an existing
                    # destination; another writer can only publish identical bytes.
                    os.link(temporary, filename, src_dir_fd=directory,
                            dst_dir_fd=directory, follow_symlinks=False)
                    os.fsync(directory)
                except FileExistsError:
                    _read_file(directory, filename, len(raw), sha)
            finally:
                os.unlink(temporary, dir_fd=directory)
    except OSError as exc:
        raise ValueError("Snapshot could not be stored in its configured local namespace") from exc
    return reference


def load_ctgov_snapshot(reference, *, expected_nct=None, as_of=None, data_root=None):
    """Read only one typed local reference; no network or path fallback."""
    sha, size, nct = _reference(reference, expected_nct, as_of)
    try:
        with _directory(data_root, create=False) as directory:
            raw = _read_file(directory, sha + ".json", size, sha)
    except OSError as exc:
        raise ValueError("Snapshot is absent or not a safe regular local file") from exc
    record = _record(raw, nct=nct, registry_version=reference["registry_version"],
                     as_of=reference["requested_as_of"])
    return {
        "schema": LOADED_SCHEMA, "raw_bytes": raw, "record": record,
        "reference": deepcopy(reference),
        "verified": {"sha256": True, "byte_length": True, "nct": True,
                     "registry_version": True, "cutoff_binding": True,
                     "historical_availability_established": False},
    }
