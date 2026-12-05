"""Explicit local backend-context configuration for a paused or blocked run.

Run with PYTHONPATH pointing at the recorded package revision. A different code
hash is still rejected by Orchestra. The selected GGUF must support the ceiling.
"""
import argparse
import json
from pathlib import Path
import sys

from pharma_orchestra import __main__ as cli
from pharma_orchestra.backends import NodeLlamaBackend
from pharma_orchestra.engine import Orchestra
from pharma_orchestra.tools import PublicNetwork


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run_id")
    p.add_argument("--data", required=True)
    p.add_argument("--runtime", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--context-limit", type=int, default=32768)
    p.add_argument("--steps", type=int, default=1000)
    p.add_argument("--public-network", action="store_true")
    args = p.parse_args()
    root = Path(args.out)
    root.mkdir(parents=True, exist_ok=True)
    config = {"run_id": args.run_id, "backend": "node", "context_limit": args.context_limit,
              "runtime": str(Path(args.runtime).resolve()), "data": str(Path(args.data).resolve()),
              "reason": "Explicit local context configuration on resume; budget and code gates retained"}
    (root / "backend-retry-config.json").write_text(json.dumps(config, indent=2) + "\n")
    backend = NodeLlamaBackend(args.runtime, str(Path(args.data).resolve().parent / "model.lock"),
                               context_limit=args.context_limit)
    engine = Orchestra(args.data, backend=backend, network=PublicNetwork(args.public_network))
    engine.resume(args.run_id)
    report = engine.advance(args.run_id, args.steps)
    engine.store.export(args.run_id, root)
    (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    (root / "REPORT_RU.md").write_text(cli.markdown(report))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if report["status"] == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
