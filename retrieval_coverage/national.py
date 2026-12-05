"""National-source capability accounting and provenance-preserving export import.

An importer is not a live database integration. No restricted service is fetched
by this module. Supplied exports require their original URL, capture time and,
for restricted sources, explicit permission for the intended use.
"""
from collections import Counter
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
import zipfile

from .models import Query, Record, Page, SourceError
from .registries import (COUNTRIES, PHASES, _date, _date_matches, _local_page,
                         _matcher, _norm, _safe_url, registry_identifiers)

VERIFIED_ON = "2026-12-04"
MAX_EXPORT_BYTES = 100_000_000

_POLICIES = {
    "pubmed": {
        "mode": "native_search_api", "implemented": True,
        "scope": "PubMed ESearch and EFetch metadata/abstracts",
        "url": "https://www.ncbi.nlm.nih.gov/books/NBK25501/",
        "limitations": "10,000-result ESearch window requires explicit date partitioning; dates have publication/update semantics. 0.4-second spacing without an API key.",
    },
    "europe_pmc": {
        "mode": "native_search_api", "implemented": True,
        "scope": "MED/PPR/PMC metadata with cursor paging; optional OA fullTextXML and citation/reference pages",
        "url": "https://europepmc.org/RestfulWebService",
        "limitations": "Search hits are not necessarily full-text accessible. JATS is retrieved only through available OA PMC/PPR endpoints; preprints are labelled.",
    },
    "crossref": {
        "mode": "native_search_api", "implemented": True,
        "scope": "Crossref bibliographic cursor search, exact DOI, references and relations metadata",
        "url": "https://www.crossref.org/documentation/retrieve-metadata/rest-api/",
        "limitations": "Metadata completeness varies; reference DOI and OA links are not downloaded full text. Cursor expiry may require restart.",
    },
    "openalex": {
        "mode": "native_search_api", "implemented": True,
        "scope": "Keyless basic work search and exact DOI/work-ID, referenced works and OA locations metadata",
        "url": "https://docs.openalex.org/how-to-use-the-api/rate-limits-and-authentication",
        "limitations": "Basic pagination is bounded at 10,000; no key is created, paid updated-date filter is rejected; OA locations do not equal full-text retrieval.",
    },
    "fda_cber": {
        "mode": "official_catalogue_subset", "implemented": True,
        "scope": "FDA OTP licensed cellular and gene therapy products",
        "url": "https://www.fda.gov/vaccines-blood-biologics/cellular-gene-therapy-products/approved-cellular-and-gene-therapy-products",
        "limitations": "Product table and links only. Per-product approval dates and document contents are not inferred. Complements Drugs@FDA; not all FDA products.",
    },
    "ctgov": {
        "mode": "native_search_api", "implemented": True,
        "scope": "ClinicalTrials.gov records; country means trial recruitment sites",
        "url": "https://clinicaltrials.gov/data-api/api",
        "limitations": "National registries contain additional records not registered in CT.gov.",
    },
    "openfda": {
        "mode": "native_search_api", "implemented": True,
        "scope": "Drugs@FDA application metadata",
        "url": "https://open.fda.gov/apis/drug/drugsfda/",
        "limitations": "Does not represent all FDA CBER cellular/gene products. Anonymous 1,000 requests/day/IP; network 403 remains unavailable.",
    },
    "ema": {
        "mode": "official_bulk_catalogue", "implemented": True,
        "scope": "Centralised medicine applications catalogue",
        "url": "https://www.ema.europa.eu/en/about-us/about-website/download-website-data-json-data-format",
        "limitations": "Not every national EU authorisation; not a CTIS trial search. Catalogue dates and decision dates differ.",
    },
    "pmda": {
        "mode": "official_catalogue_subset", "implemented": True,
        "scope": "Selected regenerative medicine review reports",
        "url": "https://www.pmda.go.jp/english/review-services/reviews/approved-information/0004.html",
        "limitations": "Selected English translations; Japanese originals prevail. PDFs remain links, with report-specific reuse rights.",
    },
    "ctis": {
        "mode": "export_only", "implemented": False, "importer": "csv",
        "scope": "Only rows in an explicitly supplied official search export",
        "url": "https://euclinicaltrials.eu/search-tips-and-guidance/",
        "limitations": "Official CSV search export and per-trial HTML/PDF are available. No unsupported API is advertised here as integrated.",
    },
    "euctr": {
        "mode": "not_integrated", "implemented": False, "importer": "mapped_csv_xml_json",
        "scope": "Legacy EudraCT records after an authorised export has been supplied and mapped",
        "url": "https://www.clinicaltrialsregister.eu/doc/How_to_Search_EU_CTR.pdf",
        "limitations": "Official search download is plaintext; native plaintext parser is not validated. Adult-only phase I outside a PIP is not publicly available.",
    },
    "who_ictrp": {
        "mode": "restricted_terms", "implemented": False, "importer": "csv_xml",
        "scope": "Only an export authorised for the intended use; not all primary registries",
        "url": "https://www.who.int/tools/clinical-trials-registry-platform/network/who-data-set/downloading-records-from-the-ictrp-database",
        "limitations": "Terms prohibit marketing/promotional/commercial use. API/crawling require issued access; no credentials obtained and no portal scraping.",
        "permission_required": True,
    },
    "jrct": {
        "mode": "restricted_terms", "implemented": False, "importer": "mapped_csv_xml_json",
        "scope": "Only an explicitly authorised Japanese export",
        "url": "https://jrct.mhlw.go.jp/agreement",
        "limitations": "Comprehensive data collection needs permission from the helpdesk; automated mass collection is discouraged. No bulk download is performed.",
        "permission_required": True,
    },
    "umin": {
        "mode": "restricted_terms", "implemented": False, "importer": "mapped_csv",
        "scope": "Only a user-supplied export authorised for the intended use",
        "url": "https://www.umin.ac.jp/ctr/csvdata.html",
        "limitations": "Terms prohibit commercial use; FAQ restricts service-side downloading/redistribution. JP snapshot includes JP+EN fields; EN is a subset.",
        "permission_required": True,
    },
    "chictr": {
        "mode": "not_integrated", "implemented": False, "importer": "mapped_csv_xml_json",
        "scope": "No native ChiCTR retrieval claimed",
        "url": "https://www.chictr.org.cn/indexEN.html",
        "limitations": "A verified public bulk/search API was not established. Captchas and access controls are never bypassed.",
    },
    "cde": {
        "mode": "not_integrated", "implemented": False, "importer": "mapped_csv_xml_json",
        "scope": "No native ChinaDrugTrials/CDE database retrieval claimed",
        "url": "https://www.chinadrugtrials.org.cn/index.html",
        "limitations": "CDE drug trials include BE/PK and phase I-IV. Public portal availability does not establish a callable open API.",
    },
    "nmpa": {
        "mode": "not_integrated", "implemented": False, "importer": "mapped_csv_xml_json",
        "scope": "No full NMPA registration database retrieval claimed",
        "url": "https://datasearch.nmpa.gov.cn/datasearch/search-help.html",
        "limitations": "English news notices are not the registration database. No authentication/captcha workaround is used.",
    },
    "grls": {
        "mode": "export_only", "implemented": False, "importer": "mapped_csv_xml_json_zip",
        "scope": "Only an explicitly supplied, dated official GRLS export",
        "url": "https://grls.minzdrav.gov.ru/grls.aspx",
        "limitations": "Official ZIP exports exist. Legacy open-data CSV updated in 2017 is not current coverage. Export schema must be mapped and verified.",
    },
    "isrctn": {
        "mode": "not_integrated", "implemented": False, "importer": "mapped_csv_xml_json",
        "scope": "Explicit identifiers can be retained when referenced by other source records",
        "url": "https://www.isrctn.com/",
        "limitations": "No native search adapter in this change.",
    },
    "anzctr": {
        "mode": "not_integrated", "implemented": False, "importer": "mapped_csv_xml_json",
        "scope": "Explicit ACTRN identifiers can be retained from other source records",
        "url": "https://www.anzctr.org.au/",
        "limitations": "No native search adapter in this change.",
    },
    "drks": {
        "mode": "not_integrated", "implemented": False, "importer": "mapped_csv_xml_json",
        "scope": "Explicit DRKS identifiers can be retained from other source records",
        "url": "https://drks.de/",
        "limitations": "No native search adapter in this change.",
    },
}


