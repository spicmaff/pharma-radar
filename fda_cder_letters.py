"""Verify dated, product-bound Drugs@FDA letters and labels from ApplicationDocs."""
from datetime import date,datetime
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
import time
from retrieval_coverage.models import SourceError
from retrieval_coverage.transport import HttpTransport


def _path(doc, app):
    role=doc.get("role")
    folder={"letter":"appletter","label":"label"}.get(role)
    suffix={"letter":"ltr","label":"lbl"}.get(role)
    sequence=app["submission_number"] if app["submission_type"]=="SUPPL" else "0"
    url=doc.get("url","")
    if not folder or not str(sequence).isdigit() or not re.fullmatch(r"\d{6}",app["number"]):
        return False
    pattern=r"https://www\.accessdata\.fda\.gov/drugsatfda_docs/"+folder+r"/20\d{2}/"+app["number"]+r"(?:Orig\d+)?s"+f"{int(sequence):03d}"+suffix+r"\.pdf"
    return re.fullmatch(pattern,url,re.I) is not None


def _pages(body):
    from pypdf import PdfReader
    if not body.startswith(b"%PDF-") or len(body)>5_000_000:raise ValueError("invalid_source_bytes")
    reader=PdfReader(BytesIO(body),strict=False)
    if not 1<=len(reader.pages)<=65:raise ValueError("page_bound")
    pages=[]
    for page in reader.pages:
        stream=page.get_contents()
        if stream and len(stream.get_data())>4_000_000:raise ValueError("stream_bound")
        text=" ".join((page.extract_text() or "").split())
        if len(text)>40_000:raise ValueError("page_text_bound")
        pages.append(text)
    return pages


def _field(text,pattern):
    match=re.search(pattern,text,re.I)
    return match.group(0) if match else None


def _reference(text):
    m=re.findall(r"Reference ID:\s*(\d{5,10})\b",text,re.I)
    return m[-1] if len(set(m))==1 else None


def verify(pages,app,day,role):
    """Keep the embedded signed letter separate from any later cover letter."""
    signed=date.fromisoformat(day).strftime("%m/%d/%Y")
    signatures={_reference(p) for p in pages if "Signature Page" in p and signed in p and "/s/" in p}
    signatures.discard(None)
    def own(p):
        return any(re.search(r"(?<!\w)"+re.escape(prod["brand"])+r"(?!\w)",p,re.I)
                   and re.search(r"(?<!\w)"+re.escape(prod["active_ingredient"])+r"(?!\w)",p,re.I)
                   for prod in app["products"] if prod.get("brand") and prod.get("active_ingredient"))
    if role=="label":
        if len(signatures)!=1 or not pages or not own(pages[0]) or _reference(pages[0]) not in signatures:
            return None
        indication=_field(pages[0],r"[\w®-]+ is indicated for the treatment of [^.!?]{3,200}\.")
        initiation=_field(pages[0],r"Treatment with [\w®-]+ should be initiated in patients with [^.!?]{3,350}\.")
        route=_field(pages[0],r"(?:injection|solution|suspension|tablets?|capsules?),? for (?:intravenous|subcutaneous|intramuscular|oral) use")
        if not (indication or route):return None
        ref = _reference(pages[0])
        selections = []
        for page_number, text in enumerate(pages, 1):
            if _reference(text) != ref:
                continue
            for section in re.finditer(r"\b(2\.\d+) Patient Selection\s+(.{10,900}?)\s+(?=2\.\d+\s+[A-Z])", text):
                quote = section[2]
                if quote.endswith(".") and not re.search(r"\b(?:Reference ID|Table of Contents|2\.\d+ [A-Z])",quote):
                    selections.append({"page":page_number, "locator":section[1]+" Patient Selection", "text":quote})
        result = dict(role=role,reference_id=ref,page=1,indication=indication,initiation=initiation,route=route)
        if len(selections) == 1:
            result["patient_selection"] = selections[0]
        return result
    orig=app["submission_type"]=="ORIG"
    ident=app["type"]+r"\s+"+app["number"]
    if not orig:ident+=r"\s*/\s*S-?0*"+str(int(app["submission_number"]))
    heading=ident+(r"\s+(?:BLA|NDA)\s+(?:ACCELERATED\s+)?APPROVAL\b" if orig else r"\s+SUPPLEMENT APPROVAL\b")
    eligible=[(i,p) for i,p in enumerate(pages) if _reference(p) in signatures and own(p) and re.search(heading,p[:450],re.I)]
    if len(eligible)!=1:return None
    i,p=eligible[0];ref=_reference(p)
    info=dict(role=role,page=i+1,reference_id=ref,pathway=None,quotes=[],signed_date=day)
    if orig:
        a=_field(p,ident+r"\s+(?:BLA|NDA) ACCELERATED APPROVAL")
        if a:info.update(pathway="accelerated",quotes=[dict(page=i+1,text=a)])
    else:
        # Only a signed same-product supplement explicitly fulfilling the
        # original accelerated-approval commitments establishes conversion.
        for k,page in enumerate(pages):
            if _reference(page)!=ref:continue
            a=_field(page,r"SUBPART E FULFILLED We approved this (?:BLA|NDA) under the regulations at 21 CFR [^.]{3,120}?Subpart E for Accelerated Approval[^.]{0,160}\. Approval of this supplement fulfills your commitments made under 21 CFR (?:601\.41|314\.510)\.")
            if a:
                info.update(pathway="accelerated_commitment_fulfilled",quotes=[dict(page=k+1,text=a)])
                for n,part in enumerate(pages):
                    if _reference(part)!=ref:continue
                    original=re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4}),? accelerated approval letter for "+app["type"]+r"\s+"+app["number"]+r"\b",part,re.I)
                    if original:
                        try:info["original_approval_date"]=datetime.strptime(original[1],"%B %d, %Y").date().isoformat()
                        except ValueError:continue
                        info["quotes"].append(dict(page=n+1,text=original[0]));break
                break
    return info


