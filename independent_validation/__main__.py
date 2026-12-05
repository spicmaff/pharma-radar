"""Run with python -m independent_validation; no package installation required."""
from __future__ import annotations

import argparse
import json

from .core import load_json, write_json, freeze, validate_bundle, public_pack, verify_freeze, ContractError
from .baselines import run_baseline
from .capture import prepare_manual, import_manual
from .evaluator import evaluate, compare_reports


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("validate"); p.add_argument("bundle")
    p = sub.add_parser("freeze"); p.add_argument("--bundle", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("verify"); p.add_argument("frozen")
    p = sub.add_parser("pack"); p.add_argument("--frozen", required=True); p.add_argument("--split", required=True, choices=["development", "control", "conformance"]); p.add_argument("--strict-snapshot", action="store_true"); p.add_argument("--out", required=True)
    p = sub.add_parser("baseline"); p.add_argument("--pack", required=True); p.add_argument("--method", choices=["bm25", "all_eligible", "phase_recency", "abstain"], default="bm25"); p.add_argument("--k", type=int, default=10); p.add_argument("--out", required=True)
    p = sub.add_parser("score"); p.add_argument("--frozen", required=True); p.add_argument("--split", required=True); p.add_argument("--submission", required=True); p.add_argument("--reviews"); p.add_argument("--pool"); p.add_argument("--out", required=True)
    p = sub.add_parser("compare"); p.add_argument("--a", required=True); p.add_argument("--b", required=True); p.add_argument("--domain", default="candidates"); p.add_argument("--metric", default="recall"); p.add_argument("--out", required=True)
    p = sub.add_parser("prepare-chatgpt"); p.add_argument("--pack", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("import-chatgpt"); p.add_argument("--pack", required=True); p.add_argument("--capture", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("pool-candidates"); p.add_argument("--pack", required=True); p.add_argument("--submissions", nargs="+", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("run-adapter"); p.add_argument("--pack", required=True); p.add_argument("--argv-json", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("forecast"); p.add_argument("--predictions", required=True); p.add_argument("--labels", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("stability"); p.add_argument("--reference", required=True); p.add_argument("--variants", required=True); p.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "validate": result = validate_bundle(load_json(args.bundle))
        elif args.command == "freeze": result = freeze(load_json(args.bundle), args.out)
        elif args.command == "verify": result = verify_freeze(args.frozen)
        elif args.command == "pack": result = public_pack(args.frozen, args.split, strict_snapshot=args.strict_snapshot)
        elif args.command == "baseline": result = run_baseline(load_json(args.pack), args.method, args.k)
        elif args.command == "score": result = evaluate(args.frozen, args.split, load_json(args.submission), load_json(args.reviews) if args.reviews else None, load_json(args.pool) if args.pool else None)
        elif args.command == "compare": result = compare_reports(load_json(args.a), load_json(args.b), args.domain, args.metric)
        elif args.command == "prepare-chatgpt": result = prepare_manual(load_json(args.pack), args.out)
        elif args.command == "import-chatgpt": result = import_manual(load_json(args.pack), load_json(args.capture))
        elif args.command == "pool-candidates":
            from .pool import blind_pool_candidates
            result = blind_pool_candidates(load_json(args.pack), [load_json(p) for p in args.submissions])
        elif args.command == "run-adapter":
            from .execute import run_adapter
            result = run_adapter(load_json(args.pack), load_json(args.argv_json), args.out)
        elif args.command == "forecast":
            from .stability import forecast_report
            result = forecast_report(load_json(args.predictions), load_json(args.labels))
        elif args.command == "stability":
            from .stability import evaluate_variants
            result = evaluate_variants(load_json(args.reference), load_json(args.variants))
        if hasattr(args, "out") and args.command not in {"freeze", "prepare-chatgpt", "run-adapter"}:
            write_json(args.out, result, exclusive=True)
            print(json.dumps({"status": "written", "path": args.out}, ensure_ascii=False))
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ContractError, ValueError, OSError, KeyError) as exc:
        parser.exit(2, f"validation error: {exc}\n")


if __name__ == "__main__":
    main()
