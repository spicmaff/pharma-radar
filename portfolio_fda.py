"""Exact-name US regulatory context from a sealed authoritative data archive.
Not indication approval, not current marketing status, not RF rights, not proof of
same active moiety across formulations. Existing query_fda parser/download reused.
"""
from pathlib import Path
from collections import defaultdict
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
import io, re, zipfile, hashlib, os
import query_fda
from retrieval_coverage.transport import atomic_json

def capture(root):
    root=Path(root);root.mkdir(mode=0o700,parents=True,exist_ok=True)
    data,stamp=query_fda._fetch()
    h=hashlib.sha256(data).hexdigest()
    p=root/(h+".zip")
    if not p.exists():
        t=p.with_suffix(".tmp")
        t.write_bytes(data);os.replace(t,p)
    elif hashlib.sha256(p.read_bytes()).hexdigest()!=h:raise ValueError("FDA source hash mismatch")
    day=parsedate_to_datetime(stamp).date().isoformat() if stamp else None
    meta={"url":query_fda.SOURCE,"documentation":query_fda.INFO,"sha256":h,
          "last_modified":day,"retrieved_at":datetime.now(timezone.utc).isoformat(),"file":p.name}
    atomic_json(root/"capture.json",meta)
    return data,meta

def index(data,end):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        first={}
        for a,t,s,d in query_fda._table(z,"Submissions",["ApplNo","SubmissionType","SubmissionStatus","SubmissionStatusDate"]):
            if t==b"ORIG" and s==b"AP" and re.fullmatch(rb"\d{4}-\d\d-\d\d",d[:10]) and d[:10].decode()<=end:
                first[a]=min(first.get(a,d[:10]),d[:10])
        apps={a:(query_fda._decode(t),query_fda._decode(s)) for a,t,s in query_fda._table(z,"Applications",["ApplNo","ApplType","SponsorName"]) if a in first}
        by=defaultdict(list)
        for a,num,b,i,f in query_fda._table(z,"Products",["ApplNo","ProductNo","DrugName","ActiveIngredient","Form"]):
            if a not in apps:continue
            app=apps[a];ingredient=query_fda._decode(i);brand=query_fda._decode(b)
            if not ingredient or ingredient.casefold() in ("unknown","n/a","none","-"):continue
            r={"application":a.decode(),"type":app[0],"sponsor":app[1],"product_no":query_fda._decode(num),"brand":brand,
                "ingredient":ingredient,"form":query_fda._decode(f),"first_approval":first[a].decode(),
                "url":"https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo="+a.decode()}
            for name in {brand.casefold(),ingredient.casefold()}:
                if name:by[name].append(r)
    return by

def apply(report,data,meta):
    by=index(data,report["scope"]["end"])
    matched=0;single=0;ingredient_groups=defaultdict(list)
    for g in report["cards"]:
        names={str(x).strip().casefold() for x in [g["name"],*g.get("aliases",[])]}
        rows={}
        for name in names:
            for r in by.get(name,[]):
                rows[(r["application"],r["product_no"])]=r
        rows=sorted(rows.values(),key=lambda x:(x["first_approval"],x["application"],x["product_no"]))
        ingredients=sorted({r["ingredient"].casefold() for r in rows})
        g["fda_context"]={"status":"exact_name_match" if rows else "no_exact_name_match",
           "count":len(rows),"ingredients":ingredients,"rows":rows[:20],"source":meta,
           "truncated_rows":max(0,len(rows)-20),"scope":"exact name to US product archive; indications/formulation and RF rights unverified"}
        if rows and g["kind"]!="unknown":
            matched+=1
            if len(ingredients)==1 and ";" not in ingredients[0]:
                single+=1
                ingredient_groups[ingredients[0]].append(g["id"])
    report["summary"]["fda_exact_match_groups"]=matched
    report["summary"]["fda_single_ingredient_match_groups"]=single
    report["summary"]["data_coverage"]["fda_exact_match"]=matched
    report["fda_context"]={"status":"dated_snapshot","source":meta,
        "distinct_exact_ingredient_labels":len(ingredient_groups),
        "ingredient_groups":[{"ingredient":k,"candidate_ids":v} for k,v in sorted(ingredient_groups.items())],
        "note":"Дополнительная сверка по точной метке FDA. Отдельная группировка активного ингредиента не объединяет эффект или продукт; отсутствие совпадения не доказывает новизну."}
    return report
