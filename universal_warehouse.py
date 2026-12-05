"""Versioned public data capture. No credentials, no bypass, no changes to legacy data.
All transfers have fixed source URLs, size bounds, free-space guard, checksums.
A stored catalogue is not automatically full coverage of a jurisdiction."""
from pathlib import Path
import urllib.request,urllib.error,shutil,hashlib,json,os,zipfile,sqlite3,csv,io,time,re,datetime as dt
from concurrent.futures import ThreadPoolExecutor
from retrieval_coverage.transport import atomic_json

ROOT=Path(os.environ.get("RADAR_WAREHOUSE",Path(__file__).parent.parent/"warehouse"))
GIB=1024**3
RESERVE=40*GIB
SOURCES={
 "pmda_drugs":("https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0001.html","html",8*1024**2),
 "nmpa_public_notices":("https://english.nmpa.gov.cn/drugs.html","html",8*1024**2),
 "ca_protocol":("https://health-products.canada.ca/api/clinical-trial/protocol/?lang=en&type=json","json",128*1024**2),
 "ca_drugproduct":("https://health-products.canada.ca/api/clinical-trial/drugproduct/?lang=en&type=json","json",128*1024**2),
 "ca_condition":("https://health-products.canada.ca/api/clinical-trial/medicalcondition/?lang=en&type=json","json",128*1024**2),
 "ca_population":("https://health-products.canada.ca/api/clinical-trial/studypopulation/?lang=en&type=json","json",128*1024**2),
 "ca_sponsor":("https://health-products.canada.ca/api/clinical-trial/sponsor/?lang=en&type=json","json",128*1024**2),
 "canada":("https://clinical-trials-search.canada.ca/en/search?_format=csv&page=","csv",128*1024**2),
 "ctgov_full":("https://clinicaltrials.gov/api/v2/studies/download?format=json.zip","zip",6*GIB),
 "fda":("https://www.fda.gov/media/89850/download?attachment=","zip",64*1024**2),
 "orange":("https://www.fda.gov/media/76860/download?attachment=","zip",32*1024**2),
 "ema":("https://www.ema.europa.eu/en/documents/report/medicines-output-medicines_json-report_en.json","json",128*1024**2),
 "ema_variations":("https://www.ema.europa.eu/en/documents/report/medicines-output-post_authorisation_json-report_en.json","json",256*1024**2),
 "fda_cber":("https://www.fda.gov/vaccines-blood-biologics/cellular-gene-therapy-products/approved-cellular-and-gene-therapy-products","html",8*1024**2),
 "pmda":("https://www.pmda.go.jp/english/review-services/reviews/approved-information/0004.html","html",8*1024**2),
 "rxnorm":("https://download.nlm.nih.gov/rxnorm/RxNorm_full_prescribe_11022026.zip","zip",512*1024**2),
 "hgnc":("https://storage.googleapis.com/public-download-files/hgnc/json/json/hgnc_complete_set.json","json",200*1024**2),
 "chembl_structures":("https://ftp.ebi.ac.uk/pub/databases/chembl/ChEMBLdb/releases/chembl_37/chembl_37_chemreps.txt.gz","gz",2*GIB),
}
TERMS={
 "pmda_drugs":"https://www.pmda.go.jp/english/",
 "nmpa_public_notices":"https://english.nmpa.gov.cn/",
 "ca_protocol":"https://www.canada.ca/en/health-canada/services/drugs-health-products/clinical-trials/clinical-trials-database/application-programming-interface.html",
 "ca_drugproduct":"https://www.canada.ca/en/health-canada/services/drugs-health-products/clinical-trials/clinical-trials-database/application-programming-interface.html",
 "ca_condition":"https://www.canada.ca/en/health-canada/services/drugs-health-products/clinical-trials/clinical-trials-database/application-programming-interface.html",
 "ca_population":"https://www.canada.ca/en/health-canada/services/drugs-health-products/clinical-trials/clinical-trials-database/application-programming-interface.html",
 "ca_sponsor":"https://www.canada.ca/en/health-canada/services/drugs-health-products/clinical-trials/clinical-trials-database/application-programming-interface.html",
 "canada":"https://www.canada.ca/en/health-canada/services/drugs-health-products/clinical-trials/search-portal/how-to-use.html",
 "ctgov_full":"https://clinicaltrials.gov/about-site/terms-conditions",
 "fda":"https://www.fda.gov/about-fda/website-policies/website-policies",
 "orange":"https://www.fda.gov/drugs/drug-approvals-and-databases/orange-book-data-files",
 "ema":"https://www.ema.europa.eu/en/about-us/legal-notice",
 "ema_variations":"https://www.ema.europa.eu/en/about-us/legal-notice",
 "rxnorm":"https://www.nlm.nih.gov/research/umls/rxnorm/docs/prescribe.html",
 "hgnc":"https://www.genenames.org/about/license/",
 "chembl_structures":"https://www.ebi.ac.uk/chembl/",
 "fda_cber":"https://www.fda.gov/about-fda/website-policies/website-policies",
 "pmda":"https://www.pmda.go.jp/english/",
}
def stamp():return dt.datetime.now(dt.timezone.utc).isoformat()
def sha_file(p):
    h=hashlib.sha256()
    with Path(p).open("rb") as f:
        while b:=f.read(1024*1024):h.update(b)
    return h.hexdigest()
