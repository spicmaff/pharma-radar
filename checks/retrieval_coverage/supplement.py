"""Small real-data development ablation and national-ID publication recovery.

The matched budgets are <=4 successful/failed HTTP attempts and <=200 fetched
records for each PubMed ablation. Identifier linking is a separate experiment,
not discovery recall or evidence of integrating a national registry.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
spec = importlib.util.spec_from_file_location("benchmark", HERE / "benchmark.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--network", action="store_true")
    parser.add_argument("--cutoff", default="2026-12-04")
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    source = Path(args.source).resolve()
    sys.path.insert(0, str(source))
    sys.dont_write_bytecode = True
    from retrieval_coverage.models import Query, SourceError
    from retrieval_coverage.engine import Retriever
    from retrieval_coverage.transport import HttpTransport, PUBLIC_HOSTS
    from retrieval_coverage.literature import PubMedAdapter, EuropePMCAdapter

    os.environ["RADAR_DATA"] = str(output / "radar-data")
    bench.install_guard(output, args.network, PUBLIC_HOSTS)
    controls = {c["id"]: c for c in bench.controls(PROJECT / "fixtures" / "retrieval_controls.json")}

    class BudgetTransport(HttpTransport):
        def __init__(self, path, limit=4, **kwargs):
            super().__init__(path, retries=0, timeout=30, **kwargs)
            self.limit = limit
        def get(self, *args, **kwargs):
            if self.metrics()["network_calls"] >= self.limit:
                raise SourceError("Fixed experiment HTTP budget reached",
                                  category="experiment_budget")
            return super().get(*args, **kwargs)

    experiments = [
        dict(id="ipsc_primary", case="jp_ipsc_parkinson", text="iPSC Parkinson",
             identifiers=[], sources=["pubmed"], expand=False, pages=2, size=100,
             request_limit=4, source_record_limit=200, purpose="concept_ablation"),
        dict(id="ipsc_expanded", case="jp_ipsc_parkinson", text="iPSC Parkinson",
             identifiers=[], sources=["pubmed"], expand=True, pages=1, size=100,
             request_limit=4, source_record_limit=200, purpose="concept_ablation"),
        dict(id="umin_identifier", case="jp_ipsc_parkinson", text="",
             identifiers=["UMIN000033564"], sources=["pubmed", "europe_pmc"],
             expand=False, pages=2, size=25, request_limit=10, source_record_limit=100,
             purpose="known_identifier_to_publication_linking"),
        dict(id="chictr_identifier", case="cn_cipsc_islets", text="",
             identifiers=["ChiCTR2300072200"], sources=["pubmed", "europe_pmc"],
             expand=False, pages=2, size=25, request_limit=10, source_record_limit=100,
             purpose="known_identifier_to_publication_linking"),
    ]
    completed = []
    summaries = []
    for exp in experiments:
        directory = output / exp["id"]
        query = Query(exp["text"], identifiers=exp["identifiers"], since="1900-01-01",
                      until=args.cutoff, date_field="published", page_size=exp["size"])
        transport = BudgetTransport(directory / "http-cache", limit=exp["request_limit"],
                                    offline=not args.network)
        constructors = {"pubmed": PubMedAdapter, "europe_pmc": EuropePMCAdapter}
        adapters = {name: constructors[name](transport) for name in exp["sources"]}
        started = time.monotonic()
        report = Retriever(adapters, directory / "run", transport=transport).run(
            query, max_pages_per_lane=exp["pages"], expand=exp["expand"],
            followup_limit=0, citation_limit=0, fulltext_limit=0, seconds=180)
        processed = sum(lane["processed"] for lane in report["coverage"])
        metrics = bench.known_item_metrics(controls[exp["case"]], report["records"])
        summary = {
            "experiment": exp, "query": query.to_dict(), "status": report["status"],
            "elapsed_s": round(time.monotonic() - started, 3), "counts": report["counts"],
            "coverage": report["coverage"], "transport": report["transport"],
            "known_item_metrics": metrics,
            "source_records_processed": processed,
            "within_declared_record_budget": processed <= exp["source_record_limit"],
            "within_declared_http_budget": report["transport"]["network_calls"] <= exp["request_limit"],
            "ranking_ablation": bench.ranking_ablation(controls[exp["case"]], report),
            "report": str(directory / "run" / "report.json"),
        }
        summaries.append(summary)
        completed.append((exp, query, report))
        bench.write_json(directory / "metrics.json", summary)
        print(json.dumps({k: summary[k] for k in ("experiment", "status", "known_item_metrics", "transport")}),
              flush=True)
    if args.network:
        bench.install_guard(output, False, PUBLIC_HOSTS)
        for exp, query, reference in completed:
            directory = output / exp["id"]
            transport = BudgetTransport(directory / "http-cache", limit=exp["request_limit"], offline=True)
            adapters = {name: constructors[name](transport) for name in exp["sources"]}
            replay = Retriever(adapters, directory / "offline", transport=transport).run(
                query, max_pages_per_lane=exp["pages"], expand=exp["expand"],
                followup_limit=0, citation_limit=0, fulltext_limit=0, seconds=180)
            ids = lambda report: sorted(row["retrieval_id"] for row in report["records"])
            check = {
                "zero_network_calls": replay["transport"]["network_calls"] == 0,
                "same_record_ids": ids(replay) == ids(reference),
                "cache_hits": replay["transport"]["cache_hits"],
                "socket_connections_blocked": True,
            }
            next(s for s in summaries if s["experiment"]["id"] == exp["id"])["offline_replay"] = check
    result = {
        "schema": "retrieval-development-ablation/1", "checked_at": bench.now(),
        "source_snapshot": str(source),
        "source_manifest_sha256": bench.sha((source / "SOURCE_MANIFEST.json").read_bytes()),
        "script_sha256": bench.sha(Path(__file__).read_bytes()),
        "development_evaluation_not_blind": True, "experiments": summaries,
        "interpretation": [
            "The same maximum HTTP and record budgets are declared for the two iPSC concept variants.",
            "The experiment may fail to recover the sentinel; no success threshold was imposed after seeing results.",
            "Identifier recovery measures publication linking, not national registry search integration.",
            "Relevance of the other retrieved records has not been independently judged.",
        ],
    }
    bench.write_json(output / "summary.json", result)


if __name__ == "__main__":
    main()