def source_capabilities():
    """Dated implementation/access declarations; never counts a hyperlink as integration."""
    return [dict(source=source, verified_on=VERIFIED_ON,
                 coverage_observed=False, found=None, processed=0, excluded=0, remaining=None, **policy)
            for source, policy in _POLICIES.items()]


class NationalAccessAdapter:
    """Produces an explicit unavailable/restricted coverage result, without any I/O."""
    version = "1.0"

    def __init__(self, source, transport=None):
        if source not in _POLICIES:
            raise ValueError("Unknown source")
        self.name = source
        self.capabilities = dict(_POLICIES[source])
        if self.capabilities.get("implemented"):
            raise ValueError("Use the implemented source adapter for this source")

    def search(self, query, cursor=None):
        raise SourceError(self.capabilities["limitations"], self.capabilities["mode"])


# These aliases describe field names in published CTIS/WHO exports. Other national
# formats require an explicit mapping, so an arbitrary CSV cannot silently count
# as a successful national integration.
_ALIASES = {
    "source_id": ("TrialID", "Main ID", "Trial ID", "Trial number", "EU trial number", "EudraCT Number"),
    "title": ("Scientific title", "Scientific_Title", "Title of the trial", "Public title", "Trial title"),
    "public_title": ("Public title", "Public_Title", "Title of the trial"),
    "abstract": ("Brief summary", "Summary", "Medical conditions", "Health Condition(s) or Problem(s) Studied"),
    "countries": ("Countries", "Countries of recruitment", "Recruitment countries"),
    "country_status": ("Location(s) and recruitment status",),
    "phases": ("Phase", "Phases", "Trial phase", "Trial Phase"),
    "status": ("Recruitment Status", "Overall trial status", "Study status"),
    "interventions": ("Interventions", "Intervention(s)", "Product"),
    "conditions": ("Conditions", "Health Condition(s) or Problem(s) Studied", "Medical conditions"),
    "secondary_ids": ("Secondary IDs", "Secondary identifiers", "Secondary_IDs", "Secondary ID"),
    "protocol_id": ("Protocol code", "Sponsor protocol number"),
    "registered": ("Date registration", "Date of registration", "Registration date", "Date_registration"),
    "updated": ("Last updated", "Last Refreshed on", "Last update", "Date last updated"),
    "published": ("Publication date", "First published"),
    "results_posted": ("Results date posted", "Results date"),
    "decision": ("Decision date",),
    "approved": ("Approval date",),
    "url": ("URL", "Trial URL", "Web address", "Url"),
    "source_register": ("Source Register", "Primary registry", "Source registry"),
    "results_url": ("Results URL",),
    "language": ("Language",),
}
_DATE_KEYS = ("registered", "updated", "published", "results_posted", "decision", "approved")
_REGULATORS = {"nmpa", "grls"}
_MAPPING_REQUIRED = {"euctr", "jrct", "umin", "chictr", "cde", "nmpa", "grls", "isrctn", "anzctr", "drks"}


