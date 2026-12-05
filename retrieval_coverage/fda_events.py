"""Verified original FDA CBER approvals from public snapshots.

A current catalogue and Purple Book index only select candidates. An original
BLA /0 approval letter establishes the event. Product-bound original passages,
not whole review text or current indications, establish downstream selectors.
"""
from collections import Counter
from copy import deepcopy
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin,urlsplit
import csv,hashlib,io,json,re,unicodedata

from .models import Query,Record,Page,SourceError,digest
VERSION="fda-original-approval/1.4"
DOWNLOADS="https://purplebooksearch.fda.gov/downloads"
MONTHS={name.lower():i for i,name in enumerate(("January","February","March","April","May","June","July","August","September","October","November","December"),1)}
DATE_RE=r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}"
BODY_LIMIT=5*1024*1024
FIELDS=("Applicant","BLA Number","Proprietary Name","Proper Name","Approval Date","Submission Type","Supplement Number","Center")
PROOF_SCHEMA="fda-original-approval-proof/1"

def _norm(s):
    return "".join(c for c in unicodedata.normalize("NFKC",str(s)).casefold() if c.isalnum())
def _compact(s):return " ".join(str(s).replace("\u00a0"," ").split())
def _day(s):
    try:return datetime.strptime(_compact(s),"%B %d, %Y").date().isoformat()
    except ValueError:return None
def _name_pattern(s):
    parts=re.findall(r"[\w]+",unicodedata.normalize("NFKC",s),re.UNICODE)
    return r"(?<!\w)"+r"[\s\-‐‑–—]+".join(re.escape(p) for p in parts)+r"(?!\w)" if parts else r"(?!x)x"
def _has_name(s,name):return bool(name and re.search(_name_pattern(name),s,re.I))
def _official(url,hosts=("www.fda.gov","fda.gov")):
    p=urlsplit(url)
    return p.scheme=="https" and p.hostname in hosts and not p.username and not p.password and p.port in (None,443)

class PublicHTML(HTMLParser):
    def __init__(self):
        super().__init__();self.links=[];self.fragments=[];self._link=None;self._parts=[];self._skip=0
    def handle_starttag(self,tag,attrs):
        if tag in {"script","style"}:self._skip+=1
        if self._skip:return
        if tag in {"p","div","li","h1","h2","h3","br","tr"}:self.fragments.append("\n")
        if tag=="a":self._link=dict(attrs).get("href");self._parts=[]
    def handle_endtag(self,tag):
        if tag in {"script","style"}:self._skip=max(0,self._skip-1);return
        if self._skip:return
        if tag=="a" and self._link is not None:
            self.links.append({"href":self._link,"label":_compact(" ".join(self._parts))});self._link=None;self._parts=[]
        if tag in {"p","div","li","h1","h2","h3","tr"}:self.fragments.append("\n")
    def handle_data(self,data):
        if not self._skip:
            self.fragments.append(data)
            if self._link is not None:self._parts.append(data)
    @property
    def text(self):return "\n".join(_compact(x) for x in "".join(self.fragments).splitlines() if _compact(x))

def parse_purplebook(body):
    """Use the full database section, never the monthly changes section."""
    if len(body)>12*1024*1024:raise SourceError("Purple Book byte bound","response_budget")
    try:rows=list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))
    except (UnicodeError,csv.Error) as e:raise SourceError("Invalid Purple Book CSV","invalid_response") from e
    headers=[i for i,row in enumerate(rows) if set(FIELDS).issubset(set(row))]
    if len(headers)!=2:raise SourceError("Purple Book two-section schema changed","invalid_response")
    start=headers[-1];columns=rows[start]
    if len(set(columns))!=len(columns):raise SourceError("Duplicate Purple Book columns","invalid_response")
    values=[]
    for i,row in enumerate(rows[start+1:],start+2):
        if not any(row):continue
        if len(row)!=len(columns):raise SourceError("Purple Book row width changed","invalid_response")
        value=dict(zip(columns,row))
        if not re.fullmatch(r"\d{6}",value["BLA Number"]):raise SourceError("Invalid Purple Book BLA","invalid_response")
        values.append(dict(value,csv_row=i))
    return values

def choose_download(html,url=DOWNLOADS):
    parser=PublicHTML();parser.feed(html);choices=[]
    for item in parser.links:
        link=urljoin(url,item["href"])
        m=re.search(r"/PurpleBook/(20\d\d)/purplebook-search-([a-z]+)-data-download\.csv$",link,re.I)
        if m and m.group(2).lower() in MONTHS and _official(link,("www.accessdata.fda.gov",)):
            choices.append(((int(m.group(1)),MONTHS[m.group(2).lower()]),link))
    if not choices:raise SourceError("No official Purple Book CSV link","invalid_response")
    return sorted(set(choices))[-1][1]

def catalogue_names(title):
    match=re.fullmatch(r"\s*(.*?)\s*\((.*)\)\s*",title)
    if not match:
        return title,""
    trade, proper=match.groups()
    # OTP sometimes annotates the official proper name with a bracketed
    # development shorthand. The stripped proper name must still match the
    # Purple Book and product detail, and be present in the original letter.
    annotation=re.fullmatch(r"(.+?)\s+\[([A-Za-z0-9]{1,8}(?:-[A-Za-z0-9]{1,8}){1,2})\]",proper)
    if annotation:
        proper=annotation.group(1)
    return trade,proper

