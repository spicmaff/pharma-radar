"""Read-only, source-scoped keyword access to company-sourcepack/1.

No aliases, network, model, or clinical admission. Returned offsets refer to the
stored extracted Unicode text; raw SHA refers to the newly captured HTTP body.
"""
from __future__ import annotations
import hashlib, json, os, re, sqlite3
from pathlib import Path
from urllib.parse import quote

MAX_TERMS=12
MAX_TERM_CHARS=100
MAX_SOURCES=18
MAX_INDEX_BYTES=20_000_000
MAX_EXCERPT=800

def _digest(value):
    return hashlib.sha256(value).hexdigest()

def _base(status, reason=None):
    value={"schema":"company-source-search/1","status":status,"results":[],
        "clinical_authority":False,"current_registry_status_verified":False,
        "model_calls":0,"network_calls":0,"fallback_search_performed":False}
    if reason:value["reason"]=reason
    return value

def _plain_file(path, max_bytes):
    p=Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():
        raise ValueError("plain_absolute_file_required")
    if p.resolve()!=Path(os.path.abspath(p)):
        raise ValueError("symlink_path_not_allowed")
    size=p.stat().st_size
    if size>max_bytes:raise ValueError("file_size_limit")
    return p

def _terms(terms):
    if not isinstance(terms,list) or not 1<=len(terms)<=MAX_TERMS:
        raise ValueError("bounded_nonempty_terms_required")
    out=[];tokens=[]
    for term in terms:
        if not isinstance(term,str) or not term.strip() or len(term)>MAX_TERM_CHARS:
            raise ValueError("invalid_term")
        word=re.findall(r"\w+",term,flags=re.UNICODE)
        if not word or len(word)>12:raise ValueError("invalid_literal_term")
        # No stemming, prefix, synonym, ontology, or biological identity mapping.
        out.append(term)
        tokens.append(word)
    expression=" OR ".join('"'+ " ".join(w) +'"' for w in tokens)
    return out,tokens,expression

def _window(text, tokens):
    positions=[]
    for group in tokens:
        pattern=r"(?<!\w)"+r"\W+".join(re.escape(t) for t in group)+r"(?!\w)"
        found=re.search(pattern,text,flags=re.I|re.UNICODE)
        if found:positions.append(found.start())
    center=min(positions) if positions else 0
    start=max(0,center-180)
    end=min(len(text),start+MAX_EXCERPT)
    return start,end,text[start:end]