def receipt(source):
    p=ROOT/source/"receipt.json"
    return json.loads(p.read_text()) if p.is_file() else {"source":source,"status":"not_captured"}
def verify(source):
    r=receipt(source)
    if r.get("status")!="captured":raise ValueError("No complete capture")
    p=ROOT/source/r["filename"]
    if p.stat().st_size!=r["bytes"] or sha_file(p)!=r["sha256"]:raise ValueError("Source integrity mismatch")
    return p,r
def download(source,timeout=30,total_seconds=1500):
    url,kind,limit=SOURCES[source]; root=ROOT/source;root.mkdir(mode=0o700,parents=True,exist_ok=True)
    old=receipt(source)
    if old.get("status")=="captured":
        verify(source);return old
    part=root/"transfer.part"; start=time.monotonic();n=0;h=hashlib.sha256()
    r={"source":source,"url":url,"terms":TERMS[source],"started_at":stamp(),"status":"downloading"}
    atomic_json(root/"receipt.json",r)
    try:
        # A failed partial transfer is retained for diagnosis, never admitted to an index.
        if part.exists():os.replace(part,root/("failed-"+str(time.time_ns())+".part"))
        if shutil.disk_usage(root).free<RESERVE+min(limit,GIB):raise ValueError("Free-space guard")
        with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"PharmaRadar/Universal public data capture"}),timeout=timeout) as response:
            if response.status!=200:raise ValueError("Unexpected HTTP "+str(response.status))
            length=response.headers.get("Content-Length")
            if length and (int(length)>limit or int(length)>shutil.disk_usage(root).free-RESERVE):raise ValueError("Content length exceeds disk/size budget")
            r.update(http=response.status,final_url=response.url,last_modified=response.headers.get("Last-Modified"),content_type=response.headers.get("Content-Type"),declared_bytes=int(length) if length else None)
            with part.open("xb") as f:
                last=0
                while b:=response.read(1024*1024):
                    if time.monotonic()-start>total_seconds or n+len(b)>limit or shutil.disk_usage(root).free<RESERVE:raise ValueError("Transfer resource bound")
                    f.write(b);h.update(b);n+=len(b)
                    if n-last>=64*1024**2:
                        atomic_json(root/"receipt.json",dict(r,bytes=n));last=n;print(source,n,flush=True)
            if length and n!=int(length):raise ValueError("Incomplete HTTP body")
        if kind=="zip":
            with zipfile.ZipFile(part) as z:
                if not z.namelist():raise ValueError("Empty ZIP")
                r["members"]=len(z.infolist());r["uncompressed_bytes"]=sum(x.file_size for x in z.infolist())
        elif kind=="json":
            with part.open() as f:x=json.load(f)
            rows=x.get("data") if isinstance(x,dict) else x
            if isinstance(x,dict) and isinstance(x.get("response"),dict):rows=x["response"].get("docs")
            if not isinstance(rows,list):raise ValueError("Unrecognised JSON catalogue")
            r["rows"]=len(rows)
            if isinstance(x,dict):
                meta=x.get("meta",{})
                if meta.get("total_records") is not None and meta["total_records"]!=len(rows):raise ValueError("Catalogue count mismatch")
                r["catalogue_timestamp"]=meta.get("timestamp")
        elif kind=="csv":
            with part.open(encoding="utf-8-sig",newline="") as f:
                reader=csv.DictReader(f); fields=reader.fieldnames or []; nrows=sum(1 for _ in reader)
            if not nrows or len(fields)<4:raise ValueError("Unrecognised CSV export")
            r.update(rows=nrows,columns=fields)
        elif kind=="gz":
            with part.open("rb") as f:
                if f.read(2)!=b"\x1f\x8b":raise ValueError("Not a gzip file")
        elif kind=="html" and n<1024:raise ValueError("HTML too small")
        filename=h.hexdigest()+"."+kind;os.replace(part,root/filename)
        r.update(status="captured",filename=filename,bytes=n,sha256=h.hexdigest(),captured_at=stamp(),seconds=round(time.monotonic()-start,2))
    except Exception as exc:
        r.update(status="partial" if n else "unavailable",bytes=n,error=type(exc).__name__+": "+str(exc)[:300],finished_at=stamp())
    atomic_json(root/"receipt.json",r);print(json.dumps(r,ensure_ascii=False),flush=True);return r

def catalogue_status():
    return [receipt(k) for k in SOURCES]

if __name__=="__main__":
    import sys
    for s in sys.argv[1:]:
        if s not in SOURCES:raise SystemExit("Unknown source")
    with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(download,sys.argv[1:]))
