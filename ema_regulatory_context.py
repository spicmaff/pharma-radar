"""Read-only EU regulatory context, corroborated against official product pages."""
from datetime import date
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO
import os
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlsplit

from retrieval_coverage.models import Query, SourceError
from retrieval_coverage.registries import EMAAdapter, EMA_URL, _date
from retrieval_coverage.transport import HttpTransport


FIELDS = (
    ("opinion", "opinion_adopted_date", "Opinion adopted", "chmp_opinion"),
    ("approved", "marketing_authorisation_date", "Marketing authorisation issued", "eu_marketing_authorisation"),
)


class ProductPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values=[]
        self.opinions=[]

    def handle_data(self, data):
        value=" ".join(data.split())
        if value:
            self.values.append(value)

    def handle_starttag(self, tag, attrs):
        if tag=="a":
            href=dict(attrs).get("href") or ""
            if re.fullmatch(r"/en/documents/smop-initial/[a-z0-9-]+_en.pdf",href):
                self.opinions.append(urljoin(EMA_URL,href))

    def field(self, label):
        values={self.values[i+1] for i,v in enumerate(self.values[:-1]) if v==label}
        return values.pop() if len(values)==1 else None


def _key(value):
    return " ".join(str(value or "").split()).casefold()


def _opinion_details(pages, product, ingredients):
    """Material from a single, already verified positive opinion, with page-local quotes."""
    result = {}
    first = pages[0]
    name = re.escape(product)
    applicant = re.findall(r"\bThe applicant for this medicinal product is ([^.!?]{2,180})\.", first, re.I)
    if len(applicant) == 1:
        result["applicant"] = {"page": 1, "text": applicant[0]}
    active = re.findall(r"\bThe active substance of "+name+r" is ([^.,;]{2,150})(?:,|\.)", first, re.I)
    if len(active) == 1 and _key(active[0]) in {_key(v) for v in ingredients if v}:
        result["active_substance"] = {"page": 1, "text": active[0]}
    doc_ids = set(re.findall(r"\bEMA/CHMP/[0-9]+/[0-9]{4}\b", first))
    if len(doc_ids) != 1:
        return result
    sections = []
    for index, text in enumerate(pages):
        if "The full indication is:" not in text:
            continue
        if set(re.findall(r"\bEMA/CHMP/[0-9]+/[0-9]{4}\b", text)) != doc_ids:
            return result
        found = re.findall(r"The full indication is:\s*(.{10,3000}?)\s+(?:"+name+
                           r" should be administered\b|Detailed recommendations for the use of this product\b)", text, re.I)
        if len(found) != 1 or text.count("The full indication is:") != 1:
            return result
        quote = found[0]
        indicated = re.findall(r"(?<!\w)([\w®-]+) is indicated for\b", quote, re.I)
        if not indicated or not all(_key(v)==_key(product) for v in indicated) or not quote.endswith("."):
            return result
        sections.append({"page": index+1, "text": quote, "locator": "The full indication is:"})
    if len(sections) == 1:
        result["recommended_indications"] = sections[0]
    return result


