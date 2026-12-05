"""Conservative document/trial identity; relations are never identity keys."""
from collections import defaultdict
import re
import unicodedata
from urllib.parse import unquote
from .models import Record, digest

_PATTERNS = {
    "nct": re.compile(r"\bNCT\d{8}\b", re.I),
    "jrct": re.compile(r"\bjRCT[a-z]?\d{8,12}\b", re.I),
    "umin": re.compile(r"\bUMIN\d{9}\b", re.I),
    "chictr": re.compile(r"\bChiCTR(?:[-A-Za-z]*)\d{6,14}\b", re.I),
    "euct": re.compile(r"\b\d{4}-\d{6}-\d{2}-\d{2}\b"),
    "eudract": re.compile(r"\b\d{4}-\d{6}-\d{2}(?!-\d{2})\b"),
    "pmcid": re.compile(r"\bPMC\d+\b", re.I),
    "doi": re.compile(r"\b10\.\d{4,9}/[^\s<>\"]+", re.I),
}
TRIAL_NAMESPACES = {"nct", "jrct", "umin", "chictr", "euct", "eudract", "isrctn", "drks", "actrn", "irct", "ctri", "kct", "rbr", "tctr", "pactr", "slctr", "cde"}
PUBLICATION_NAMESPACES = {"doi", "pmid", "pmcid", "openalex", "arxiv"}


def normalize(namespace, value):
    namespace = namespace.lower()
    text = unicodedata.normalize("NFKC", str(value)).strip()
    if namespace == "doi":
        text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:)", "", text, flags=re.I)
        return unquote(text).strip().rstrip(".,;").lower()
    if namespace == "pmid":
        return re.sub(r"^(?:PMID\s*:|https?://pubmed\.ncbi\.nlm\.nih\.gov/)", "", text, flags=re.I).strip().strip("/")
    if namespace == "openalex":
        return text.rstrip("/").rsplit("/", 1)[-1].upper()
    return text.upper()


def extract_identifiers(text):
    result = {}
    for namespace, pattern in _PATTERNS.items():
        values = sorted({normalize(namespace, m.group()) for m in pattern.finditer(text or "")})
        if values:
            result[namespace] = values
    for value in re.findall(r"\bPMID\s*[:=]?\s*(\d{1,10})\b", text or "", re.I):
        result.setdefault("pmid", []).append(value)
    return result


def normalized_identifiers(record):
    data = record.to_dict() if isinstance(record, Record) else record
    result = {}
    for namespace, values in data.get("identifiers", {}).items():
        if isinstance(values, str):
            values = [values]
        namespace = {"ctis": "euct", "euctr": "eudract", "rebec": "rbr", "anzctr": "actrn"}.get(namespace.lower(), namespace.lower())
        result.setdefault(namespace, [])
        result[namespace] = sorted(set(result[namespace]) | {normalize(namespace, v) for v in values if str(v).strip()})
    return result


def identity_keys(record):
    data = record.to_dict() if isinstance(record, Record) else record
    kind = data["kind"]
    namespaces = TRIAL_NAMESPACES if kind == "trial" else PUBLICATION_NAMESPACES if kind in {"publication", "preprint", "fulltext"} else set()
    # Full text is a representation of a publication; preprint DOI stays distinct
    # from published DOI unless the provider explicitly declares the same identifier.
    group = "publication" if kind in {"publication", "preprint", "fulltext"} else kind
    keys = {(group, namespace, value) for namespace, values in normalized_identifiers(data).items()
            if namespace in namespaces for value in values}
    keys.add((group, "source:" + data["source"], str(data["source_id"])))
    return keys


def _canonical_key(keys):
    # Prefer identifiers stable across sources. A newly discovered stronger key may
    # supersede this key; identity_aliases and source-qualified parent links survive.
    priority = {name: index for index, name in enumerate(
        ["pmid", "doi", "pmcid", "openalex", "arxiv", "nct", "jrct", "umin",
         "chictr", "euct", "eudract", "isrctn", "drks", "actrn", "irct", "ctri", "kct", "rbr"])}
    return min(keys, key=lambda x: (priority.get(x[1], 999), x))


def _explicit_true(value):
    return value is True or (isinstance(value, str) and value.casefold() in {"true", "yes", "y", "1"})


