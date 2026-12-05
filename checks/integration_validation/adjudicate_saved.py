"""Disclosed post-hoc query review; immutable raw/corpus and strict metrics survive."""
from copy import deepcopy
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse
import gzip
import json
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from checks.integration_validation.query_audit import SCHEMA,evaluate_case,normalized

HERE=Path(__file__).resolve().parent

def matching_entities(result,rule):
    labels={normalized(x) for x in rule["actual_labels"]}
    return [e for e in result.get("entities",[]) if e.get("kind")==rule["kind"]
        and e.get("polarity")=="include" and rule["ontology_id"] in e.get("ids",[])
        and normalized(e.get("canonical")) in labels]

def reviewed_expectation(case,result,spec):
    view=deepcopy(case);decisions=[]
    for rule in spec.get("rules",[]):
        matches=matching_entities(result,rule)
        subtype = rule["type"] == "explicit_requested_subtype"
        if subtype:
            if not any(normalized(p) in normalized(case["question"]) for p in rule["question_phrases"]):
                continue
            # The reviewed expectation belongs to the question, even if an
            # erroneous product returned only the unqualified antibody class.
            labels = rule["actual_labels"]
        elif matches:
            labels = [e["canonical"] for e in matches]
        else:
            continue
        wanted={normalized(x) for x in rule["expected_labels"]}
        changed=False
        for alternatives in view["expected"].get(rule["retrieval_field"],[]):
            if wanted.intersection(normalized(x) for x in alternatives):
                if subtype:
                    alternatives[:] = [v for v in alternatives if normalized(v) not in wanted]
                    forbidden = view["expected"].setdefault("forbidden_includes", {}).setdefault(rule["retrieval_field"], [])
                    forbidden.extend(v for v in rule["expected_labels"] if v not in forbidden)
                for label in labels:
                    if label not in alternatives:alternatives.append(label);changed=True
        for expected in view["expected"].get("entities",[]):
            if expected["kind"]==rule["kind"] and wanted.intersection(normalized(x) for x in expected["any_of"]):
                if subtype:
                    expected["any_of"][:] = [v for v in expected["any_of"] if normalized(v) not in wanted]
                for label in labels:
                    if label not in expected["any_of"]:expected["any_of"].append(label);changed=True
        if changed:decisions.append({"rule_id":rule["id"],"ontology_id":rule["ontology_id"],
            "source_url":rule["source_url"],"reason":rule["reason"],"actual_labels":labels})
    for rule in spec.get("corpus_errors",[]):
        if case["id"]!=rule["case_id"] or case["question"]!=rule["question"]:continue
        if not matching_entities(result,rule):continue
        view["expected"]=deepcopy(rule["corrected_expected"])
        view["required_texts"]=deepcopy(rule["corrected_required_texts"])
        decisions.append({"rule_id":rule["id"],"ontology_id":rule["ontology_id"],
            "source_url":rule["source_url"],"reason":rule["reason"],"corpus_error":True})
    return view,decisions

def evaluate_reviewed(case, result, spec):
    view, decisions = reviewed_expectation(case, result, spec)
    checks = evaluate_case(view, result)
    rules = {rule["id"]: rule for rule in spec["rules"]}
    for decision in decisions:
        rule = rules.get(decision["rule_id"])
        if not rule:
            continue
        matching = matching_entities(result, rule)
        bindings = []
        for entity in matching:
            source = entity.get("source") or {}
            start, end = source.get("start"), source.get("end")
            if not (type(start) is int and type(end) is int and 0 <= start < end <= len(case["question"])
                    and case["question"][start:end] == source.get("text")):
                continue
            if rule["type"] == "explicit_requested_subtype" and normalized(source["text"]) not in {
                    normalized(phrase) for phrase in rule["question_phrases"]}:
                continue
            bindings.extend(c for c in result.get("constraints", []) if c.get("source") == source
                            and c.get("kind") == rule["kind"] and c.get("polarity") == "include"
                            and c.get("value") == entity["canonical"] and rule["ontology_id"] in c.get("ontology_ids", [])
                            and c.get("enforcement") in ("native", "post_filter"))
        if not bindings:
            error = "reviewed ontology term lacks the matching enforced source span: " + rule["id"]
            checks["semantic_errors"].append(error)
            checks["safety_errors"].append(error)
            checks["semantic_pass"] = checks["safety_pass"] = False
    return view, decisions, checks


