"""Read the public official GRLS/price workbook snapshots, without opening macros.

Each original row remains addressable in an immutable ZIP. Price is a registered
ceiling excluding VAT for the stated packaging, NOT a procurement or net price.
"""
from contextlib import closing
from pathlib import Path
from collections import Counter
import csv, io, json, os, re, sqlite3, zipfile, unicodedata, posixpath
from datetime import datetime
import xml.etree.ElementTree as ET
from universal_warehouse import ROOT,verify,sha_file,stamp
from retrieval_coverage.transport import atomic_json
from query_indications import norm

DB=ROOT/"grls.sqlite3"
META=ROOT/"grls-index.json"
NS="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
def tag(s):return "{"+NS+"}"+s
def rows(z,sh,shared):
    with z.open(sh) as f:
        for _,e in ET.iterparse(f,events=("end",)):
            if e.tag!=tag("row"):continue
            val={}
            for c in e:
                if c.tag!=tag("c"):continue
                addr=c.get("r","")
                k=re.match(r"([A-Z]+)\d+$",addr)
                if not k:raise ValueError("Invalid cell coordinate")
                t=c.get("t");v=c.find(tag("v"))
                value=v.text or "" if v is not None else "".join(n.text or "" for n in c.iter(tag("t")))
                if t=="s" and value:value=shared[int(value)]
                if value:val[k[1]]=value
            yield int(e.get("r")),val
            e.clear()