def _merge_metadata(variants, best):
    metadata = dict(best.get("metadata", {}))
    # A shorter abstract must not hide a later retraction/withdrawal notice.
    aliases = {"retracted": ("retracted", "is_retracted"),
               "pulled": ("pulled", "is_pulled"),
               "withdrawn": ("withdrawn", "is_withdrawn"),
               "expression_of_concern": ("expression_of_concern", "has_expression_of_concern")}
    notices = {}
    for flag, fields in aliases.items():
        observations = [dict(source=row["source"], source_id=row["source_id"], field=field,
                             value=row.get("metadata", {})[field], dates=row.get("dates", {}))
                        for row in variants for field in fields if field in row.get("metadata", {})]
        if observations:
            value = any(_explicit_true(obs["value"]) for obs in observations)
            notices[flag] = dict(value=value, observations=observations)
            for field in fields:
                metadata[field] = value
    if notices:
        metadata["negative_notice_observations"] = notices
    ignored = {"snapshot", "bibliographic_snapshot", "raw_sha256", "source_data_version",
               "import_sha256", "import_origin_url", "fulltext_sha256", "fulltext_body",
               "sections", "abstract_sections", "export_fields", "source_document_url"}
    keys = set().union(*(row.get("metadata", {}).keys() for row in variants))
    conflicts = []
    for field in sorted(keys - ignored):
        observations = [dict(source=row["source"], source_id=row["source_id"],
                             value=row["metadata"][field], dates=row.get("dates", {}))
                        for row in variants if field in row.get("metadata", {})]
        if len({digest(obs["value"]) for obs in observations}) > 1:
            conflicts.append(dict(field=field, observations=observations,
                                  interpretation="Source observations differ; no truth adjudication"))
    return metadata, conflicts


def deduplicate(records):
    rows = [r.to_dict() if isinstance(r, Record) else r for r in records]
    parent = list(range(len(rows)))
    seen = {}
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, row in enumerate(rows):
        for key in identity_keys(row):
            if key in seen:
                a, b = root(i), root(seen[key])
                if a != b:
                    parent[max(a, b)] = min(a, b)
            else:
                seen[key] = i
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        groups[root(i)].append(row)
    merged = []
    for group in groups.values():
        versions = {digest({k: v for k, v in row.items() if k != "retrieved_at"}): row for row in group}
        variants = list(versions.values())
        best = max(variants, key=lambda r: (len(r.get("abstract", "")), len(r.get("title", "")), r["source"]))
        out = dict(best)
        ids = defaultdict(set)
        for row in variants:
            for ns, vals in normalized_identifiers(row).items():
                ids[ns].update(vals)
        out["identifiers"] = {ns: sorted(vals) for ns, vals in sorted(ids.items())}
        keys = sorted(set().union(*(identity_keys(row) for row in variants)))
        canonical = _canonical_key(keys)
        out["retrieval_id"] = digest(canonical)[:24]
        out["identity_key"] = ":".join(canonical)
        out["identity_aliases"] = sorted({namespace + ":" + value for _, namespace, value in keys})
        out["metadata"], out["metadata_conflicts"] = _merge_metadata(variants, best)
        out["identifier_conflicts"] = [dict(namespace=ns, values=sorted(vals))
            for ns, vals in ids.items() if ns in {"pmid", "doi", "pmcid", "openalex"} and len(vals) > 1]
        out["date_observations"] = [dict(field=field, value=value, source=row["source"],
            source_id=row["source_id"], retrieved_at=row.get("retrieved_at"),
            source_version=row.get("source_version"))
            for row in variants for field, value in row.get("dates", {}).items()]
        out["sources"] = sorted({r["source"] for r in variants})
        out["countries"] = sorted({v for r in variants for v in r.get("countries", [])})
        out["phases"] = sorted({v for r in variants for v in r.get("phases", [])})
        links = {digest(v): v for r in variants for v in r.get("links", [])}
        out["links"] = list(links.values())
        out["provenance"] = [dict(source=r["source"], source_id=r["source_id"], url=r["url"],
                                 retrieved_at=r.get("retrieved_at"), source_version=r.get("source_version"),
                                 dates=r.get("dates", {}), countries=r.get("countries", []),
                                 phases=r.get("phases", []), record_sha256=h,
                                 metadata=r.get("metadata", {})) for h, r in versions.items()]
        out["retrieval_status"] = "candidate_for_screening"
        merged.append(out)
    merged.sort(key=lambda r: r["retrieval_id"])
    return merged