def index_catalogue(catalogue,rows,since,until):
    """Exact source-name joins are candidates; detail+letter must verify BLA."""
    original=[r for r in rows if r["Center"].strip()=="CBER" and
              r["Submission Type"].strip()=="Original" and r["Supplement Number"].strip() in {"","0"}]
    queued=[];excluded=Counter()
    for product in catalogue:
        trade,proper=catalogue_names(product.title)
        matches=[r for r in original if (_norm(r["Proprietary Name"])==_norm(trade) and _norm(trade)) and
                 (not proper or _norm(r["Proper Name"])==_norm(proper))]
        blas={r["BLA Number"] for r in matches}
        if len(blas)==1:
            dated=[(d,r) for r in matches if (d:=_day(r["Approval Date"]))]
            if dated:
                day,row=min(dated,key=lambda v:v[0])
                queued.append(dict(product=product.to_dict(),index_row=row,index_date=day,join="exact_trade_and_proper_name"))
                continue
        queued.append(dict(product=product.to_dict(),index_row=None,index_date=None,join="unresolved_requires_product_detail"))
    # The index is a priority hint. Real official index/letter date conflicts
    # exist; never discard an event without inspecting its original document.
    def priority(row):
        day=row["index_date"]
        rank=1 if day is None else 0 if (not since or day>=since) and (not until or day<=until) else 2
        return rank,day or "",row["product"]["source_id"]
    queued.sort(key=priority)
    return queued,excluded

def parse_detail(html,url):
    parser=PublicHTML();parser.feed(html);text=parser.text
    def field(name,next_labels):
        pattern=re.escape(name)+r"\s*:\s*(.+?)(?=\s*(?:"+ "|".join(re.escape(x) for x in next_labels)+r")\s*:|\n\s*(?:Product Information|Supporting Documents)|$)"
        m=re.search(pattern,text,re.I|re.S)
        return _compact(m.group(1)) if m else None
    blas=set(re.findall(r"\bSTN\s*:\s*(?:BL[A]?\s*)?(\d{6})\b",text,re.I))
    if len(blas)>1:raise SourceError("FDA product identity has conflicting STN values","unverified_identity")
    bla=next(iter(blas),None)
    proper=field("Proper Name",["Tradename","Trade Name","Manufacturer","Indication","Indications"])
    trade=field("Tradename",["Manufacturer","Indication","Indications"]) or field("Trade Name",["Manufacturer","Indication","Indications"])
    if not bla or not proper or not trade:raise SourceError("FDA product identity fields missing","unverified_identity")
    links=[]
    for item in parser.links:
        target=urljoin(url,item["href"])
        if not _official(target):continue
        if not (urlsplit(target).path.startswith("/media/") or urlsplit(target).path.lower().endswith(".pdf")):continue
        m=re.match("("+DATE_RE+r")\s+(?:Original\s+)?Approval Letter\b",item["label"],re.I)
        links.append(dict(url=target,label=item["label"],date=_day(m.group(1)) if m else None,
                          document_kind="approval_letter" if m else "regulatory_review" if "summary basis for regulatory action" in item["label"].casefold() else "other"))
    letters=sorted([x for x in links if x["document_kind"]=="approval_letter" and x["date"]],key=lambda x:x["date"])
    return dict(bla=bla,proper_name=proper,trade_name=trade,text=text,source_url=url,letters=letters,
                reviews=[x for x in links if x["document_kind"]=="regulatory_review"])

def extract_pdf(body,*,url,receipt,control=None):
    if len(body)>BODY_LIMIT or not body.startswith(b"%PDF-"):raise SourceError("Invalid or oversized regulatory PDF","invalid_response")
    try:import pypdf
    except ImportError as e:raise SourceError("pypdf is not installed; no PDF content asserted","pdf_parser_unavailable") from e
    try:
        reader=pypdf.PdfReader(io.BytesIO(body),strict=True)
        if len(reader.pages)>200:raise ValueError("PDF page bound")
        pages=[]
        for i,page in enumerate(reader.pages):
            if i>=12:break
            if control:control()
            contents=page.get_contents()
            if contents and len(contents.get_data())>5*1024*1024:raise ValueError("PDF stream bound")
            text=page.extract_text() or ""
            if len(text)>40000:raise ValueError("PDF page text bound")
            pages.append(dict(page=i+1,text=text))
    except SourceError:raise
    except Exception as e:raise SourceError("Regulatory PDF cannot be extracted: "+type(e).__name__,"invalid_response") from e
    if not pages or not pages[0]["text"].strip():raise SourceError("Regulatory PDF has no verifiable text layer","unverified_document")
    sha=hashlib.sha256(body).hexdigest()
    if receipt.get("sha256")!=sha:raise SourceError("PDF receipt checksum mismatch","cache_corrupt")
    return dict(schema="public-regulatory-pdf-text/1",url=url,sha256=sha,receipt=deepcopy(receipt),
                parser="pypdf",parser_version=pypdf.__version__,document_pages=len(reader.pages),
                extracted_pages=len(pages),truncated=len(reader.pages)>len(pages),pages=pages)

def _evidence(pdf,page,text,kind):
    whole=next(p["text"] for p in pdf["pages"] if p["page"]==page)
    start=whole.find(text)
    if start<0:raise ValueError("Evidence text is not an exact extracted-page span")
    return dict(source_url=pdf["url"],source_sha256=pdf["sha256"],page=page,start=start,end=start+len(text),
                text=text,locator=f"PDF page {page}, extracted text [{start}:{start+len(text)}]",kind=kind)

def _paragraphs(pdf):
    for page in pdf["pages"]:
        for match in re.finditer(r"[^\n]*(?:\n(?!\s*\n)[^\n]*)*",page["text"]):
            text=match.group(0)
            if text.strip():yield page["page"],text