def workbooks(source):
    path,r=verify(source)
    with zipfile.ZipFile(path) as outer:
        for name in outer.namelist():
            if not name.endswith(".xlsx"):raise ValueError("Unexpected workbook")
            with zipfile.ZipFile(io.BytesIO(outer.read(name))) as z:
                if any(i.file_size>256*1024**2 for i in z.infolist()):raise ValueError("Worksheet guard")
                with z.open("xl/sharedStrings.xml") as f:
                    shared=["".join(n.text or "" for n in e.iter(tag("t"))) for e in ET.parse(f).getroot()]
                rel={e.get("Id"):e.get("Target") for e in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
                for s in ET.fromstring(z.read("xl/workbook.xml")).find(tag("sheets")):
                    target=posixpath.normpath(posixpath.join("xl",rel[s.get("{"+REL+"}id")]))
                    if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml",target):raise ValueError("Worksheet relationship")
                    yield name,s.get("name"),rows(z,target,shared),r
def build():
    tmp=DB.with_suffix(".building.sqlite3")
    if tmp.exists():raise ValueError("Remove or inspect own interrupted GRLS build first")
    c=sqlite3.connect(tmp)
    c.execute("PRAGMA journal_mode=OFF")
    c.execute("PRAGMA synchronous=OFF")
    c.executescript("""CREATE TABLE drugs(member TEXT,sheet TEXT,row_num INTEGER,reg TEXT,inn TEXT,brand TEXT,registered TEXT,expires TEXT,cancelled TEXT,holder TEXT,country TEXT,forms TEXT,vital TEXT,group_name TEXT,inn_key TEXT,brand_key TEXT,source_sha256 TEXT);
CREATE TABLE prices(member TEXT,sheet TEXT,row_num INTEGER,reg TEXT,inn TEXT,brand TEXT,package TEXT,holder TEXT,atc TEXT,quantity TEXT,ceiling_rub_ex_vat TEXT,primary_package TEXT,decision TEXT,barcode TEXT,effective_or_exclusion TEXT,inn_key TEXT,brand_key TEXT,source_sha256 TEXT);
""")
    counts=Counter();seen=Counter();dates=set()
    for source in ("grls_drugs","grls_prices"):
        for member,sheet,rr,r in workbooks(source):
            header=False;state=""
            date_match=re.search(r"(\d{4}-\d{2}-\d{2})",member)
            if not date_match:raise ValueError("Missing version date")
            dates.add(date_match[1])
            table="drugs" if source=="grls_drugs" else "prices"
            for ix,v in rr:
                if not v:continue
                seen[source]+=1
                if source=="grls_drugs":
                    if ix==5:
                        if v.get("C")!="Номер регистрационного удостоверения" or not v.get("J","").startswith("Международное непатентованное"):raise ValueError("Drug header mismatch")
                        header=True;continue
                    if ix==6:state=v.get("C","");continue
                    if ix<7:continue
                    if not header or not state:raise ValueError("Missing drug table metadata")
                    if not v.get("C") or not (v.get("I") or v.get("J")):
                        counts["drugs_unparsed"]+=1;continue
                    fields=[v.get(k,"") for k in ("C","J","I","D","E","F","G","H","K","O","N")]
                    values=(member,state,ix,*fields,norm(v.get("J","")),norm(v.get("I","")),r["sha256"])
                else:
                    if ix==3:
                        if v.get("A")!="МНН" or v.get("I")!="№ РУ" or "без НДС" not in v.get("G",""):raise ValueError("Price header mismatch")
                        header=True;continue
                    if ix<4:continue
                    if not header:raise ValueError("Missing price table metadata")
                    if not v.get("I") or not (v.get("A") or v.get("B")):
                        counts["prices_unparsed"]+=1;continue
                    fields=[v.get(k,"") for k in ("I","A","B","C","D","E","F","G","H","J","K")]
                    # L is exclusion reason for excluded; M is its date. Keep raw workbook reference.
                    fields.append(v.get("M","") if sheet=="Исключенные" else v.get("L",""))
                    values=(member,sheet,ix,*fields,norm(v.get("A","")),norm(v.get("B","")),r["sha256"])
                c.execute("INSERT INTO "+table+" VALUES ("+",".join("?" for _ in values)+")",values)
                counts[table]+=1;counts[table+":"+values[1]]+=1
            if not header:raise ValueError("Empty workbook header")
            c.commit()
    if len(dates)!=1:raise ValueError("Snapshot date mismatch")
    c.executescript("""CREATE INDEX drug_inn ON drugs(inn_key); CREATE INDEX drug_brand ON drugs(brand_key);
CREATE INDEX price_inn ON prices(inn_key); CREATE INDEX price_brand ON prices(brand_key);
CREATE INDEX price_reg ON prices(reg);""")
    if c.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("Index corrupt")
    c.commit();c.close();os.replace(tmp,DB)
    result={"status":"indexed","snapshot_date":dates.pop(),"created_at":stamp(),"rows":counts["drugs"]+counts["prices"],
        "counts":dict(counts),"nonempty_rows":dict(seen),"sha256":sha_file(DB),"source_sha256":{s:verify(s)[1]["sha256"] for s in ("grls_drugs","grls_prices")}}
    atomic_json(META,result);print(json.dumps(result,ensure_ascii=False),flush=True);return result
# Curated bilingual INN search hypotheses supplement the original lexicon.
# The resulting exact native label is evidence for the native product only.
BRIDGE={"enzalutamide":"энзалутамид","abiraterone":"абиратерон","abiraterone acetate":"абиратерона ацетат",
"darolutamide":"даролутамид","apalutamide":"апалутамид","docetaxel":"доцетаксел","cabazitaxel":"кабазитаксел",
"relugolix":"релуголикс","degarelix":"дегареликс","leuprolide":"лейпрорелин",
"pembrolizumab":"пембролизумаб","nivolumab":"ниволумаб","avelumab":"авелумаб","atezolizumab":"атезолизумаб",
"olaparib":"олапариб","talazoparib":"талазопариб","rucaparib":"рукапариб","niraparib":"нирапариб",
"semaglutide":"семаглутид","tirzepatide":"тирзепатид","dulaglutide":"дулаглутид","liraglutide":"лираглутид",
"metformin":"метформин","empagliflozin":"эмпаглифлозин","dapagliflozin":"дапаглифлозин","capecitabine":"капецитабин",
"gemcitabine":"гемцитабин","cisplatin":"цисплатин","carboplatin":"карбоплатин","paclitaxel":"паклитаксел"}
def query(name,aliases,cutoff,limit=20):
    if not DB.is_file() or not META.is_file():return {"status":"unavailable","reason":"GRLS index absent"}
    meta=json.loads(META.read_text())
    # Public capture date is checked, never reconstruct past registration from current data.
    if cutoff<meta["snapshot_date"] or any(verify_receipt(s).get("captured_at","9999")[:10]>cutoff for s in ("grls_drugs","grls_prices")):
        return {"status":"after_cutoff","snapshot_date":meta["snapshot_date"]}
    from semantic_lexicon import PRODUCTS
    names=set([name,*aliases[:20]]);mapped={}
    for x in list(names):
        k=norm(x)
        if k in BRIDGE:mapped[BRIDGE[k]]=x
        if k in PRODUCTS:
            for a in PRODUCTS[k]:mapped[a]=x
    names.update(mapped)
    keys=sorted({norm(x) for x in names if norm(x)})
    if not keys:return {"status":"empty"}
    p=",".join("?" for _ in keys)
    out={}
    with closing(sqlite3.connect("file:"+str(DB)+"?mode=ro",uri=True)) as c:
        c.row_factory=sqlite3.Row
        for table in ("drugs","prices"):
            cond=f"(inn_key IN ({p}) OR brand_key IN ({p}))"
            args=keys+keys
            n=c.execute("SELECT COUNT(*) FROM "+table+" WHERE "+cond,args).fetchone()[0]
            rs=[dict(r) for r in c.execute("SELECT * FROM "+table+" WHERE "+cond+" ORDER BY CASE WHEN sheet IN ('Действующий','Действующие','Выдано по правилам ЕАЭС') THEN 0 ELSE 1 END,reg,row_num LIMIT ?",args+[limit])]
            for r in rs:
                r["url"]="https://grls.minzdrav.gov.ru/"+("GRLS.aspx" if table=="drugs" else "PriceLims.aspx")
                r["snapshot_date"]=meta["snapshot_date"]
                r["name_match"]="native_label_context_not_cross_registry_equivalence"
                r["source_id"]="GRLS:"+r["reg"]
            out[table]={"count":n,"rows":rs,"truncated":n>len(rs)}
    return {"status":"native_name_context" if any(v["count"] for v in out.values()) else "no_name_match",
        "snapshot_date":meta["snapshot_date"],"search_names":sorted(names),"bilingual_search_hypotheses":mapped,**out,
        "limit":"Записи национальных меток; проверяйте РУ, форму, МНН и показание. Предельная цена без НДС для указанной упаковки не равна отпускной, розничной, закупочной или чистой цене."}
def verify_receipt(source):
    from universal_warehouse import receipt
    return receipt(source)
if __name__=="__main__":build()