def search(index_path, terms: list[str], *, source_ids: list[str], limit: int = 4):
    """Return <=4 exact excerpts (<=800 chars) only from explicit source_ids.

    Unknown sources, absent scope, malformed/oversize input, changed index or
    incompatible schema return empty results plus a bounded error reason.
    Literal terms are OR-ed only within the caller's source subset.
    """
    result=_base("invalid_input")
    try:
        if isinstance(limit,bool) or not isinstance(limit,int) or not 1<=limit<=4:
            raise ValueError("limit_must_be_1_to_4")
        terms,tokens,expression=_terms(terms)
        if not isinstance(source_ids,list) or not 1<=len(source_ids)<=MAX_SOURCES:
            raise ValueError("bounded_nonempty_source_scope_required")
        if any(not isinstance(s,str) or re.fullmatch(r"[a-z0-9_]{1,64}",s) is None for s in source_ids):
            raise ValueError("invalid_source_id")
        if len(set(source_ids))!=len(source_ids):raise ValueError("duplicate_source_id")
        if not isinstance(index_path,(str,os.PathLike)):raise ValueError("invalid_index_path")
    except (ValueError,TypeError) as ex:
        result["reason"]=str(ex)[:160];return result
    try:
        index=_plain_file(index_path,MAX_INDEX_BYTES)
        mf=_plain_file(index.parent/"manifest.json",1_000_000)
        manifest=json.loads(mf.read_bytes())
        if manifest.get("schema")!="company-sourcepack/1" or manifest.get("clinical_authority") is not False:
            raise ValueError("unsupported_or_untrusted_sourcepack")
        expected=manifest.get("index")
        if not isinstance(expected,dict) or expected.get("path")!=index.name:
            raise ValueError("index_manifest_binding_mismatch")
        raw=index.read_bytes()
        if len(raw)!=expected.get("bytes") or _digest(raw)!=expected.get("sha256"):
            raise ValueError("index_hash_mismatch")
        uri="file:"+quote(str(index),safe="/")+"?mode=ro&immutable=1"
        with sqlite3.connect(uri,uri=True,timeout=0.25) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            meta=dict(db.execute("SELECT key,value FROM meta"))
            if meta.get("schema")!="company-source-index/1" or meta.get("clinical_authority")!="false":
                raise ValueError("unsupported_index_schema")
            placeholders=",".join("?" for _ in source_ids)
            source_rows=db.execute("SELECT source_id,url,raw_sha256,metadata_json FROM sources WHERE source_id IN ("+placeholders+")",source_ids).fetchall()
            byid={r[0]:r for r in source_rows}
            if set(byid)!=set(source_ids):
                value=_base("invalid_input","unknown_source_id")
                value["unknown_source_ids"]=[s for s in source_ids if s not in byid]
                return value
            rows=db.execute("""
                SELECT c.chunk_id,c.source_id,c.unit_id,c.page,c.section,c.text_start,c.text_end,
                  c.text,c.chunk_sha256,c.unit_text_sha256,c.locator_json
                FROM chunks_fts JOIN chunks c ON c.chunk_id=chunks_fts.chunk_id
                WHERE chunks_fts MATCH ? AND c.source_id IN ("""+placeholders+""")
                ORDER BY bm25(chunks_fts),c.source_id,c.unit_id,c.text_start LIMIT ?
            """,[expression,*source_ids,limit]).fetchall()
            results=[]
            for row in rows:
                chunk_id,sid,unit,page,section,begin,end,txt,chunk_hash,unit_hash,loc=row
                if _digest(txt.encode())!=chunk_hash or end-begin!=len(txt):
                    raise ValueError("chunk_integrity_mismatch")
                source=byid[sid];metadata=json.loads(source[3]);capture=metadata["capture"]
                if capture.get("outcome")!="captured" or capture.get("complete") is not True:
                    raise ValueError("ineligible_source_capture")
                if source[2]!=capture.get("sha256") or capture.get("requested_url")!=source[1]:
                    raise ValueError("source_integrity_binding_mismatch")
                a,b,excerpt=_window(txt,tokens)
                results.append({"source_id":sid,"url":source[1],"raw_sha256":source[2],
                    "raw_path":capture.get("raw_path"),"captured_at":capture.get("capture_finished_at"),
                    "checked_asof":capture.get("checked_asof"),"http_status":capture.get("http_status"),
                    "content_type":capture.get("content_type"),
                    "source_document_dates":metadata["profile_source"].get("document_dates",[]),
                    "current_source_or_registry_status":"not_established_by_capture",
                    "chunk_id":chunk_id,"chunk_sha256":chunk_hash,"unit_text_sha256":unit_hash,
                    "page":page,"section":section,
                    "locator":{"unit_id":unit,"chunk_start":begin,"chunk_end":end,
                        "excerpt_start":begin+a,"excerpt_end":begin+b,
                        "offset_basis":"Unicode codepoints in extracted unit text; not raw-byte offsets"},
                    "text":excerpt,"excerpt_sha256":_digest(excerpt.encode()),
                    "clinical_authority":False})
            value=_base("matched" if results else "no_match")
            value.update({"terms":terms,"source_ids":source_ids,"match_mode":"unicode61 literal-token phrases OR within explicit sources",
                "limit":limit,"results":results,"index_sha256":expected["sha256"],
                "sourcepack_manifest_sha256":_digest(mf.read_bytes()),
                "source_gaps":[{"source_id":sid,"capture_outcome":json.loads(byid[sid][3])["capture"]["outcome"],
                    "extraction_status":json.loads(byid[sid][3])["extraction"]["status"],
                    "index_coverage":json.loads(byid[sid][3])["capture"].get("index_coverage")}
                    for sid in source_ids if json.loads(byid[sid][3])["capture"]["outcome"]!="captured"
                    or json.loads(byid[sid][3])["extraction"]["status"]!="extracted"
                    or json.loads(byid[sid][3])["capture"].get("index_coverage",{}).get("truncated",False)]})
            return value
    except (OSError,ValueError,KeyError,TypeError,json.JSONDecodeError,sqlite3.Error) as ex:
        return _base("unavailable",str(ex)[:180])

def main():
    import argparse
    parser=argparse.ArgumentParser(description="Local company metadata search; no model/network.")
    parser.add_argument("--index",required=True)
    parser.add_argument("--term",action="append",required=True)
    parser.add_argument("--source-id",action="append",required=True)
    parser.add_argument("--limit",type=int,default=4)
    args=parser.parse_args()
    print(json.dumps(search(args.index,args.term,source_ids=args.source_id,limit=args.limit),ensure_ascii=False,indent=2))
if __name__=="__main__":main()
