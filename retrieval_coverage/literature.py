"""Independent public scholarly adapters; no network or data writes at import.

The adapters retrieve evidence candidates. Search hits, bibliographic references,
trial mentions and accessible full text are distinct objects; none establishes a
clinical effect. Native query text is preserved, and countries/phases never turn
author affiliations or free text into trial-site/phase facts.
"""
from collections import Counter
import datetime as dt
import hashlib
import html
import re
from urllib.parse import quote
from xml.etree import ElementTree as ET

from .models import Query, Record, Page, SourceError, utcnow, digest

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
CROSSREF = "https://api.crossref.org/works"
OPENALEX = "https://api.openalex.org/works"

_REGISTRY = {
    "nct": re.compile(r"(?<!\w)NCT\d{8}(?!\w)", re.I),
    "jrct": re.compile(r"(?<!\w)jRCT[a-z]?\d{9,12}(?!\w)", re.I),
    "umin": re.compile(r"(?<!\w)UMIN\d{9}(?!\w)", re.I),
    "chictr": re.compile(r"(?<!\w)ChiCTR(?:[-A-Z]{0,12})?\d{7,14}(?!\w)", re.I),
    "isrctn": re.compile(r"(?<!\w)ISRCTN\d{8}(?!\w)", re.I),
    "euct": re.compile(r"(?<!\d)\d{4}-\d{6}-\d{2}-\d{2}(?!\d)"),
    "eudract": re.compile(r"(?<!\d)\d{4}-\d{6}-\d{2}(?!-\d{2})(?!\d)"),
}
_DOI = re.compile(r"10\.\d{4,9}/\S+", re.I)


def _get_json(transport, *args, **kwargs):
    if callable(getattr(transport, "get", None)):
        response = transport.get(*args, **kwargs)
        return response.json(), response.receipt
    return transport.get_json(*args, **kwargs), {}


def _get_text(transport, *args, **kwargs):
    if callable(getattr(transport, "get", None)):
        response = transport.get(*args, **kwargs)
        return response.text, response.receipt
    return transport.get_text(*args, **kwargs), {}


def _stamp(record, receipt):
    if receipt:
        record.retrieved_at = receipt.get("fetched_at", record.retrieved_at)
        record.metadata["snapshot"] = {key: receipt[key] for key in
            ("url", "sha256", "fetched_at", "status") if key in receipt}
    return record


def _text(value):
    if value is None:
        return ""
    if isinstance(value, ET.Element):
        return " ".join("".join(value.itertext()).split())
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(value))).split())


def _doi(value):
    value = str(value or "").strip()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.I)
    value = re.sub(r"^doi:\s*", "", value, flags=re.I)
    return value.lower() if _DOI.fullmatch(value) else ""


def _registry(text):
    result = {}
    for namespace, pattern in _REGISTRY.items():
        values = sorted(set(pattern.findall(text or "")), key=str.casefold)
        if values:
            result[namespace] = [
                "jRCT" + x[4:5].lower() + x[5:] if namespace == "jrct" else
                "ChiCTR" + x[6:] if namespace == "chictr" else x.upper()
                for x in values
            ]
    return result


def _trial_links(registry, locator):
    return [dict(relation="mentions_trial", namespace=ns, identifier=x,
                 locator=locator, effect_verified=False)
            for ns, values in registry.items() for x in values]


def _id_add(ids, key, value):
    if value:
        ids.setdefault(key, [])
        if str(value) not in ids[key]:
            ids[key].append(str(value))


def _xml(payload):
    data = payload.encode() if isinstance(payload, str) else payload
    if b"<!ENTITY" in data.upper():
        raise SourceError("XML entity declarations are not permitted", "invalid_response")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise SourceError("Malformed source XML", "invalid_response") from exc


def _integer(value, name):
    try:
        n = int(value)
    except (ValueError, TypeError) as exc:
        raise SourceError("Invalid source " + name, "invalid_response") from exc
    if n < 0:
        raise SourceError("Negative source " + name, "invalid_response")
    return n


def _cursor(cursor, default):
    if cursor is None:
        return dict(default)
    if not isinstance(cursor, dict):
        raise SourceError("Cursor must be a saved adapter cursor", "invalid_cursor")
    return dict(cursor)


def _date_parts(parts):
    if not isinstance(parts, list) or not parts or not isinstance(parts[0], list):
        return None
    values = parts[0]
    if not values or not isinstance(values[0], int):
        return None
    if len(values) == 1:
        return str(values[0])
    try:
        year, month = values[:2]
        if not 1 <= month <= 12:
            return None
        if len(values) == 2:
            return f"{year:04d}-{month:02d}"
        return dt.date(year, month, values[2]).isoformat()
    except (ValueError, TypeError):
        return None


