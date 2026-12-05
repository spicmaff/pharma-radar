"""Read-only scan for previous task exposure before sealing a new control set.

Absence of a text match is not proof of unseen model-training data. Registry IDs,
canonical names and dated aliases are checked against tracked project artifacts.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
from pathlib import Path

from .core import ContractError, digest, load_json, write_json


def terms_for(case):
    terms = [case["asset"]] + case.get("aliases", []) + case.get("expected_studies", [])
    return sorted({v.casefold().replace("PMID:", "") for v in terms if isinstance(v, str) and len(v) >= 4})


def scan_cases(cases: list[dict], texts: dict[str, str]) -> list[dict]:
    rows = []
    for case in cases:
        terms = terms_for(case)
        hits = []
        for path, text in texts.items():
            low = text.casefold()
            matched = [term for term in terms if term in low and re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", low)]
            if matched:
                hits.append({"path": path, "terms": matched})
        rows.append({"case_id": case["case_id"], "split": case["split"], "hits": hits,
                     "status": "previously_exposed" if hits else "not_found_in_scanned_artifacts"})
    return rows


def audit_repository(history: dict, repository: str | Path) -> dict:
    root = Path(repository).resolve()
    names = subprocess.check_output(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=root, text=True).splitlines()
    texts, hashes = {}, {}
    for name in sorted(set(names)):
        p = (root/name).resolve()
        if not p.is_relative_to(root) or name.startswith("independent_validation/"):
            continue
        if p.suffix not in {".py", ".json", ".jsonl", ".md", ".txt", ".csv", ".html", ".js"} or not p.is_file():
            continue
        if p.stat().st_size > 10 * 1024 * 1024:
            continue
        body = p.read_bytes()
        hashes[name] = hashlib.sha256(body).hexdigest()
        texts[name] = body.decode("utf-8", errors="replace")
    rows = scan_cases(history["cases"], texts)
    exposed_controls = [r["case_id"] for r in rows if r["split"] == "control" and r["hits"]]
    return {"repository_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
            "scanned_file_count": len(texts), "scanned_file_hashes_sha256": digest(hashes),
            "rows": rows, "exposed_controls": exposed_controls,
            "control_text_exposure_gate": not exposed_controls,
            "scope": "tracked and unignored text files <=10MB; excludes this evaluator",
            "limitations": ["No evidence about model training memory, private prior chats, ignored files or unseen future work."]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", required=True); parser.add_argument("--repo", required=True); parser.add_argument("--out", required=True)
    args = parser.parse_args()
    report = audit_repository(load_json(args.history), args.repo)
    write_json(args.out, report, exclusive=True)
    print({"control_text_exposure_gate": report["control_text_exposure_gate"], "exposed_controls": report["exposed_controls"], "scanned": report["scanned_file_count"]})
