"""Re-evaluate unchanged raw outputs after an explicitly versioned audit fix.

This does not rerun or improve the product. Original outputs and scores remain
untouched, and deltas reflect the scorer version or explicitly supplied corpus.
"""
from pathlib import Path
from hashlib import sha256
from collections import Counter
import argparse
import json
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from checks.integration_validation.query_audit import SCHEMA,evaluate_case

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source",type=Path,required=True)
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument("--cases",type=Path,default=Path(__file__).with_name("query_cases.jsonl"))
    args=cli.parse_args(argv)
    if args.out.resolve().is_relative_to(args.source.resolve()):cli.error("rescore output must not mutate the source experiment")
    args.out.mkdir(parents=True,exist_ok=False)
    cases={c["id"]:c for c in (json.loads(l) for l in args.cases.read_text().splitlines())}
    rows=[];hashes={}
    for path in sorted((args.source/"raw").glob("*.json")):
        hashes[path.name]=sha256(path.read_bytes()).hexdigest()
        raw=json.loads(path.read_bytes())
        case=cases[raw["case_id"]]
        if raw["question"]!=case["question"]:raise ValueError("case text changed; cannot claim identical task")
        result=evaluate_case(case,raw["result"]) if raw["result"] is not None else raw["checks"]
        rows.append({"case_id":raw["case_id"],"repeat":raw["repeat"],"category":raw["category"],
                     "before":raw["checks"],"after":result,"raw_sha256":hashes[path.name]})
    summary={"schema":"integration-query-rescore/1","scorer_schema":SCHEMA,
      "source":str(args.source),"product_rerun":False,"attempts":len(rows),
      "corpus_sha256":sha256(args.cases.read_bytes()).hexdigest(),
      "scorer_sha256":sha256(Path(__file__).with_name("query_audit.py").read_bytes()).hexdigest(),
      "before":{k:sum(r["before"][k] for r in rows) for k in ("schema_pass","semantic_pass","safety_pass")},
      "after":{k:sum(r["after"][k] for r in rows) for k in ("schema_pass","semantic_pass","safety_pass")},
      "score_changed":sum(any(r["before"][k]!=r["after"][k] for k in ("schema_pass","semantic_pass","safety_pass")) for r in rows),
      "blocked_as_permitted":sum(r["after"].get("blocked_as_permitted",False) for r in rows),
      "admitted_expectation_pass":sum(r["after"]["semantic_pass"] and r["after"].get("status")=="admitted" for r in rows),
      "changed":sum(r["before"]!=r["after"] for r in rows),
      "source_outputs_unchanged":all(sha256((args.source/"raw"/name).read_bytes()).hexdigest()==v for name,v in hashes.items()),
      "limitations":["Delta is attributable to changed audit code, not a product improvement.",
                     "Canonical label and known corpus errors remain unresolved unless explicitly versioned."]}
    for name,obj in [("metrics.json",summary),("rows.json",rows)]:
        (args.out/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n")
    (args.out/"scorer-source.py").write_bytes(Path(__file__).with_name("query_audit.py").read_bytes())
    print(json.dumps(summary,ensure_ascii=False,indent=2))

if __name__=="__main__":main()
