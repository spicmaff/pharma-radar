"""Compact query history from the same authorized RADAR_DATA only."""
from pathlib import Path
import heapq,json,re
from copy import deepcopy
SCHEMA="research-query-history/1"
def metadata(record):
    if not isinstance(record,dict):raise ValueError("History record must be an object")
    identifier=record.get("id")
    if not isinstance(identifier,str) or not re.fullmatch("[0-9a-f]{32}",identifier):raise ValueError("Invalid history query id")
    text=lambda name:record.get(name) if isinstance(record.get(name),str) else None
    link=lambda name:text(name) if re.fullmatch("[0-9a-f]{32}",text(name) or "") else None
    return {"id":identifier,"question":(text("question") or "Сохранённый запрос — открыть исходную запись")[:3000],
            "created":text("created"),"speed":record.get("speed") if record.get("speed") in ("fast","full","deep") else None,
            "lane":record.get("lane") if record.get("lane") in ("interactive","bulk") else None,
            "state":text("state") or "saved","parent":link("parent"),"replay_of":link("replay_of")}
def remember(directory,record,writer):
    root=Path(directory);index=root/"question-history"
    if index.is_symlink():raise ValueError("History directory must not be a symlink")
    value=metadata(record);target=index/(value["id"]+".json")
    if target.is_symlink():raise ValueError("History entry must not be a symlink")
    writer(target,value)
def recent(directory,*,offset=0,limit=20):
    if type(offset) is not int or not 0<=offset<=10000:raise ValueError("History offset is outside limits")
    if type(limit) is not int or not 1<=limit<=50:raise ValueError("History limit is outside limits")
    root=Path(directory);candidates={};unavailable=[]
    # Legacy queries remain readable without migration or rewriting their bytes.
    for folder,indexed in ((root/"questions",False),(root/"question-history",True)):
        if folder.is_symlink():
            unavailable.append(dict(reason="unsafe_history_directory",source="index" if indexed else "queries"));continue
        if not folder.exists():continue
        for p in folder.iterdir():
            if p.is_symlink() or not p.is_file() or not re.fullmatch("[0-9a-f]{32}\\.json",p.name):continue
            if p.stem not in candidates or indexed:candidates[p.stem]=(p,indexed)
    latest=heapq.nlargest(offset+limit+1,candidates.values(),key=lambda value:(value[0].stat().st_mtime_ns,value[0].stem))
    selected=latest[offset:offset+limit];rows=[]
    for p,indexed in selected:
        try:
            if p.stat().st_size>(32768 if indexed else 2*1024*1024):
                rows.append(dict(id=p.stem,question="Сохранённый запрос — открыть исходную запись",created=None,state="saved",speed=None,lane=None,parent=None,replay_of=None))
                unavailable.append(dict(id=p.stem,reason="legacy_large_snapshot_open_directly"));continue
            value=json.loads(p.read_bytes())
            if not isinstance(value,dict) or value.get("id")!=p.stem:raise ValueError("History file identity mismatch")
            rows.append(metadata(value))
        except (OSError,ValueError,TypeError):
            unavailable.append(dict(id=p.stem,reason="unreadable_metadata"))
    return dict(schema=SCHEMA,items=rows,offset=offset,limit=limit,total=len(candidates),
                has_more=len(latest)>offset+limit and offset+limit<=10000,unavailable=unavailable,window_limited=len(candidates)>10000+limit,
                scope="saved_queries_in_current_data_directory",ordering="recently_saved_first")