def _xml_date(node):
    if node is None:
        return None
    def part(key):
        return node.findtext(key) or node.findtext(key.lower())
    year, month, day = part("Year"), part("Month"), part("Day")
    if not year or not year.isdigit():
        # Keep a MedlineDate as source text rather than inventing a day.
        return node.findtext("MedlineDate")
    if month:
        names = {m.lower(): i for i, m in enumerate(
            ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
             "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
        month = int(month) if month.isdigit() else names.get(month[:3].lower())
    values = [int(year)]
    if month:
        values.append(month)
        if day and day.isdigit():
            values.append(int(day))
    return _date_parts([values])


def _literature_warnings(query):
    warnings = []
    if query.countries:
        warnings.append("countries_not_applied:publication_affiliation_is_not_trial_location")
    if query.phases:
        warnings.append("phases_not_applied:publication_metadata_has_no_structured_trial_phase")
    return warnings


def _term(query, source):
    chunks = []
    if query.text.strip():
        chunks.append("(" + query.text.strip() + ")")
    if query.identifiers:
        terms = []
        for raw in query.identifiers:
            identifier = raw.strip()
            safe = identifier.replace('"', " ")
            if source == "europe_pmc" and identifier.isdigit():
                terms.append(f"(EXT_ID:{identifier} AND SRC:MED)")
            elif source == "europe_pmc" and re.fullmatch(r"PMC\d+", identifier, re.I):
                terms.append(f"PMCID:{identifier.upper()}")
            elif source == "europe_pmc" and _doi(identifier):
                terms.append('DOI:"' + _doi(identifier) + '"')
            elif source == "pubmed" and identifier.isdigit():
                terms.append(identifier + "[uid]")
            elif source == "pubmed":
                terms.append('"' + safe + '"[All Fields]')
            else:
                terms.append('"' + safe + '"')
        chunks.append("(" + " OR ".join(terms) + ")")
    return " AND ".join(chunks)


def _parsed_page(raw, parser):
    records, reasons = [], Counter()
    for item in raw:
        try:
            if not isinstance(item, dict):
                raise ValueError("not_an_object")
            records.append(parser(item))
        except (ValueError, TypeError, KeyError) as exc:
            reasons["malformed_record"] += 1
    return records, dict(reasons)


def _epmc_record(item, version=""):
    ident, corpus = str(item.get("id") or ""), item.get("source")
    if not ident or not isinstance(corpus, str):
        raise ValueError("missing_source_identifier")
    ids = {"europe_pmc": [corpus + ":" + ident]}
    _id_add(ids, "pmid", item.get("pmid") or (ident if corpus == "MED" else None))
    _id_add(ids, "pmcid", item.get("pmcid") or (ident if corpus == "PMC" else None))
    _id_add(ids, "doi", _doi(item.get("doi")))
    title, abstract = _text(item.get("title")), _text(item.get("abstractText"))
    registry = _registry(title + " " + abstract)
    types = (item.get("pubTypeList") or {}).get("pubType") or []
    corrections = (item.get("commentCorrectionList") or {}).get("commentCorrection") or []
    retracted = str(item.get("isRetracted", "")).upper() in ("Y", "TRUE")
    retracted = retracted or any("retract" in str(x.get("type", x.get("refType", ""))).lower()
                               for x in corrections if isinstance(x, dict))
    links = _trial_links(registry, "title_or_abstract")
    for link in (item.get("fullTextUrlList") or {}).get("fullTextUrl") or []:
        if isinstance(link, dict) and link.get("url"):
            links.append(dict(relation="fulltext_location", url=link["url"],
                              access=link.get("availabilityCode"),
                              document_style=link.get("documentStyle"),
                              retrieved=False))
    versions = item.get("versionList") or {}
    dates = {key: item[field] for key, field in (
        ("published", "firstPublicationDate"), ("indexed", "firstIndexDate"),
        ("created", "dateOfCreation"), ("updated", "dateOfRevision"))
        if item.get(field)}
    return Record(
        source="europe_pmc", source_id=corpus + ":" + ident,
        kind="preprint" if corpus == "PPR" or "Preprint" in types else "publication",
        title=title, url="https://europepmc.org/article/" + quote(corpus) + "/" + quote(ident),
        identifiers=ids, abstract=abstract, dates=dates, links=links,
        metadata=dict(corpus=corpus, publication_types=types,
                      journal=((item.get("journalInfo") or {}).get("journal") or {}).get("title"),
                      language=item.get("language"), is_open_access=item.get("isOpenAccess") == "Y",
                      in_epmc=item.get("inEPMC") == "Y", has_references=item.get("hasReferences") == "Y",
                      registry_identifiers=registry, retracted=retracted,
                      comment_corrections=corrections, versions=versions,
                      version_number=item.get("versionNumber"),
                      peer_review_status="preprint" if corpus == "PPR" else "not_assessed"),
        retrieved_at=utcnow(), source_version=version)


class EuropePMCAdapter:
    name = "europe_pmc"
    version = "1.0"
    capabilities = ["search", "cursor_pagination", "preprints", "references",
                    "citations", "open_fulltext", "published_date", "updated_date"]

    def __init__(self, transport):
        self.transport = transport

    def search(self, query, cursor=None):
        state = _cursor(cursor, {"token": "*", "offset": 0})
        offset = _integer(state.get("offset", 0), "offset")
        token = state.get("token", "*")
        if not isinstance(token, str) or not token:
            raise SourceError("Invalid Europe PMC cursor", "invalid_cursor")
        term = _term(query, self.name)
        if query.options.get("preprints_only"):
            term += " AND SRC:PPR"
        if query.since or query.until:
            fields = {"published": "FIRST_PDATE", "updated": "UPDATE_DATE"}
            if query.date_field not in fields:
                raise SourceError("Europe PMC does not expose that trial date semantic",
                                  "unsupported_date_filter")
            term += " AND " + fields[query.date_field] + ":[" + (query.since or "1000-01-01")
            term += " TO " + (query.until or "3000-12-31") + "]"
        params = dict(query=term, format="json", resultType="core",
                      pageSize=query.page_size, cursorMark=token,
                      synonym="true" if query.options.get("synonyms", False) else "false")
        data, receipt = _get_json(self.transport, EPMC + "/search", params, source=self.name, min_interval=1.0)
        if not isinstance(data, dict) or data.get("errCode") or "resultList" not in data:
            raise SourceError("Europe PMC search response contains an error", "invalid_response")
        raw = data["resultList"].get("result", [])
        if not isinstance(raw, list):
            raise SourceError("Europe PMC result list is not an array", "invalid_response")
        total = _integer(data.get("hitCount"), "hitCount")
        version = str(data.get("version") or "")
        records, reasons = _parsed_page(raw, lambda x: _stamp(_epmc_record(x, version), receipt))
        warnings = _literature_warnings(query)
        advanced = offset + len(raw)
        exhausted = advanced >= total
        next_token = data.get("nextCursorMark")
        next_cursor = None
        if not exhausted:
            if raw and isinstance(next_token, str) and next_token and next_token != token:
                next_cursor = dict(token=next_token, offset=advanced)
            else:
                warnings.append("cursor_stalled:remaining_source_records_unread")
        return Page(records, total, next_cursor, exhausted, len(raw), sum(reasons.values()),
                    reasons, warnings, version)

    def references(self, record, page=1, page_size=100, direction="references"):
        if direction not in ("references", "citations") or not 1 <= page_size <= 1000 or page < 1:
            raise ValueError("Invalid citation pagination")
        epmc = (record.identifiers.get("europe_pmc") or [None])[0]
        if epmc:
            corpus, ident = epmc.split(":", 1)
        elif record.identifiers.get("pmid"):
            corpus, ident = "MED", record.identifiers["pmid"][0]
        else:
            raise SourceError("An EPMC identifier or PMID is needed", "unsupported_identifier")
        if not re.fullmatch(r"[A-Z]{2,6}", corpus) or not re.fullmatch(r"[A-Za-z0-9._-]+", ident):
            raise SourceError("Invalid citation source identifier", "invalid_identifier")
        data, receipt = _get_json(self.transport,
            EPMC + "/" + corpus + "/" + quote(ident, safe="") + "/" + direction,
            dict(format="json", page=page, pageSize=page_size), source=self.name, min_interval=1.0)
        singular = "reference" if direction == "references" else "citation"
        key = singular + "List"
        if not isinstance(data, dict) or data.get("errCode") or "hitCount" not in data:
            raise SourceError("Invalid Europe PMC citation response", "invalid_response")
        raw = (data.get(key) or {}).get(singular) or []
        if not isinstance(raw, list):
            raise SourceError("Citation list is not an array", "invalid_response")
        total = _integer(data["hitCount"], "hitCount")
        version = str(data.get("version") or "")
        records, reasons = [], Counter()
        for item in raw:
            if not isinstance(item, dict):
                reasons["malformed_reference"] += 1
                continue
            row = dict(item)
            if not row.get("source") or not row.get("id"):
                # Bibliographic references without a resolvable identifier are retained
                # as unresolved edges; they are not called integrated publications.
                key_id = hashlib.sha256(repr(sorted(row.items())).encode()).hexdigest()[:24]
                result = Record(self.name, "reference:" + key_id, "reference",
                                _text(row.get("title")), "",
                                metadata=dict(unresolved_reference=row), retrieved_at=utcnow(),
                                source_version=version)
            else:
                result = _epmc_record(row, version)
            result.links.append(dict(relation="cited_by" if direction == "references" else "cites",
                                     source=record.source, source_id=record.source_id,
                                     evidence_level="bibliographic_relation"))
            records.append(_stamp(result, receipt))
        exhausted = page * page_size >= total
        warnings = []
        next_cursor = None if exhausted else dict(page=page + 1, direction=direction)
        if not raw and not exhausted:
            next_cursor = None
            warnings.append("empty_citation_page:remaining_source_records_unread")
        return Page(records, total, next_cursor, exhausted, len(raw), sum(reasons.values()),
                    dict(reasons), warnings, version)

    def fulltext(self, record):
        if not record.metadata.get("is_open_access"):
            raise SourceError("Record is not declared open access by Europe PMC",
                              "fulltext_not_open_access")
        ids = record.identifiers
        identifier = (ids.get("pmcid") or [None])[0]
        if not identifier:
            epmc_id = (ids.get("europe_pmc") or [""])[0]
            if epmc_id.startswith("PPR:"):
                identifier = epmc_id.split(":", 1)[1]
        if not identifier or not re.fullmatch(r"(?:PMC|PPR)\d+", identifier):
            raise SourceError("Only OA PMC/PPR full text is supported", "unsupported_identifier")
        url = EPMC + "/" + identifier + "/fullTextXML"
        payload, receipt = _get_text(self.transport, url, source=self.name, min_interval=1.0)
        article = _xml(payload)
        if article.tag != "article" or article.find("body") is None:
            raise SourceError("Endpoint did not return an article body", "fulltext_unavailable")
        meta = article.find("front/article-meta")
        if meta is None:
            raise SourceError("Full text lacks article metadata", "invalid_response")
        actual = {node.get("pub-id-type"): _text(node) for node in meta.findall("article-id")}
        actual_pmc = actual.get("pmcid") or actual.get("pmc")
        if actual_pmc and actual_pmc.isdigit():
            actual_pmc = "PMC" + actual_pmc
        if identifier.startswith("PMC") and actual_pmc and actual_pmc != identifier:
            raise SourceError("Full text belongs to a different PMCID", "identifier_mismatch")
        body = article.find("body")
        body_text = _text(body)
        registry = _registry(body_text)
        sections = [dict(title=_text(sec.find("title")), text=_text(sec))
                    for sec in body.findall("sec")]
        links = _trial_links(registry, "fulltext_body")
        for ref in article.findall("./back/ref-list/ref"):
            for node in ref.findall(".//pub-id"):
                namespace = node.get("pub-id-type")
                ident = _doi(_text(node)) if namespace == "doi" else _text(node)
                if namespace in ("doi", "pmid") and ident:
                    links.append(dict(relation="references", namespace=namespace,
                                      identifier=ident, locator=ref.get("id")))
        metadata = dict(record.metadata, fulltext_body=body_text, sections=sections,
                        fulltext_retrieved=True, extraction_scope="JATS article body; bibliography as links",
                        no_claim_validation=True, bibliographic_snapshot=record.metadata.get("snapshot"),
                        fulltext_sha256=hashlib.sha256(payload.encode()).hexdigest(),
                        registry_identifiers=registry,
                        license_text=_text(meta.find("permissions")),
                        source_document_url=url,
                        fulltext_version=actual.get("pmcid-ver") or actual.get("manuscript"))
        return _stamp(Record(source=self.name, source_id=record.source_id, kind=record.kind,
                      title=record.title, url=record.url, identifiers=dict(ids),
                      abstract=record.abstract, dates=dict(record.dates),
                      links=list(record.links) + links, metadata=metadata,
                      retrieved_at=utcnow(), source_version=record.source_version), receipt)


def _pubmed_record(article, source_version="PubMed XML"):
    book = article.tag == "PubmedBookArticle"
    citation = article.find("BookDocument" if book else "MedlineCitation")
    if citation is None:
        raise ValueError("missing_citation")
    pmid = citation.findtext("PMID")
    if not pmid or not pmid.isdigit():
        raise ValueError("missing_pmid")
    ids = {"pmid": [pmid]}
    # ReferenceList also contains ArticleId nodes. Only the direct article-level
    # list describes this document; reference identifiers are graph edges below.
    data_path = "PubmedBookData" if book else "PubmedData"
    for node in article.findall("./" + data_path + "/ArticleIdList/ArticleId"):
        key, value = node.get("IdType"), _text(node)
        if key == "doi":
            _id_add(ids, "doi", _doi(value))
        elif key == "pmc":
            _id_add(ids, "pmcid", value)
    reference_links = []
    for index, reference in enumerate(article.findall("./" + data_path + "/ReferenceList//Reference"), 1):
        for node in reference.findall("./ArticleIdList/ArticleId"):
            kind, value = node.get("IdType"), _text(node)
            namespace = {"doi": "doi", "pubmed": "pmid", "pmc": "pmcid"}.get(kind)
            if namespace == "doi":
                value = _doi(value)
            if namespace == "pmid" and not value.isdigit():
                continue
            if namespace and value:
                reference_links.append(dict(relation="references", namespace=namespace,
                    identifier=value, locator="ReferenceList/Reference[" + str(index) + "]",
                    evidence_level="bibliographic_relation"))
    title = _text(citation.find(".//ArticleTitle"))
    if not title and book:
        title = _text(citation.find(".//BookTitle"))
    abs_nodes = citation.findall(".//Abstract/AbstractText")
    abstract = " ".join(_text(x) for x in abs_nodes)
    structured = " ".join(_text(x) for x in citation.findall(".//DataBank"))
    registry = _registry(title + " " + abstract + " " + structured)
    dates = {}
    publication = [x for n in citation.findall(".//ArticleDate") if (x := _xml_date(n))]
    journal_date = _xml_date(citation.find(".//JournalIssue/PubDate"))
    if publication:
        dates["published"] = min(publication)
    elif journal_date:
        dates["published"] = journal_date
    for field, tag in (("updated", "DateRevised"), ("completed", "DateCompleted")):
        if value := _xml_date(citation.find(tag)):
            dates[field] = value
    for node in article.findall(".//PubMedPubDate"):
        value = _xml_date(node)
        if value:
            dates["pubmed_" + str(node.get("PubStatus"))] = value
    types = [_text(n) for n in citation.findall(".//PublicationType")]
    corrections = [dict(type=n.get("RefType"), pmid=n.findtext("PMID"),
                        source=_text(n.find("RefSource")))
                   for n in citation.findall(".//CommentsCorrections")]
    retracted = "Retracted Publication" in types or any(
        c["type"] in ("RetractionIn", "RetractionOf", "RetractedandRepublishedIn")
        for c in corrections)
    return Record(
        source="pubmed", source_id=pmid,
        kind="preprint" if "Preprint" in types else "publication",
        title=title, url="https://pubmed.ncbi.nlm.nih.gov/" + pmid + "/",
        identifiers=ids, abstract=abstract, dates=dates,
        links=_trial_links(registry, "abstract_or_structured_databank") + reference_links,
        metadata=dict(publication_types=types, language=citation.findtext(".//Language"),
                      journal=citation.findtext(".//Journal/Title"), is_book=book,
                      pmid_version=citation.find("PMID").get("Version"),
                      registry_identifiers=registry, retracted=retracted,
                      corrections=corrections,
                      abstract_sections=[dict(label=n.get("Label") or n.get("NlmCategory"),
                                              text=_text(n)) for n in abs_nodes]),
        retrieved_at=utcnow(), source_version=source_version)


class PubMedAdapter:
    name = "pubmed"
    version = "1.1"
    capabilities = ["search", "frozen_uid_snapshot", "published_date", "updated_date",
                    "structured_identifiers", "provider_window_10000"]
    cursor_schema = "pubmed-frozen-uids/1"

    def __init__(self, transport):
        self.transport = transport

    @staticmethod
    def _validate_ids(identifiers, total, category):
        if (type(total) is not int or total < 0 or not isinstance(identifiers, list)
                or len(identifiers) != min(total, 10000)
                or any(not isinstance(i, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", i)
                       for i in identifiers)
                or len(set(identifiers)) != len(identifiers)):
            raise SourceError("PubMed UID snapshot is missing, malformed or incomplete", category)

    def search(self, query, cursor=None):
        # Freeze the complete accessible ID window once. Repeating ESearch by
        # offset can reorder ties between calls and silently skip/duplicate PMIDs.
        params = dict(db="pubmed", term=_term(query, self.name), retmode="json",
                      retmax=10000, retstart=0, sort="relevance", tool="PharmaRadarCoverage")
        if query.since or query.until:
            if query.date_field not in ("published", "updated"):
                raise SourceError("PubMed has no requested trial date semantic",
                                  "unsupported_date_filter")
            params.update(datetype="pdat" if query.date_field == "published" else "mdat",
                          mindate=(query.since or "1000-01-01").replace("-", "/"),
                          maxdate=(query.until or "3000-12-31").replace("-", "/"))
        query_sha = digest(params)
        if cursor is None:
            data, search_receipt = _get_json(self.transport, NCBI + "/esearch.fcgi", params,
                                             source=self.name, min_interval=0.4)
            result = data.get("esearchresult") if isinstance(data, dict) else None
            if not isinstance(result, dict) or result.get("ERROR") or result.get("errorlist"):
                raise SourceError("PubMed returned a search error", "invalid_response")
            total = _integer(result.get("count"), "count")
            ids = result.get("idlist")
            self._validate_ids(ids, total, "invalid_response")
            snapshot = {key: search_receipt[key] for key in
                        ("url", "sha256", "fetched_at", "status") if key in search_receipt}
            state = dict(schema=self.cursor_schema, ids=ids, total=total, offset=0,
                         id_set_sha=digest(ids), query_sha=query_sha, search_snapshot=snapshot)
        else:
            if not isinstance(cursor, dict) or cursor.get("schema") != self.cursor_schema:
                raise SourceError("PubMed cursor lacks a frozen UID snapshot", "invalid_cursor")
            state = dict(cursor)
            ids, total = state.get("ids"), state.get("total")
            self._validate_ids(ids, total, "invalid_cursor")
            if (state.get("id_set_sha") != digest(ids) or state.get("query_sha") != query_sha
                    or type(state.get("offset")) is not int or not 0 <= state["offset"] <= len(ids)
                    or not isinstance(state.get("search_snapshot", {}), dict)):
                raise SourceError("PubMed frozen cursor integrity/query mismatch", "invalid_cursor")
        ids, total, offset = state["ids"], state["total"], state["offset"]
        if offset >= 10000 and total > 10000:
            raise SourceError("PubMed requires date partitioning beyond 10000 hits", "provider_window")
        identifiers = ids[offset:offset + query.page_size]
        records, reasons = [], Counter()
        if identifiers:
            payload, receipt = _get_text(self.transport, NCBI + "/efetch.fcgi",
                dict(db="pubmed", id=",".join(identifiers), retmode="xml", tool="PharmaRadarCoverage"),
                source=self.name, min_interval=0.4)
            root = _xml(payload)
            if root.tag != "PubmedArticleSet":
                raise SourceError("PubMed EFetch returned an unexpected document", "invalid_response")
            fetched = {}
            for element in root:
                if element.tag not in ("PubmedArticle", "PubmedBookArticle"):
                    continue
                try:
                    row = _stamp(_pubmed_record(element), receipt)
                except (ValueError, TypeError, KeyError):
                    continue
                if row.source_id in identifiers:
                    row.metadata["search_snapshot"] = state.get("search_snapshot", {})
                    row.metadata["uid_snapshot_sha256"] = state["id_set_sha"]
                    fetched[row.source_id] = row
            records = [fetched[i] for i in identifiers if i in fetched]
            if len(records) != len(identifiers):
                reasons["missing_or_malformed_efetch_record"] = len(identifiers) - len(records)
        advanced = offset + len(identifiers)
        warnings = _literature_warnings(query)
        exhausted = advanced >= total and not reasons
        next_cursor = None
        if not exhausted:
            if reasons:
                warnings.append("incomplete_efetch:requested_identifiers_not_all_received")
            elif advanced >= 10000:
                warnings.append("provider_window:date_partitioning_required_above_10000")
            elif not identifiers:
                warnings.append("empty_search_page:remaining_source_records_unread")
            else:
                next_cursor = dict(state, offset=advanced)
        return Page(records, total, next_cursor, exhausted, len(identifiers),
                    sum(reasons.values()), dict(reasons), warnings, "PubMed XML; frozen UID snapshot/1")


def _crossref_record(item, version=""):
    doi = _doi(item.get("DOI"))
    if not doi:
        raise ValueError("missing_doi")
    titles = item.get("title") or []
    title = _text(titles[0] if titles else "")
    abstract = _text(item.get("abstract"))
    registry = _registry(title + " " + abstract)
    links = _trial_links(registry, "title_or_abstract")
    for ref in item.get("reference") or []:
        if isinstance(ref, dict) and (ref_doi := _doi(ref.get("DOI"))):
            links.append(dict(relation="references", namespace="doi", identifier=ref_doi,
                              evidence_level="bibliographic_relation"))
    for relation, related in (item.get("relation") or {}).items():
        for other in related if isinstance(related, list) else []:
            if isinstance(other, dict) and other.get("id"):
                links.append(dict(relation=relation, namespace=other.get("id-type", "unknown"),
                                  identifier=other["id"], evidence_level="publisher_relation"))
    for link in item.get("link") or []:
        if isinstance(link, dict) and link.get("URL"):
            links.append(dict(relation="fulltext_location", url=link["URL"], retrieved=False,
                              content_type=link.get("content-type"),
                              content_version=link.get("content-version")))
    dates = {}
    for target, key in (("published", "published"), ("published_online", "published-online"),
                        ("published_print", "published-print"), ("issued", "issued")):
        if value := _date_parts((item.get(key) or {}).get("date-parts")):
            dates[target] = value
    for target, key in (("updated", "deposited"), ("indexed", "indexed"), ("created", "created")):
        if value := (item.get(key) or {}).get("date-time"):
            dates[target] = value
    update_to = item.get("update-to") or []
    record_type = item.get("type")
    preprint = record_type == "posted-content" and str(item.get("subtype", "")).lower() == "preprint"
    return Record(
        "crossref", doi, "preprint" if preprint else "publication", title,
        item.get("URL") or "https://doi.org/" + doi,
        identifiers={"doi": [doi]}, abstract=abstract, dates=dates, links=links,
        metadata=dict(crossref_type=record_type, subtype=item.get("subtype"),
                      publisher=item.get("publisher"), language=item.get("language"),
                      registry_identifiers=registry, update_to=update_to,
                      licenses=item.get("license") or [], references_count=item.get("reference-count"),
                      content_links_retrieved=False), retrieved_at=utcnow(), source_version=version)


class CrossrefAdapter:
    name = "crossref"
    version = "1.0"
    capabilities = ["search", "cursor_pagination", "doi_lookup", "references",
                    "published_date", "updated_date", "preprint_metadata"]

    def __init__(self, transport):
        self.transport = transport

    def search(self, query, cursor=None):
        warnings = _literature_warnings(query)
        # Exact DOI lookup is a first-class path, not an imprecise keyword search.
        if len(query.identifiers) == 1 and _doi(query.identifiers[0]) and not query.text.strip():
            doi = _doi(query.identifiers[0])
            data, receipt = _get_json(self.transport, CROSSREF + "/" + quote(doi, safe=""),
                                           source=self.name, min_interval=1.1)
            item = data.get("message") if isinstance(data, dict) else None
            if not isinstance(item, dict):
                raise SourceError("Crossref returned an invalid DOI response", "invalid_response")
            row = _stamp(_crossref_record(item, str(data.get("message-version") or "")), receipt)
            if row.source_id != doi:
                raise SourceError("Crossref DOI does not match request", "identifier_mismatch")
            if query.since or query.until:
                if query.date_field not in ("published", "updated"):
                    raise SourceError("Crossref has no requested trial date semantic",
                                      "unsupported_date_filter")
                key = "published" if query.date_field == "published" else "updated"
                date = row.dates.get(key)
                if not date or len(date) < 10:
                    return Page([row], 1, exhausted=True,
                                warnings=warnings + ["date_filter_not_verified:missing_date"])
                if (query.since and date[:10] < query.since) or (query.until and date[:10] > query.until):
                    return Page([], 1, exhausted=True, raw_count=1, excluded=1,
                                exclusion_reasons={"outside_requested_date": 1})
            return Page([row], 1, exhausted=True, warnings=warnings, source_version=row.source_version)
        state = _cursor(cursor, {"token": "*", "offset": 0})
        token = state.get("token")
        if not isinstance(token, str) or not token:
            raise SourceError("Invalid Crossref cursor", "invalid_cursor")
        offset = _integer(state.get("offset", 0), "offset")
        term = " ".join([query.text.strip(), *query.identifiers]).strip()
        params = {"query.bibliographic": term, "rows": query.page_size, "cursor": token,
                  "sort": "score", "order": "desc"}
        filters = []
        if query.since or query.until:
            if query.date_field not in ("published", "updated"):
                raise SourceError("Crossref has no requested trial date semantic",
                                  "unsupported_date_filter")
            field = "pub-date" if query.date_field == "published" else "update-date"
            if query.since:
                filters.append("from-" + field + ":" + query.since)
            if query.until:
                filters.append("until-" + field + ":" + query.until)
        if query.options.get("preprints_only"):
            filters.append("type:posted-content")
            warnings.append("posted_content_includes_non_preprint_content")
        if filters:
            params["filter"] = ",".join(filters)
        data, receipt = _get_json(self.transport, CROSSREF, params, source=self.name,
                                       min_interval=1.1, ttl=240)
        value = data.get("message") if isinstance(data, dict) else None
        if not isinstance(value, dict) or not isinstance(value.get("items"), list):
            raise SourceError("Crossref returned an invalid work-list", "invalid_response")
        raw = value["items"]
        total = _integer(value.get("total-results"), "total-results")
        version = str(data.get("message-version") or "")
        records, reasons = _parsed_page(raw, lambda x: _stamp(_crossref_record(x, version), receipt))
        advanced = offset + len(raw)
        exhausted = len(raw) < query.page_size or advanced >= total
        next_token = value.get("next-cursor")
        next_cursor = None
        if not exhausted:
            if isinstance(next_token, str) and next_token and next_token != token:
                next_cursor = dict(token=next_token, offset=advanced)
            else:
                warnings.append("cursor_stalled:remaining_source_records_unread")
        warnings.extend(["bibliographic_hits_require_relevance_screening",
                         "crossref_cursor_may_expire_after_5_minutes"])
        return Page(records, total, next_cursor, exhausted, len(raw), sum(reasons.values()),
                    reasons, warnings, version)


def _openalex_record(item, version=""):
    identifier = item.get("id") or ""
    if not re.fullmatch(r"https://openalex.org/W\d+", identifier):
        raise ValueError("missing_work_id")
    ids = {"openalex": [identifier.rsplit("/", 1)[-1]]}
    id_map = item.get("ids") or {}
    _id_add(ids, "doi", _doi(item.get("doi") or id_map.get("doi")))
    pmid = (id_map.get("pmid") or "").rstrip("/").rsplit("/", 1)[-1]
    if pmid.isdigit():
        _id_add(ids, "pmid", pmid)
    pmcid = (id_map.get("pmcid") or "").rstrip("/").rsplit("/", 1)[-1]
    if re.fullmatch(r"PMC\d+", pmcid):
        _id_add(ids, "pmcid", pmcid)
    inverted = item.get("abstract_inverted_index") or {}
    pairs = [(position, token) for token, positions in inverted.items()
             if isinstance(positions, list) for position in positions if type(position) is int]
    abstract = " ".join(token for _, token in sorted(pairs))
    title = _text(item.get("display_name") or item.get("title"))
    registry = _registry(title + " " + abstract)
    links = _trial_links(registry, "title_or_abstract")
    for reference in item.get("referenced_works") or []:
        links.append(dict(relation="references", namespace="openalex",
                          identifier=str(reference).rsplit("/", 1)[-1],
                          evidence_level="bibliographic_relation"))
    for place in item.get("locations") or []:
        if isinstance(place, dict):
            url = place.get("pdf_url") or place.get("landing_page_url")
            if url:
                links.append(dict(relation="fulltext_location", url=url, retrieved=False,
                                  declared_open_access=place.get("is_oa"),
                                  license=place.get("license"), version=place.get("version")))
    return Record(
        "openalex", ids["openalex"][0],
        "preprint" if item.get("type") == "preprint" else "publication",
        title, identifier, identifiers=ids, abstract=abstract,
        dates={key: item[field] for key, field in (
            ("published", "publication_date"), ("updated", "updated_date"),
            ("created", "created_date")) if item.get(field)}, links=links,
        metadata=dict(openalex_type=item.get("type"), language=item.get("language"),
                      is_retracted=bool(item.get("is_retracted")),
                      is_pulled=bool(item.get("is_pulled")),
                      registry_identifiers=registry,
                      publication_date_precision=item.get("publication_date_precision"),
                      open_access=item.get("open_access") or {},
                      author_affiliation_countries=sorted(set(
                          country for author in item.get("authorships") or []
                          for country in author.get("countries") or [])),
                      affiliation_countries_are_not_trial_locations=True),
        retrieved_at=utcnow(), source_version=version)


class OpenAlexAdapter:
    name = "openalex"
    version = "1.0"
    capabilities = ["search", "basic_pagination", "doi_lookup", "references",
                    "published_date", "provider_window_10000", "keyless_free_budget"]

    def __init__(self, transport):
        # No implicit credentials: keyless use cannot consume prepaid credit.
        self.transport = transport

    def search(self, query, cursor=None):
        if (query.since or query.until) and query.date_field != "published":
            raise SourceError("OpenAlex update-date filters require a paid plan and are disabled",
                              "unsupported_date_filter")
        state = _cursor(cursor, {"page": 1})
        page = _integer(state.get("page", 1), "page")
        size = min(query.page_size, 100)
        if page < 1 or page * size > 10000:
            raise SourceError("OpenAlex keyless basic paging ends at 10000; free-key deep paging is not configured",
                              "provider_window")
        if len(query.identifiers) == 1 and not query.text.strip():
            work_id = query.identifiers[0].removeprefix("https://openalex.org/")
            if re.fullmatch(r"W\d+", work_id):
                item, receipt = _get_json(self.transport, OPENALEX + "/" + work_id,
                                          source=self.name, min_interval=1.1)
                row = _stamp(_openalex_record(item, "OpenAlex works API"), receipt)
                if row.source_id != work_id:
                    raise SourceError("OpenAlex work identity differs from request", "identifier_mismatch")
                warnings = _literature_warnings(query)
                date = row.dates.get("published")
                if (query.since or query.until) and (not date or len(date) < 10):
                    warnings.append("date_filter_not_verified:missing_or_partial_date")
                elif date and ((query.since and date < query.since) or
                               (query.until and date > query.until)):
                    return Page([], 1, exhausted=True, raw_count=1, excluded=1,
                                exclusion_reasons={"outside_requested_date": 1})
                return Page([row], 1, exhausted=True, warnings=warnings,
                            source_version=row.source_version)
        params = dict(per_page=size, page=page, include_pulled="true", corpus="all")
        filters = []
        if len(query.identifiers) == 1 and _doi(query.identifiers[0]) and not query.text.strip():
            filters.append("doi:https://doi.org/" + _doi(query.identifiers[0]))
        elif query.text.strip() or query.identifiers:
            params["search"] = " ".join([query.text.strip(), *query.identifiers]).strip()
        if query.since:
            filters.append("from_publication_date:" + query.since)
        if query.until:
            filters.append("to_publication_date:" + query.until)
        if query.options.get("preprints_only"):
            filters.append("type:preprint")
        if filters:
            params["filter"] = ",".join(filters)
        data, receipt = _get_json(self.transport, OPENALEX, params, source=self.name, min_interval=1.1)
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise SourceError("OpenAlex returned an invalid work-list", "invalid_response")
        meta = data.get("meta") or {}
        total = _integer(meta.get("count"), "count")
        raw = data["results"]
        version = "OpenAlex works API"
        records, reasons = _parsed_page(raw, lambda x: _stamp(_openalex_record(x, version), receipt))
        advanced = (page - 1) * size + len(raw)
        exhausted = advanced >= total
        warnings = _literature_warnings(query)
        next_cursor = None
        if not exhausted:
            if not raw:
                warnings.append("empty_page:remaining_source_records_unread")
            elif (page + 1) * size > 10000:
                warnings.append("provider_window:keyless_basic_paging_10000_free_key_cursor_not_configured")
            else:
                next_cursor = dict(page=page + 1)
        warnings.append("keyless_free_daily_budget_shared_by_ip:no_paid_features")
        return Page(records, total, next_cursor, exhausted, len(raw), sum(reasons.values()),
                    reasons, warnings, version)


ADAPTERS = {cls.name: cls for cls in
            (EuropePMCAdapter, PubMedAdapter, CrossrefAdapter, OpenAlexAdapter)}