def _key(value):
    return re.sub(r"[\W_]+", "", str(value).casefold(), flags=re.UNICODE)


def _string(value):
    if isinstance(value, (list, tuple)):
        return "; ".join(_string(x) for x in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value or "").strip()


def _load_bytes(path, encoding):
    if path.stat().st_size > MAX_EXPORT_BYTES:
        raise SourceError("Export exceeds the configured size limit", "invalid_export")
    body = path.read_bytes()
    suffix = path.suffix.casefold()
    if suffix == ".gz":
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as gz:
            body = gz.read(MAX_EXPORT_BYTES + 1)
        suffix = Path(path.stem).suffix.casefold()
    elif suffix == ".zip":
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            members = [x for x in archive.infolist() if not x.is_dir()]
            if len(members) != 1 or members[0].file_size > MAX_EXPORT_BYTES:
                raise SourceError("Import one bounded export file from the ZIP at a time", "invalid_export")
            suffix = Path(members[0].filename).suffix.casefold()
            with archive.open(members[0]) as member:
                body = member.read(MAX_EXPORT_BYTES + 1)
    if len(body) > MAX_EXPORT_BYTES:
        raise SourceError("Expanded export exceeds size limit", "invalid_export")
    try:
        text = body.decode(encoding)
    except (UnicodeError, LookupError) as exc:
        raise SourceError("Export encoding does not match; supply the documented encoding", "invalid_export") from exc
    return text.lstrip("\ufeff"), suffix, hashlib.sha256(body).hexdigest()


