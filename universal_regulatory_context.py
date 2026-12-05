"""Date-bound local official regulatory context and patent leads.

Preserve jurisdiction, precise product/application and original dates. This is
not an FTO or a verified Russian approval decision.
"""
from functools import lru_cache
from collections import defaultdict,Counter
from pathlib import Path
from urllib.parse import urljoin,urlsplit
import csv,io,re,json,calendar,datetime as dt,zipfile,unicodedata
from universal_warehouse import ROOT,verify,receipt,stamp
from retrieval_coverage.registries import _TableParser
from retrieval_coverage.transport import atomic_json
from universal_scope import digest
import cn14
def key(v):return " ".join(unicodedata.normalize("NFKC",str(v or "")).casefold().split())
def exact_labels(name,aliases):
    return {key(x) for x in [name,*aliases[:20]] if key(x)}
def date_us(v):
    try:return dt.datetime.strptime(v.strip(),"%b %d, %Y").date().isoformat()
    except (ValueError,TypeError,AttributeError):return None
def pmda_index():
    out=[]
    for src in ("pmda","pmda_drugs"):
        p,r=verify(src);parser=_TableParser();parser.feed(p.read_text(encoding="utf-8",errors="strict"))
        rows=[(a,b) for a,b in parser.rows if len(a)>=5 and a[0]!="Brand Name" and any("/files/" in x for g in b for x in g)]
        if not rows:raise ValueError("Unrecognised PMDA table")
        for i,(cells,links) in enumerate(rows):
            brand,inn,day=cells[:3]
            normalized=re.sub(r"\s+(?:Initial Approval|Partial Change Approval)$","",brand,flags=re.I)
            m=re.search(r"\b("+"|".join(calendar.month_name[1:])+r")\s+(\d{4})\b",day)
            month=f"{m[2]}-{list(calendar.month_name).index(m[1]):02d}" if m else None
            docs=[]
            for idx,group in enumerate(links[3:5]):
                for u in group:
                    url=urljoin(r["url"],u)
                    if urlsplit(url).scheme=="https" and urlsplit(url).hostname in ("www.pmda.go.jp","pmda.go.jp"):
                        docs.append({"url":url,"language":"en" if idx==0 else "ja","status":"linked_not_downloaded"})
            out.append({"source":src,"jurisdiction":"JP","id":digest([src,cells,docs])[:20],"brand":brand,
                "brand_key":key(normalized),"inn":inn,"inn_key":key(inn),"event_text":day,"approval_month":month,
                "event_kind":"rejection" if "reject" in day.casefold() else "review_catalogue_entry",
                "conditional":"conditional" in day.casefold(),"source_sha256":r["sha256"],"captured_at":r["captured_at"],"url":r["url"],
                "locator":"Selected review table row "+str(i+1),"documents":docs})
    return out
def orange_index():
    p,r=verify("orange");by=defaultdict(list);pat=defaultdict(list);excl=defaultdict(list)
    with zipfile.ZipFile(p) as z:
        def rows(n):
            with z.open(n) as f:
                yield from csv.DictReader(io.TextIOWrapper(f,encoding="cp1252"),delimiter="~")
        for row in rows("products.txt"):
            aid=(row["Appl_Type"],row["Appl_No"],row["Product_No"])
            for lab in {key(row["Ingredient"]),key(row["Trade_Name"])}:
                if lab:by[lab].append((aid,row))
        for row in rows("patent.txt"):
            aid=(row["Appl_Type"],row["Appl_No"],row["Product_No"])
            pat[aid].append(row)
        for row in rows("exclusivity.txt"):
            aid=(row["Appl_Type"],row["Appl_No"],row["Product_No"])
            excl[aid].append(row)
    return r,by,pat,excl
@lru_cache(maxsize=1)
def _pmda():return pmda_index()
@lru_cache(maxsize=1)
def _orange():return orange_index()
def context(name,aliases,cutoff):
    labels=exact_labels(name,aliases)
    jp=[];us_products=[];patents=[];exclusivities=[];errors=[]
    try:
        for x in _pmda():
            if x["captured_at"][:10]<=cutoff and (x["brand_key"] in labels or x["inn_key"] in labels):
                # Month precision never converted to an exact day or applied retroactively.
                jp.append({k:v for k,v in x.items() if k not in ("brand_key","inn_key")})
    except (ValueError,OSError,KeyError) as e:errors.append("PMDA:"+type(e).__name__)
    try:
        r,by,pat,excl=_orange()
        if r["captured_at"][:10]<=cutoff:
            matches={}
            for lab in labels:
                for aid,row in by.get(lab,[]):matches[aid]=row
            for aid,row in sorted(matches.items()):
                ref={"application_type":aid[0],"application":aid[1],"product_no":aid[2],"jurisdiction":"US","source_sha256":r["sha256"],
                     "captured_at":r["captured_at"],"url":"https://www.fda.gov/drugs/drug-approvals-and-databases/orange-book-data-files"}
                us_products.append(dict(ref,ingredient=row["Ingredient"],brand=row["Trade_Name"],strength=row["Strength"],form_route=row["DF;Route"],approval_text=row["Approval_Date"]))
                for p in pat[aid]:
                    patents.append(dict(ref,patent_number=p["Patent_No"],listed_expiry=date_us(p["Patent_Expire_Date_Text"]),submitted=date_us(p["Submission_Date"]),
                         delist_flag=p["Delist_Flag"],use_code=p["Patent_Use_Code"],substance_flag=p["Drug_Substance_Flag"],product_flag=p["Drug_Product_Flag"]))
                for p in excl[aid]:
                    exclusivities.append(dict(ref,code=p["Exclusivity_Code"],listed_date=date_us(p["Exclusivity_Date"])))
    except (ValueError,OSError,KeyError,zipfile.BadZipFile) as e:errors.append("Orange:"+type(e).__name__)
    return {"status":"context_only","pmda_review_rows":jp[:30],"pmda_count":len(jp),"orange_products":us_products[:30],"orange_product_count":len(us_products),
        "orange_patents":patents[:50],"orange_patent_count":len(patents),"orange_exclusivities":exclusivities[:50],"orange_exclusivity_count":len(exclusivities),
        "errors":errors,"limit":"PMDA selected Japanese review reports and US Orange Book entries: exact native label context. Not current sale, Russian/Eurasian rights, claims scope, FTO, patent legal status or licence availability. No patent expiration is treated as Russian entry date."}
def source_summary():
    out={}
    for s in ("pmda","pmda_drugs"):
        try:out[s]=sum(x["source"]==s for x in _pmda())
        except (ValueError,OSError,KeyError):pass
    try:
        r,by,pat,exc=_orange();out["orange"]={"product_rows":len({k for v in by.values() for k,_ in v}),"patent_rows":sum(len(v) for v in pat.values()),"exclusivity_rows":sum(len(v) for v in exc.values())}
    except (ValueError,OSError,KeyError):pass
    return out
if __name__=="__main__":print(json.dumps(source_summary(),ensure_ascii=False))