def validate_spec(spec,cases_raw):
    if sha256(cases_raw).hexdigest()!=spec["corpus_sha256"]:
        raise ValueError("adjudication is not approved for this frozen corpus")
    source=ROOT/spec["ontology_fixture"]["path"]
    if sha256(source.read_bytes()).hexdigest()!=spec["ontology_fixture"]["sha256"]:
        raise ValueError("pinned ontology changed; review is required")
    records={r["id"]:r for r in json.loads(gzip.decompress(source.read_bytes()))["records"]}
    for rule in spec["rules"]:
        record=records[rule["ontology_id"]]
        official={normalized(record["label"]),*(normalized(x) for x in record["aliases"])}
        if rule["type"]=="exact_ontology_alias":
            if not all(normalized(x) in official for x in rule["expected_labels"]+rule["actual_labels"]):
                raise ValueError("declared alias not present in the pinned official descriptor")
        elif rule["type"]=="explicit_requested_subtype":
            if record["label"]!="Antibodies, Bispecific" or rule["ontology_id"]!="MESH:D018033":
                raise ValueError("unreviewed subtype")
        else:raise ValueError("unreviewed adjudication kind")

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source",type=Path,required=True)
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument("--cases",type=Path,default=HERE/"query_cases.jsonl")
    cli.add_argument("--review",type=Path,default=HERE/"query_adjudications.json")
    args=cli.parse_args(argv)
    out=args.out.resolve();source=args.source.resolve()
    if out.is_relative_to(source) or out.is_relative_to(ROOT):
        cli.error("review output must be separate from raw experiment and source tree")
    corpus_raw=args.cases.read_bytes()
    spec=json.loads(args.review.read_bytes());validate_spec(spec,corpus_raw)
    cases={c["id"]:c for c in (json.loads(l) for l in corpus_raw.splitlines())}
    out.mkdir(parents=True,exist_ok=False)
    rows=[];hashes={};rule_counts=Counter()
    for path in sorted((source/"raw").glob("*.json")):
        data=path.read_bytes();hashes[path.name]=sha256(data).hexdigest()
        raw=json.loads(data);case=cases[raw["case_id"]]
        if raw["question"]!=case["question"] or raw["expected"]!=case["expected"]:
            raise ValueError("raw/corpus binding mismatch")
        if not isinstance(raw.get("result"),dict):
            strict=reviewed=raw["checks"];decisions=[];view=case
        else:
            strict=evaluate_case(case,raw["result"])
            view,decisions,reviewed=evaluate_reviewed(case,raw["result"],spec)
        for d in decisions:rule_counts[d["rule_id"]]+=1
        rows.append({"case_id":case["id"],"question":case["question"],"repeat":raw["repeat"],
            "raw_sha256":hashes[path.name],"published_checks":raw["checks"],
            "strict_current":strict,"reviewed":reviewed,"adjudications":decisions,
            "original_expected":case["expected"],"reviewed_expected":view["expected"],
            "original_required_texts":case["required_texts"],"reviewed_required_texts":view["required_texts"]})
    def aggregate(key):
        return {k:sum(r[key][k] for r in rows) for k in ("schema_pass","semantic_pass","safety_pass")}
    summary={"schema":"integration-query-adjudication-view/2","post_hoc":True,"blind":False,
        "product_rerun":False,"source":str(source),"scorer_schema":SCHEMA,"attempts":len(rows),
        "corpus_sha256":sha256(corpus_raw).hexdigest(),"review_sha256":sha256(args.review.read_bytes()).hexdigest(),
        "published":aggregate("published_checks"),"strict_current":aggregate("strict_current"),
        "reviewed":aggregate("reviewed"),"reviewed_rows":sum(bool(r["adjudications"]) for r in rows),
        "adjudications_by_rule":dict(rule_counts),
        "changed_scores":sum(any(r["strict_current"][k]!=r["reviewed"][k] for k in ("schema_pass","semantic_pass","safety_pass")) for r in rows),
        "source_outputs_unchanged":all(sha256((source/"raw"/name).read_bytes()).hexdigest()==v for name,v in hashes.items()),
        "limitations":["Reviewed view is post-hoc and never replaces original strict results.",
            "Exact ontology aliases and explicitly requested subtype are applied only with matching IDs.",
            "A declared corpus error remains visible; no blind/general clinical accuracy is inferred."]}
    for name,obj in (("metrics.json",summary),("rows.json",rows),("review.json",spec)):
        (out/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n")
    for filename in ("query_audit.py","adjudicate_saved.py"):
        (out/filename).write_bytes((HERE/filename).read_bytes())
    print(json.dumps(summary,ensure_ascii=False,indent=2))

if __name__=="__main__":main()
