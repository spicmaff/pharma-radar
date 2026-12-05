"""Reproduce the real public registry stress cases using explicit local directories.

Default is offline. --network permits only the package's public HTTPS sources.
No service, production database or source export is modified.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from retrieval_coverage.models import Query
from retrieval_coverage.engine import Retriever
from retrieval_coverage.registries import (ClinicalTrialsGovAdapter, EMAAdapter, PMDAAdapter,
                                          OpenFDAAdapter, FDACBERAdapter)
from retrieval_coverage.transport import HttpTransport, atomic_json

CASES = [
    ("china_early_car_t_lupus", ClinicalTrialsGovAdapter,
     Query('(lupus) AND ("CAR T" OR "CAR-T" OR "chimeric antigen receptor")',
           countries=["CN"], phases=["EARLY_PHASE1", "PHASE1"], page_size=20), 8),
    ("japan_ipsc", ClinicalTrialsGovAdapter,
     Query('"induced pluripotent" OR iPSC', countries=["JP"], page_size=20), 8),
    ("china_sentinel_exact", ClinicalTrialsGovAdapter, Query("NCT05030779", page_size=5), 2),
    ("ema_cell_gene", EMAAdapter, Query("cell OR gene", page_size=10), 40),
    ("pmda_regenerative", PMDAAdapter, Query("cell OR ciltacabtagene OR idecabtagene", page_size=10), 12),
    ("fda_cber_catalogue", FDACBERAdapter, Query("", page_size=20, options={"allow_empty": True}), 10),
    ("fda_olaparib", OpenFDAAdapter, Query("olaparib", page_size=10), 3),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--network", action="store_true")
    parser.add_argument("--cases")
    args = parser.parse_args()
    output = Path(args.output).resolve()
    selected = set(args.cases.split(",")) if args.cases else {c[0] for c in CASES}
    unknown = selected - {c[0] for c in CASES}
    if unknown:
        parser.error("Unknown cases: " + ",".join(sorted(unknown)))
    transport = HttpTransport(args.cache, offline=not args.network, retries=1, timeout=30)
    summary = dict(schema="registry-coverage-benchmark/1", offline=not args.network, cases=[])
    for key, cls, query, budget in CASES:
        if key not in selected:
            continue
        report = Retriever({cls.name: cls(transport)}, output / key, transport=transport).run(
            query, max_pages_per_lane=budget, seconds=300)
        rows = report["records"]
        source = report["sources"][0]
        record_hash = hashlib.sha256(json.dumps(
            sorted((r["source_id"], r["source_version"]) for r in rows),
            ensure_ascii=False).encode()).hexdigest()
        result = dict(case=key, source=cls.name, status=report["status"], counts=report["counts"],
                      source_coverage=source, streams=report["coverage"],
                      record_identity_sha256=record_hash,
                      report=str(output / key / "report.json"))
        summary["cases"].append(result)
        print(json.dumps({k: result[k] for k in ("case", "status", "counts")}), flush=True)
    summary["transport"] = transport.metrics()
    atomic_json(output / "summary.json", summary)


if __name__ == "__main__":
    main()