def _header(pdf):
    text=pdf["pages"][0]["text"]
    return text.split("Dear ",1)[0][:2200]

def verify_letter(pdf,identity,expected_date=None):
    header=_header(pdf)
    stn=re.search(r"\b(?:STN\s*:?\s*(?:BL[A]?\s*)?|BL[A]?\s+)(\d{6})\s*/\s*0\b",header,re.I)
    if not stn or stn.group(1)!=identity["bla"]:raise SourceError("Original BLA /0 identity not established","unverified_original_approval")
    if not re.search(r"\bBLA\s+(?:ACCELERATED\s+)?APPROVAL\b",header,re.I) or re.search(r"\bSUPPLEMENT(?:AL)?\b",header,re.I):
        raise SourceError("Document does not establish original BLA approval","unverified_original_approval")
    date_match=re.search(DATE_RE,header,re.I);day=_day(date_match.group(0)) if date_match else None
    if not day or (expected_date and day!=expected_date):raise SourceError("Approval date conflicts with source index/anchor","unverified_original_approval")
    proper=identity["proper_name"]
    first="\n".join(p["text"] for p in pdf["pages"][:2])
    if not _has_name(first,proper):raise SourceError("Proper product name absent from original approval","unverified_identity")
    indications=[];descriptions=[];associated=[]
    for page,text in _paragraphs(pdf):
        if page>2:continue
        compact=_compact(text)
        if _has_name(text,proper) and re.search(r"\bindicated for\b",compact,re.I):
            indications.append(_evidence(pdf,page,text,"original_indication"))
        limit=re.search(r"\bindicated for\b",text,re.I)
        definition=text[:limit.start()] if limit else text
        if _has_name(definition,proper) and re.search(r"\b(?:is|which is)\b",definition,re.I) and re.search(r"\b(?:directed|autologous|allogeneic|cells?|gene|genetically)\b",definition,re.I):
            descriptions.append(_evidence(pdf,page,definition,"product_description"))
        elif _has_name(text,identity["trade_name"]) and re.search(r"may label your product with (?:the )?proprietary name",compact,re.I):
            descriptions.append(_evidence(pdf,page,text,"licensed_product_presentation"))
        if "review of this product was associated" in compact.lower():
            associated.extend(re.findall(r"\bNCT\d{8}\b",text,re.I))
    if not indications:raise SourceError("Original indication passage is not bound to the product","unverified_document")
    return dict(bla=identity["bla"],proper_name=proper,trade_name=identity["trade_name"],approval_date=day,
                regulatory_action="initial_approval",action_evidence=_evidence(pdf,1,header,"original_approval_action"),
                date_evidence=_evidence(pdf,1,date_match.group(0),"approval_date"),
                bla_evidence=_evidence(pdf,1,stn.group(0),"original_bla"),indication_evidence=indications,
                description_evidence=descriptions,associated_ncts=sorted(set(x.upper() for x in associated)))

def review_identity(pdf,event):
    header=_header(pdf)
    stn=re.search(r"\b(?:BLA(?:/NDA)?\s*)?(?:STN\s*#?\s*:?)?\s*(\d{6})\s*/\s*0\b",header,re.I)
    dates=re.findall(DATE_RE,header,re.I)
    day=_day(dates[0]) if dates else None
    original_stn=bool(stn and stn.group(1)==event["bla"])
    # Some original SBRA headers print only BLA #, omitting /0. They may
    # supply product properties only when co-dated with an independently
    # verified original BLA /0 letter for the exact same product and BLA.
    bare=re.search(r"\bBLA(?:/NDA)?\s*(?:STN\s*)?(?:#|Number|No\.?)?\s*:?\s*(\d{6})(?!\d)(?!\s*/)",header,re.I)
    codated_review=bool(not stn and bare and bare.group(1)==event["bla"]
        and day==event["approval_date"] and event.get("regulatory_action")=="initial_approval"
        and re.search(r"\bsummary\s+basis\s+for\s+regulatory\s+action\b",header,re.I)
        and re.search(r"\b(?:STN\s*:?\s*(?:BL[A]?\s*)?|BL[A]?\s+)"+re.escape(event["bla"])+r"\s*/\s*0\b",
                      event.get("action_evidence",{}).get("text",""),re.I))
    if not (original_stn or codated_review) or not day or day>event["approval_date"] or re.search(r"\bsupplement(?:al)?\b",header,re.I):
        raise SourceError("Review is not an original dated BLA-bound document","unverified_document")
    proper_field=re.search(r"(?im)^[ \t]*Proper\s+Name[ \t]*:[ \t]*([^\n]+)",header)
    if proper_field and _norm(proper_field.group(1))!=_norm(event["proper_name"]):
        raise SourceError("Review declared proper-name field conflicts with original letter","unverified_identity")
    if (codated_review and not proper_field) or not _has_name(header,event["proper_name"]):
        raise SourceError("Review product identity mismatch","unverified_identity")
    return dict(schema="original-review-product-binding/1",
        basis="explicit_review_bla_zero" if original_stn else "paired_original_letter_and_codated_sbra",
        bla=event["bla"],proper_name=event["proper_name"],review_date=day,
        review_sha256=pdf["sha256"],review_header_evidence=_evidence(pdf,1,header,"review_identity_header"),
        original_letter_sha256=event["action_evidence"]["source_sha256"],
        original_approval_date=event["approval_date"],
        original_action_evidence=deepcopy(event["action_evidence"]),
        approval_action_inferred_from_review=False,
        purpose="Product-property provenance only; original approval action remains bound to its BLA /0 letter")