def _opinion_direction(page, product, day, transport):
    links=list(dict.fromkeys(page.opinions))
    if len(links)!=1:
        return None
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError:
        return None
    try:
        response=transport.get(links[0],source="ema",min_interval=1,ttl=43200)
        if len(response.body)>1_000_000 or not response.body.startswith(b"%PDF-"):
            return None
        pdf=PdfReader(BytesIO(response.body))
        if len(pdf.pages)>8 or not pdf.pages:
            return None
        text=" ".join((pdf.pages[0].extract_text(extraction_mode="plain") or "").split())
        stamp=date.fromisoformat(day)
        day_pattern=r"0?"+str(stamp.day)+r"\s+"+stamp.strftime("%B %Y")
        m=re.search(r"\bOn\s+"+day_pattern+r",?\s+the Committee for Medicinal Products for Human Use\s*"
                    r"\(CHMP\)\s+adopted a (positive|negative) opinion\b",text,re.I)
        if not m:return None
        sentence=re.split(r"\.\s+(?=[A-Z])",text[m.start():m.start()+700],maxsplit=1)[0]
        if not re.search(r"\b"+re.escape(product)+r"(?:\d+)?\b",sentence,re.I):
            return None
        details = {}
        if m[1].lower() == "positive" and re.search(
                r"\b(?:medicinal product|medicine)\s+"+re.escape(product)+r"(?:\d+)?\b", sentence, re.I):
            pages = [text, *[" ".join((p.extract_text(extraction_mode="plain") or "").split()) for p in pdf.pages[1:]]]
            if all(len(v) <= 40_000 for v in pages):
                details = _opinion_details(pages, product, [page.field("Active substance"), page.field("International non-proprietary name (INN) or common name")])
        return dict(value=m[1].lower(),url=links[0],page=1,sha256=sha256(response.body).hexdigest(),**details,
                    fetched_at=response.receipt.get("fetched_at"),locator="dated CHMP opinion in opening paragraph")
    except (OSError,ValueError,KeyError,TypeError,SourceError,PdfReadError):
        return None


def _product(row, names, start, end, transport):
    allowed={_key(v) for v in names}
    item=dict(product=row.title,product_id=row.source_id,source_url=row.url,events=[],gaps=[],
              catalogue_url=EMA_URL,catalogue_sha256=row.metadata["raw_sha256"],
              catalogue_fetched_at=row.retrieved_at)
    url=urlsplit(row.url)
    if url.scheme!="https" or url.hostname!="www.ema.europa.eu" or not re.fullmatch(r"/en/medicines/human/EPAR/[\w-]+",url.path):
        item["gaps"].append("official_epar_url_unresolved");return item
    try:
        response=transport.get(row.url,source="ema",min_interval=1,ttl=43200)
        if len(response.body)>2_000_000:raise ValueError("EPAR exceeds bounded size")
        page=ProductPage();page.feed(response.text)
    except (SourceError,ValueError,TypeError):
        item["gaps"].append("epar_page_unavailable");return item
    if page.field("EMA product number")!=row.source_id or _key(page.field("Name of medicine"))!=_key(row.title):
        item["gaps"].append("epar_product_identity_unconfirmed");return item
    native={_key(page.field(k)) for k in ("Name of medicine","Active substance","International non-proprietary name (INN) or common name")}
    if not (native & allowed):
        item["gaps"].append("requested_name_not_on_epar");return item
    item.update(epar_sha256=sha256(response.body).hexdigest(),epar_fetched_at=response.receipt.get("fetched_at"))
    for field, catalogue_field, epar_field, kind in FIELDS:
        raw=page.field(epar_field); recorded=row.dates.get(field)
        if not recorded or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",recorded) or _date(raw)!=recorded:
            item["gaps"].append(kind+"_date_unconfirmed");continue
        if not start<=recorded<=end:
            continue
        event=dict(kind=kind,date=recorded,source_fields=[catalogue_field,epar_field])
        if kind=="chmp_opinion":
            direction=_opinion_direction(page,row.title,recorded,transport)
            event["direction"]=direction["value"] if direction else None
            if direction:event["dated_opinion_source"]=direction
            else:item["gaps"].append("opinion_direction_unverified")
        item["events"].append(event)
    if not item["events"]:
        item["gaps"].append("no_corroborated_catalogue_event_in_requested_window")
    return item