def attach(record,directory,*,transport=None,cancelled=None):
    scope=(record.get("semantic_query") or {}).get("retrieval") or {}
    if scope.get("event_classes")!=["regulatory"] or len(scope.get("products") or [])!=1:return
    rows=sorted((v for v in record.get("items",[]) if v.get("source")=="FDA Drugs@FDA" and
                 v.get("fda_application",{}).get("documents") and v.get("date","")<=scope["end"]),key=lambda v:v["date"])
    if not rows or record.get("physical_course_note"):return
    if transport is None:
        transport=HttpTransport(Path(directory)/"integrated-research"/"http-cache",offline=os.environ.get("RADAR_RESEARCH_NETWORK","1")!="1",
                                timeout=6,retries=0,max_requests=4,deadline=time.monotonic()+17,cancelled=cancelled)
    selected=[rows[0]] if len(rows)==1 else [rows[0],rows[-1]]
    events=[];gaps=[];summaries=[];origins=set()
    for row in selected:
        app=row["fda_application"];facts=[]
        for role in ("letter","label"):
            docs=[d for d in app["documents"] if d["role"]==role and _path(d,app)]
            if len(docs)!=1:
                gaps.append({"event_id":row.get("event_id"),"role":role,"reason":"no_unique_official_document"});continue
            doc=docs[0]
            try:
                resp=transport.get(doc["url"],source="fda_cder_primary",min_interval=.3,ttl=86400)
                from pypdf.errors import PyPdfError
                try:
                    verified=verify(_pages(resp.body),app,row["date"],role)
                except (PyPdfError,RecursionError,IndexError):
                    verified=None
                if role=="label" and verified and not any(f["role"]=="letter" and f["reference_id"]==verified["reference_id"] for f in facts):
                    verified=None
            except SourceError as exc:
                if exc.category=="cancelled":raise
                gaps.append(dict(role=role,reason=exc.category,url=doc["url"]));continue
            except (ImportError,OSError,KeyError,TypeError,ValueError,RuntimeError):
                verified=None
            if verified:
                verified.update(url=doc["url"],sha256=sha256(resp.body).hexdigest(),fetched_at=resp.receipt.get("fetched_at"),index_date=doc["index_date"])
                facts.append(verified)
            else:gaps.append(dict(role=role,reason="signed_source_binding_unconfirmed",url=doc["url"]))
        if not facts:continue
        event=dict(event_id=row.get("event_id"),application=app["number"],date=row["date"],source_index_sha256=row.get("source_snapshot_sha256"),documents=facts)
        events.append(event)
        for fact in facts:
            if fact["role"]=="letter":
                if fact["pathway"]=="accelerated":
                    origins.add((app["number"],row["date"]));summaries.append("FDA · "+row["date"]+" · ускоренное одобрение ("+app["type"]+" "+app["number"]+").")
                elif fact["pathway"]=="accelerated_commitment_fulfilled" and (app["number"],fact.get("original_approval_date")) in origins:
                    summaries.append("FDA · "+row["date"]+" · переход к традиционному одобрению: подписанное дополнение подтверждает выполнение обязательств ускоренного одобрения.")
            elif fact["role"]=="label":
                if fact.get("indication"):summaries.append("Показание по инструкции от "+row["date"]+": "+fact["indication"]+(" "+fact["initiation"] if fact.get("initiation") else ""))
                if fact.get("patient_selection"):
                    selection = fact["patient_selection"]
                    summaries.append("Отбор пациентов по инструкции FDA от "+row["date"]+" (стр. "+
                                     str(selection["page"])+", "+selection["locator"]+"): "+selection["text"])
                if fact.get("route"):summaries.append("Путь введения по той же инструкции: "+fact["route"]+".")
    record["cder_historical_evidence"]=dict(events=events,gaps=gaps,summaries=summaries,eligible_rows=len(rows),
                                            examined_rows=len(selected),world_recall=None,clinical_claims_admitted=False)