def review_descriptions(pdf,event,*,detail=None):
    review_identity(pdf,event)
    header=_header(pdf)
    stn=re.search(r"\b(?:BLA(?:/NDA)?\s*)?(?:STN\s*#?\s*:?)?\s*(\d{6})\s*/\s*0\b",header,re.I)
    dates=re.findall(DATE_RE,header,re.I)
    day=_day(dates[0]) if dates else None
    if re.search(r"\bSUPPLEMENT(?:AL)?\b",header,re.I):
        raise SourceError("Supplemental review cannot establish the original product","unverified_document")
    if not _has_name(header,event["proper_name"]):raise SourceError("Review product identity mismatch","unverified_identity")
    binding=None
    if not stn:
        # Some official original SBRA headers print only BLA #:123456. The
        # original /0 approval letter remains mandatory, and this alternate
        # path additionally binds exact identity, same-day review, document
        # kind, action and the dated link on that same product page.
        bare=re.search(r"\bBLA\s*(?:#|Number|No\.?)?\s*:\s*(\d{6})(?!\d)(?!\s*/)",header,re.I)
        dated=re.search(r"\bDate\s*:\s*("+DATE_RE+r")",header,re.I)
        link=next((x for x in (detail or {}).get("reviews",[]) if _same_url(x["url"],pdf["url"])),None)
        anchor=re.match("("+DATE_RE+r")\s+Summary Basis for Regulatory Action\b",(link or {}).get("label",""),re.I)
        original=event.get("bla_evidence") or {}
        original_id=re.search(r"\b"+re.escape(event["bla"])+r"\s*/\s*0\b",original.get("text",""))
        valid=(bare and bare.group(1)==event["bla"] and dated
               and _day(dated.group(1))==event["approval_date"] and day==event["approval_date"]
               and re.search(r"\bSummary Basis for Regulatory Action\b",header,re.I)
               and re.search(r"\bRecommended Action\s*:\s*Approval\b",header,re.I)
               and re.search(r"\bProper Name\s*:\s*"+_name_pattern(event["proper_name"])+r"\s*(?:\n|$)",header,re.I)
               and detail and detail.get("bla")==event["bla"]
               and _norm(detail.get("proper_name",""))==_norm(event["proper_name"])
               and _norm(detail.get("trade_name",""))==_norm(event["trade_name"])
               and _official(detail.get("source_url",""))
               and anchor and _day(anchor.group(1))==event["approval_date"]
               and original_id and _official(original.get("source_url",""))
               and re.fullmatch(r"[a-f0-9]{64}",original.get("source_sha256","")))
        if not valid:
            raise SourceError("Review without /0 lacks exact same-day original-approval and product-page binding","unverified_document")
        binding={"basis":"same_day_SBRA_and_product_page_joined_to_original_BLA_0",
                 "bla":event["bla"],"proper_name":event["proper_name"],"approval_date":event["approval_date"],
                 "product_detail_url":detail["source_url"],"product_detail_link_label":link["label"],
                 "review_bla_evidence":_evidence(pdf,1,bare.group(0),"review_bla_identity"),
                 "review_date_evidence":_evidence(pdf,1,dated.group(0),"review_document_date"),
                 "original_bla_evidence":deepcopy(original)}
    elif stn.group(1)!=event["bla"] or not day or day>event["approval_date"]:
        raise SourceError("Review is not an original dated BLA /0 document","unverified_document")
    names=[event["proper_name"],event["trade_name"]];out=[]
    alternatives=[]
    for name in names:
        other=next((x for x in names if x!=name),name)
        alternatives.append(_name_pattern(name)+r"(?:[™®])?(?:\s*\(\s*"+_name_pattern(other)+r"\s*\))?")
    subject=re.compile(r"(?:^[ \t]*|(?<=[.!?])[ \t\r\n]+)(?:"+"|".join(alternatives)+r")\s+(?:is|consists|contains|comprises)\b",re.I|re.M)
    for page in pdf["pages"]:
        for match in subject.finditer(page["text"]):
            rest=page["text"][match.start():].lstrip();ending=re.search(r"\n\s*\n",rest)
            text=rest[:ending.start()] if ending else rest
            population=re.search(r"\b(?:indicated for|for the treatment of)\b",text,re.I)
            if population:text=text[:population.start()]
            # Keep the own-product definition, not following comparator, risk or patient sentences.
            boundary=re.search(r"(?<=[.;])\s+(?=[A-Z]|as such\b)",text)
            if boundary:text=text[:boundary.start()]
            compact=_compact(text)
            if re.search(r"\b(?:is not|does not)\b",compact[:250],re.I):continue
            if not re.search(r"\b(?:cell|cells|gene|genetically|autologous|allogeneic|antibody|antibodies|lymphocyte|lymphocytes)\b",compact,re.I):continue
            evidence=_evidence(pdf,page["page"],text,"product_description")
            if binding is not None:evidence["review_original_event_binding"]=deepcopy(binding)
            if evidence not in out:out.append(evidence)
    return out


