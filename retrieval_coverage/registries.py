"""Independent public registry adapters; no database, service or network import effects.

A trial, publication, regulatory application and approval are different entities.
Catalogue totals are the number of source rows inspected, not worldwide coverage.
"""
from collections import Counter
import calendar
import datetime as dt
import hashlib
from html.parser import HTMLParser
import json
import re
import unicodedata
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from .models import Query, Record, Page, SourceError, utcnow

CTGOV_URL = "https://clinicaltrials.gov/api/v2/studies"
FDA_URL = "https://api.fda.gov/drug/drugsfda.json"
EMA_URL = "https://www.ema.europa.eu/en/documents/report/medicines-output-medicines_json-report_en.json"
PMDA_URL = "https://www.pmda.go.jp/english/review-services/reviews/approved-information/0004.html"

COUNTRIES = {
    "US": "United States", "CN": "China", "JP": "Japan", "RU": "Russian Federation",
    "UK": "United Kingdom", "GB": "United Kingdom", "KR": "South Korea",
    "DE": "Germany", "FR": "France", "IT": "Italy", "ES": "Spain",
    "AU": "Australia", "CA": "Canada", "IN": "India", "BR": "Brazil",
}
PHASES = {
    "EARLY_PHASE1": "EARLY_PHASE1", "EARLY PHASE 1": "EARLY_PHASE1",
    "PHASE1": "PHASE1", "PHASE 1": "PHASE1", "1": "PHASE1",
    "PHASE2": "PHASE2", "PHASE 2": "PHASE2", "2": "PHASE2",
    "PHASE3": "PHASE3", "PHASE 3": "PHASE3", "3": "PHASE3",
    "PHASE4": "PHASE4", "PHASE 4": "PHASE4", "4": "PHASE4",
    "NA": "NA", "N/A": "NA", "NOT APPLICABLE": "NA",
}
REGISTRY_PATTERNS = {
    "nct": r"\bNCT\d{8}\b",
    "jrct": r"\bjRCT[a-z]?\d{9,11}\b",
    "umin": r"\bUMIN\d{9}\b",
    "chictr": r"\bChiCTR(?:[-A-Z]{2,18}[-]?)?\d{8,14}\b",
    "ctis": r"\b\d{4}-\d{6}-\d{2}-\d{2}\b",
    "eudract": r"(?<![\d-])\d{4}-\d{6}-\d{2}(?!-\d{2}|\d)",
    "isrctn": r"\bISRCTN\d{8}\b",
    "actrn": r"\bACTRN\d{14}\b",
    "drks": r"\bDRKS\d{8}\b",
    "ctri": r"\bCTRI/\d{4}/\d{2}/\d{6}\b",
    "irct": r"\bIRCT\d{8,20}[A-Z]\d+\b",
    "kct": r"\bKCT\d{7}\b",
    "tctr": r"\bTCTR\d{14}\b",
    "pactr": r"\bPACTR\d{15}\b",
    "slctr": r"\bSLCTR/\d{4}/\d{3}\b",
    "rebec": r"\bRBR-[A-Za-z0-9]+\b",
    "cde": r"\bCTR\d{8}\b",
}


def registry_identifiers(value):
    """Only explicit trial identifiers; publication IDs belong to links."""
    text = " ".join(str(x) for x in value) if isinstance(value, (list, tuple)) else str(value or "")
    out = {}
    for key, pattern in REGISTRY_PATTERNS.items():
        found = list(dict.fromkeys(m.group() for m in re.finditer(pattern, text, re.I)))
        if found:
            if key in {"nct", "umin", "isrctn", "actrn", "drks", "ctri", "kct", "tctr", "cde"}:
                found = [x.upper() for x in found]
            elif key == "jrct":
                found = ["jRCT" + x[4:] for x in found]
            elif key == "chictr":
                found = ["ChiCTR" + x[6:] for x in found]
            out[key] = found
    return out


def _norm(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())


def _tree(text):
    """Small explicit Boolean grammar; adjacent words are AND, quoted phrases stay intact."""
    if len(re.findall(r'(?<!\\)"', text)) % 2:
        raise ValueError("Unbalanced query quotation marks")
    tokens = re.findall(r'"(?:[^"\\]|\\.)*"|\(|\)|[^\s()]+', text.strip())
    if not tokens:
        return ("term", "")
    pos = 0

    def atom():
        nonlocal pos
        if pos >= len(tokens):
            raise ValueError("Missing query operand")
        token = tokens[pos]
        pos += 1
        if token.upper() == "NOT":
            return ("not", atom())
        if token == "(":
            result = disjunction()
            if pos >= len(tokens) or tokens[pos] != ")":
                raise ValueError("Unbalanced query parentheses")
            pos += 1
            return result
        if token == ")" or token.upper() in {"AND", "OR"}:
            raise ValueError("Unexpected query operator")
        if token.startswith('"'):
            token = token[1:-1].replace('\\"', '"')
        if not token:
            raise ValueError("Empty search term")
        return ("term", token)

    def conjunction():
        nonlocal pos
        result = atom()
        while pos < len(tokens) and tokens[pos] != ")" and tokens[pos].upper() != "OR":
            if tokens[pos].upper() == "AND":
                pos += 1
            result = ("and", result, atom())
        return result

    def disjunction():
        nonlocal pos
        result = conjunction()
        while pos < len(tokens) and tokens[pos].upper() == "OR":
            pos += 1
            result = ("or", result, conjunction())
        return result

    result = disjunction()
    if pos != len(tokens):
        raise ValueError("Unexpected trailing query token")
    return result