def attach(record, directory, *, transport=None, cancelled=None):
    scope=(record.get("semantic_query") or {}).get("retrieval") or {}
    names=scope.get("products") or []
    if len(names)!=1 or "EU" not in (scope.get("countries") or []) or "regulatory" not in scope.get("event_classes",[]):
        return
    start,end=scope["start"],scope["end"]
    if transport is None:
        transport=HttpTransport(Path(directory)/"integrated-research"/"http-cache",
            offline=os.environ.get("RADAR_RESEARCH_NETWORK","1")!="1",timeout=5,retries=0,
            max_requests=3,deadline=time.monotonic()+16,cancelled=cancelled)
    before=getattr(transport,"network_attempts",0)
    old_notes=(record.get("eu_regulatory_context") or {}).get("notes",[])
    out=dict(source="EMA",jurisdiction="EU",products=names,window=[start,end],records=[],gaps=[],
             historical_status_verified=False,clinical_claims_admitted=False,world_recall=None)
    try:
        # Lookup by exact product across the current index, then date-filter
        # each corroborated action individually. A later EC decision must not
        # discard an earlier CHMP opinion or imply an earlier authorisation.
        page=EMAAdapter(transport).search(Query(names[0],page_size=100))
        candidates=[r for r in page.records if _key(names[0]) in
                    {_key(r.title),_key(r.metadata.get("active_substance")),_key(r.metadata.get("inn"))}]
        out["catalogue_source_version"]=page.source_version
        out["matching_records_in_page"]=len(candidates)
        if not page.exhausted:
            out["gaps"].append("catalogue_search_page_incomplete")
        if len(candidates)==1:
            out["records"].append(_product(candidates[0],names,start,end,transport))
        else:
            out["gaps"].append("multiple_products_require_separate_identity" if candidates else "no_exact_catalogue_product")
    except (SourceError,ValueError,TypeError,KeyError) as exc:
        out["gaps"].append("catalogue_unavailable")
        out["source_error"]=getattr(exc,"category",type(exc).__name__)
    out["http_attempts"]=getattr(transport,"network_attempts",0)-before
    out["capture_basis"]="current official catalogue and EPAR; positive or negative opinion requires dated CHMP document"
    record["eu_regulatory_context"]=out
    rows=record.setdefault("source_coverage",[])
    rows[:]=[r for r in rows if not (r.get("country")=="EU" and r.get("source")=="EMA" and r.get("channel")=="regulatory")]
    events=[(product,event) for product in out["records"] for event in product["events"]]
    rows.append(dict(country="EU",source="EMA",channel="regulatory",scope="centralised_products_catalogue_and_epar",
                     status="unavailable" if "catalogue_unavailable" in out["gaps"] else "partial",
                     loaded=None if "catalogue_unavailable" in out["gaps"] else len(out["records"]),
                     confirmed_dated_events=len(events),source_version=out.get("catalogue_source_version")))
    notes=[]
    statements=[]
    for product,event in events:
        if event["kind"]=="chmp_opinion":
            kind={"positive":"положительное заключение CHMP","negative":"отрицательное заключение CHMP"}.get(event["direction"],"заключение CHMP, направление не подтверждено")
        else:kind="выдано разрешение ЕС на обращение"
        statement=product["product"]+" · "+event["date"]+" · "+kind+"."
        document = event.get("dated_opinion_source") or {}
        for key, label in (("applicant", "Заявитель"), ("active_substance", "Действующее вещество"),
                           ("recommended_indications", "Показания, рекомендованные CHMP")):
            if key in document:
                fact = document[key]
                statement += " " + label + " (стр. " + str(fact["page"]) + "): " + fact["text"].rstrip(".") + "."
        statements.append(statement)
        notes.append(statement+" "+product["source_url"])
    for product in out["records"]:
        if any(e["kind"]=="chmp_opinion" for e in product["events"]) and not any(e["kind"]=="eu_marketing_authorisation" for e in product["events"]):
            statements.append("Разрешение ЕС в запрошенном временном окне не подтверждено.")
    if not events:
        notes.append("EMA: на заданный период датированные события не подтверждены. Это не устанавливает отсутствие иных регуляторных действий.")
    out["summary"]=" ".join(statements) if events else notes[-1]
    out["notes"]=notes
    existing=record.setdefault("notes",[])
    record["notes"]=[v for v in existing if v not in old_notes]+notes


def append_summary(record):
    value=(record.get("eu_regulatory_context") or {}).get("summary")
    if not value or record.get("state")!="done":
        return
    summary=record.get("summary") or ""
    if value not in summary:
        record["summary"]=(summary+" "+value).strip()