def _explicit_car_t_description(text):
    """Require a literal T-cell CAR relation in the own-product passage.

    A chimeric receptor alone also occurs in non-T cellular products. Ambiguous
    mixed NK/T or negated descriptions remain unclassified for later review.
    """
    text=_compact(text).translate(str.maketrans({"‐":"-","‑":"-","–":"-","—":"-"}))
    if re.search(r"\bCAR[- ](?:NK|negative)\b|\b(?:natural killer|NK)[- ]cells?\b",text,re.I):
        return False
    if re.search(r"\b(?:no|not|without|non|absence of)[- ]+(?:[\w-]+\s+){0,4}(?:CAR[- ]T\b|CAR[- ]positive\b|chimeric antigen receptor\b)",text,re.I):
        return False
    patterns=(
        r"\bT[- ]cells? expressing (?:a |an )?chimeric antigen receptor\b",
        r"\bCAR[- ]T\b",
        r"\bCAR[- ]positive(?: viable)? T[- ]cells?\b",
        r"\bchimeric antigen receptor(?: \(CAR\))?(?:[- ](?:modified|transduced|engineered|positive))?[- ]T[- ]cells?\b",
        r"\bT[- ]cells? transduced with a retroviral vector containing a chimeric antigen receptor\b",
    )
    return any(re.search(pattern,text,re.I) for pattern in patterns)

def source_properties(event):
    evidence=event["description_evidence"]
    properties={"regulatory_action":{"value":"initial_approval","status":"verified","evidence":[event["action_evidence"]]},
                "approval_date":{"value":event["approval_date"],"status":"verified","evidence":[event["date_evidence"]]}}
    for origin in ("autologous","allogeneic"):
        matches=[x for x in evidence if re.search(r"\b"+origin+r"\b",x["text"],re.I)]
        if matches:
            if "cell_origin" in properties:properties.pop("cell_origin");break
            properties["cell_origin"]={"value":origin,"status":"verified","evidence":matches}
    targets=[]
    for item in evidence:
        for match in re.finditer(r"\b(CD\d+[A-Za-z]?|BCMA|DLL3|HER2|EGFR|PSMA)\s*\)?\s*[-‐‑–—]?\s*directed\b|\b(?:CAR|chimeric antigen receptor(?:\s*\(CAR\))?)\s+targeting\s+(CD\d+[A-Za-z]?|BCMA|DLL3|HER2|EGFR|PSMA)\b",item["text"],re.I):
            value=(match.group(1) or match.group(2)).upper()
            if value not in [r["value"] for r in targets]:targets.append(dict(value=value,status="verified",evidence=[item]))
    if targets:properties["targets"]=targets
    modalities=[]
    for item in evidence:
        text=_compact(item["text"])
        if _explicit_car_t_description(text):
            modalities.extend([dict(value="car_t",status="verified",evidence=[item]),dict(value="cell",status="verified",evidence=[item])])
        if re.search(r"tumou?r[- ]infiltrating (?:T[- ]?)?lymphocyte|\bTIL(?:s)?\b",text,re.I):
            modalities.extend([dict(value="til",status="verified",evidence=[item]),dict(value="cell",status="verified",evidence=[item])])
    if modalities:properties["modalities"]=list({x["value"]:x for x in modalities}.values())
    for value in properties.values():
        for entry in value if isinstance(value,list) else [value]:
            bound=entry["evidence"][0]
            entry.update(source_quote=bound["text"],source_locator=bound["locator"],
                         source_sha256=bound["source_sha256"],source_url=bound["source_url"])
    return properties

def _artifact(role,url,response):
    return dict(role=role,url=url,sha256=response.receipt["sha256"],receipt=deepcopy(response.receipt))
def _body(transport,url,source):
    response=transport.get(url,source=source,min_interval=1.0,ttl=86400)
    if response.receipt.get("status")!=200:raise SourceError("FDA source was not HTTP 200","unavailable")
    return response
def _blob(transport,response):
    return extract_pdf(response.body,url=response.receipt["url"],receipt=response.receipt,
                       control=getattr(transport,"_check_control",None))
def _need_review(event,scope):
    props=source_properties(event)
    if scope.get("cell_origin") and not props.get("cell_origin"):return True
    targets={x["value"].casefold() for x in props.get("targets",[])}
    if any(str(x).casefold() not in targets for x in scope.get("targets",[])):return True
    modalities={x["value"] for x in props.get("modalities",[])}
    if scope.get("modalities") and not modalities.intersection(scope["modalities"]):return True
    return False

