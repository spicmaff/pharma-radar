"""python -m retrieval_coverage: public search with explicit artifact directories."""
import argparse
import json
from pathlib import Path
from .models import Query, canonical
from .transport import HttpTransport, atomic_json
from .engine import Retriever
from .bridge import evidence_candidates


def adapters(transport):
    from .literature import ADAPTERS as literature
    from .registries import ClinicalTrialsGovAdapter, OpenFDAAdapter, EMAAdapter, PMDAAdapter
    from .national import NationalAccessAdapter, source_capabilities
    classes = dict(literature, ctgov=ClinicalTrialsGovAdapter, openfda=OpenFDAAdapter,
                   ema=EMAAdapter, pmda=PMDAAdapter)
    instances = {name: cls(transport) for name, cls in classes.items()}
    try:
        from .registries import FDACBERAdapter
        instances["fda_cber"] = FDACBERAdapter(transport)
    except ImportError:
        pass
    for row in source_capabilities():
        if not row.get("implemented"):
            instances[row["source"]] = NationalAccessAdapter(row["source"], transport)
    return instances


def main(argv=None):
    parser = argparse.ArgumentParser(description="Independent PHARMA RADAR public-source coverage")
    sub = parser.add_subparsers(dest="action", required=True)
    search = sub.add_parser("search")
    search.add_argument("query")
    search.add_argument("--sources", default="ctgov,pubmed,europe_pmc,crossref,openalex,ema,pmda,openfda,fda_cber,ctis,euctr,who_ictrp,jrct,umin,chictr,cde,nmpa,grls")
    search.add_argument("--output", required=True)
    search.add_argument("--cache", required=True)
    search.add_argument("--pages", type=int, default=3, help="Additional pages per stream on this invocation")
    search.add_argument("--page-size", type=int, default=100)
    search.add_argument("--seconds", type=float, default=300)
    search.add_argument("--since")
    search.add_argument("--until")
    search.add_argument("--date-field", default="updated")
    search.add_argument("--country", action="append", default=[])
    search.add_argument("--phase", action="append", default=[])
    search.add_argument("--identifier", action="append", default=[])
    search.add_argument("--alias", action="append", default=[])
    search.add_argument("--expand", action="store_true")
    search.add_argument("--followups", type=int, default=0)
    search.add_argument("--citation-seeds", type=int, default=0)
    search.add_argument("--fulltexts", type=int, default=0)
    search.add_argument("--date-partitions", type=int, default=0)
    search.add_argument("--offline", action="store_true")
    search.add_argument("--preprints", action="store_true", help="Europe PMC PPR stream only; other selected sources retain their corpus")
    inventory = sub.add_parser("inventory")
    inventory.add_argument("--output")
    inventory.add_argument("--report", action="append", default=[])
    importer = sub.add_parser("import-export")
    importer.add_argument("source")
    importer.add_argument("path")
    importer.add_argument("query")
    importer.add_argument("--origin-url", required=True)
    importer.add_argument("--captured-at", required=True)
    importer.add_argument("--mapping")
    importer.add_argument("--rights-authorized", action="store_true", help="Only if permission for this use has actually been obtained")
    importer.add_argument("--output", required=True)
    importer.add_argument("--pages", type=int, default=20)
    handoff = sub.add_parser("handoff")
    handoff.add_argument("report")
    handoff.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    if args.action == "inventory":
        from .access import inventory as access_inventory
        value = access_inventory([json.loads(Path(p).read_text()) for p in args.report])
        if args.output:
            atomic_json(args.output, value)
        print(json.dumps(value, ensure_ascii=False, indent=2))
        return 0
    if args.action == "import-export":
        from .national import OfficialExportAdapter
        mapping = json.loads(Path(args.mapping).read_text()) if args.mapping else None
        adapter = OfficialExportAdapter(args.source, args.path, origin_url=args.origin_url,
                                        captured_at=args.captured_at, rights_authorized=args.rights_authorized,
                                        field_map=mapping)
        report = Retriever({args.source: adapter}, args.output).run(Query(args.query), max_pages_per_lane=args.pages)
        print(json.dumps({key: report[key] for key in ("status", "counts", "sources")}, ensure_ascii=False, indent=2))
        return 0
    if args.action == "handoff":
        value = evidence_candidates(json.loads(Path(args.report).read_text()))
        atomic_json(args.output, value)
        print(canonical(dict(output=args.output, candidates=len(value["candidates"]), schema=value["schema"])))
        return 0
    transport = HttpTransport(args.cache, offline=args.offline)
    available = adapters(transport)
    names = [name.strip() for name in args.sources.split(",") if name.strip()]
    unknown = set(names) - set(available)
    if unknown:
        parser.error("Unknown sources: " + ", ".join(sorted(unknown)))
    options = dict(aliases=args.alias)
    if args.preprints:
        options["preprints_only"] = True
    query = Query(args.query, identifiers=args.identifier, countries=args.country, phases=args.phase,
                  since=args.since, until=args.until, date_field=args.date_field, page_size=args.page_size,
                  options=options)
    report = Retriever({name: available[name] for name in names}, args.output, transport=transport).run(
        query, max_pages_per_lane=args.pages, expand=args.expand, followup_limit=args.followups,
        citation_limit=args.citation_seeds, fulltext_limit=args.fulltexts,
        partition_limit=args.date_partitions, seconds=args.seconds)
    print(json.dumps({key: report[key] for key in ("schema", "status", "counts", "sources", "transport")}, ensure_ascii=False, indent=2))
    print("Report: " + str(Path(args.output).resolve() / "report.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