def _parse_rows(text, fmt):
    if fmt == "csv":
        try:
            dialect = csv.Sniffer().sniff(text[:16384], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
        names = reader.fieldnames or []
        if not names or len({_key(x) for x in names}) != len(names):
            raise SourceError("CSV headers missing or ambiguous", "invalid_export")
        rows = list(reader)
        if any(None in row for row in rows):
            raise SourceError("CSV row has more columns than its header", "invalid_export")
        return rows
    if fmt == "json":
        try:
            value = json.loads(text)
        except ValueError as exc:
            raise SourceError("Invalid export JSON", "invalid_export") from exc
        if isinstance(value, dict):
            for name in ("trials", "records", "data", "studies"):
                if isinstance(value.get(name), list):
                    value = value[name]
                    break
        if not isinstance(value, list):
            raise SourceError("Expected an array of export records", "invalid_export")
        return value
    if fmt == "xml":
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
            raise SourceError("DTD and entity declarations are not accepted", "invalid_export")
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise SourceError("Invalid export XML", "invalid_export") from exc
        nodes = [node for node in root.iter()
                 if node.tag.rsplit("}", 1)[-1].casefold() in {"trial", "study", "clinicaltrial"}]
        if not nodes:
            raise SourceError("No recognised XML trial elements; supply a verified export schema", "invalid_export")
        rows = []
        for node in nodes:
            row = {}
            for leaf in node.iter():
                if len(leaf) == 0:
                    key = leaf.tag.rsplit("}", 1)[-1]
                    value = "".join(leaf.itertext()).strip()
                    row[key] = (row[key] + "; " if key in row and row[key] else "") + value
            rows.append(row)
        return rows
    raise SourceError("Supported export formats are CSV, XML and JSON; native plaintext is not yet validated",
                      "unsupported_format")


def _phase_values(raw):
    value = _norm(raw).upper()
    result = []
    early_pattern = r"EARLY\s*PHASE\s*1|EARLY_PHASE1|PHASE\s*0"
    if re.search(early_pattern, value):
        result.append("EARLY_PHASE1")
        value = re.sub(early_pattern, "", value)
    for number in range(1, 5):
        roman = ("I", "II", "III", "IV")[number - 1]
        if re.search(r"(?:\bPHASE\s*|(?<=[/;\-]))" + str(number) + r"\b", value) or \
           re.fullmatch(r"\s*" + str(number) + r"\s*", value) or \
           re.search(r"(?:\bPHASE\s+|(?<=[/\-]))" + roman + r"\b", value) or \
           re.search(r"(?<![A-Z0-9])(?:" + str(number) + "|" + roman + r")\s*[期相]", value):
            result.append("PHASE" + str(number))
    if value in {"NA", "N/A", "NOT APPLICABLE"}:
        result.append("NA")
    return list(dict.fromkeys(result))


class OfficialExportAdapter:
    """Search a supplied snapshot without claiming to have queried its source.

    field_map maps canonical keys (source_id,title,...) to exact source headers.
    The input is never edited. Cursor resumes only the identical expanded bytes.
    """
    version = "1.0"

    def __init__(self, source, path, *, origin_url, captured_at, rights_authorized=False,
                 field_map=None, format=None, encoding="utf-8-sig"):
        if source not in _POLICIES or not _POLICIES[source].get("importer"):
            raise ValueError("No export format is implemented for this source")
        self.name = source
        self.path = Path(path)
        self.origin_url = _safe_url(origin_url)
        if not self.origin_url:
            raise ValueError("An explicit HTTP(S) source URL is required")
        try:
            stamp = dt.datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
        except (ValueError, AttributeError) as exc:
            raise ValueError("A capture timestamp with timezone is required") from exc
        if stamp.tzinfo is None:
            raise ValueError("Capture timestamp must include its timezone")
        self.captured_at = stamp.isoformat()
        self.rights_authorized = rights_authorized is True
        self.field_map = dict(field_map or {})
        if set(self.field_map) - set(_ALIASES):
            raise ValueError("Unknown canonical field in export mapping")
        self.format, self.encoding = format, encoding
        self.capabilities = dict(mode="authorised_export_import", scope="supplied_file_only",
                                 live_database_integration=False, source_policy=_POLICIES[source]["mode"])

    def _value(self, row, name):
        if name in self.field_map:
            return _string(row.get(self.field_map[name]))
        normalized = {_key(k): v for k, v in row.items()}
        for alias in _ALIASES[name]:
            value = normalized.get(_key(alias))
            if value is not None and _string(value):
                return _string(value)
        return ""

    def _record(self, row, snapshot):
        source_id, title = self._value(row, "source_id"), self._value(row, "title")
        if not source_id or not title:
            raise ValueError("Export row lacks identifier/title")
        identifiers = registry_identifiers(source_id + "; " + self._value(row, "secondary_ids"))
        known_format = bool(identifiers)
        if self.name not in _REGULATORS and not identifiers:
            identifiers[self.name + "_record"] = [source_id]
        if self.name in _REGULATORS:
            identifiers[self.name + "_registration"] = [source_id]
        countries = [x.strip() for x in re.split(r"[;|]", self._value(row, "countries")) if x.strip()]
        countries = [COUNTRIES.get(x.upper(), x) for x in countries]
        country_status = self._value(row, "country_status")
        if not countries and country_status:
            # CTIS stores 'country: status'. Unrecognised plain text is retained,
            # never labelled as a country merely because it occurs in the title.
            countries = [x.strip().split(":", 1)[0].strip()
                         for x in re.split(r"[;|\n]", country_status) if ":" in x]
        phases = _phase_values(self._value(row, "phases"))
        dates = {key: _date(self._value(row, key)) for key in _DATE_KEYS}
        dates = {k: v for k, v in dates.items() if v}
        record_url = _safe_url(self._value(row, "url"))
        links = []
        result_url = _safe_url(self._value(row, "results_url"))
        if result_url:
            links.append({"relation": "reported_results", "url": result_url,
                          "access": "linked_not_downloaded"})
        return Record(
            source=self.name, source_id=source_id,
            kind="regulatory_product" if self.name in _REGULATORS else "trial",
            title=title, url=record_url or self.origin_url,
            identifiers=identifiers, abstract=self._value(row, "abstract"),
            countries=countries, phases=phases, dates=dates, links=links,
            retrieved_at=self.captured_at, source_version=snapshot,
            metadata={"import_origin_url": self.origin_url, "import_sha256": snapshot,
                      "source_register": self._value(row, "source_register"),
                      "record_url_present": bool(record_url), "status": self._value(row, "status"),
                      "primary_id_format": "recognised" if known_format else "opaque_source_specific",
                      "interventions": self._value(row, "interventions"),
                      "conditions": self._value(row, "conditions"),
                      "phase_original": self._value(row, "phases"),
                      "country_status_original": country_status,
                      "protocol_id": self._value(row, "protocol_id"),
                      "language": self._value(row, "language"),
                      "country_role": "recruitment_site" if self.name not in _REGULATORS else "not_assigned",
                      "coverage_scope": "supplied_export_only", "export_fields": row})

    def search(self, query, cursor=None):
        policy = _POLICIES[self.name]
        if policy.get("permission_required") and not self.rights_authorized:
            raise SourceError("Permission for intended use must be established before importing this source: " +
                              policy["limitations"], "restricted_terms")
        if self.name in _MAPPING_REQUIRED and not {"source_id", "title"} <= self.field_map.keys():
            raise SourceError("This national export schema requires explicit source_id/title column mapping",
                              "schema_mapping_required")
        if self.name in _REGULATORS and (query.countries or query.phases):
            raise SourceError("Trial site/phase filters do not apply to a regulatory export", "unsupported_filter")
        try:
            text, suffix, snapshot = _load_bytes(self.path, self.encoding)
            rows = _parse_rows(text, (self.format or suffix.lstrip(".")).casefold())
        except SourceError:
            raise
        except (OSError, ValueError, zipfile.BadZipFile, EOFError) as exc:
            raise SourceError("Cannot read the supplied export: " + str(exc), "invalid_export") from exc
        records, exclusions, match = [], Counter(), _matcher(query)
        country_filter = {_norm(COUNTRIES.get(x.upper(), x)) for x in query.countries}
        try:
            phase_filter = {PHASES[x.upper()] for x in query.phases}
        except KeyError as exc:
            raise SourceError("Unknown phase filter", "unsupported_filter") from exc
        for row in rows:
            try:
                if not isinstance(row, dict):
                    raise ValueError("Row is not an object")
                record = self._record(row, snapshot)
            except (TypeError, KeyError, ValueError, AttributeError):
                exclusions["invalid_export_record"] += 1
                continue
            if not match(" ".join([record.title, record.abstract, record.source_id,
                                   self._value(row, "public_title"), self._value(row, "interventions"),
                                   self._value(row, "conditions"), self._value(row, "secondary_ids")])):
                exclusions["query_not_matched"] += 1
                continue
            if country_filter and not country_filter.intersection(_norm(x) for x in record.countries):
                exclusions["country_missing" if not record.countries else "country_not_matched"] += 1
                continue
            if phase_filter and not phase_filter.intersection(record.phases):
                exclusions["phase_missing" if not record.phases else "phase_not_matched"] += 1
                continue
            field = "published" if query.date_field == "first_posted" else query.date_field
            valid_date = _date_matches(record.dates.get(field), query)
            if valid_date is not True:
                exclusions["date_missing" if valid_date is None else "outside_date_interval"] += 1
                continue
            records.append(record)
        return _local_page(records, len(rows), exclusions, query, cursor, snapshot,
                           ["total is the supplied export size; source-wide remaining records are unknown.",
                            "Importer readiness and file replay do not establish native database integration.",
                            "No source record is inferred absent because it is missing from this export."])