def acquire_product(transport,selected,index_artifacts,scope):
    row=selected["product"];detail_response=_body(transport,row["url"],"fda_cber_product_details")
    detail=parse_detail(detail_response.text,row["url"])
    trade,proper=catalogue_names(row["title"])
    if _norm(detail["trade_name"])!=_norm(trade) or (proper and _norm(detail["proper_name"])!=_norm(proper)):
        raise SourceError("Catalogue/detail product identity mismatch","unverified_identity")
    index_row=selected["index_row"]
    if index_row and (detail["bla"]!=index_row["BLA Number"] or _norm(detail["proper_name"])!=_norm(index_row["Proper Name"])):
        raise SourceError("Purple Book/detail product identity mismatch","unverified_identity")
    dates=detail["letters"]
    if not dates:raise SourceError("No dated approval letter linked","unverified_original_approval")
    preferred=[x for x in dates if x["date"]==selected["index_date"]]
    link=(preferred or dates)[0]
    response=_body(transport,link["url"],"fda_cber_original_approval")
    pdf=_blob(transport,response)
    event=verify_letter(pdf,detail,link["date"])
    date_conflict=bool(selected["index_date"] and selected["index_date"]!=event["approval_date"])
    artifacts=[*deepcopy(index_artifacts),_artifact("product_detail",row["url"],detail_response),
               _artifact("original_approval",link["url"],response)]
    review_binding=None
    if date_conflict or _need_review(event,scope):
        candidates=[]
        for item in detail["reviews"]:
            m=re.match("("+DATE_RE+")",item["label"],re.I);day=_day(m.group(1)) if m else None
            if day and day>event["approval_date"]:continue
            candidates.append((day!=event["approval_date"],day is None,day or "",item))
        if candidates:
            review_link=sorted(candidates,key=lambda x:x[:3])[0][3]
            review_response=_body(transport,review_link["url"],"fda_cber_original_review")
            reviewed=_blob(transport,review_response)
            review_binding=review_identity(reviewed,event)
            event["description_evidence"].extend(review_descriptions(reviewed,event,detail=detail))
            review_dates=re.findall(DATE_RE,_header(reviewed),re.I)
            if date_conflict and (not review_dates or _day(review_dates[0])!=event["approval_date"]):
                raise SourceError("Conflicting index date not corroborated by original review","unverified_original_approval")
            artifacts.append(_artifact("original_review",review_link["url"],review_response))
        elif date_conflict:raise SourceError("Conflicting index date needs original review","unverified_original_approval")
    properties=source_properties(event)
    proof=dict(schema=PROOF_SCHEMA,status="verified",catalogue_row=deepcopy(row),
               index_row=deepcopy(index_row),index_date=selected["index_date"],join=selected["join"],
               index_date_conflict=dict(index=selected["index_date"],original_letter=event["approval_date"],
                    corroborated_by_original_review=True) if date_conflict else None,
               artifacts=artifacts,event=event,source_properties=properties,original_review_binding=review_binding,
               scope="original regulatory event for one source-identified BLA; not a clinical benefit or global product-identity assertion",
               historical_semantics="Original dated documents retrieved now; current catalogue/index only select candidates, not an as-of website reconstruction",
               parser_version=VERSION,clinical_claims_admitted=False)
    proof["proof_sha256"]=digest(proof)
    descriptions=event["description_evidence"]
    source_text="\n\n".join(dict.fromkeys(x["text"] for x in [event["action_evidence"],*descriptions,*event["indication_evidence"]]))
    return Record(source="fda_cber",source_id=f"BLA{event['bla']}/ORIG/{event['approval_date']}",
                  kind="regulatory_approval",title=event["trade_name"]+" ("+event["proper_name"]+")",
                  url=pdf["url"],identifiers={"fda_bla":[event["bla"]]},abstract=source_text,
                  countries=["US"],dates={"approved":event["approval_date"],"decision":event["approval_date"]},
                  retrieved_at=pdf["receipt"].get("fetched_at",""),source_version=proof["proof_sha256"],
                  links=[dict(relation="regulatory_original_approval",url=pdf["url"],access="downloaded_verified",
                              sha256=pdf["sha256"])]+[
                         dict(relation="associated_trial",url="https://clinicaltrials.gov/study/"+x,identifier=x,
                              access="linked_not_downloaded",clinical_effect_attribution=False) for x in event["associated_ncts"]],
                  metadata=dict(regulatory_event=proof,country_role="regulatory_jurisdiction",
                                raw_sha256=pdf["sha256"],regulatory_jurisdiction="US",
                                clinical_claims_admitted=False,source_text=source_text,
                                source_properties=properties))

def held_document_record(candidate,index_artifacts,error):
    """Preserve an unverified catalogue item without asserting an approval event.

    This is a context record, never a negative scientific match or a dated
    regulatory approval. Keeping it as a record lets the source cursor progress
    while the ordinary admission layer explicitly retains the unresolved item.
    """
    row=candidate["product"]
    hold=dict(schema="fda-document-hold/1",source_id=row["source_id"],url=row["url"],
        catalogue_title=row["title"],index_row=deepcopy(candidate.get("index_row")),
        index_date_hint=candidate.get("index_date"),join=candidate.get("join"),
        index_artifacts=deepcopy(index_artifacts),error=error.to_dict(),
        approval_event_verified=False,clinical_claims_admitted=False,
        retry_scope="Explicit source-product retry after source/parser availability changes; no automatic cursor cycle",
        meaning="Current catalogue/index context only; date/action/product properties remain unverified")
    catalogue=next(x for x in index_artifacts if x["role"]=="catalogue")
    return Record(source="fda_cber",source_id="DOCUMENT-HOLD:"+row["source_id"],
        kind="regulatory_document_hold",title=row["title"],url=row["url"],abstract="",
        countries=["US"],dates={},identifiers={},retrieved_at=catalogue["receipt"].get("fetched_at",""),
        source_version=digest(hold),metadata=dict(regulatory_hold=hold,
            raw_sha256=catalogue["sha256"],regulatory_jurisdiction="US",
            clinical_claims_admitted=False,regulatory_action_verified=False,
            scope="unverified source catalogue context, not an original approval"))

