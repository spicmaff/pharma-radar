"""Qualify a clean, committed v5.6 tree with private data and durable receipts."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import argparse
import json
import os
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def require(value, message):
    if not value:
        raise RuntimeError(message)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--candidate", required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--plan", type=Path, required=True)
    cli.add_argument("--python", type=Path, default=Path(sys.executable))
    args = cli.parse_args()
    require(bool(re.fullmatch("[0-9a-f]{40}", args.candidate)), "Use a complete commit SHA.")
    require(git("rev-parse", "HEAD") == args.candidate and not git("status", "--porcelain"),
            "The exact candidate must be clean and committed.")
    out = args.out.resolve()
    require(not out.is_relative_to(ROOT), "Receipts must be outside the source tree.")
    os.umask(0o077)
    out.mkdir(parents=True, exist_ok=False)
    for name in ("data", "factory", "tmp"):
        (out / name).mkdir()
    env = {k: v for k, v in os.environ.items()
           if k in ("PATH", "HOME", "LANG", "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES")}
    env.update(RADAR_DATA=str(out / "data"), RADAR_FACTORY=str(out / "factory"),
               RADAR_AUTO_RUN="0", RADAR_PLAN=str(args.plan.resolve()),
               RADAR_LOCAL_DIR=str(out / "no-model"), TMPDIR=str(out / "tmp"),
               PYTHONDONTWRITEBYTECODE="1")
    receipt = dict(schema=1, candidate=args.candidate, started=datetime.now(timezone.utc).isoformat(),
                   python=str(args.python), no_external_model=True, commands=[])
    commands = [
        ("discover", ["-B", "-m", "unittest", "discover", "-v"], None),
        ("pilot", ["-B", "-m", "unittest", "-v", "verify.PilotChecks"], 9),
        ("promotion_guards", ["-B", "-m", "unittest", "discover",
                             "-s", "cycle_results/audit_tools", "-p", "test_promotion_guard.py", "-v"], 4),
        ("qualification_guards", ["-B", "-m", "unittest", "discover",
                                 "-s", "cycle_results/audit_tools", "-p", "test_qualify_release.py", "-v"], None),
    ]
    for name, command, expected in commands:
        start = time.monotonic()
        path = out / (name + ".log")
        with path.open("xb") as stream:
            run = subprocess.run([str(args.python), *command], cwd=ROOT, env=env,
                                 stdout=stream, stderr=subprocess.STDOUT)
        raw = path.read_bytes()
        content = raw.decode(errors="replace")
        counts = re.findall(r"^Ran (\d+) tests? in [0-9.]+s", content, re.M)
        count = int(counts[-1]) if counts else None
        success = (run.returncode == 0 and bool(count) and
                   bool(re.search(r"^OK(?:\s*\(.*?\))?\s*$", content, re.M)) and
                   (expected is None or count == expected))
        row = dict(name=name, args=command, code=run.returncode, tests=count, success=success,
                   elapsed_seconds=round(time.monotonic()-start, 3), log_sha256=sha256(raw).hexdigest(),
                   skipped=len(re.findall(r"\.\.\. skipped ", content)))
        receipt["commands"].append(row)
        (out / "receipt.json").write_text(json.dumps(receipt, indent=2))
        print(json.dumps(row), flush=True)
    javascript = sorted(p for p in ROOT.joinpath("static").glob("*.js"))
    syntax = []
    for path in javascript:
        run = subprocess.run(["node", "--check", str(path)], cwd=ROOT, env=env, capture_output=True, text=True)
        syntax.append(dict(file=str(path.relative_to(ROOT)), code=run.returncode, error=run.stderr.strip()))
    (out / "javascript.json").write_text(json.dumps(syntax, indent=2))
    receipt["javascript"] = dict(files=len(syntax), passed=all(x["code"] == 0 for x in syntax))
    receipt["valid"] = (all(x["success"] for x in receipt["commands"]) and
                        receipt["javascript"]["passed"] and
                        git("rev-parse", "HEAD") == args.candidate and not git("status", "--porcelain"))
    receipt["completed"] = datetime.now(timezone.utc).isoformat()
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2))
    require(receipt["valid"], "Candidate qualification failed. Read the individual logs.")


if __name__ == "__main__":
    main()