def _eval_tree(tree, haystack):
    op = tree[0]
    if op == "term":
        needle = _norm(tree[1])
        if not needle:
            return True
        if re.fullmatch(r"[a-z0-9 ./'_-]+", needle):
            return bool(re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", haystack))
        return needle in haystack
    if op == "not":
        return not _eval_tree(tree[1], haystack)
    left, right = _eval_tree(tree[1], haystack), _eval_tree(tree[2], haystack)
    return left and right if op == "and" else left or right


def _matcher(query):
    tree = _tree(query.text) if query.text.strip() else None
    ids = [_norm(x) for x in query.identifiers]
    if tree is None and not ids:
        return lambda text: True
    return lambda text: ((tree is not None and _eval_tree(tree, _norm(text))) or
                         any(x in _norm(text) for x in ids))


def _response_version(response):
    body = response.body
    return hashlib.sha256(body).hexdigest()


def _capture_time(response):
    receipt = getattr(response, "receipt", {}) or {}
    return receipt.get("retrieved_at") or receipt.get("fetched_at") or receipt.get("captured_at") or utcnow()


def _json(response):
    try:
        return response.json()
    except (ValueError, UnicodeError) as exc:
        raise SourceError("Source response is not valid JSON", "invalid_response") from exc


def _safe_url(value, hosts=None):
    value = str(value or "").strip()
    parts = urlsplit(value)
    if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or parts.password:
        return ""
    if hosts and parts.hostname.lower() not in hosts:
        return ""
    return value


def _date(value):
    """Preserve month/year precision; never invent an exact event day."""
    value = str(value or "").strip()
    if not value:
        return ""
    if re.fullmatch(r"\d{4}(?:-\d{2}){0,2}", value):
        try:
            if len(value) == 10:
                dt.date.fromisoformat(value)
            elif len(value) == 7:
                dt.date.fromisoformat(value + "-01")
            else:
                dt.date(int(value), 1, 1)
            return value
        except ValueError:
            return ""
    for fmt in ("%d/%m/%Y", "%Y%m%d", "%d %B %Y", "%B %d, %Y", "%B %Y"):
        try:
            parsed = dt.datetime.strptime(value, fmt)
            return parsed.strftime("%Y-%m" if fmt == "%B %Y" else "%Y-%m-%d")
        except ValueError:
            pass
    return ""


def _date_matches(value, query):
    if not query.since and not query.until:
        return True
    value = _date(value)
    if not value:
        return None
    if len(value) == 4:
        lower, upper = value + "-01-01", value + "-12-31"
    elif len(value) == 7:
        year, month = map(int, value.split("-"))
        lower = value + "-01"
        upper = value + f"-{calendar.monthrange(year, month)[1]:02d}"
    else:
        lower = upper = value
    return not ((query.since and upper < query.since) or (query.until and lower > query.until))


def _check_regulatory_filters(query, supported_dates):
    if query.countries or query.phases:
        raise SourceError("Trial site/phase filters cannot be applied to a regulatory catalogue",
                          "unsupported_filter")
    if (query.since or query.until) and query.date_field not in supported_dates:
        raise SourceError(f"Date semantic {query.date_field!r} is unavailable for this source",
                          "unsupported_filter")


def _local_page(records, total, exclusions, query, cursor, version, warnings):
    """Source rows are counted exactly once, including local exclusions on the first page."""
    offset = 0
    if cursor is not None:
        if not isinstance(cursor, dict) or cursor.get("snapshot") != version:
            raise SourceError("Catalogue changed or cursor is invalid; start a fresh run",
                              "snapshot_changed")
        offset = cursor.get("offset")
        if type(offset) is not int or offset < 0 or offset > len(records):
            raise SourceError("Invalid catalogue offset", "invalid_cursor")
    page = records[offset:offset + query.page_size]
    after = offset + len(page)
    done = after >= len(records)
    reasons = dict(exclusions) if offset == 0 else {}
    excluded = sum(reasons.values())
    return Page(records=page, total=total,
                next_cursor=None if done else {"offset": after, "snapshot": version},
                exhausted=done, raw_count=len(page) + excluded, excluded=excluded,
                exclusion_reasons=reasons, source_version=version, warnings=warnings)


def _pub_links(references):
    links = []
    for item in references or []:
        if not isinstance(item, dict):
            continue
        pmid = str(item.get("pmid") or "")
        if re.fullmatch(r"\d+", pmid):
            links.append({"relation": "publication", "identifier_type": "pmid", "identifier": pmid,
                          "url": "https://pubmed.ncbi.nlm.nih.gov/" + pmid + "/",
                          "reference_type": item.get("type", "")})
        for match in re.finditer(r"\b10\.\d{4,9}/[^\s<>]+", item.get("citation", ""), re.I):
            doi = match.group().rstrip(".,;)")
            links.append({"relation": "publication", "identifier_type": "doi", "identifier": doi,
                          "url": "https://doi.org/" + doi,
                          "reference_type": item.get("type", "")})
    return links


class ClinicalTrialsGovAdapter:
    name = "ctgov"
    version = "1.0"
    capabilities = {"mode": "native_search_api", "pagination": "pageToken",
                    "geography": "recruitment_site", "early_phases": True,
                    "trial_status_filter_default": "all", "api_key_required": False}

    def __init__(self, transport):
        self.transport = transport

    def _params(self, query, cursor):
        date_fields = {"updated": "LastUpdatePostDate", "published": "StudyFirstPostDate",
                       "registered": "StudyFirstPostDate", "first_posted": "StudyFirstPostDate",
                       "results_posted": "ResultsFirstPostDate"}
        if (query.since or query.until) and query.date_field not in date_fields:
            raise SourceError("This date semantic is not a CT.gov posting date", "unsupported_filter")
        if cursor is not None and (not isinstance(cursor, str) or not cursor.strip() or len(cursor) > 16384):
            raise SourceError("Invalid CT.gov pageToken", "invalid_cursor")
        clauses = []
        terms = [query.text.strip()] if query.text.strip() else []
        terms += ['"' + x.replace('"', '\\"') + '"' for x in query.identifiers]
        if terms:
            clauses.append("(" + " OR ".join("(" + x + ")" for x in terms) + ")")
        if query.countries:
            countries = [COUNTRIES.get(x.upper(), x) for x in query.countries]
            if any(x.upper() == "EU" for x in countries):
                raise SourceError("EU must be expanded to explicit member-state site countries", "unsupported_filter")
            clauses.append("(" + " OR ".join('AREA[LocationCountry]"' + x.replace('"', '\\"') + '"'
                                             for x in countries) + ")")
        if query.phases:
            try:
                phases = [PHASES[x.upper()] for x in query.phases]
            except KeyError as exc:
                raise SourceError("Unrecognised clinical phase", "unsupported_filter") from exc
            clauses.append("(" + " OR ".join("AREA[Phase]" + x for x in phases) + ")")
        if query.since or query.until:
            clauses.append("AREA[" + date_fields[query.date_field] + "]RANGE[" +
                           (query.since or "MIN") + ", " + (query.until or "MAX") + "]")
        params = {"format": "json", "pageSize": query.page_size, "countTotal": "true"}
        if query.options.get("exact_nct_ids"):
            if not query.identifiers or any(not re.fullmatch(r"NCT[0-9]{8}", value) for value in query.identifiers):
                raise SourceError("Exact CT.gov lookup requires NCT identifiers", "unsupported_identifier")
            params["filter.ids"]=",".join(query.identifiers)
        if clauses:
            params["query.term"] = " AND ".join(clauses)
        for option, field in (("condition", "query.cond"), ("intervention", "query.intr")):
            if query.options.get(option):
                params[field] = str(query.options[option])
        if cursor:
            params["pageToken"] = cursor
        return params

    def _record(self, obj, captured, raw_hash):
        p = obj["protocolSection"]
        ident = p["identificationModule"]
        nct = ident["nctId"]
        if not re.fullmatch(r"NCT\d{8}", nct):
            raise ValueError("Invalid NCT identifier")
        title = ident.get("officialTitle") or ident.get("briefTitle")
        if not title:
            raise ValueError("Missing trial title")
        status = p.get("statusModule", {})
        design = p.get("designModule", {})
        arms = p.get("armsInterventionsModule", {})
        identifiers = registry_identifiers([nct] + [x.get("id", "") for x in ident.get("secondaryIdInfos", [])])
        dates = {}
        for name, field in (("registered", "studyFirstPostDateStruct"), ("updated", "lastUpdatePostDateStruct"),
                            ("results_posted", "resultsFirstPostDateStruct"), ("start", "startDateStruct"),
                            ("primary_completion", "primaryCompletionDateStruct"),
                            ("completion", "completionDateStruct")):
            struct = status.get(field) or {}
            if struct.get("date"):
                dates[name] = struct["date"]
        countries = sorted({x.get("country") for x in p.get("contactsLocationsModule", {}).get("locations", [])
                            if x.get("country")})
        links = _pub_links(p.get("referencesModule", {}).get("references", []))
        for doc in obj.get("documentSection", {}).get("largeDocumentModule", {}).get("largeDocs", []):
            if not isinstance(doc, dict):
                continue
            filename = str(doc.get("filename") or "")
            if re.fullmatch(r"[A-Za-z0-9_.-]+\.pdf", filename):
                links.append({"relation": "study_document",
                              "url": f"https://cdn.clinicaltrials.gov/large-docs/{nct[-2:]}/{nct}/{filename}",
                              "document_type": doc.get("typeAbbrev", ""),
                              "has_protocol": doc.get("hasProtocol"), "has_sap": doc.get("hasSap")})
        version_holder = obj.get("derivedSection", {}).get("miscInfoModule", {}).get("versionHolder", "")
        return Record(source=self.name, source_id=nct, kind="trial", title=title,
                      url="https://clinicaltrials.gov/study/" + nct, identifiers=identifiers,
                      abstract=p.get("descriptionModule", {}).get("briefSummary", ""),
                      countries=countries, phases=design.get("phases", []), dates=dates, links=links,
                      retrieved_at=captured, source_version=dates.get("updated", "") + "|" + version_holder,
                      metadata={"status": status.get("overallStatus", ""), "last_known_status": status.get("lastKnownStatus"),
                                "study_type": design.get("studyType"), "enrollment": design.get("enrollmentInfo"),
                                "conditions": p.get("conditionsModule", {}).get("conditions", []),
                                "keywords": p.get("conditionsModule", {}).get("keywords", []),
                                "interventions": arms.get("interventions", []), "arms": arms.get("armGroups", []),
                                "design": design.get("designInfo", {}), "protocol_outcomes": p.get("outcomesModule", {}),
                                "has_results": obj.get("hasResults", False),
                                "results_modules": sorted((obj.get("resultsSection") or {}).keys()),
                                "sponsor_protocol_id": ident.get("orgStudyIdInfo", {}).get("id"),
                                "secondary_identifiers": ident.get("secondaryIdInfos", []),
                                "country_role": "recruitment_site_not_registry_coverage",
                                "date_types": {k: v.get("type") for k, v in status.items() if isinstance(v, dict) and "date" in v},
                                "source_data_version": version_holder, "raw_sha256": raw_hash})

    def search(self, query, cursor=None):
        response = self.transport.get(CTGOV_URL, self._params(query, cursor), source=self.name,
                                      min_interval=1.1, ttl=86400)
        data = _json(response)
        if not isinstance(data, dict) or not isinstance(data.get("studies"), list):
            raise SourceError("CT.gov response lacks a studies array", "invalid_response")
        rows = data["studies"]
        if len(rows) > query.page_size:
            raise SourceError("CT.gov page exceeds requested pageSize", "invalid_response")
        total = data.get("totalCount")
        if total is not None and (type(total) is not int or total < 0):
            raise SourceError("Invalid CT.gov totalCount", "invalid_response")
        token = data.get("nextPageToken") or None
        if token and (not isinstance(token, str) or not token.strip() or len(token) > 16384 or token == cursor):
            raise SourceError("Invalid or repeated CT.gov pageToken", "pagination_error")
        captured, raw_hash = _capture_time(response), _response_version(response)
        records, exclusions = [], Counter()
        for row in rows:
            try:
                record=self._record(row, captured, raw_hash)
                if query.options.get("exact_nct_ids") and record.source_id not in query.identifiers:
                    exclusions["outside_requested_identifier_scope"] += 1
                    continue
                records.append(record)
            except (KeyError, TypeError, ValueError, AttributeError):
                exclusions["invalid_registry_record"] += 1
        warnings = ["CT.gov country filters refer to trial sites, not national registry coverage.",
                    "Current source versions are retrieved; an event-date filter is not a historical snapshot."]
        if total is None:
            warnings.append("Source omitted totalCount; remaining count is unknown.")
        return Page(records, total=total, next_cursor=token, exhausted=token is None,
                    raw_count=len(rows), excluded=sum(exclusions.values()),
                    exclusion_reasons=dict(exclusions), warnings=warnings,
                    source_version="ctgov-api-v2")


def _fda_render(tree):
    op = tree[0]
    if op == "term":
        term = tree[1].replace("\\", "\\\\").replace('"', '\\"')
        fields = ("products.active_ingredients.name", "products.brand_name",
                  "openfda.generic_name", "openfda.brand_name")
        return "(" + " OR ".join(field + ':"' + term + '"' for field in fields) + ")"
    if op == "not":
        return "NOT " + _fda_render(tree[1])
    return "(" + _fda_render(tree[1]) + (" AND " if op == "and" else " OR ") + _fda_render(tree[2]) + ")"


class OpenFDAAdapter:
    name = "openfda"
    version = "1.0"
    capabilities = {"mode": "native_search_api", "pagination": "Link.search_after",
                    "scope": "Drugs@FDA applications, not all CBER cell/gene products",
                    "api_key_required": False, "unauthenticated_daily_limit": 1000}

    def __init__(self, transport):
        self.transport = transport

    def _params(self, query):
        _check_regulatory_filters(query, {"approved", "decision"})
        parts = []
        if query.options.get("native_search"):
            parts.append(str(query.options["native_search"]))
        elif query.text.strip():
            parts.append(_fda_render(_tree(query.text)))
        for identifier in query.identifiers:
            if not re.fullmatch(r"(?:NDA|ANDA|BLA)\d{6}", identifier, re.I):
                raise SourceError("FDA lookup requires an NDA/ANDA/BLA application identifier", "unsupported_identifier")
            parts.append('application_number:"' + identifier.upper() + '"')
        search = "(" + " OR ".join(parts) + ")" if parts else ""
        if query.since or query.until:
            field = "submissions.submission_status_date"
            period = field + ":[" + (query.since or "0001-01-01").replace("-", "") + " TO " + (query.until or "9999-12-31").replace("-", "") + "]"
            if query.date_field == "approved":
                period = 'submissions.submission_status:"AP" AND ' + period
            search = (search + " AND " if search else "") + "(" + period + ")"
        params = {"limit": query.page_size, "sort": "application_number:asc"}
        if search:
            params["search"] = search
        return params

    def _record(self, row, query, captured, raw_hash, version):
        app = str(row.get("application_number") or "")
        if not re.fullmatch(r"(?:NDA|ANDA|BLA)\d{6}", app):
            raise ValueError("Missing FDA application number")
        products = row.get("products") or []
        names = list(dict.fromkeys(x.get("brand_name") for x in products if x.get("brand_name")))
        if not names:
            raise ValueError("Missing FDA product name")
        submissions = row.get("submissions") or []
        if query.since or query.until:
            matching = [x for x in submissions if
                        (query.date_field != "approved" or x.get("submission_status") == "AP") and
                        _date_matches(_date(x.get("submission_status_date")), query)]
            if not matching:
                return None
        links = []
        for submission in submissions:
            for doc in submission.get("application_docs") or []:
                url = _safe_url(doc.get("url"))
                if url:
                    links.append({"relation": "regulatory_document", "url": url,
                                  "document_type": doc.get("type", ""), "document_title": doc.get("title", ""),
                                  "date": _date(doc.get("date")), "submission_number": submission.get("submission_number")})
        approvals = sorted({_date(x.get("submission_status_date")) for x in submissions
                            if x.get("submission_status") == "AP" and _date(x.get("submission_status_date"))})
        return Record(source=self.name, source_id=app, kind="regulatory_application", title=" / ".join(names),
                      url="https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo=" + app[-6:],
                      identifiers={"fda_application": [app]}, dates={"approved": approvals[0]} if approvals else {},
                      links=links, retrieved_at=captured, source_version=version,
                      metadata={"products": products, "submissions": submissions,
                                "all_approval_dates": approvals, "sponsor_name": row.get("sponsor_name"),
                                "regulatory_jurisdiction": "US", "source_scope": self.capabilities["scope"],
                                "raw_sha256": raw_hash})

    def search(self, query, cursor=None):
        params, url, loaded = self._params(query), FDA_URL, 0
        if cursor is not None:
            if not isinstance(cursor, dict) or type(cursor.get("loaded")) is not int or cursor["loaded"] < 0:
                raise SourceError("Invalid FDA cursor", "invalid_cursor")
            loaded = cursor["loaded"]
            if cursor.get("url"):
                url = _safe_url(cursor["url"], {"api.fda.gov"})
                if not url or urlsplit(url).scheme != "https" or urlsplit(url).path != "/drug/drugsfda.json":
                    raise SourceError("FDA cursor points outside the approved endpoint", "invalid_cursor")
                params = None
            else:
                if loaded > 25000:
                    raise SourceError("FDA skip window exhausted; use official bulk export", "pagination_limit")
                params["skip"] = loaded
        try:
            response = self.transport.get(url, params, source=self.name, min_interval=1.0, ttl=86400)
        except SourceError as exc:
            body = getattr(exc, "response_body", b"")
            try:
                error = json.loads(body).get("error", {})
            except (ValueError, TypeError, AttributeError):
                error = {}
            if exc.status == 404 and error.get("code") == "NOT_FOUND" and error.get("message") == "No matches found!":
                if loaded:
                    raise SourceError("FDA cursor ended with 404 after previous matches", "pagination_error") from exc
                return Page([], total=0, exhausted=True,
                            warnings=["FDA returned an explicit No matches found response."], source_version="openfda-drugsfda")
            raise
        data = _json(response)
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise SourceError("FDA response lacks a results array", "invalid_response")
        rows = data["results"]
        total = data.get("meta", {}).get("results", {}).get("total")
        if total is not None and (type(total) is not int or total < 0):
            raise SourceError("Invalid FDA source total", "invalid_response")
        version = str(data.get("meta", {}).get("last_updated") or _response_version(response))
        captured, raw_hash = _capture_time(response), _response_version(response)
        records, exclusions = [], Counter()
        for row in rows:
            try:
                record = self._record(row, query, captured, raw_hash, version)
                if record is None:
                    exclusions["date_not_same_submission"] += 1
                else:
                    records.append(record)
            except (KeyError, ValueError, TypeError, AttributeError):
                exclusions["invalid_fda_record"] += 1
        new_loaded = loaded + len(rows)
        link = response.headers.get("link", "")
        match = re.search(r'<([^>]+)>\s*;\s*rel=["\']?next["\']?', link, re.I)
        if match and cursor and cursor.get("url") == match.group(1):
            raise SourceError("FDA repeated its continuation URL", "pagination_error")
        continuation = {"url": match.group(1), "loaded": new_loaded} if match else None
        warnings = [self.capabilities["scope"],
                    "Application metadata and approval events do not prove availability, indication suitability or rights."]
        if continuation is None and total is not None and new_loaded < total:
            if not rows:
                raise SourceError("FDA returned an empty page before the declared end", "pagination_error")
            continuation = {"loaded": new_loaded}
            warnings.append("No Link cursor returned; bounded skip fallback, then explicit pagination_limit.")
        if total is None and continuation is None and len(rows) == query.page_size:
            raise SourceError("FDA omitted both total and continuation for a full page", "pagination_error")
        return Page(records, total=total, next_cursor=continuation, exhausted=continuation is None,
                    raw_count=len(rows), excluded=sum(exclusions.values()), exclusion_reasons=dict(exclusions),
                    warnings=warnings, source_version=version)


class EMAAdapter:
    name = "ema"
    version = "1.0"
    capabilities = {"mode": "official_bulk_catalogue", "pagination": "local_snapshot_offset",
                    "scope": "centralised medicine application catalogue", "api_key_required": False}

    def __init__(self, transport):
        self.transport = transport

    def search(self, query, cursor=None):
        _check_regulatory_filters(query, {"updated", "published", "first_posted", "approved", "decision"})
        response = self.transport.get(EMA_URL, source=self.name, min_interval=2.0, ttl=43200)
        payload = _json(response)
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise SourceError("EMA catalogue data array missing", "invalid_response")
        declared = payload.get("meta", {}).get("total_records")
        if declared is not None and declared != len(rows):
            raise SourceError("EMA catalogue count disagrees with meta.total_records", "count_mismatch")
        raw_hash = _response_version(response)
        version = str(payload.get("meta", {}).get("timestamp") or "") + "|" + raw_hash
        captured, match = _capture_time(response), _matcher(query)
        records, exclusions = [], Counter()
        field = {"updated": "updated", "published": "published", "first_posted": "published",
                 "approved": "approved", "decision": "decision"}.get(query.date_field, query.date_field)
        for row in rows:
            if not isinstance(row, dict):
                exclusions["invalid_ema_record"] += 1
                continue
            if _norm(row.get("category")) != "human":
                exclusions["non_human_catalogue_record"] += 1
                continue
            title = str(row.get("name_of_medicine") or "")
            url = _safe_url(row.get("medicine_url"), {"www.ema.europa.eu", "ema.europa.eu"})
            if not title or not url:
                exclusions["invalid_ema_record"] += 1
                continue
            if not match(" ".join(str(row.get(x) or "") for x in (
                    "name_of_medicine", "international_non_proprietary_name_common_name", "active_substance",
                    "therapeutic_area_mesh", "therapeutic_indication", "ema_product_number"))):
                exclusions["query_not_matched"] += 1
                continue
            dates = {key: _date(row.get(source)) for key, source in (
                ("updated", "last_updated_date"), ("published", "first_published_date"),
                ("approved", "marketing_authorisation_date"), ("decision", "european_commission_decision_date"),
                ("opinion", "opinion_adopted_date"), ("withdrawn", "withdrawal_expiry_revocation_lapse_of_marketing_authorisation_date"))}
            dates = {k: v for k, v in dates.items() if v}
            valid_date = _date_matches(dates.get(field), query)
            if valid_date is not True:
                exclusions["date_missing" if valid_date is None else "outside_date_interval"] += 1
                continue
            product_id = str(row.get("ema_product_number") or urlsplit(url).path)
            records.append(Record(
                source=self.name, source_id=product_id, kind="regulatory_product", title=title, url=url,
                identifiers={"ema_product": [product_id]}, abstract=str(row.get("therapeutic_indication") or ""),
                dates=dates, retrieved_at=captured,
                source_version=str(row.get("revision_number") or "") + "|" + version,
                metadata={"active_substance": row.get("active_substance"),
                          "inn": row.get("international_non_proprietary_name_common_name"),
                          "medicine_status": row.get("medicine_status"), "opinion_status": row.get("opinion_status"),
                          "advanced_therapy": row.get("advanced_therapy"), "orphan_medicine": row.get("orphan_medicine"),
                          "conditional_approval": row.get("conditional_approval"),
                          "marketing_authorisation_holder": row.get("marketing_authorisation_developer_applicant_holder"),
                          "regulatory_jurisdiction": "EU", "source_scope": self.capabilities["scope"],
                          "catalogue_timestamp": payload.get("meta", {}).get("timestamp"), "raw_sha256": raw_hash}))
        warnings = ["total is the raw official catalogue size, not the number matching this query.",
                    "Centralised EMA applications do not cover every national EU authorisation or CTIS trial.",
                    "Current catalogue revisions are used; date filtering is not an as-of historical reconstruction."]
        return _local_page(records, len(rows), exclusions, query, cursor, version, warnings)


class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.row, self.cell = [], None, None
        self.links, self.cell_links = [], []
        self.table_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table_depth += 1
        if not self.table_depth:
            return
        if tag == "tr":
            self.row, self.links = [], []
        elif tag in {"td", "th"} and self.row is not None:
            self.cell, self.cell_links = [], []
        elif tag == "a" and self.cell is not None:
            self.cell_links.append(dict(attrs).get("href", ""))
        elif tag in {"br", "sup", "sub"} and self.cell is not None:
            self.cell.append(" ")

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.links.append(self.cell_links)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append((self.row, self.links))
            self.row, self.cell = None, None
        elif tag == "table":
            self.table_depth = max(0, self.table_depth - 1)


class PMDAAdapter:
    name = "pmda"
    version = "1.0"
    capabilities = {"mode": "official_catalogue_subset", "pagination": "local_snapshot_offset",
                    "scope": "selected regenerative medicine review reports; not all Japanese approvals"}

    def __init__(self, transport):
        self.transport = transport

    def search(self, query, cursor=None):
        _check_regulatory_filters(query, {"approved", "decision"})
        response = self.transport.get(PMDA_URL, source=self.name, min_interval=3.0, ttl=86400)
        parser = _TableParser()
        parser.feed(response.text)
        rows = [(cells, links) for cells, links in parser.rows
                if len(cells) >= 5 and cells[0] != "Brand Name" and
                any("/files/" in url for group in links for url in group)]
        if not rows:
            raise SourceError("PMDA catalogue tables not recognised; do not report an empty search",
                              "invalid_response")
        raw_hash, captured = _response_version(response), _capture_time(response)
        version = response.headers.get("last-modified", "") + "|" + raw_hash
        match, records, exclusions = _matcher(query), [], Counter()
        for cells, cell_links in rows:
            title, inn, approval_text = cells[:3]
            if not match(title + " " + inn):
                exclusions["query_not_matched"] += 1
                continue
            month = re.search(r"\b(" + "|".join(calendar.month_name[1:]) + r")\s+(\d{4})\b", approval_text)
            approved = _date(month.group()) if month else ""
            rejected = "reject" in approval_text.casefold()
            date_value = approved
            if query.date_field == "approved" and rejected and (query.since or query.until):
                exclusions["not_an_approval_event"] += 1
                continue
            valid_date = _date_matches(date_value, query)
            if valid_date is not True:
                exclusions["date_missing" if valid_date is None else "outside_date_interval"] += 1
                continue
            links = []
            for index in (3, 4):
                if index >= len(cell_links):
                    continue
                for href in cell_links[index]:
                    url = _safe_url(urljoin(PMDA_URL, href), {"www.pmda.go.jp", "pmda.go.jp"})
                    if url:
                        links.append({"relation": "regulatory_review", "url": url,
                                      "language": "en" if index == 3 else "ja",
                                      "access": "linked_not_downloaded", "rights": "check_report_rights"})
            if not links:
                exclusions["missing_document_link"] += 1
                continue
            source_id = "review:" + hashlib.sha256("|".join(x["url"] for x in links).encode()).hexdigest()[:24]
            dates = {"approved": approved} if approved and not rejected else {}
            records.append(Record(
                source=self.name, source_id=source_id, kind="regulatory_review", title=title + " — " + inn,
                url=PMDA_URL, dates=dates, links=links, retrieved_at=captured, source_version=version,
                metadata={"brand": title, "inn": inn, "event_text": approval_text,
                          "event_type": "rejected" if rejected else "approval_report",
                          "date_precision": "month" if approved else "unknown",
                          "conditional_time_limited": "conditional" in approval_text.casefold(),
                          "current_authorisation_status": "not_inferred_from_review_catalogue",
                          "regulatory_jurisdiction": "JP", "source_scope": self.capabilities["scope"],
                          "rights": "PMDA English reports are selected translations; Japanese originals prevail; report reuse rights require review.",
                          "raw_sha256": raw_hash}))
        return _local_page(
            records, len(rows), exclusions, query, cursor, version,
            ["total counts rows in a selected PMDA regenerative review catalogue, not all Japanese products or trials.",
             "Month-level approval dates are interval-matched; the catalogue update is not the event date.",
             "Report links are metadata only; PDF content has not been downloaded or integrated."])


FDA_CBER_URL = "https://www.fda.gov/vaccines-blood-biologics/cellular-gene-therapy-products/approved-cellular-and-gene-therapy-products"


class FDACBERAdapter:
    """The documented OTP licensed-product catalogue complements Drugs@FDA."""
    name = "fda_cber"
    version = "1.1"
    capabilities = {"mode": "official_catalogue_subset", "pagination": "local_snapshot_offset",
                    "scope": "FDA Office of Therapeutic Products licensed cellular and gene therapy product list",
                    "original_approvals": {"requires": "explicit initial_approval and bounded approval dates",
                       "sources": "current catalogue/Purple Book discovery, original BLA /0 letter verification",
                       "pagination": "source snapshot and query bound candidate cursor",
                       "global_historical_recall": "unknown"}}

    def __init__(self, transport):
        self.transport = transport

    def search(self, query, cursor=None):
        if (query.options.get("semantic_scope") or {}).get("regulatory_action")=="initial_approval":
            from .fda_events import search_initial_approvals
            return search_initial_approvals(self.transport,query,cursor)
        # The table has no approval or publication date for an individual product.
        # Last-Modified describes the catalogue as a whole, not a row event.
        _check_regulatory_filters(query, set())
        response = self.transport.get(FDA_CBER_URL, source=self.name, min_interval=3.0, ttl=86400)
        parser = _TableParser()
        parser.feed(response.text)
        if not any(len(cells) >= 2 and _norm(cells[0]) == "product & trade name" and
                   _norm(cells[1]) == "manufacturer" for cells, _ in parser.rows):
            raise SourceError("FDA CBER catalogue header not recognised", "invalid_response")
        rows = [(cells, links) for cells, links in parser.rows
                if len(cells) == 2 and _norm(cells[0]) != "product & trade name"]
        if not rows:
            raise SourceError("FDA CBER catalogue unexpectedly has no product rows", "invalid_response")
        raw_hash, captured = _response_version(response), _capture_time(response)
        version = response.headers.get("last-modified", "") + "|" + raw_hash
        match, records, exclusions = _matcher(query), [], Counter()
        for cells, links_by_cell in rows:
            title, manufacturer = cells
            links = [_safe_url(urljoin(FDA_CBER_URL, href), {"www.fda.gov", "fda.gov"})
                     for href in (links_by_cell[0] if links_by_cell else [])]
            links = [u for u in links if u and urlsplit(u).path.startswith("/vaccines-blood-biologics/")]
            if not title or not manufacturer or not links:
                exclusions["invalid_fda_cber_record"] += 1
                continue
            if not match(title + " " + manufacturer + " " + links[0]):
                exclusions["query_not_matched"] += 1
                continue
            url = links[0]
            source_id = urlsplit(url).path
            records.append(Record(
                source=self.name, source_id=source_id, kind="regulatory_product", title=title, url=url,
                identifiers={"fda_cber_product": [source_id]}, retrieved_at=captured, source_version=version,
                links=[{"relation": "regulatory_product_details", "url": url, "access": "linked_not_downloaded"}],
                metadata={"manufacturer": manufacturer, "regulatory_jurisdiction": "US",
                          "catalogue_status": "listed_as_licensed_by_FDA_OTP",
                          "catalogue_last_modified": response.headers.get("last-modified", ""),
                          "approval_date": "not_reported_in_catalogue",
                          "market_availability": "not_inferred_from_licence_listing",
                          "source_scope": self.capabilities["scope"], "raw_sha256": raw_hash}))
        return _local_page(
            records, len(rows), exclusions, query, cursor, version,
            ["total counts the official OTP licensed cellular/gene product catalogue rows, not all FDA products.",
             "Product detail links are not downloaded regulatory documents or full-text evidence.",
             "Per-product approval dates are absent; catalogue Last-Modified is not an approval event date."])
