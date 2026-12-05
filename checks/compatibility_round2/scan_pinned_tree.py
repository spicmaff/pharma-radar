"""Read-only Python/JSON/merge-marker check against an immutable Git tree."""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--commit", required=True)
parser.add_argument("--out", type=Path, required=True)
args = parser.parse_args()
out = args.out.resolve()
if not out.is_relative_to(ROOT.parent.resolve()) or out.exists():
    raise SystemExit("Use a fresh output file inside this cycle")
os.environ["GIT_OPTIONAL_LOCKS"] = "0"
def git(*a):
    return subprocess.check_output(["git", "-C", str(ROOT), *a])
commit = git("rev-parse", args.commit + "^{commit}").decode().strip()
tree = git("rev-parse", commit + "^{tree}").decode().strip()
entries = []
for raw in git("ls-tree", "-r", "-z", commit).split(b"\0"):
    if not raw:
        continue
    info, name = raw.split(b"\t", 1)
    mode, kind, oid = info.split()
    path = name.decode()
    if kind == b"blob" and mode != b"120000" and Path(path).suffix in {
        ".py", ".json", ".js", ".mjs", ".html", ".css", ".toml", ".yml", ".yaml"
    }:
        entries.append((path, oid.decode()))
proc = subprocess.run(["git", "-C", str(ROOT), "cat-file", "--batch"],
    input="".join(oid + "\n" for _, oid in entries).encode(), capture_output=True, check=True)
data, offset = proc.stdout, 0
errors, source_hashes, counts = [], {}, {"files": 0, "python": 0, "json": 0}
for path, oid in entries:
    end = data.index(b"\n", offset)
    header = data[offset:end].split()
    if header[:2] != [oid.encode(), b"blob"]:
        raise RuntimeError("Unexpected Git object response")
    size = int(header[2])
    body = data[end + 1:end + 1 + size]
    offset = end + 2 + size
    source_hashes[path] = hashlib.sha256(body).hexdigest()
    counts["files"] += 1
    try:
        text = body.decode("utf-8-sig")
        markers = re.findall(r"(?m)^(<<<<<<<|=======|>>>>>>>)(?: |$)", text)
        if all(x in markers for x in ("<<<<<<<", "=======", ">>>>>>>")):
            errors.append({"file": path, "kind": "merge_markers"})
        if path.endswith(".py"):
            counts["python"] += 1
            ast.parse(text, filename=path)
        elif path.endswith(".json"):
            counts["json"] += 1
            json.loads(text)
    except (UnicodeError, SyntaxError, ValueError) as exc:
        errors.append({"file": path, "kind": type(exc).__name__, "detail": str(exc)[:500]})
receipt = {"schema": "pinned-source-static-scan/1", "commit": commit, "tree": tree,
    "counts": counts, "errors": errors, "passed": not errors,
    "source_sha256": source_hashes,
    "limits": ["Syntax and marker checks do not prove behavioral compatibility.",
               "JavaScript/HTML/CSS are checked for conflict markers, not runtime behavior.",
               "Only immutable Git blobs are read; no foreign worktree/index is modified."]}
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
print(json.dumps({k:v for k,v in receipt.items() if k != "source_sha256"},
                 ensure_ascii=False, indent=2))
raise SystemExit(0 if receipt["passed"] else 1)
