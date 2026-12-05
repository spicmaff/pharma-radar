"""Implementation capabilities and measured query coverage are separate facts."""
from .national import source_capabilities
from .models import utcnow

LITERATURE = {
    "pubmed": ("native_search_api", "https://www.ncbi.nlm.nih.gov/books/NBK25499/",
               "ESearch/EFetch query coverage; 10000 window, explicit date partitioning above it"),
    "europe_pmc": ("native_search_api", "https://europepmc.org/RestfulWebService",
                   "Independent multi-corpus search including preprints, permitted OA XML and citation edges"),
    "crossref": ("native_search_api", "https://www.crossref.org/documentation/retrieve-metadata/rest-api/",
                "DOI metadata and bibliographic search; not an exhaustive clinical literature database"),
    "openalex": ("native_search_api", "https://docs.openalex.org/how-to-use-the-api",
                "Keyless bibliographic coverage; basic pagination window; paid filters disabled"),
}


def inventory(reports=()):
    rows = {r["source"]: r for r in source_capabilities()}
    for name, (mode, url, limits) in LITERATURE.items():
        rows[name] = dict(source=name, mode=mode, implemented=True, url=url, scope=limits,
                          limitations=limits, coverage_observed=False, found=None,
                          processed=0, excluded=0, remaining=None, verified_on="2026-12-04")
    for report in reports:
        for lane in report.get("coverage", []):
            name = lane["source"]
            row = rows.setdefault(name, dict(source=name, mode="unknown", implemented=None))
            row.setdefault("query_observations", []).append({
                key: lane.get(key) for key in ("id", "query", "stage", "status", "found", "processed",
                                              "unique_parsed", "excluded", "remaining", "pages", "warnings", "errors")
            })
            if lane.get("pages", 0):
                row["coverage_observed"] = True
    return dict(schema="retrieval-source-access/1", generated_at=utcnow(),
                sources=list(rows.values()),
                interpretation="Capability is not measured integration. Counts belong to each query observation; overlapping query totals must not be added.",
                world_recall=None)
