"""Dated reading inventory, separate from admitted clinical effect evidence.

Older safety letters, case reports and observational articles must remain
visible when a narrow trial extractor cannot calculate an effect. Presence in
this inventory never admits a causal claim, population incidence or prediction.
Only title/abstract/publication metadata are projected; later correction-link
text and modern indexing terms never become historical evidence.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import re
import xml.etree.ElementTree as ET
from biomedical_normalization.contract import digest

SCHEMA = "dated-publication-reading-inventory/1"


def build(snapshots, compiled, admitted=()):
    import publication_evidence_runtime as p
    allowed = {a["pmid"] for a in admitted}
    cutoff = (compiled.get("retrieval") or {}).get("end")
    rows, held, seen = [], [], set()
    for envelope in snapshots:
        body = p._load(envelope)
        try:
            tree = ET.fromstring(body)
        except ET.ParseError:
            held.append({"snapshot_sha256": envelope["sha256"], "reason": "source_xml_not_parseable"})
            continue
        for article in tree.findall("PubmedArticle"):
            citation = article.find("MedlineCitation")
            pmid = citation.findtext("PMID", "") if citation is not None else ""
            if pmid not in envelope.get("read_pmids", envelope["requested_pmids"]) or pmid in seen:
                continue
            seen.add(pmid)
            native = citation.find("Article")
            if native is None:
                continue
            dates = [v for n in [*native.findall("ArticleDate"), native.find("Journal/JournalIssue/PubDate")]
                     if (v := p._date_bounds(n))]
            if not dates or not cutoff or min(dates, key=lambda x:x[1])[1] > cutoff:
                held.append({"pmid": pmid, "reason": "date_unknown_or_after_cutoff"})
                continue
            lower, upper = min(dates, key=lambda x:x[1])
            title = p._text(native.find("ArticleTitle"))
            abstract = "\n".join(p._text(v) for v in native.findall("Abstract/AbstractText"))
            if not title or len(title)+len(abstract) > p.MAX_ABSTRACT:
                continue
            types = sorted({p._text(n) for n in native.findall("PublicationTypeList/PublicationType")})
            text = title+"\n"+abstract
            products = (compiled.get("retrieval") or {}).get("products") or []
            mentions = []
            for name in products:
                match = p._named_product(name, text)
                if match:
                    mentions.append({"requested_name": name, "quote": match.group(), "span": list(match.span()),
                                     "basis": "literal_name_or_controlled_alias; relevance_only"})
            limitations = ["Current capture of a dated publication; historical web edition is unverified.",
                           "Reading context is not an admitted clinical effect or company intention."]
            if not abstract:
                limitations.append("Abstract unavailable: title alone cannot support numerical estimates or a complete safety assessment.")
            if "Case Reports" in types:
                limitations.append("Selected case reports have no population denominator; incidence cannot be estimated.")
            if not p.PRIMARY_TYPES.intersection(types):
                limitations.append("Randomized primary trial status is not established by this record.")
            row = {"pmid": pmid, "url": "https://pubmed.ncbi.nlm.nih.gov/"+pmid+"/",
                   "title": title, "abstract": abstract, "text": text,
                   "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                   "publication_date_bounds": [lower, upper], "available_by": upper,
                   "publication_types": types, "captured_at": envelope["captured_at"],
                   "snapshot_sha256": envelope["sha256"], "historical_snapshot_verified": False,
                   "later_annotations_excluded": True, "requested_product_mentions": mentions,
                   "effect_admitted": pmid in allowed, "relevance_verified": False,
                   "role": "reading_context_only", "limitations": limitations}
            row["context_id"] = "publication-context:"+digest(row)
            rows.append(row)
    value = {"schema": SCHEMA, "interpretation_hash": compiled.get("interpretation_hash"),
             "cutoff": cutoff, "sources": rows, "held": held,
             "scientific_effects_admitted_by_inventory": 0, "company_predictions": 0,
             "methods_sha256": hashlib.sha256(__import__("pathlib").Path(__file__).read_bytes()).hexdigest()}
    value["hash"] = digest(value)
    return value


def attach(card, query_record):
    """Rebuild from original bytes; never trust a persisted context-ready flag."""
    evidence = query_record.get("publication_evidence") or {}
    compiled = query_record.get("semantic_query") or {}
    if not evidence or compiled.get("status") != "admitted":
        return card
    import publication_evidence_runtime as p
    parsed = p.extract_publications(evidence.get("snapshots") or [], compiled)
    out = deepcopy(card)
    inventory = build(evidence.get("snapshots") or [], compiled, parsed["accepted"])
    out["publication_reading_context"] = inventory
    return out
