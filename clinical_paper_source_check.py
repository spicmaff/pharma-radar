"""Reproduce the three PMID checks from current public EFetch XML, without storing abstracts.
Intended for the release canary; ordinary unit tests use only factual projections.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import clinical_papers as papers


def fetch_facts():
    pmids=sorted(s["pmid"] for s in papers.PAPERS.values())
    url="https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?"+urllib.parse.urlencode(
        dict(db="pubmed",retmode="xml",id=",".join(pmids)))
    with urllib.request.urlopen(url,timeout=25) as response:
        raw=response.read(1500001)
    if len(raw)>1_500_000 or b"<!ENTITY" in raw.upper():
        raise ValueError("Invalid response size/format")
    root=ET.fromstring(raw)
    articles={a.findtext("./MedlineCitation/PMID"):a for a in root.findall("PubmedArticle")}
    fixtures=[]
    for aid,spec in papers.PAPERS.items():
        article=articles[spec["pmid"]]
        outcome=papers.extract_projection(aid,article)
        if outcome["status"]!="verified":
            raise ValueError(aid+" "+outcome["reason"])
        fixtures.append(dict(asset=aid,pmid=spec["pmid"],doi=spec["doi"],trial=aid.upper(),count=len(outcome["observations"]),
                             methods_sha256=outcome["methods_sha256"],results_sha256=outcome["results_sha256"],
                             projection_sha256=hashlib.sha256(papers._dump(outcome)).hexdigest(),
                             observations=[{k:v for k,v in o.items() if k in ("id","value","unit","ci95","p_value","week","statistic","role","comparator")}
                                           for o in outcome["observations"]]))
        # A changed source paragraph, even with every identifier unchanged, must not inherit the reviewed result.
        results=article.find("./MedlineCitation/Article/Abstract/AbstractText[@Label='RESULTS']")
        results.text="Updated results."
        if papers.extract_projection(aid,article)["status"]!="abstained":
            raise ValueError("Changed source text was accepted")
    return dict(captured_at=dt.datetime.now(dt.timezone.utc).isoformat(),source=url,source_response_sha256=hashlib.sha256(raw).hexdigest(),
                raw_retained=False,documents=fixtures)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path)
    args=p.parse_args()
    facts=fetch_facts()
    if args.output:
        args.output.write_text(json.dumps(facts,ensure_ascii=False,indent=2))
    print(json.dumps({row["asset"]:row["count"] for row in facts["documents"]}))