def search_initial_approvals(transport,query,cursor=None):
    """Bounded, resumable initial approvals; no global or undated expansion."""
    scope=query.options.get("semantic_scope") or {}
    if scope.get("regulatory_action")!="initial_approval":
        raise SourceError("Explicit initial-approval semantic scope required","unsupported_filter")
    if query.date_field not in {"approved","decision"} or not query.since or not query.until:
        raise SourceError("Initial FDA discovery requires a bounded approval-date interval","unsupported_filter")
    if query.countries or query.phases:raise SourceError("Trial site/phase is not a regulator event property","unsupported_filter")
    from .registries import FDACBERAdapter
    catalogue=FDACBERAdapter(transport).search(Query("",page_size=1000,options={"allow_empty":True}))
    if not catalogue.exhausted or catalogue.total!=len(catalogue.records):
        raise SourceError("FDA catalogue snapshot not fully accounted","invalid_response")
    catalogue_receipt=next((x for x in reversed(transport.receipts) if x.get("source")=="fda_cber" and x.get("sha256")),None)
    if not catalogue_receipt:raise SourceError("Catalogue receipt missing","invalid_response")
    downloaded=_body(transport,DOWNLOADS,"fda_purplebook_download_index")
    csv_url=choose_download(downloaded.text)
    response=_body(transport,csv_url,"fda_purplebook_csv")
    rows=parse_purplebook(response.body)
    selected,excluded=index_catalogue(catalogue.records,rows,query.since,query.until)
    # Product subjects can narrow the official catalogue by exact source names;
    # all other selectors are checked against original product-bound passages.
    subjects=scope.get("products") or []
    if subjects:
        kept=[]
        for candidate in selected:
            trade,proper=catalogue_names(candidate["product"]["title"])
            matched=any(_norm(x) in {_norm(trade),_norm(proper)} for x in subjects)
            if matched:kept.append(candidate)
            else:excluded["exact_source_product_not_matched"]+=1
        selected=kept
    version=digest(dict(version=VERSION,catalogue=catalogue_receipt["sha256"],purplebook=response.receipt["sha256"],query=query.to_dict()))
    if cursor:
        if not isinstance(cursor,dict) or cursor.get("schema")!="fda-original-cursor/1" or cursor.get("version")!=version:
            raise SourceError("FDA source snapshot or query changed during resume","snapshot_changed")
        offset=cursor.get("offset");prefiltered=bool(cursor.get("prefilter_accounted"))
        if type(offset) is not int or not 0<=offset<=len(selected):raise SourceError("Invalid FDA cursor","invalid_cursor")
    else:offset=0;prefiltered=False
    artifacts=[dict(role="catalogue",url=catalogue_receipt["url"],sha256=catalogue_receipt["sha256"],receipt=deepcopy(catalogue_receipt)),
               _artifact("purplebook_index",DOWNLOADS,downloaded),_artifact("purplebook_csv",csv_url,response)]
    records=[];local_excluded=Counter() if prefiltered else Counter(excluded)
    raw_count=0 if prefiltered else sum(excluded.values());warnings=[]
    stop=None;i=offset
    while i<len(selected) and i-offset<min(query.page_size,25):
        candidate=selected[i]
        try:
            record=acquire_product(transport,candidate,artifacts,scope)
            actual=record.dates["approved"]
            if not query.since<=actual<=query.until:
                local_excluded["verified_original_approval_outside_period"]+=1
            else:records.append(record)
            raw_count+=1;i+=1
        except SourceError as e:
            if e.category=="cancelled":raise
            # A global run budget cannot establish a product-level failure.
            # Preserve the pending offset; if nothing was returned, propagate
            # the budget error instead of returning an identical empty cursor.
            if e.category in {"time_budget","request_budget"}:
                if raw_count==0:raise
                stop=e;warnings.append(json.dumps(dict(source_id=candidate["product"]["source_id"],error=e.to_dict(),
                    admitted=False,pending_cursor_offset=i,budget_stop=True),ensure_ascii=False));break
            hold=held_document_record(candidate,artifacts,e)
            records.append(hold);raw_count+=1;i+=1
            warnings.append(json.dumps(dict(source_id=candidate["product"]["source_id"],error=e.to_dict(),
                admitted=False,held_record_id=hold.source_id,cursor_advanced=True),ensure_ascii=False))
    pending=i<len(selected)
    next_cursor=dict(schema="fda-original-cursor/1",version=version,offset=i,prefilter_accounted=True) if pending else None
    warnings.extend([
        "Scope is the current FDA OTP catalogue joined to the selected Purple Book full-database snapshot; withdrawn/absent historical products may be missing.",
        "Original approval letters, BLA /0 and original-date product passages are verified separately. Current labels are not historical indications.",
        "Candidate selectors require downstream source-scope verification; trial associations are links, not clinical outcomes.",
        "Document-hold records retain unknown source facts separately; catalogue pagination completion does not mean original approvals are all verified.",
        f"FDA catalogue rows={len(catalogue.records)}; pending original-document checks={len(selected)-i}; Purple Book CSV={csv_url}."])
    return Page(records=records,total=len(catalogue.records),next_cursor=next_cursor,exhausted=not pending,
                raw_count=raw_count,excluded=sum(local_excluded.values()),exclusion_reasons=dict(local_excluded),
                warnings=warnings,source_version=version)

def _same_url(left,right):
    from urllib.parse import parse_qsl
    a,b=urlsplit(left),urlsplit(right)
    return (a.scheme,a.hostname,a.path,sorted(parse_qsl(a.query,keep_blank_values=True)))==(b.scheme,b.hostname,b.path,sorted(parse_qsl(b.query,keep_blank_values=True)))

