#!/usr/bin/env python3
"""Explicit public model download for offline experiments; never used in inference.

Fetch a pinned official public snapshot without credentials, HF tokens or paid
providers. Only safetensors/config/tokenizer/license files are materialized.
Public SHA256 LFS hashes and git-blob hashes are checked before atomic rename.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import time
import urllib.parse
import urllib.request

APPROVED = {
    "cambridgeltl/SapBERT-from-PubMedBERT-fulltext": "apache-2.0",
    "BAAI/bge-m3": "mit",
    "intfloat/multilingual-e5-small": "mit",
}
FILES = {
    "README.md", "LICENSE", "LICENSE.txt", "config.json", "tokenizer.json",
    "tokenizer_config.json", "special_tokens_map.json", "vocab.txt",
    "sentencepiece.bpe.model", "spiece.model", "added_tokens.json",
    "model.safetensors", "model.safetensors.index.json",
}


def fetch_json(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.load(response)


def file_digest(path, algorithm="sha256", git_blob=False):
    digest = hashlib.new(algorithm)
    if git_blob:
        digest.update(("blob " + str(path.stat().st_size) + "\0").encode())
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prepare(repo, revision, output, max_bytes):
    if repo not in APPROVED:
        raise ValueError("Only the explicitly researched public model repositories are supported")
    if len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
        raise ValueError("An exact 40-character lowercase revision is required")
    metadata_url = "https://huggingface.co/api/models/" + repo + "/revision/" + revision + "?blobs=true"
    metadata = fetch_json(metadata_url)
    if metadata.get("sha") != revision or metadata.get("gated"):
        raise ValueError("Snapshot mismatch or gated model; no authentication is attempted")
    license_id = metadata.get("cardData", {}).get("license")
    if license_id != APPROVED[repo]:
        raise ValueError("Snapshot model license does not match the researched declaration")
    files = [f for f in metadata.get("siblings", [])
             if f["rfilename"] in FILES or
             (f["rfilename"].startswith("model-") and f["rfilename"].endswith(".safetensors")
              and "/" not in f["rfilename"])]
    if not any(f["rfilename"].endswith(".safetensors") for f in files):
        raise ValueError("No safetensors weights; pickle fallback is disabled")
    expected_bytes = sum(f.get("size", 0) for f in files)
    if expected_bytes > max_bytes:
        raise ValueError("Snapshot exceeds explicit download size budget")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "upstream_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    started = time.monotonic()
    manifest = {"repo": repo, "revision": revision, "license": license_id,
                "metadata_url": metadata_url, "authentication": "none",
                "expected_bytes": expected_bytes, "files": []}
    for entry in files:
        name = entry["rfilename"]
        path = output / name
        lfs = entry.get("lfs") or {}
        expected_sha256 = lfs.get("sha256") or lfs.get("oid")
        git_sha1 = entry.get("blobId") if not lfs else None
        if not expected_sha256 and not git_sha1:
            raise ValueError("Upstream verification hash missing: " + name)
        def verified(target):
            return (target.is_file() and (not entry.get("size") or target.stat().st_size == entry["size"])
                    and (not expected_sha256 or file_digest(target) == expected_sha256)
                    and (not git_sha1 or file_digest(target, "sha1", git_blob=True) == git_sha1))
        reused = verified(path)
        file_started = time.monotonic()
        if not reused:
            url = "https://huggingface.co/" + repo + "/resolve/" + revision + "/" + urllib.parse.quote(name)
            temporary = output / (name + ".partial")
            downloaded, last_report = 0, 0
            with urllib.request.urlopen(url, timeout=90) as response, temporary.open("wb") as stream:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    stream.write(chunk)
                    downloaded += len(chunk)
                    if downloaded > max_bytes:
                        raise ValueError("Response exceeds explicit download size budget")
                    if downloaded - last_report >= 32 * 1024 * 1024:
                        elapsed = max(.001, time.monotonic() - file_started)
                        print(json.dumps({"file": name, "bytes": downloaded,
                                          "mib_per_second": round(downloaded / 2**20 / elapsed, 2)}), flush=True)
                        last_report = downloaded
            if not verified(temporary):
                temporary.unlink()
                raise ValueError("Downloaded file hash or size mismatch: " + name)
            temporary.replace(path)
        row = {"file": name, "bytes": path.stat().st_size, "sha256": file_digest(path),
               "upstream_sha256": expected_sha256, "upstream_git_blob_sha1": git_sha1,
               "reused": reused, "elapsed_seconds": time.monotonic() - file_started}
        manifest["files"].append(row)
        print(json.dumps(row), flush=True)
        (output / "download_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    manifest["elapsed_seconds"] = time.monotonic() - started
    manifest["complete"] = True
    (output / "download_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, choices=sorted(APPROVED))
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--max-bytes", type=int, default=3 * 1024**3)
    args = parser.parse_args()
    result = prepare(args.repo, args.revision, args.output, args.max_bytes)
    print(json.dumps({"complete": result["complete"], "repo": result["repo"],
                      "revision": result["revision"], "elapsed_seconds": result["elapsed_seconds"]}), flush=True)


if __name__ == "__main__":
    main()
