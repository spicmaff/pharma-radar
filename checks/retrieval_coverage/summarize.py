"""Summarize captured paired retrieval and rerank its fixed corpus offline.

Counts are query-level PMID instances, not distinct worldwide trials. This is
an openly labelled development sentinel set with incomplete relevance labels.
"""
import argparse
import csv
import importlib.util
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
spec = importlib.util.spec_from_file_location("benchmark", HERE / "benchmark.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def read(path):
    return json.loads(Path(path).read_text())


def native(case):
    pages = [p for p in case["source_pages"] if p["provider"] == "PubMed"
             and p["stage"] == "product_condition" and "error" not in p]
    if not pages:
        raise ValueError("Missing successful native PubMed page")
    primary_query = pages[0]["query"]
    secondary = [p for p in pages if p["query"] != primary_query]
    pages = [p for p in pages if p["query"] == primary_query]
    totals = {p["total_hits"] for p in pages}
    if len(totals) != 1:
        raise ValueError("Native primary denominator drift must be reported separately")
    source_ids = {str(r["pmid"]) for p in pages for r in p["rows"] if r.get("pmid")}
    secondary_ids = {str(r["pmid"]) for p in secondary for r in p["rows"] if r.get("pmid")}
    if secondary_ids - source_ids:
        raise ValueError("Secondary native queries added records; evaluate primary-only known-item metrics separately")
    requests = [r for r in case["http_requests"] if "esearch.fcgi" in r["url"]]
    boundaries = set()
    for request in requests:
        params = parse_qs(urlsplit(request["url"]).query)
        boundaries.add(tuple(params.get(k, [None])[0] for k in ("datetype", "mindate", "maxdate", "sort")))
    return {
        "query": primary_query, "provider_total": next(iter(totals)),
        "additional_narrower_queries": sorted({p["query"] for p in secondary}),
        "additional_query_records_outside_primary": len(secondary_ids - source_ids),
        "unique_source_ids": len(source_ids), "processed_records": sum(len(p["rows"]) for p in pages),
        "source_ids": source_ids, "pages": len(pages),
        "http_attempts": len(case["http_requests"]), "date_and_sort_boundaries": sorted(boundaries),
        "retrieval_known_items": case["metrics"], "displayed_known_items": case["display_metrics"],
        "legacy_counts": case["counts"], "elapsed_s": case["elapsed_s"],
    }


def channel_metrics(case, records, ranking):
    lookup = {r["retrieval_id"]: r for r in records}
    channels = ["bm25", "vocabulary_bm25", "character_similarity", "hybrid_rrf"]
    result = {}
    for channel in channels:
        ordered = sorted(ranking, key=(lambda r: r["rank"]) if channel == "hybrid_rrf"
                         else lambda r: (-r["channels"][channel]["score"], r["retrieval_id"]))
        positions = {}
        for publication in case["publications"]:
            label = str(publication.get("pmid") or publication.get("doi") or publication.get("pmcid"))
            target = bench.identifier_keys(publication)
            positions[label] = next((i for i, row in enumerate(ordered, 1)
                                     if target & bench.identifier_keys(lookup[row["retrieval_id"]])), None)
        found = [position for position in positions.values() if position is not None]
        result[channel] = {
            "known_publication_positions": positions,
            "known_publications_at_k": {str(k): sum(x <= k for x in found) for k in (10, 50, 100)},
            "denominator": len(positions),
            "reciprocal_rank_sum": sum(1 / position for position in found),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main", required=True)
    parser.add_argument("--v56", required=True)
    parser.add_argument("--current", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    base, prior, current = [Path(x).resolve() for x in (args.main, args.v56, args.current)]
    old_summary, stage_summary, new_summary = [read(p / "summary.json") for p in (base, prior, current)]
    source = Path(new_summary["source"])
    sys.path.insert(0, str(source))
    sys.dont_write_bytecode = True
    from retrieval_coverage.models import Query
    from retrieval_coverage.ranking import rank
    bench.install_guard(output, False)
    cases = {c["id"]: c for c in bench.controls(PROJECT / "fixtures" / "retrieval_controls.json")}
    paired, ranking_rows = [], []
    expected_boundary = ("pdat", "1900/01/01", old_summary["cutoff"].replace("-", "/"), "relevance")
    for entry in new_summary["cases"]:
        case_id = entry["case_id"]
        a, b = [native(read(p / (case_id + ".json"))) for p in (base, prior)]
        report = read(current / "runs" / case_id / "report.json")
        initial = read(current / "runs" / case_id / "initial-report.json")
        coverage = report["coverage"]
        if len(coverage) != 1 or coverage[0]["source"] != "pubmed":
            raise ValueError("Matched comparison requires exactly one PubMed lane")
        lane = coverage[0]
        assert a["query"] == b["query"] == entry["query"]["text"]
        assert entry["query"]["since"] == "1900-01-01"
        assert entry["query"]["until"] == old_summary["cutoff"] == stage_summary["cutoff"]
        assert a["date_and_sort_boundaries"] == b["date_and_sort_boundaries"] == [expected_boundary]
        assert a["provider_total"] == b["provider_total"] == lane["found"]
        new_ids = {str(v) for record in report["records"] for v in record.get("identifiers", {}).get("pmid", [])}
        aggregate_source = report["sources"][0]
        assert len(new_ids) == aggregate_source["unique_records"]
        cumulative_transport = {key: initial["transport"].get(key, 0) + report["transport"].get(key, 0)
                                for key in ("network_calls", "cache_hits", "failed_requests", "downloaded_bytes")}
        # The worker always performs the initial call and a separate resume call.
        for old in (a, b):
            old["remaining_query_hits"] = old["provider_total"] - old["unique_source_ids"]
            old["all_retrieved_ids_in_current_snapshot"] = old.pop("source_ids") <= new_ids
        paired.append({
            "case_id": case_id, "query": entry["query"]["text"], "natural_query": cases[case_id]["query"],
            "same_boolean_query": True, "same_dates_and_sort": True, "same_provider_total": True,
            "main": a, "v56": b,
            "current": {
                "provider_total": lane["found"], "unique_source_ids": len(new_ids),
                "unique_documents_after_dedup": report["counts"]["unique_records"],
                "processed_records": lane["processed"], "excluded": lane["excluded"],
                "remaining_query_hits": lane["remaining"], "complete": lane["complete"],
                "pages": lane["pages"], "retrieval_known_items": entry["metrics"],
                "elapsed_s": entry["elapsed_s"], "transport_all_invocations": cumulative_transport,
                "resume": entry["resume"], "offline_cache_replay": entry["offline_cache_replay"],
            },
        })
        # Use the natural query fixed in the fixture, without PMID/DOI sentinels
        # or Boolean field tags, for local ranking of the identical fixed corpus.
        natural_query = Query(cases[case_id]["query"])
        ranking = rank(report["records"], natural_query)
        ranking_rows.append({"case_id": case_id, "query": natural_query.to_dict(),
                             "fixed_documents": len(report["records"]),
                             "channels": channel_metrics(cases[case_id], report["records"], ranking)})
    aggregates = {}
    for name in ("main", "v56", "current"):
        aggregates[name] = {
            "sum_unique_source_ids_per_query": sum(r[name]["unique_source_ids"] for r in paired),
            "sum_provider_totals_per_query": sum(r[name]["provider_total"] for r in paired),
            "sum_remaining_query_hits": sum(r[name]["remaining_query_hits"] for r in paired),
            "known_publications_found": sum(r[name]["retrieval_known_items"]["found"] for r in paired),
            "known_publications_expected": sum(r[name]["retrieval_known_items"]["denominator"] for r in paired),
            "elapsed_s": round(sum(r[name]["elapsed_s"] for r in paired), 3),
        }
    channel_totals = {}
    for name in ranking_rows[0]["channels"]:
        rows = [r["channels"][name] for r in ranking_rows]
        denominator = sum(r["denominator"] for r in rows)
        channel_totals[name] = {
            "known_publications_at_k": {str(k): sum(r["known_publications_at_k"][str(k)] for r in rows)
                                        for k in (10, 50, 100)},
            "expected_publication_instances": denominator,
            "mean_reciprocal_position_of_known_publications": sum(r["reciprocal_rank_sum"] for r in rows) / denominator,
        }
    result = {
        "schema": "paired-retrieval-development-comparison/1", "checked_at": bench.now(),
        "inputs": {"main": str(base), "v56": str(prior), "current": str(current)},
        "source_manifests": {"main": old_summary["source_manifest_sha256"],
                             "v56": stage_summary["source_manifest_sha256"],
                             "current": new_summary["source_manifest_sha256"]},
        "controls_sha256": bench.sha((PROJECT / "fixtures" / "retrieval_controls.json").read_bytes()),
        "script_sha256": bench.sha(Path(__file__).read_bytes()),
        "aggregates": aggregates, "cases": paired,
        "ranking_fixed_corpus": {"aggregate": channel_totals, "cases": ranking_rows,
                                 "embeddings_or_neural_reranker_used": False},
        "interpretation": [
            "The eight PubMed Boolean queries, publication-date boundaries and relevance sort are identical.",
            "Pagination budgets differ deliberately: native main and unfinished v5.6 defaults versus up to 50 pages of 100.",
            "This tests achievable query coverage, not equal-cost algorithm efficiency or global database recall.",
            "Counts sum per-query records; overlapping queries do not represent independent worldwide trials.",
            "The sentinel set contains 9 publications selected during development; it is not blind or representative.",
            "All other retrieved documents remain unjudged; precision, MAP and clinical validity cannot be estimated.",
            "Ranking compares the same final corpus and fixture query; lexical RRF is not a validated dense semantic model.",
            "New document deduplication can merge genuine shared publication identifiers; source PMID counts are reported separately.",
        ],
    }
    bench.write_json(output / "comparison.json", result)
    with (output / "paired-counts.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["case", "query_total", "main_pmids", "v56_pmids", "new_pmids", "new_documents",
                         "main_known", "v56_known", "new_known", "expected_known", "remaining", "complete"])
        for row in paired:
            writer.writerow([row["case_id"], row["current"]["provider_total"],
                             row["main"]["unique_source_ids"], row["v56"]["unique_source_ids"],
                             row["current"]["unique_source_ids"], row["current"]["unique_documents_after_dedup"],
                             row["main"]["retrieval_known_items"]["found"], row["v56"]["retrieval_known_items"]["found"],
                             row["current"]["retrieval_known_items"]["found"],
                             row["current"]["retrieval_known_items"]["denominator"],
                             row["current"]["remaining_query_hits"], row["current"]["complete"]])
    print(json.dumps({"aggregates": aggregates, "ranking": channel_totals}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