def verify_saved_proof(proof,cache_root):
    """Reconstruct event/properties from real content-addressed source bytes."""
    if not isinstance(proof,dict) or proof.get("schema")!=PROOF_SCHEMA or proof.get("status")!="verified":
        raise SourceError("Unverified FDA event proof","unverified_document")
    declared=proof.get("proof_sha256");value={k:v for k,v in proof.items() if k!="proof_sha256"}
    if declared!=digest(value):raise SourceError("FDA proof digest mismatch","cache_corrupt")
    root=Path(cache_root).resolve();sources={}
    for artifact in proof.get("artifacts",[]):
        role=artifact.get("role");sha=artifact.get("sha256");url=artifact.get("url","")
        if role in sources or not re.fullmatch(r"[a-f0-9]{64}",str(sha)):raise SourceError("FDA artifact identity invalid","cache_corrupt")
        hosts=("www.fda.gov","fda.gov") if role not in {"purplebook_index","purplebook_csv"} else ("purplebooksearch.fda.gov","www.accessdata.fda.gov")
        receipt=artifact.get("receipt") or {}
        if not _official(url,hosts) or receipt.get("status")!=200 or receipt.get("sha256")!=sha or not _same_url(url,receipt.get("url","")):
            raise SourceError("FDA artifact source receipt mismatch","cache_corrupt")
        blob=root/"blobs"/(sha+".bin")
        if not blob.is_file() or hashlib.sha256(blob.read_bytes()).hexdigest()!=sha:
            raise SourceError("FDA raw source snapshot is missing or changed","cache_corrupt")
        sources[role]=(artifact,blob.read_bytes())
    if not {"catalogue","purplebook_index","purplebook_csv","product_detail","original_approval"}.issubset(sources):
        raise SourceError("FDA source chain incomplete","cache_corrupt")
    csv_url=choose_download(sources["purplebook_index"][1].decode("utf-8"))
    if not _same_url(csv_url,sources["purplebook_csv"][0]["url"]):raise SourceError("Purple Book download provenance mismatch","cache_corrupt")
    from .registries import FDACBERAdapter,FDA_CBER_URL
    from .transport import Response
    class ReadOnly:
        def get(self,url,**kwargs):
            if not _same_url(url,FDA_CBER_URL):raise SourceError("Unexpected replay source","cache_corrupt")
            artifact,body=sources["catalogue"]
            return Response(body,artifact["receipt"].get("headers",{}),artifact["receipt"])
    catalogue=FDACBERAdapter(ReadOnly()).search(Query("",page_size=1000,options={"allow_empty":True}))
    source_row=proof["catalogue_row"]
    matching=[r for r in catalogue.records if r.source_id==source_row.get("source_id") and r.title==source_row.get("title") and r.url==source_row.get("url")]
    if len(matching)!=1 or not _same_url(source_row["url"],sources["product_detail"][0]["url"]):
        raise SourceError("FDA product not linked from source catalogue","cache_corrupt")
    detail=parse_detail(sources["product_detail"][1].decode("utf-8"),source_row["url"])
    trade,proper=catalogue_names(source_row["title"])
    if _norm(detail["trade_name"])!=_norm(trade) or (proper and _norm(proper)!=_norm(detail["proper_name"])):
        raise SourceError("FDA source product identity changed","cache_corrupt")
    index_row=proof.get("index_row")
    if index_row:
        rows=parse_purplebook(sources["purplebook_csv"][1])
        actual=next((r for r in rows if r["csv_row"]==index_row.get("csv_row")),None)
        if actual!=index_row or detail["bla"]!=actual["BLA Number"] or _norm(detail["proper_name"])!=_norm(actual["Proper Name"]):
            raise SourceError("Purple Book row binding mismatch","cache_corrupt")
        if actual["Submission Type"]!="Original" or actual["Supplement Number"].strip() not in {"","0"} or _day(actual["Approval Date"])!=proof.get("index_date"):
            raise SourceError("Purple Book original-event binding mismatch","cache_corrupt")
    letter_artifact,body=sources["original_approval"]
    linked=[l for l in detail["letters"] if _same_url(l["url"],letter_artifact["url"])]
    if len(linked)!=1:raise SourceError("Original letter not linked from exact product page","cache_corrupt")
    pdf=extract_pdf(body,url=letter_artifact["receipt"]["url"],receipt=letter_artifact["receipt"])
    event=verify_letter(pdf,detail,linked[0]["date"])
    date_conflict=bool(proof.get("index_date") and proof["index_date"]!=event["approval_date"])
    expected_conflict=dict(index=proof["index_date"],original_letter=event["approval_date"],corroborated_by_original_review=True) if date_conflict else None
    if proof.get("index_date_conflict")!=expected_conflict:raise SourceError("FDA index conflict was not preserved","cache_corrupt")
    if "original_review" in sources:
        artifact,body=sources["original_review"]
        if not any(_same_url(l["url"],artifact["url"]) for l in detail["reviews"]):
            raise SourceError("Original review not linked from exact product page","cache_corrupt")
        reviewed=extract_pdf(body,url=artifact["receipt"]["url"],receipt=artifact["receipt"])
        binding=review_identity(reviewed,event)
        declared_binding=proof.get("original_review_binding")
        if declared_binding is not None or proof.get("parser_version")==VERSION or binding["basis"]=="paired_original_letter_and_codated_sbra":
            if declared_binding!=binding:raise SourceError("Original review/letter pairing does not reconstruct","cache_corrupt")
        event["description_evidence"].extend(review_descriptions(reviewed,event,detail=detail))
        review_dates=re.findall(DATE_RE,_header(reviewed),re.I)
        if date_conflict and (not review_dates or _day(review_dates[0])!=event["approval_date"]):
            raise SourceError("Conflicting index date lacks original-review corroboration","cache_corrupt")
    elif date_conflict:raise SourceError("Conflicting index date lacks original review","cache_corrupt")
    properties=source_properties(event)
    if event!=proof.get("event") or properties!=proof.get("source_properties"):
        raise SourceError("FDA event fields do not reproduce from primary artifacts","cache_corrupt")
    return dict(event=event,source_properties=properties,proof_sha256=declared,verified=True)
