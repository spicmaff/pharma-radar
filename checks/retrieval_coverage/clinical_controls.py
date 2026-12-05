"""Check retained registry phase/status fields on public sentinel trials.

These are real development controls, not evidence of drug benefit or a random
sample of all trials. Network is opt-in and all responses are archived.
"""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from retrieval_coverage.models import Query
from retrieval_coverage.registries import ClinicalTrialsGovAdapter
from retrieval_coverage.transport import HttpTransport, atomic_json

CONTROLS = [
    dict(nct="NCT05030779", tag="China early cell therapy", expected_phase="EARLY_PHASE1", country="China"),
    dict(nct="NCT01739348", tag="terminated negative control", expected_status="TERMINATED"),
    dict(nct="NCT02906202", tag="rare beta-thalassemia gene-modified cell therapy", expected_phase="PHASE3"),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--network", action="store_true")
    args = parser.parse_args()
    transport = HttpTransport(args.cache, offline=not args.network, retries=1)
    adapter = ClinicalTrialsGovAdapter(transport)
    out = dict(schema="registry-sentinel-check/1", controls=[], inference="Registry field checks only")
    for item in CONTROLS:
        page = adapter.search(Query(item["nct"], page_size=5))
        found = [record for record in page.records if record.source_id == item["nct"]]
        check = dict(item, count=len(found), returned_total=page.total, passed=len(found) == 1)
        if found:
            record = found[0]
            check["record"] = record.to_dict()
            if "expected_phase" in item:
                check["phase_matches"] = item["expected_phase"] in record.phases
                check["passed"] &= check["phase_matches"]
            if "expected_status" in item:
                check["status_matches"] = record.metadata.get("status") == item["expected_status"]
                check["passed"] &= check["status_matches"]
            if "country" in item:
                check["country_matches"] = item["country"] in record.countries
                check["passed"] &= check["country_matches"]
        out["controls"].append(check)
    out["transport"] = transport.metrics()
    atomic_json(args.output, out)
    print(json.dumps({key: value for key, value in out.items() if key != "controls"}, indent=2))
    print(json.dumps([{k: v for k, v in row.items() if k != "record"} for row in out["controls"]], indent=2))
    return 0 if all(row["passed"] for row in out["controls"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
